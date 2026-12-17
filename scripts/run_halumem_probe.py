#!/usr/bin/env python3
"""Use the existing HaluMem runner and official evaluator with a one-user dataset.

Modes are deliberately separate: dry-run only reads data; run and score call the
existing inference and judging code respectively and require their own setup.
"""
import argparse
import fcntl
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import re
import shutil
import time
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import halumem_full_local as runner
from scripts.halumem_probe_backends import LIMIT, MODEL, URL, create_backend, close_backend, probe_config
from casp_mem.config import load_config
from casp_mem.concurrency import ordered_map
from casp_mem.trace_context import trace_context, set_request_metadata

METHODS = ('mem0', 'amem', 'lightmem', 'memorybank', 'casp')
CONFIG = ROOT / 'config/casp_mem.yaml'



def load_user(dataset):
    path = Path(dataset)
    if path.is_dir():
        path = path / 'HaluMem-Medium.jsonl'
    path = path.resolve()
    data = path.read_bytes()
    users = [json.loads(line) for line in data.splitlines() if line.strip()]
    if len(users) != 1:
        raise ValueError('The probe must contain exactly one complete user')
    user = users[0]
    if not isinstance(user.get('uuid'), str) or not user['uuid'] or not isinstance(user.get('persona_info'), str):
        raise ValueError('Invalid user identity or persona')
    sessions = user.get('sessions')
    if not isinstance(sessions, list) or not sessions:
        raise ValueError('User has no sessions')
    for session in sessions:
        if not isinstance(session.get('dialogue'), list):
            raise ValueError('Session dialogue missing')
        if not session.get('is_generated_qa_session', False):
            if not isinstance(session.get('memory_points'), list) or not isinstance(session.get('questions', []), list):
                raise ValueError('Session annotations missing or invalid')
    return path, data, users


def process_user(user, work, method, cfg, backend_factory=create_backend, initial_result=None, initial_worker_state=None,
                 session_indices=None, total_sessions=None):
    from openai import OpenAI
    from prompts import PROMPT_MEMZERO
    name = re.search(r'Name:\s*(.*?); Gender:', user['persona_info'])
    if not name:
        raise ValueError('Cannot extract user name')
    user_name = name.group(1).strip()
    user_id = 'halu-' + user['uuid']
    backend = backend_factory(method, cfg, work, user_id)
    configured_concurrency = cfg.get('probe_concurrency', 4)
    if type(configured_concurrency) is not int or configured_concurrency < 1:
        raise ValueError('probe_concurrency must be a positive integer')
    max_concurrency = configured_concurrency if method == 'casp' else 1
    if initial_worker_state is not None:
        if method != 'amem' or not callable(getattr(backend, 'restore_checkpoint', None)):
            raise ValueError('worker checkpoint requires A-MEM')
        backend.restore_checkpoint(user_id, initial_worker_state)
    client = OpenAI(base_url=URL, api_key='local-only', timeout=900, max_retries=0)
    result = deepcopy(initial_result) if initial_result is not None else {'uuid': user['uuid'], 'user_name': user_name, 'sessions': []}
    if result.get('uuid') != user['uuid'] or result.get('user_name') != user_name:
        raise ValueError('checkpoint identity mismatch')
    try:
        def search(query):
            start = time.monotonic()
            hits = backend.search(query, user_id)
            if not isinstance(hits, list) or any(not isinstance(x.get('memory'), str) for x in hits):
                raise ValueError('invalid retrieval result')
            return [f"{x.get('created_at', x.get('timestamp', ''))}: {x['memory']}" for x in hits], (time.monotonic() - start) * 1000

        if session_indices is not None and len(session_indices) != len(user['sessions']):
            raise ValueError('session indices must match the supplied sessions')
        for position, source in enumerate(user['sessions'], 1):
            index = session_indices[position - 1] if session_indices is not None else position
            if position <= len(result['sessions']):
                continue
            messages = [{'role': d['role'], 'content': d['content']} for d in source['dialogue']]
            if method == 'mem0':
                evidence = messages
            elif method == 'lightmem':
                evidence = '\n'.join(m['content'] for m in messages if m['role'] == 'user')
            else:
                evidence = '\n'.join(f"{m['role']}: {m['content']}" for m in messages)
            if not evidence:
                raise ValueError('session has no usable dialogue')
            start = time.monotonic()
            backend.session_index = index
            # A-MEM can persist a note even when its evolution request fails.
            # Detect that partial write so it is not lost from the audit.
            before_ids = {str(x['id']) for x in backend.read(user_id)} if method == 'amem' else set()
            try:
                with trace_context(session_idx=index):
                    outcome = backend.update(evidence, user_id)
            except Exception as exc:
                # Never retry an ambiguous write. Continue only for exhausted JSON
                # and keep all completed actions and the partial-write audit.
                from scripts.run_benchmark import invalid_action_id
                recoverable = any(marker in str(exc) for marker in ('HALU_JSON_RETRIES_EXHAUSTED', 'HALU_CONTEXT_WINDOW_EXCEEDED', 'missing or truncated model response', 'model response truncated or incomplete'))
                if not recoverable and not invalid_action_id(str(exc)):
                    raise
                completed = getattr(exc, 'completed_actions', None) or []
                if method == 'amem':
                    completed = [{'event': 'ADD', 'id': x['id'], 'memory': x['memory'], 'recovered_partial': True}
                                 for x in backend.read(user_id) if str(x['id']) not in before_ids]
                outcome = {'result': {'results': completed,
                                      'action_audit': getattr(exc, 'action_audit', None)},
                           'skipped_json_exhausted': 'HALU_JSON_RETRIES_EXHAUSTED' in str(exc), 'skipped_inference_error': True, 'error': str(exc)}
            if not isinstance(outcome, dict):
                raise RuntimeError(f'invalid write outcome: {outcome}')
            if outcome.get('guard_rejected') and outcome.get('result') is None:
                outcome['result'] = {'results': []}
            if not isinstance(outcome.get('result'), dict):
                raise RuntimeError(f'write failed: {outcome}')
            action_result = outcome['result']
            actions = action_result.get('results')
            if not isinstance(actions, list):
                raise ValueError('invalid write actions')
            readback = {str(x['id']): x['memory'] for x in backend.read(user_id)}
            extracted = []
            for action in actions:
                if not isinstance(action, dict) or action.get('event') not in ('ADD', 'UPDATE'):
                    continue
                text = action.get('memory') or readback.get(str(action.get('id')))
                if isinstance(text, str):
                    extracted.append({'memory': text})
            session = runner.official_session(source, {'results': extracted}, (time.monotonic()-start)*1000)
            if not source.get('is_generated_qa_session', False):
                session['method_add_result'] = action_result
                session['guard_rejected'] = outcome.get('guard_rejected')
                if outcome.get('error'):
                    session['write_error'] = outcome['error']
                if outcome.get('skipped_inference_error'):
                    session['skipped_inference_error'] = True
                if outcome.get('skipped_json_exhausted'):
                    session['skipped_json_exhausted'] = True
                def answer_question(question, memories, duration):
                    context = f'Memories for user {user_name}:\n\n    {json.dumps(memories, indent=4)}\n'
                    start = time.monotonic()
                    answer = None
                    qa_error = None
                    for attempt in range(2):
                        set_request_metadata(None)
                        from scripts.halumem_probe_retry import context_safe_call, ContextWindowExceeded, record_attempt
                        request = {'model': MODEL,
                                   'messages': [{'role':'user', 'content': PROMPT_MEMZERO.format(context=context, question=question)}],
                                   'temperature': 0.6, 'top_p': 0.95, 'max_tokens': 4096,
                                   'extra_body': {'chat_template_kwargs': {'enable_thinking': False}}}
                        try:
                            with trace_context(session_idx=index, stage='qa', attempt=attempt + 1,
                                               max_tokens=request['max_tokens'], thinking=False):
                                response = context_safe_call(client.chat.completions.create, (), request)
                        except ContextWindowExceeded as exc:
                            with trace_context(session_idx=index, stage='qa'):
                                record_attempt(request, attempt + 1, error=exc, status='error')
                            qa_error = str(exc)
                            break
                        except Exception as exc:
                            with trace_context(session_idx=index, stage='qa'):
                                record_attempt(request, attempt + 1, error=exc, status='error')
                            raise
                        choice = response.choices[0] if response.choices else None
                        valid = choice is not None and choice.finish_reason == 'stop' and choice.message.content and choice.message.content.strip()
                        with trace_context(session_idx=index, stage='qa'):
                            record_attempt(request, attempt + 1, response=response, status='success' if valid else 'retry')
                        if valid:
                            answer = choice.message.content
                            break
                    if answer is None:
                        answer = ''
                    return {'context': context, 'system_response': answer,
                            'search_duration_ms': duration,
                            'response_duration_ms': (time.monotonic()-start)*1000,
                            'skipped_inference_error': qa_error or (
                                'missing or truncated QA answer after retry' if answer == '' else None)}

                query_jobs = []
                for point_index, point in enumerate(session['memory_points']):
                    if point['is_update'] != 'False' and point.get('original_memories'):
                        query_jobs.append(('point', point_index, point['memory_content']))
                for qa_index, qa in enumerate(session.get('questions', [])):
                    query_jobs.append(('qa', qa_index, qa['question']))

                def process_query_job(job):
                    kind, item_index, query = job
                    memories, duration = search(query)
                    if kind == 'point':
                        return kind, item_index, memories
                    with trace_context(session_idx=index):
                        return kind, item_index, answer_question(query, memories, duration)

                query_results = ordered_map(process_query_job, query_jobs, max_workers=max_concurrency)
                for (kind, item_index, _), (_, _, value) in zip(query_jobs, query_results):
                    if kind == 'point':
                        session['memory_points'][item_index]['memories_from_system'] = value
                        continue
                    qa = session['questions'][item_index]
                    if value['skipped_inference_error']:
                        qa['skipped_inference_error'] = value['skipped_inference_error']
                    qa.update({key: value[key] for key in ('context', 'system_response',
                                                           'search_duration_ms', 'response_duration_ms')})
            result['sessions'].append(session)
            if method == 'amem' and callable(getattr(backend, 'checkpoint', None)):
                runner.atomic_json(work / 'amem_checkpoint.json',
                                   {'result': result, 'worker_state': backend.checkpoint(user_id)})
            runner.atomic_json(work / 'partial_result.json', result)
            print(json.dumps({'method': method, 'session': index, 'total_sessions': total_sessions or len(user['sessions']), 'skipped': bool(outcome.get('skipped_inference_error'))}), flush=True)
        return result
    finally:
        client.close()
        close_backend(backend)


def smoke_probe(users, output, method):
    # One actual dialogue turn, isolated from any full-run checkpoint.
    turns = [d['content'] for d in users[0]['sessions'][0]['dialogue'] if d['role'] == 'user' and d['content'].strip()]
    if len(turns) < 2:
        raise ValueError('probe does not contain the expected smoke turn')
    # Keep one factual clause from the actual turn so the smoke remains brief.
    evidence = turns[1].split(',', 1)[0].strip()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    cfg = probe_config(load_config(CONFIG))
    backend = create_backend(method, cfg, output, 'halu-smoke')
    try:
        raw = [{'role': 'user', 'content': evidence}] if method == 'mem0' else evidence
        outcome = backend.update(raw, 'halu-smoke')
        if not isinstance(outcome, dict) or not isinstance(outcome.get('result'), dict):
            raise ValueError(f'smoke write failed: {outcome}')
        records = backend.read('halu-smoke')
        if not records:
            raise ValueError('smoke write produced no stored memories')
        hits = backend.search(evidence, 'halu-smoke')
        if not hits:
            raise ValueError('smoke retrieval returned no hits')
        result = {'method': method, 'status': 'success', 'write': outcome['result'],
                  'readback_count': len(records), 'retrieval_count': len(hits),
                  'retrieval': {'qa_limit': LIMIT, 'update_limit': LIMIT, 'query_prompt': True},
                  'model': MODEL, 'url': URL}
        runner.atomic_json(output / 'smoke.json', result)
        return result
    finally:
        close_backend(backend)


def run_probe(path, data, users, output, resume, method='mem0', resume_from_partial=None,
              resume_amem_checkpoint=None, max_concurrency=4):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with (output / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = probe_config(load_config(CONFIG), max_concurrency=max_concurrency)
        os.environ['HALU_JSON_RETRY_LOG'] = str(output / 'json_retries.jsonl')
        files = [Path(__file__), Path(runner.__file__), ROOT/'scripts/halumem_probe_backends.py',
                 ROOT/'scripts/halumem_probe_worker.py', ROOT/'scripts/halumem_probe_retry.py', ROOT/'scripts/run_benchmark.py',
                 ROOT/'scripts/amem_worker.py', ROOT/'scripts/lightmem_worker.py',
                 ROOT/'scripts/memorybank_backend.py', ROOT/'casp_mem/integration/mem0_adapter.py',
                 ROOT/'scripts/amem_bridge.py', ROOT/'scripts/lightmem_bridge.py',
                 ROOT/'scripts/run_casp_update.py']
        files = sorted(set(files) | set((ROOT/'casp_mem').rglob('*.py')))
        spec = {'dataset_path': str(path), 'dataset_sha256': hashlib.sha256(data).hexdigest(),
                'source_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                'config': cfg, 'method': method, 'model': MODEL, 'url': URL,
                'retrieval': {'qa_limit': LIMIT, 'update_limit': LIMIT, 'query_prompt': True},
                'users': 1, 'sessions': None}
        if resume_from_partial is not None:
            spec['resume_from_partial'] = str(Path(resume_from_partial).resolve())
        if resume_amem_checkpoint is not None:
            spec['resume_amem_checkpoint'] = str(Path(resume_amem_checkpoint).resolve())
        manifest = output / 'run.json'
        if manifest.exists():
            if not resume or json.loads(manifest.read_text(encoding='utf-8')) != spec:
                raise ValueError('Resume requires identical run configuration')
        else:
            if resume:
                raise ValueError('No existing run to resume')
            if any(p.name != '.lock' for p in output.iterdir()):
                raise ValueError('Output directory is not empty')
            runner.atomic_json(manifest, spec)
        os.environ.update(MEM0_DIR=str(output / 'mem0_runtime'), MEM0_TELEMETRY='false',
                          HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OPENAI_API_KEY='local-only',
                          NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
        os.environ.pop('OPENROUTER_API_KEY', None)
        sys.path.insert(0, str(runner.OFFICIAL))
        if resume_from_partial is not None:
            # This recovery is limited to the observed pre-write failure in the
            # copied Mem0 run. Other interrupted writes need manual inspection.
            if method != 'mem0' or len(users) != 1 or resume:
                raise ValueError('partial recovery requires a new Mem0 output directory')
            source = Path(resume_from_partial).resolve()
            prior_manifest = json.loads((source/'mem0/run.json').read_text())
            if prior_manifest.get('dataset_sha256') != spec['dataset_sha256']:
                raise ValueError('partial checkpoint dataset mismatch')
            log = (source/'mem0_inference.log').read_text(encoding='utf8')
            if 'mem0/memory/main.py", line 355' not in log or 'maximum context length is 8192 tokens' not in log:
                raise ValueError('cannot prove checkpoint stopped before Mem0 writes')
            prior = source/'mem0/work'/users[0]['uuid']
            checkpoint = json.loads((prior/'partial_result.json').read_text())
            if checkpoint.get('uuid') != users[0]['uuid'] or not checkpoint.get('sessions'):
                raise ValueError('invalid partial checkpoint')
            if len(checkpoint['sessions']) >= len(users[0]['sessions']):
                raise ValueError('partial checkpoint is already complete')
            for saved, original in zip(checkpoint['sessions'], users[0]['sessions']):
                if not saved.get('is_generated_qa_session') and saved.get('dialogue') != original.get('dialogue'):
                    raise ValueError('partial checkpoint session mismatch')
            work = output/'work'/users[0]['uuid']
            work.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(prior, work)
            value = process_user(users[0], work, method, cfg, initial_result=checkpoint)
            runner.atomic_json(output/'users'/(users[0]['uuid']+'.json'), value)
        elif resume_amem_checkpoint is not None:
            if method != 'amem' or len(users) != 1 or resume:
                raise ValueError('A-MEM recovery requires a new output directory')
            checkpoint = json.loads(Path(resume_amem_checkpoint).read_text(encoding='utf8'))
            saved = checkpoint['result']
            if saved.get('uuid') != users[0]['uuid'] or not saved.get('sessions'):
                raise ValueError('invalid A-MEM checkpoint identity')
            for previous, original in zip(saved['sessions'], users[0]['sessions']):
                if not previous.get('is_generated_qa_session') and previous.get('dialogue') != original.get('dialogue'):
                    raise ValueError('A-MEM checkpoint session mismatch')
            work = output/'work'/users[0]['uuid']; work.mkdir(parents=True)
            value = process_user(users[0], work, method, cfg, initial_result=saved,
                                 initial_worker_state=checkpoint['worker_state'])
            runner.atomic_json(output/'users'/(users[0]['uuid']+'.json'), value)
        else:
            runner.run_users(users, output, lambda user, work: process_user(user, work, method, cfg))
        result = output / 'memzero_eval_results.jsonl'
        temp = result.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as f:
            for user in users:
                f.write((output / 'users' / (user['uuid'] + '.json')).read_text(encoding='utf-8').strip() + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, result)
        runner.atomic_json(output / 'status.json', {'status': 'completed', 'users': len(users), 'output': str(result)})
        return result


def score_probe(output, users, workers, judge_profile='qwen'):
    output = output.resolve()
    source = output / 'memzero_eval_results.jsonl'
    data = source.read_bytes()
    rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    if len(rows) != 1 or rows[0].get('uuid') != users[0]['uuid'] or len(rows[0].get('sessions', [])) != len(users[0]['sessions']):
        raise ValueError('Scoring input does not match the complete probe user')
    if judge_profile == 'deepseek-flash':
        from scripts.halumem_official_resumable import run
        with (output / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return run(source, output / 'official_scoring_deepseek_flash', 'probe', workers, judge_profile)
    with (output / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        staging = output / 'official_scoring'
        target = staging / 'results' / 'memzero-probe'
        target.mkdir(parents=True, exist_ok=True)
        dest = target / 'memzero_eval_results.jsonl'
        if dest.exists() and dest.read_bytes() != data:
            raise ValueError('Existing scoring input differs; use a separate run directory')
        if not dest.exists():
            dest.write_bytes(data)
        sys.path.insert(0, str(runner.OFFICIAL))
        evaluation = importlib.import_module('evaluation')
        previous = Path.cwd()
        try:
            os.chdir(staging)
            evaluation.main(frame='memzero', version='probe', user_num=1, max_workers=workers)
        finally:
            os.chdir(previous)
        return target / 'memzero_eval_stat_result.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset/HaluMem_probe1')
    parser.add_argument('--mode', choices=('dry-run', 'smoke', 'run', 'score'), required=True)
    parser.add_argument('--method', choices=METHODS, default='mem0')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--resume-from-partial', type=Path)
    parser.add_argument('--resume-amem-checkpoint', type=Path)
    parser.add_argument('--workers', type=int, default=10)
    parser.add_argument('--concurrency', type=int, default=4,
                        help='Maximum concurrent read/inference tasks within one CASP session')
    parser.add_argument('--judge-profile', choices=('qwen', 'deepseek-flash'), default='qwen',
                        help='Judge for --mode score (default: existing Qwen configuration)')
    args = parser.parse_args()
    path, data, users = load_user(args.dataset)
    if args.mode == 'dry-run':
        u = users[0]
        print(json.dumps({'dataset': str(path), 'uuid': u['uuid'], 'method': args.method, 'model': MODEL, 'url': URL,
                          'retrieval': {'qa_limit': LIMIT, 'update_limit': LIMIT, 'query_prompt': True}, 'sessions': len(u['sessions']),
                          'memory_points': sum(len(s.get('memory_points', [])) for s in u['sessions']),
                          'updates': sum(p.get('is_update') == 'True' for s in u['sessions'] for p in s.get('memory_points', [])),
                          'questions': sum(len(s.get('questions', [])) for s in u['sessions'])}))
        return
    if args.output_dir is None:
        parser.error('--output-dir is required for smoke, run and score')
    if args.workers < 1:
        parser.error('--workers must be positive')
    if args.concurrency < 1:
        parser.error('--concurrency must be positive')
    if args.mode == 'smoke':
        print(json.dumps(smoke_probe(users, args.output_dir, args.method), ensure_ascii=False))
        return
    result = (run_probe(path, data, users, args.output_dir, args.resume, args.method,
                        args.resume_from_partial, args.resume_amem_checkpoint, args.concurrency) if args.mode == 'run'
              else score_probe(args.output_dir, users, args.workers, args.judge_profile))
    print(json.dumps({'output': str(result)}))


if __name__ == '__main__':
    main()
