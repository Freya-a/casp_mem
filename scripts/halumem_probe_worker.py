"""Probe-only wrapper around the existing A-MEM and LightMem workers."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def create(args):
    if args.method == 'amem':
        from scripts.amem_worker import create_worker
        worker = create_worker(args)
        retriever = worker.memory.retriever
        prompt = retriever.embedding_function._model.prompts.get('query')
        if not isinstance(prompt, str) or not prompt:
            raise ValueError('embedding model has no query prompt')
        original_search = retriever.search
        def search(query, k=5):
            return original_search(prompt + query, k=k)
        retriever.search = search
        return worker
    from scripts.lightmem_worker import create_worker
    worker = create_worker(args)
    model = worker.memory.text_embedder.model
    if not model.prompts.get('query'):
        raise ValueError('embedding model has no query prompt')
    original = worker.execute
    def execute(req):
        if req['op'] != 'search':
            return original(req)
        vector = model.encode(req['question'], convert_to_numpy=True, prompt_name='query').tolist()
        hits = worker.memory.embedding_retriever.search(query_vector=vector, limit=req.get('limit', 20), return_full=True)
        return [{'id': str(hit['id']), 'memory': hit['payload']['memory'], 'score': hit['score'],
                 'timestamp': hit['payload'].get('time_stamp', '')} for hit in hits]
    worker.execute = execute
    return worker


def snapshot_amem(worker):
    memory = worker.memory
    collection = memory.retriever.collection
    data = collection.get(include=['embeddings', 'documents', 'metadatas'])
    ids = list(data['ids'])
    if set(ids) != set(memory.memories) or len(ids) != len(memory.memories):
        raise ValueError('cannot checkpoint inconsistent A-MEM state')
    embeddings = data['embeddings']
    if hasattr(embeddings, 'tolist'):
        embeddings = embeddings.tolist()
    return {'version': 1, 'evo_cnt': memory.evo_cnt,
            'notes': {ident: dict(memory.memories[ident].__dict__) for ident in ids},
            'collection': {'ids': ids, 'embeddings': embeddings,
                           'documents': data['documents'], 'metadatas': data['metadatas']}}


def restore_amem(worker, state):
    from agentic_memory.memory_system import MemoryNote
    if not isinstance(state, dict) or state.get('version') != 1:
        raise ValueError('invalid A-MEM checkpoint version')
    data = state['collection']; ids = data['ids']; notes = state['notes']
    if len(ids) != len(set(ids)) or set(ids) != set(notes):
        raise ValueError('invalid A-MEM checkpoint IDs')
    if any(len(data[name]) != len(ids) for name in ('embeddings', 'documents', 'metadatas')):
        raise ValueError('invalid A-MEM checkpoint collection')
    collection = worker.memory.retriever.collection
    if collection.get(include=[])['ids']:
        raise ValueError('A-MEM restore requires a fresh empty collection')
    if ids:
        collection.add(ids=ids, embeddings=data['embeddings'], documents=data['documents'], metadatas=data['metadatas'])
    restored = {}
    for ident in ids:
        note = MemoryNote.__new__(MemoryNote)
        note.__dict__.update(notes[ident])
        if note.id != ident:
            raise ValueError('A-MEM note ID mismatch')
        restored[ident] = note
    worker.memory.memories = restored
    worker.memory.evo_cnt = state['evo_cnt']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--method', required=True, choices=('amem', 'lightmem'))
    for name in ('db', 'model', 'url', 'embedding'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--compressor')
    args = parser.parse_args()
    protocol, sys.stdout = sys.stdout, sys.stderr
    worker = None
    from openai.resources.chat.completions import Completions
    from scripts.halumem_probe_retry import call, context_safe_call
    original_create = Completions.create
    def checked_create(resource, *args, **kwargs):
        fmt = kwargs.get('response_format')
        if isinstance(fmt, dict) and fmt.get('type') in ('json_object', 'json_schema'):
            validator = None
            if args_method == 'lightmem' and worker is not None and worker.phase in ('extract', 'update'):
                from scripts.lightmem_worker import validate_model_json
                phase = worker.phase
                validator = lambda content: validate_model_json(content, phase)
            return call(lambda *a, **kw: original_create(resource, *a, **kw), args, kwargs, validator=validator)
        return context_safe_call(lambda *a, **kw: original_create(resource, *a, **kw), args, kwargs)
    args_method = args.method
    Completions.create = checked_create
    for line in sys.stdin:
        req = None
        try:
            req = json.loads(line)
            if worker is None:
                worker = create(args)
            if req['op'] == 'init':
                result = None
            elif args.method == 'amem' and req['op'] == 'checkpoint':
                result = snapshot_amem(worker)
            elif args.method == 'amem' and req['op'] == 'restore':
                restore_amem(worker, req['state'])
                result = None
            else:
                result = worker.execute(req)
            response = {'ok': True, 'result': result}
        except Exception as exc:
            response = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
            if isinstance(req, dict) and req.get('op') == 'update' and worker is not None:
                response['model_calls'] = getattr(worker, 'last_usage', None)
        protocol.write(json.dumps(response, ensure_ascii=False) + '\n')
        protocol.flush()


if __name__ == '__main__':
    main()
