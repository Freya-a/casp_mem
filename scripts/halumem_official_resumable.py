"""Run official HaluMem evaluation with durable per-judgement caching.

The official prompts, judgement functions, data preparation, and aggregation
are unchanged. A thread pool replaces its per-stage process pools; each
successful judgement is cached so a later interruption can be resumed.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT.parent/'mem0_halumem_diagnosis/HaluMem/eval'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(OFFICIAL))


def cached_function(func, name, cache, counts, lock):
    def wrapped(*args, **kwargs):
        key=hashlib.sha256(json.dumps([name,args,kwargs], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        path=cache/(key+'.json')
        if path.exists():
            with path.open(encoding='utf8') as f: result=json.load(f)
            with lock: counts['cache_hits'] += 1
            return result
        try:
            result=func(*args, **kwargs)
        except Exception:
            with lock: counts['errors'] += 1
            raise
        temp=cache/(key+'.'+uuid.uuid4().hex+'.tmp')
        with temp.open('w', encoding='utf8') as f:
            json.dump(result, f, ensure_ascii=False)
            f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
        with lock: counts['completed'] += 1
        return result
    return wrapped


def run(source, staging, method, workers=6, judge_profile='qwen'):
    if judge_profile not in ('qwen', 'deepseek-flash'):
        raise ValueError('unknown judge profile')
    if judge_profile == 'deepseek-flash':
        from scripts.halumem_judge_profile import configure_deepseek
        configure_deepseek()
    source=Path(source).resolve(); staging=Path(staging).resolve()
    # Cache entries and aggregate results are judge-specific. Never mix profiles.
    marker=staging/'judge_profile.json'
    if marker.exists():
        if json.loads(marker.read_text()) != {'judge_profile': judge_profile}:
            raise ValueError('staging belongs to another judge profile; choose a new staging directory')
    elif judge_profile != 'qwen' and ((staging/'judgement_cache').exists() or
                                     (staging/'results').exists()):
        raise ValueError('existing unlabelled cache or results may belong to Qwen; choose a new staging directory')
    staging.mkdir(parents=True, exist_ok=True)
    if not marker.exists():
        marker.write_text(json.dumps({'judge_profile': judge_profile}) + '\n')
    data=source.read_bytes()
    result_dir=staging/'results/memzero-probe';result_dir.mkdir(parents=True,exist_ok=True)
    input_path=result_dir/'memzero_eval_results.jsonl'
    if input_path.exists() and input_path.read_bytes()!=data:raise ValueError('input differs from staging')
    if not input_path.exists():input_path.write_bytes(data)
    cache=staging/'judgement_cache';cache.mkdir(exist_ok=True)
    os.environ['HALU_JSON_RETRY_LOG'] = str(staging/'context_budget.jsonl')
    import evaluation
    import llms
    from scripts.halumem_probe_retry import context_safe_call
    create=llms.client.chat.completions.create
    if judge_profile == 'deepseek-flash':
        from scripts.halumem_judge_profile import deepseek_json_call
        llms.client.chat.completions.create=lambda *a, **kw: deepseek_json_call(create,a,kw)
    else:
        llms.client.chat.completions.create=lambda *a, **kw: context_safe_call(create,a,kw)
    evaluation.ProcessPoolExecutor=ThreadPoolExecutor
    counts={'completed':0,'cache_hits':0,'errors':0};lock=threading.Lock()
    for name in ('evaluation_for_memory_integrity','evaluation_for_memory_accuracy',
                 'evaluation_for_update_memory','evaluation_for_question'):
        setattr(evaluation,name,cached_function(getattr(evaluation,name),name,cache,counts,lock))
    previous=Path.cwd()
    try:
        os.chdir(staging)
        evaluation.main(frame='memzero',version='probe',user_num=1,max_workers=workers)
    finally:
        os.chdir(previous)
        llms.client.close()
    output=result_dir/'memzero_eval_stat_result.json'
    if not output.is_file():raise RuntimeError('official evaluator did not produce output')
    print(json.dumps({'method':method,'output':str(output),'cache':counts}),flush=True)
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--staging',required=True,type=Path)
    parser.add_argument('--method',required=True)
    parser.add_argument('--workers',type=int,default=6)
    parser.add_argument('--judge-profile', choices=('qwen', 'deepseek-flash'), default='qwen')
    args=parser.parse_args()
    if args.workers<1:parser.error('--workers must be positive')
    run(args.source,args.staging,args.method,args.workers,args.judge_profile)

if __name__=='__main__':main()
