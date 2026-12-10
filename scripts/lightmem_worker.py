"""LightMem worker: JSON lines on stdout, upstream diagnostics on stderr."""
import argparse
import concurrent.futures
from contextlib import contextmanager
from datetime import datetime
import json
import math
import sys
import threading


@contextmanager
def checked_threadpool_maps():
    """Consume executor.map results so upstream cannot discard task exceptions."""
    cls = concurrent.futures.ThreadPoolExecutor
    original = cls.map
    def checked(self, *args, **kwargs):
        return iter(list(original(self, *args, **kwargs)))
    cls.map = checked
    try:
        yield
    finally:
        cls.map = original


def validate_model_json(text, phase):
    try:
        obj = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError('invalid model JSON') from exc
    if phase == 'extract':
        if not isinstance(obj, dict) or not isinstance(obj.get('data'), list):
            raise ValueError('invalid extraction JSON data')
        for fact in obj['data']:
            if not isinstance(fact, dict) or type(fact.get('source_id')) is not int or fact['source_id'] < 0 or not isinstance(fact.get('fact'), str) or not fact['fact'].strip():
                raise ValueError('invalid extraction JSON fact')
    elif phase == 'update':
        if not isinstance(obj, dict) or obj.get('action') not in ('update', 'delete', 'ignore'):
            raise ValueError('invalid update action')
        if obj['action'] == 'update' and (not isinstance(obj.get('new_memory'), str) or not obj['new_memory'].strip()):
            raise ValueError('invalid update action new_memory')
    return obj


class LightMemWorker:
    def __init__(self, memory, client, model, entry_type):
        self.memory, self.client, self.model, self.entry_type = memory, client, model, entry_type
        self.usage = None
        self.last_usage = None
        self.errors = []
        self.phase = None
        self.lock = threading.Lock()
        if client is not None:
            create = client.chat.completions.create
            def counted(*args, **kwargs):
                try:
                    response = create(*args, **kwargs)
                    choice = response.choices[0] if getattr(response, 'choices', None) else None
                    usage = getattr(response, 'usage', None)
                    tokens = getattr(usage, 'completion_tokens', None)
                    content = getattr(getattr(choice, 'message', None), 'content', None)
                    item = {'output_tokens': tokens if type(tokens) is int and tokens >= 0 else None}
                    if isinstance(content, str): item['raw_response'] = content
                    if choice is None or getattr(choice, 'finish_reason', None) != 'stop':
                        item['status'] = 'truncated'
                        raise ValueError('model response truncated or incomplete')
                    if self.phase in ('extract', 'update'):
                        validate_model_json(content, self.phase)
                    return response
                except Exception as exc:
                    with self.lock:
                        self.errors.append(f'{type(exc).__name__}: {exc}')
                    if 'item' not in locals(): item = {'output_tokens': None, 'status': 'error'}
                    raise
                finally:
                    if self.usage is not None and 'item' in locals():
                        with self.lock: self.usage.append(item)
            client.chat.completions.create = counted
        compressor = getattr(getattr(memory, 'compressor', None), 'inner_compressor', None)
        if compressor is not None:
            original_compress = compressor.compress_prompt
            def checked_compress(*args, **kwargs):
                try: return original_compress(*args, **kwargs)
                except Exception as exc:
                    with self.lock: self.errors.append(f'compression {type(exc).__name__}: {exc}')
                    raise
            compressor.compress_prompt = checked_compress

    def _check_errors(self):
        if self.errors: raise RuntimeError('; '.join(self.errors))

    def execute(self, req):
        op = req['op']
        if op == 'seed':
            dt = datetime.fromisoformat('2000-01-01T00:00:00')
            entry = self.entry_type(time_stamp=dt.isoformat(timespec='milliseconds'),
                float_time_stamp=dt.timestamp(), weekday='Sat', memory=req['text'],
                entry_type='factual', speaker_id='user', speaker_name='User')
            self.memory.offline_update([entry])
            readback = self.execute({'op': 'read'})
            if len(readback) != 1 or readback[0]['id'] != entry.id or readback[0]['memory'] != req['text']:
                raise ValueError('LightMem seed readback mismatch')
            return None
        if op == 'read':
            result = []
            for entry in self.memory.embedding_retriever.get_all(with_vectors=False):
                value = entry.get('payload', {}).get('memory')
                if not isinstance(value, str): raise ValueError('invalid stored LightMem text')
                result.append({'id': str(entry['id']), 'memory': value,
                               'timestamp': entry['payload'].get('time_stamp', '')})
            return result
        if op == 'update':
            self.usage, self.errors = [], []
            try:
                before = {item['id']: item['memory'] for item in self.execute({'op': 'read'})}
                self.phase = 'extract'
                with checked_threadpool_maps():
                    result = self.memory.add_memory(messages=[{'role': 'user', 'content': req['text'],
                        'time_stamp': '2000-01-02T00:00:00', 'speaker_id': 'user', 'speaker_name': 'User'}],
                        force_segment=True, force_extract=True)
                self._check_errors()
                if not isinstance(result, dict) or not result.get('api_call_nums'):
                    raise ValueError('LightMem extraction did not execute')
                self.phase = None
                with checked_threadpool_maps():
                    self.memory.construct_update_queue_all_entries(top_k=20, keep_top_n=10, max_workers=1)
                queue_scores = []
                for entry in self.memory.embedding_retriever.get_all(with_vectors=False):
                    queue = entry.get('payload', {}).get('update_queue', [])
                    if not isinstance(queue, list): raise ValueError('invalid update queue')
                    candidates = []
                    for item in queue:
                        score = item.get('score')
                        if not isinstance(score, (int, float)) or not math.isfinite(score): raise ValueError('invalid queue score')
                        candidates.append({'id': str(item['id']), 'score': float(score), 'passes_threshold': score >= 0.8})
                    queue_scores.append({'id': str(entry['id']), 'candidates': candidates})
                print('LightMem queue scores: ' + json.dumps(queue_scores, ensure_ascii=False), file=sys.stderr, flush=True)
                self.phase = 'update'
                with checked_threadpool_maps():
                    self.memory.offline_update_all_entries(score_threshold=0.8, max_workers=1)
                self._check_errors()
                after = {item['id']: item['memory'] for item in self.execute({'op': 'read'})}
                actions = []
                for ident, text in before.items():
                    if ident not in after:
                        actions.append({'event': 'DELETE', 'id': ident, 'old_memory': text})
                    elif after[ident] != text:
                        actions.append({'event': 'UPDATE', 'id': ident, 'old_memory': text, 'memory': after[ident]})
                for ident, text in after.items():
                    if ident not in before:
                        actions.append({'event': 'ADD', 'id': ident, 'memory': text})
                return {'result': {'results': actions, 'queue_scores': queue_scores, 'extraction': result},
                        'queue_scores': queue_scores, 'model_calls': list(self.usage)}
            finally:
                self.last_usage, self.usage, self.phase = list(self.usage), None, None
        if op == 'search':
            vector = self.memory.text_embedder.embed(req['question'])
            hits = self.memory.embedding_retriever.search(query_vector=vector, limit=req.get('limit', 10), return_full=True)
            return [{'id': str(hit['id']), 'memory': hit['payload']['memory'], 'score': hit['score'],
                     'timestamp': hit['payload'].get('time_stamp', '')} for hit in hits]
        if op == 'answer':
            if not isinstance(req['hits'], list): raise ValueError('invalid hits')
            memories = [x['memory'] for x in req['hits']]
            prompt = 'Retrieved memory records (JSON array):\n' + json.dumps(memories, ensure_ascii=False) + '\n\nQuestion: ' + req['question']
            response = self.client.chat.completions.create(model=self.model, temperature=0, max_tokens=256,
                messages=[{'role': 'system', 'content': 'Answer using only retrieved memory records. If unknown or conflicting, say so. Give a concise answer.'}, {'role': 'user', 'content': prompt}])
            answer = response.choices[0].message.content
            if not isinstance(answer, str) or not answer.strip(): raise ValueError('empty QA answer')
            return answer.strip()
        raise ValueError('unknown operation: ' + str(op))


def create_worker(args):
    from lightmem.memory.lightmem import LightMemory
    from lightmem.memory.utils import MemoryEntry
    config = {
        'pre_compress': True,
        'pre_compressor': {'model_name': 'llmlingua-2', 'configs': {'llmlingua_config': {
            'model_name': args.compressor, 'device_map': 'cpu', 'use_llmlingua2': True}}},
        'topic_segment': True, 'precomp_topic_shared': True,
        'topic_segmenter': {'model_name': 'llmlingua-2'},
        'messages_use': 'user_only', 'metadata_generate': True, 'text_summary': True,
        'memory_manager': {'model_name': 'openai', 'configs': {'model': args.model, 'api_key': 'local-only',
            'openai_base_url': args.url, 'temperature': 0.0, 'top_p': 1.0, 'max_tokens': 2048}},
        'index_strategy': 'embedding', 'text_embedder': {'model_name': 'huggingface', 'configs': {
            'model': args.embedding, 'embedding_dims': 1024, 'model_kwargs': {'device': 'cpu', 'local_files_only': True}}},
        'retrieve_strategy': 'embedding', 'embedding_retriever': {'model_name': 'qdrant', 'configs': {
            'collection_name': 'memories', 'embedding_model_dims': 1024, 'path': args.db, 'on_disk': True}},
        'update': 'offline',
    }
    memory = LightMemory.from_config(config)
    return LightMemWorker(memory, memory.manager.client, args.model, MemoryEntry)


def main():
    parser = argparse.ArgumentParser()
    for arg in ('db', 'model', 'url', 'embedding', 'compressor'): parser.add_argument('--' + arg, required=True)
    args = parser.parse_args()
    protocol, sys.stdout = sys.stdout, sys.stderr
    worker = None
    for line in sys.stdin:
        req = None
        try:
            req = json.loads(line)
            if worker is None: worker = create_worker(args)
            response = {'ok': True, 'result': worker.execute(req)}
        except Exception as exc:
            response = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
            if isinstance(req, dict) and req.get('op') == 'update' and worker is not None:
                response['model_calls'] = worker.last_usage
        protocol.write(json.dumps(response, ensure_ascii=False) + '\n')
        protocol.flush()


if __name__ == '__main__': main()
