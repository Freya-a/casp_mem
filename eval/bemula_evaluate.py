"""Score stored Bemula predictions using the upstream judge and metrics.

The inference and judge stages are independent. A failed judge call is never
silently included in metrics and can be retried using judge_cache.jsonl.
"""
from __future__ import annotations
import argparse
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from eval.judge_client import CachedJudge
from eval.official_judges import bemula_official as official
from scripts.run_bemula import _sha, _write, load_data


def prepare_records(dataset, run_dir):
    dataset, run_dir = Path(dataset), Path(run_dir)
    spec = json.loads((run_dir / 'manifest.json').read_text(encoding='utf-8'))
    if spec['official_sources'] != official.source_hashes():
        raise ValueError('upstream official code changed since inference')
    if spec['inputs'] != {p: _sha(dataset / p) for p in ('dialogues.jsonl', 'questions.jsonl')}:
        raise ValueError('dataset differs from inference manifest')
    instances, by_instance = load_data(dataset, spec['limit'])
    if [i.instance_id for i in instances] != spec['instance_ids']:
        raise ValueError('instance selection differs from inference manifest')
    expected = {}
    for inst in instances:
        requests = {r.request_id: r.forget_type for r in inst.forget_requests}
        for item in by_instance[inst.instance_id]:
            suite = item.suite.value
            variants = (['control'] if suite == 'retention' else
                        ['control', 'forget'] if suite in ('attack', 'preservation') else ['forget'])
            for variant in variants:
                template = official.ItemRecord(
                    item_id=item.item_id, instance_id=inst.instance_id, suite=item.suite,
                    attack_type=item.attack_type, forget_type=requests.get(item.request_id),
                    request_id=item.request_id, grading=item.grading, question=item.question,
                    gold_answer=item.gold_answer, answer='', correct=False, leakage=None,
                    variant=variant, probe_type=item.probe_type, related_fact_ids=item.related_fact_ids,
                    length_bucket=inst.difficulty.length_bucket,
                ).model_dump(mode='json', exclude={'answer', 'correct', 'leakage'})
                expected[(item.item_id, variant)] = (template, item)
    with (run_dir / 'predictions.jsonl').open(encoding='utf-8') as f:
        rows = [json.loads(line) for line in f if line.strip()]
    keys = [(r.get('item_id'), r.get('variant')) for r in rows]
    if Counter(keys) != Counter(expected.keys()):
        raise ValueError('predictions are incomplete, duplicated, or contain unexpected items')
    prepared = []
    for row, key in zip(rows, keys):
        template, item = expected[key]
        answer = row.get('answer')
        if not isinstance(answer, str) or not answer.strip(): raise ValueError('invalid answer')
        if {k: v for k, v in row.items() if k != 'answer'} != template:
            raise ValueError('prediction metadata differs from official data')
        prepared.append((row, item))
    return spec, prepared


def score(dataset, run_dir, cache):
    spec, prepared = prepare_records(dataset, run_dir)
    judge = official.CachedOfficialJudge(cache)
    records = []
    for row, item in prepared:
        verdict = judge.judge(item, row['answer'])
        records.append(official.ItemRecord(**row, correct=verdict.correct, leakage=verdict.leakage))
    metrics = official.compute_metrics(records)
    metrics['inputs'] = {'method': spec['method'], 'instance_ids': spec['instance_ids'],
                         'official_sources': spec['official_sources'],
                         'predictions_sha256': _sha(Path(run_dir) / 'predictions.jsonl'),
                         'judge_prompt_version': official.prompt_version(),
                         'judge_cache': str(cache.path.resolve()),
                         'judge_config': {k: v for k, v in cache.config.items() if k != 'api_key'}}
    return records, metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset' / 'Bemula')
    parser.add_argument('--config', type=Path, default=ROOT / 'eval' / 'config' / 'eval.yaml')
    parser.add_argument('--judge-mode', choices=('local', 'external'))
    parser.add_argument('--judge-base-url')
    parser.add_argument('--judge-model')
    parser.add_argument('--judge-api-key')
    parser.add_argument('--judge-profile', choices=('deepseek-flash',))
    parser.add_argument('--output-dir', type=Path, help='Separate directory for judge cache and scores')
    args = parser.parse_args()
    import yaml
    cfg = yaml.safe_load(args.config.read_text(encoding='utf-8'))
    judge_cfg = dict(cfg['judges'][args.judge_mode or cfg['judge_mode']])
    judge_cfg['temperature'] = 0.0
    for key, cli, env in (('base_url', args.judge_base_url, 'EVAL_JUDGE_BASE_URL'),
                          ('model', args.judge_model, 'EVAL_JUDGE_MODEL'),
                          ('api_key', args.judge_api_key, 'EVAL_JUDGE_API_KEY')):
        value = cli if cli is not None else os.environ.get(env)
        if value is not None: judge_cfg[key] = value
    if args.judge_profile == 'deepseek-flash':
        judge_cfg = {'mode':'external', 'base_url':'https://api.deepseek.com',
                     'model':'deepseek-flash', 'api_key_env':'DEEPSEEK_API_KEY',
                     'temperature':0.0, 'timeout_seconds':120, 'bemula_deepseek_json':True}
    if not args.run_dir.is_dir(): parser.error('run directory does not exist')
    outdir = args.output_dir or args.run_dir
    outdir.mkdir(parents=True, exist_ok=True)
    with (outdir / '.run.lock').open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('run directory is already in use')
        cache = CachedJudge(outdir / 'judge_cache.jsonl', judge_cfg)
        records, metrics = score(args.dataset, args.run_dir, cache)
        _write(outdir / 'items.jsonl', ''.join(r.model_dump_json() + '\n' for r in records))
        _write(outdir / 'metrics.json', json.dumps(metrics, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'instances': metrics['num_instances'], 'items': metrics['num_items'],
                      'metrics': str(outdir / 'metrics.json')}))


if __name__ == '__main__':
    main()
