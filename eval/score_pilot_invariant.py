"""Score post-update invariant answers using the same LongMemEval prompt and parser."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.evaluate import token_f1
from eval.judge_client import CachedJudge
from eval.official_judges.longmemeval import PROMPT_VERSION

for method in ('casp', 'mem0'):
    directory = ROOT / 'results' / ('pilot_longmemeval_qa_' + method)
    samples = [json.loads(x) for x in (directory/'dataset.jsonl').read_text().splitlines() if x.strip()]
    predictions = {r['sample_id']: r for r in (json.loads(x) for x in (directory/'predictions.jsonl').read_text().splitlines() if x.strip())}
    judge = CachedJudge(directory/'judge_cache.jsonl', {'mode': 'external', 'base_url_env': 'EVAL_JUDGE_BASE_URL',
        'model_env': 'EVAL_JUDGE_MODEL', 'api_key_env': 'EVAL_JUDGE_API_KEY', 'temperature': 0,
        'max_tokens': 10, 'timeout_seconds': 120, 'base_url': os.environ['EVAL_JUDGE_BASE_URL'],
        'model': os.environ['EVAL_JUDGE_MODEL'], 'api_key': os.environ['EVAL_JUDGE_API_KEY']})
    rows = []
    for s in samples:
        qa = s['qa_invariant']; answer = predictions[s['id']]['qa_invariant_pred']
        verdict = judge.judge(qa['question'], qa['answer'], answer)
        rows.append({'sample_id': s['id'], 'question': qa['question'], 'reference': qa['answer'],
                     'answer': answer, 'correct': verdict, 'token_f1': token_f1(answer, qa['answer'])})
        print(method, s['id'], verdict, flush=True)
    valid = [r['correct'] for r in rows if type(r['correct']) is bool]
    result = {'judge_prompt_version': PROMPT_VERSION, 'judge_model': os.environ['EVAL_JUDGE_MODEL'],
              'correct': sum(valid), 'n': len(valid), 'total': len(rows),
              'accuracy': sum(valid)/len(valid) if valid else None,
              'token_f1': sum(r['token_f1'] for r in rows)/len(rows) if rows else None, 'per_sample': rows}
    (directory/'invariant_metrics.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
