#!/usr/bin/env python3
"""Native Mem0 HaluMem-Medium runner, with user-level durable checkpoints."""
import argparse
import copy
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT.parent / 'mem0_halumem_diagnosis/mem0_v0.1.118'
OFFICIAL = ROOT.parent / 'mem0_halumem_diagnosis/HaluMem/eval'
DATASET = ROOT / 'dataset/HaluMem-Medium/HaluMem-Medium.jsonl'
MODEL = 'Qwen3-8B-local'
URL = 'http://127.0.0.1:18888/v1'


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def run_users(users, run, process):
    run = Path(run)
    for n, user in enumerate(users, 1):
        uid = user['uuid']
        if not re.fullmatch(r'[\w-]+', uid):
            raise ValueError('Unsafe user ID')
        result = run / 'users' / (uid + '.json')
        if result.exists():
            if json.loads(result.read_text())['uuid'] != uid:
                raise ValueError('Checkpoint user mismatch')
            print(f'[{n}/{len(users)}] {uid}: checkpoint exists', flush=True)
            continue
        work = run / 'work' / uid
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        value = process(user, work)
        if value['uuid'] != uid:
            raise ValueError('Incorrect result user')
        atomic_json(result, value)
        print(f'[{n}/{len(users)}] {uid}: user saved', flush=True)


def official_session(source, result, elapsed_ms):
    if source.get('is_generated_qa_session', False):
        return {'is_generated_qa_session': True, 'add_dialogue_duration_ms': elapsed_ms}
    session = {'dialogue': copy.deepcopy(source['dialogue']),
               'memory_points': copy.deepcopy(source['memory_points']),
               'extracted_memories': [x['memory'] for x in result['results']],
               'mem0_add_result': result, 'add_dialogue_duration_ms': elapsed_ms}
    if 'questions' in source:
        session['questions'] = copy.deepcopy(source['questions'])
    return session


def select_smoke_examples(user):
    sessions = [s for s in user['sessions'] if not s.get('is_generated_qa_session')]
    updates = [p for s in sessions for p in s['memory_points']
               if p.get('is_update') == 'True' and p.get('original_memories') and p.get('memories_from_system')]
    if not updates:
        raise ValueError('No update retrieval found')
    extraction = next((s for s in sessions if s['extracted_memories'] and s['memory_points']), None)
    qa = next((q for s in sessions for q in s.get('questions', []) if q.get('system_response')), None)
    if extraction is None or qa is None:
        raise ValueError('No extraction or QA result found')
    return extraction, updates[0], qa


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.errors = []

    def emit(self, record):
        self.errors.append(record.getMessage())


def process_native(user, work):
    from mem0 import Memory
    from openai import OpenAI
    from prompts import PROMPT_MEMZERO

    uid = user['uuid']
    name = re.search(r'Name:\s*(.*?); Gender:', user['persona_info'])
    if not name:
        raise ValueError(f'Cannot extract user name: {uid}')
    user_name = name.group(1).strip()
    usage = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0, 'requests': 0}
    def account(response):
        if response.usage is None:
            raise ValueError('Missing model token usage')
        for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
            usage[key] += getattr(response.usage, key)
        usage['requests'] += 1
        if response.choices[0].finish_reason != 'stop':
            raise ValueError('Model output was truncated')

    def callback(_llm, response, _params):
        account(response)

    config = {'version': 'v1.1',
              'llm': {'provider': 'openai', 'config': {'model': MODEL, 'api_key': 'local-only',
                      'openai_base_url': URL, 'temperature': 0.6, 'top_p': 0.95, 'top_k': 20,
                      'max_tokens': 4096, 'response_callback': callback}},
              'embedder': {'provider': 'huggingface', 'config': {'model': str(ROOT / 'model/Qwen3-Embedding-0.6B'),
                           'embedding_dims': 1024, 'model_kwargs': {'device': 'cpu', 'local_files_only': True}}},
              'vector_store': {'provider': 'qdrant', 'config': {'collection_name': 'memory', 'path': str(work / 'qdrant'),
                               'on_disk': True, 'embedding_model_dims': 1024}},
              'history_db_path': str(work / 'history.db')}
    start = time.monotonic()
    memory = Memory.from_config(config)
    client = OpenAI(base_url=URL, api_key='local-only', timeout=600, max_retries=0)
    handler = Capture()
    logger = logging.getLogger('mem0')
    logger.addHandler(handler)
    result = {'uuid': uid, 'user_name': user_name, 'sessions': []}
    try:
        def search(query, limit):
            before = time.monotonic()
            hits = memory.search(query, user_id=user_name, limit=limit)['results']
            return [f"{item.get('created_at', '')}: {item['memory']}" for item in hits], (time.monotonic()-before)*1000

        for index, source in enumerate(user['sessions'], 1):
            before = time.monotonic()
            added = memory.add([{'role': d['role'], 'content': d['content']} for d in source['dialogue']], user_id=user_name)
            if handler.errors:
                raise RuntimeError(f'Mem0 logged errors: {handler.errors}')
            session = official_session(source, added, (time.monotonic()-before)*1000)
            if not source.get('is_generated_qa_session', False):
                for point in session['memory_points']:
                    if point['is_update'] != 'False' and point.get('original_memories'):
                        point['memories_from_system'], _ = search(point['memory_content'], 10)
                for qa in session.get('questions', []):
                    memories, duration = search(qa['question'], 20)
                    context = f'Memories for user {user_name}:\n\n    {json.dumps(memories, indent=4)}\n'
                    before = time.monotonic()
                    response = client.chat.completions.create(model=MODEL, messages=[{'role':'user', 'content': PROMPT_MEMZERO.format(context=context, question=qa['question'])}], temperature=0.6, top_p=0.95, max_tokens=4096)
                    account(response)
                    answer = response.choices[0].message.content
                    if not answer or not answer.strip():
                        raise ValueError('Empty QA response')
                    qa.update(context=context, system_response=answer, search_duration_ms=duration,
                              response_duration_ms=(time.monotonic()-before)*1000)
            result['sessions'].append(session)
            print(f'{uid}: session {index}/{len(user["sessions"])}; tokens={usage["total_tokens"]}', flush=True)
        result['runtime'] = {'elapsed_seconds': time.monotonic()-start, 'llm_tokens': usage}
        return result
    finally:
        logger.removeHandler(handler)
        client.close()
        memory.vector_store.client.close()
        memory._telemetry_vector_store.client.close()
        memory.db.connection.close()
        memory.llm.client.close()


def main():
    import fcntl
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--users', type=int, default=20)
    p.add_argument('--sessions', type=int)
    p.add_argument('--resume', action='store_true')
    args = p.parse_args()
    run = args.output.resolve()
    run.mkdir(parents=True, exist_ok=True)
    with (run / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        users = [json.loads(line) for line in DATASET.read_text().splitlines() if line.strip()]
        if len(users) != 20 or not 1 <= args.users <= 20 or (args.sessions is not None and args.sessions < 1):
            raise ValueError('Unexpected dataset or subset')
        users = users[:args.users]
        if args.sessions:
            for user in users:
                user['sessions'] = user['sessions'][:args.sessions]
        config = {'dataset_sha256': hashlib.sha256(DATASET.read_bytes()).hexdigest(),
                  'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  'native': str(NATIVE), 'model': MODEL, 'temperature': 0.6, 'top_p': 0.95,
                  'top_k': 20, 'seed': 42, 'dtype': 'bfloat16', 'users': args.users, 'sessions': args.sessions}
        config_file = run / 'run.json'
        if config_file.exists():
            if not args.resume or json.loads(config_file.read_text()) != config:
                raise ValueError('Resume requires identical run configuration')
        else:
            if args.resume:
                raise ValueError('No existing run to resume')
            atomic_json(config_file, config)
        os.environ.update(MEM0_DIR=str(run / 'mem0_runtime'), MEM0_TELEMETRY='false', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OPENAI_API_KEY='local-only')
        os.environ.pop('OPENROUTER_API_KEY', None)
        sys.path.insert(0, str(NATIVE))
        sys.path.insert(0, str(OFFICIAL))
        import mem0
        import importlib.metadata
        if not Path(mem0.__file__).resolve().is_relative_to(NATIVE.resolve()) or importlib.metadata.version('mem0ai') != '0.1.118':
            raise RuntimeError('Incorrect Mem0 package')
        run_users(users, run, process_native)
        output = run / 'memzero_eval_results.jsonl'
        temp = output.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as f:
            for user in users:
                f.write((run / 'users' / (user['uuid'] + '.json')).read_text().strip() + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, output)
        atomic_json(run / 'status.json', {'status': 'completed', 'users': len(users), 'output': str(output)})


if __name__ == '__main__':
    main()
