#!/usr/bin/env python3
"""Replay complete LongMemEval sessions with existing Mem0/CASP backends.

The probe is QA-only: its source contains no invariant or update-scope labels.
Generation and judging are separate explicit modes. Dry-run and export-eval do
not initialize backends, judge clients, or services.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_DATASET = ROOT / 'dataset/LongMemEval_probe20/longmemeval_s_knowledge_update.json'


def load_dataset(path):
    data = Path(path).read_bytes()
    rows = json.loads(data)
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a nonempty LongMemEval array')
    ids = []
    for row in rows:
        if not isinstance(row, dict) or row.get('question_type') != 'knowledge-update':
            raise ValueError('Expected knowledge-update records')
        qid = row.get('question_id')
        if not isinstance(qid, str) or not qid or not isinstance(row.get('question'), str) or not isinstance(row.get('answer'), (str, int, float)) or isinstance(row.get('answer'), bool):
            raise ValueError('Invalid question or answer')
        ids.append(qid)
        sessions, dates, session_ids = (row.get(k) for k in ('haystack_sessions', 'haystack_dates', 'haystack_session_ids'))
        if not isinstance(sessions, list) or not sessions or not isinstance(dates, list) or not isinstance(session_ids, list) or not len(sessions) == len(dates) == len(session_ids):
            raise ValueError('Invalid session metadata')
        for date, session in zip(dates, sessions):
            if not isinstance(date, str) or not isinstance(session, list) or not session:
                raise ValueError('Invalid session')
            if any(not isinstance(t, dict) or t.get('role') not in ('user', 'assistant') or not isinstance(t.get('content'), str) for t in session):
                raise ValueError('Invalid session turn')
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate question IDs')
    return data, rows


def eval_rows(rows):
    return [{'id': r['question_id'], 'source': {'dataset': 'LongMemEval-S',
            'original_question_type': r['question_type'],
            'official_qa': {'question': r['question'], 'answer': str(r['answer'])}, 'original_answer': r['answer']}} for r in rows]


def session_messages(session, date):
    messages = [{'role': t['role'], 'content': t['content']} for t in session]
    messages[0]['content'] = '[Session date: ' + date + ']\n' + messages[0]['content']
    return messages


def replay(row, method, backend, user_id):
    for date, session in zip(row['haystack_dates'], row['haystack_sessions']):
        messages = session_messages(session, date)
        evidence = messages if method == 'mem0' else '\n'.join(f"{m['role']}: {m['content']}" for m in messages)
        outcome = backend.update(evidence, user_id)
        if not isinstance(outcome, dict) or outcome.get('error') or (method == 'casp' and outcome.get('guard_rejected') and not outcome.get('fallback_add')):
            raise RuntimeError('Session update failed or was rejected')
    hits = backend.search(row['question'], user_id)
    if not isinstance(hits, list):
        raise ValueError('Invalid search result')
    answer = backend.answer(row['question'], hits)
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('Empty answer')
    return answer


def generate(rows, data, method, config_path, output):
    from casp_mem.config import load_config
    from scripts.run_benchmark import RealBackend, _atomic
    config = load_config(config_path)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    spec = {'dataset_sha256': hashlib.sha256(data).hexdigest(), 'method': method,
            'config_sha256': hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            'runner_sha256': hashlib.sha256((ROOT / 'scripts/run_benchmark.py').read_bytes()).hexdigest(),
            'wrapper_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'session_order': 'source', 'format': 1}
    with (output / '.run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = output / 'manifest.json'
        if manifest.exists():
            if json.loads(manifest.read_text(encoding='utf-8')) != spec:
                raise ValueError('Output manifest differs')
        else:
            if any(p.name != '.run.lock' for p in output.iterdir()):
                raise ValueError('Output directory is not empty')
            _atomic(manifest, json.dumps(spec, ensure_ascii=False, indent=2) + '\n')
        directory = output / 'samples'
        directory.mkdir(exist_ok=True)
        def path_for(row):
            return directory / (hashlib.sha256(row['question_id'].encode()).hexdigest() + '.json')
        def snapshot():
            results = [json.loads(path_for(r).read_text(encoding='utf-8')) for r in rows if path_for(r).exists()]
            _atomic(output / 'predictions.jsonl', ''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in results))
            return results
        pending = [r for r in rows if not path_for(r).exists() or json.loads(path_for(r).read_text(encoding='utf-8')).get('status') != 'success']
        backend = RealBackend(method, config, output) if pending else None
        for row in pending:
            qid = row['question_id']
            record = {'sample_id': qid, 'method': method, 'user_id': 'longmem-' + uuid.uuid4().hex}
            try:
                record['official_qa_pred'] = replay(row, method, backend, record['user_id'])
                record['status'] = 'success'
            except Exception as exc:
                record.update(status='failed', error_type=type(exc).__name__, error=str(exc))
            _atomic(path_for(row), json.dumps(record, ensure_ascii=False) + '\n')
            snapshot()
            print(json.dumps({'sample_id': qid, 'status': record['status']}), flush=True)
        return snapshot()


def score(rows, predictions, judge):
    mapping = {}
    expected = {r['question_id'] for r in rows}
    for pred in predictions:
        sid = pred.get('sample_id')
        if sid not in expected or sid in mapping:
            raise ValueError('Unknown or duplicate prediction ID')
        mapping[sid] = pred
    from eval.official_judges.longmemeval import original_prompt
    results = []
    for row in rows:
        prediction = mapping.get(row['question_id'], {})
        answer = prediction.get('official_qa_pred') if prediction.get('status') == 'success' else None
        verdict = None
        if isinstance(answer, str) and answer.strip():
            prompt = original_prompt(row['question_type'], row['question'], row['answer'], answer)
            verdict = judge.judge_prompt(prompt, 'longmemeval-original-knowledge-update-strict-v1')
        results.append({'question_id': row['question_id'], 'correct': verdict if type(verdict) is bool else None})
    valid = [r['correct'] for r in results if r['correct'] is not None]
    return {'samples': len(rows), 'valid': len(valid), 'missing_or_invalid': len(rows)-len(valid),
            'accuracy_valid': sum(valid)/len(valid) if valid else None, 'results': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', required=True, choices=('dry-run', 'export-eval', 'run', 'score'))
    parser.add_argument('--dataset', type=Path, default=DEFAULT_DATASET)
    parser.add_argument('--output', type=Path, help='JSONL path for export-eval; run directory for run/score')
    parser.add_argument('--method', choices=('mem0', 'casp'))
    parser.add_argument('--config', type=Path, default=ROOT / 'config/casp_mem.yaml')
    parser.add_argument('--eval-config', type=Path, default=ROOT / 'eval/config/eval.yaml')
    parser.add_argument('--judge-mode', choices=('local', 'external'))
    args = parser.parse_args()
    data, rows = load_dataset(args.dataset)
    if args.mode == 'dry-run':
        print(json.dumps({'questions': len(rows), 'sessions': sum(len(r['haystack_sessions']) for r in rows)}))
        return
    if args.output is None:
        parser.error('--output is required')
    if args.mode == 'export-eval':
        with args.output.open('x', encoding='utf-8') as f:
            for row in eval_rows(rows):
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        print(str(args.output))
    elif args.mode == 'run':
        if not args.method:
            parser.error('--method is required for run')
        results = generate(rows, data, args.method, args.config, args.output)
        if any(x['status'] != 'success' for x in results):
            raise SystemExit('One or more questions failed; rerun to retry')
    else:
        import yaml
        from eval.judge_client import CachedJudge
        config = yaml.safe_load(args.eval_config.read_text(encoding='utf-8'))
        mode = args.judge_mode or config['judge_mode']
        judge_config = dict(config['judges'][mode]); judge_config['temperature'] = 0.0
        for key, env in (('base_url','EVAL_JUDGE_BASE_URL'), ('model','EVAL_JUDGE_MODEL'), ('api_key','EVAL_JUDGE_API_KEY')):
            if env in os.environ: judge_config[key] = os.environ[env]
        predictions = [json.loads(s) for s in (args.output/'predictions.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()]
        judge = CachedJudge(args.output/'judge_cache.jsonl', judge_config)
        result = score(rows, predictions, judge)
        (args.output/'longmemeval_qa_metrics.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({'samples': result['samples'], 'valid': result['valid'], 'accuracy_valid': result['accuracy_valid']}))


if __name__ == '__main__':
    main()
