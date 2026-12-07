#!/usr/bin/env python3
"""Detached, single-owner lifecycle for the 72-case comparison."""
import collections, json, os, signal, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT=Path('/home/shu1004/ld/system/casp_mem_project')
OUT=ROOT/'results/memory_update_72_full_20261206'
DATA=ROOT/'dataset/memory_update_72/benchmark.jsonl'
PYTHON=ROOT/'.venv-py310/bin/python'
VLLM=Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
status_file=OUT/'status.json'
child=None

def status(stage, **extra):
    payload={'stage':stage,'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),**extra}
    tmp=status_file.with_suffix('.tmp');tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,status_file)
    print(json.dumps(payload,ensure_ascii=False),flush=True)

def spawn(args, log):
    global child
    stream=(OUT/log).open('a',buffering=1)
    child=subprocess.Popen([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    stream.close()
    return child

def stop_child():
    global child
    p=child;child=None
    if p is None or p.poll() is not None:return
    os.killpg(p.pid,signal.SIGTERM)
    try:p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid,signal.SIGKILL);p.wait()

def handle_signal(signum, frame):
    raise KeyboardInterrupt(f'signal {signum}')

for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,handle_signal)

def wait_ready(p,port,seconds=900):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        if p.poll() is not None:raise RuntimeError(f'server exited: {p.returncode}')
        try:
            with opener.open(f'http://127.0.0.1:{port}/v1/models',timeout=2) as response:
                if response.status==200:return
        except Exception:time.sleep(2)
    raise RuntimeError('server startup timeout')

def run(args, log):
    with (OUT/log).open('a',buffering=1) as stream:
        p=subprocess.run([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
    return p.returncode

def validate_predictions(method):
    samples=[json.loads(x) for x in DATA.read_text().splitlines() if x.strip()]
    path=OUT/method/'predictions.jsonl'
    rows=[json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    ids=[x['sample_id'] for x in rows]
    if len(rows)!=72 or len(set(ids))!=72 or set(ids)!={x['id'] for x in samples}:
        raise RuntimeError(f'{method}: prediction IDs incomplete or duplicated: {len(rows)}')
    needed=('database_readback','qa_updated_pred','qa_invariant_before_pred','qa_invariant_after_pred','official_qa_pred')
    incomplete=[x['sample_id'] for x in rows if any(k not in x for k in needed)]
    if incomplete:raise RuntimeError(f'{method}: incomplete predictions: {incomplete}')
    return dict(collections.Counter(x.get('error_type','success') for x in rows))

def comparison(paths):
    data=[json.loads(p.read_text()) for p in paths]
    lines=['# 72 条记忆更新实验对比','', '每项格式为：数值（有效分母 n）；空值表示不可用。详细不可用原因见 CSV 和 metrics.json。','']
    for group in ('Overall','source:LongMemEval','source:LongMemEval-S','source:HaluMem-Medium','A','B','C'):
        if not all(group in d['groups'] for d in data):continue
        a,b=(d['groups'][group] for d in data)
        lines += [f'## {group}（样本数 {a["sample_count"]}）','','| 指标 | CASP | Mem0 |','| --- | ---: | ---: |']
        for key in a['metrics']:
            def fmt(m):
                x=m[key];v=x['value'];return ('N/A' if v is None else f'{v:.4f}')+f' (n={x["n"]})'
            lines.append(f'| {key} | {fmt(a["metrics"])} | {fmt(b["metrics"])} |')
        for key in a['audit_counts']:
            def count(block):
                x=block['audit_counts'][key];return f'{x["count"]}/{x["denominator"]}'
            lines.append(f'| {key} | {count(a)} | {count(b)} |')
        lines.append('')
    (OUT/'comparison.md').write_text('\n'.join(lines),encoding='utf8')

try:
    status('starting_8b')
    server=spawn([PYTHON,'-u',OUT/'server_8b.py'],'server_8b_background.log');wait_ready(server,18888)
    for method in ('casp','mem0'):
        status('running_'+method)
        code=run([PYTHON,'-u','scripts/run_benchmark.py','--method',method,'--dataset',DATA,'--output-dir',OUT/method],method+'_background.log')
        if server.poll() is not None:raise RuntimeError(f'8B server exited while running {method}')
        counts=validate_predictions(method)
        status('finished_'+method,runner_exit_code=code,outcomes=counts)
    status('stopping_8b');stop_child()
    status('starting_32b')
    judge=spawn([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001','--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq','--gpu-memory-utilization','0.92','--max-model-len','8192','--enforce-eager'],'server_32b.log')
    wait_ready(judge,18001)
    metrics=[]
    for method in ('casp','mem0'):
        status('evaluating_'+method)
        target=OUT/(method+'_eval');code=run([PYTHON,'-u','eval/evaluate.py','--run-id','memory_update_72_'+method,'--dataset',DATA,'--predictions',OUT/method/'predictions.jsonl','--output-dir',target,'--judge-mode','local','--judge-base-url','http://127.0.0.1:18001/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ'],method+'_eval.log')
        if code:raise RuntimeError(f'{method} evaluation exited {code}')
        if judge.poll() is not None:raise RuntimeError('32B judge exited during evaluation')
        m=target/'metrics.json';d=json.loads(m.read_text())
        if d['diagnostics']['missing_predictions'] or d['diagnostics']['duplicate_prediction_ids']:raise RuntimeError(f'{method}: prediction mismatch in evaluation')
        metrics.append(m)
    status('stopping_32b');stop_child()
    status('generating_reports')
    code=run([PYTHON,'eval/report.py',*metrics,'--csv',OUT/'report.csv','--markdown',OUT/'report.md'],'report.log')
    if code:raise RuntimeError(f'report exited {code}')
    comparison(metrics)
    status('complete',comparison=str(OUT/'comparison.md'),report=str(OUT/'report.csv'))
except BaseException as exc:
    try:stop_child()
    finally:status('failed',error=f'{type(exc).__name__}: {exc}')
    raise
