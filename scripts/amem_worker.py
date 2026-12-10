"""Isolated A-MEM worker. Protocol is JSON lines on stdout; diagnostics go to stderr."""
import argparse
from contextlib import redirect_stdout
import io
import json
import logging
import sys


class AMemWorker:
    def __init__(self, memory, client, model):
        self.memory = memory
        self.client = client
        self.model = model
        self.usage = None
        self.call_error = None
        if client is not None:
            create = client.chat.completions.create
            def counted(*args, **kwargs):
                try:
                    response = create(*args, **kwargs)
                except Exception as exc:
                    if self.usage is not None:
                        self.usage.append({'output_tokens': None, 'status': 'error'})
                    self.call_error = str(exc)
                    raise
                usage = getattr(response, 'usage', None)
                tokens = getattr(usage, 'completion_tokens', None)
                choice = response.choices[0] if getattr(response, 'choices', None) else None
                truncated = choice is None or getattr(choice, 'finish_reason', None) != 'stop'
                if self.usage is not None:
                    call = {'output_tokens': tokens if type(tokens) is int and tokens >= 0 else None}
                    content = getattr(getattr(choice, 'message', None), 'content', None)
                    if isinstance(content, str): call['raw_response'] = content
                    if truncated: call['status'] = 'truncated'
                    self.usage.append(call)
                if truncated:
                    self.call_error = 'model response truncated or incomplete'
                    raise ValueError(self.call_error)
                return response
            client.chat.completions.create = counted

    def _add(self, text):
        class Capture(logging.Handler):
            def __init__(self): super().__init__(logging.ERROR); self.errors = []
            def emit(self, record): self.errors.append(record.getMessage())
        handler = Capture()
        logger = logging.getLogger('agentic_memory')
        logger.addHandler(handler)
        self.call_error = None
        printed = io.StringIO()
        try:
            with redirect_stdout(printed):
                ident = self.memory.add_note(text)
            errors = handler.errors
            if self.call_error: errors.append(self.call_error)
            if 'Error analyzing content:' in printed.getvalue(): errors.append(printed.getvalue().strip())
            if errors: raise RuntimeError('; '.join(errors))
            return ident
        finally:
            logger.removeHandler(handler)
            if printed.getvalue(): print(printed.getvalue(), file=sys.stderr)

    def execute(self, req):
        op = req['op']
        if op == 'seed':
            self._add(req['text'])
            return None
        if op == 'update':
            self.usage = []
            try:
                ident = self._add(req['text'])
                return {'result': {'results': [{'event': 'ADD', 'id': ident}]}, 'model_calls': list(self.usage)}
            finally:
                self.last_usage = self.usage
                self.usage = None
        if op == 'read':
            ids = self.memory.retriever.collection.get(include=[])['ids']
            if set(ids) != set(self.memory.memories) or len(ids) != len(self.memory.memories):
                raise ValueError('A-MEM in-memory and Chroma IDs disagree')
            return [{'id': ident, 'memory': note.content} for ident, note in self.memory.memories.items()]
        if op == 'search':
            if not self.memory.memories: return []
            return [{'id': x['id'], 'memory': x['content'],
                     'timestamp': getattr(self.memory.memories[x['id']], 'timestamp', '')}
                    for x in self.memory.search(req['question'], k=req.get('limit', 5))]
        if op == 'answer':
            hits = req['hits']
            if not isinstance(hits, list): raise ValueError('invalid retrieved hits')
            memories = [x['memory'] for x in hits if isinstance(x, dict) and isinstance(x.get('memory'), str)]
            prompt = 'Retrieved memory records (JSON array):\n' + json.dumps(memories, ensure_ascii=False) + '\n\nQuestion: ' + req['question']
            response = self.client.chat.completions.create(model=self.model, temperature=0, max_tokens=256,
                messages=[{'role': 'system', 'content': 'Answer using only retrieved memory records. If unknown or conflicting, say so. Give a concise answer.'}, {'role': 'user', 'content': prompt}])
            answer = response.choices[0].message.content
            if not isinstance(answer, str) or not answer.strip(): raise ValueError('empty QA answer')
            return answer.strip()
        raise ValueError('unknown operation: ' + str(op))


def create_worker(args):
    import chromadb
    from chromadb.config import Settings
    from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
    import agentic_memory.memory_system as upstream
    from agentic_memory.retrievers import ChromaRetriever
    from openai import OpenAI

    class IsolatedRetriever(ChromaRetriever):
        def __init__(self, collection_name='memories', model_name='all-MiniLM-L6-v2'):
            self.client = chromadb.PersistentClient(path=args.db, settings=Settings(allow_reset=True, anonymized_telemetry=False))
            self.embedding_function = SentenceTransformerEmbeddingFunction(model_name=model_name, device='cpu')
            self.collection = self.client.get_or_create_collection(name=collection_name, embedding_function=self.embedding_function)

    upstream.ChromaRetriever = IsolatedRetriever
    memory = upstream.AgenticMemorySystem(model_name=args.embedding, llm_backend='openai', llm_model=args.model, api_key='local-only')
    client = OpenAI(base_url=args.url, api_key='local-only', timeout=900)
    memory.llm_controller.llm.client = client
    return AMemWorker(memory, client, args.model)


def main():
    parser = argparse.ArgumentParser()
    for arg in ('db', 'model', 'url', 'embedding'): parser.add_argument('--' + arg, required=True)
    args = parser.parse_args()
    protocol = sys.stdout
    sys.stdout = sys.stderr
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
                response['model_calls'] = getattr(worker, 'last_usage', None)
        protocol.write(json.dumps(response, ensure_ascii=False) + '\n')
        protocol.flush()


if __name__ == '__main__': main()
