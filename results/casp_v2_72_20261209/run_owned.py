#!/usr/bin/env python3
"""Owned, checkpointed local CASP run and five-way report; no baseline mutation."""
import collections
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
DATA = ROOT/'dataset/memory_update_72/benchmark.jsonl'
PYTHON = ROOT/'.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
CONFIG = OUT/'config.yaml'
OLD = ROOT/'results/memory_update_72_final_20261207'
BASELINES = [OLD/'casp_eval/metrics.json', OLD/'mem0_eval/metrics.json',
             ROOT/'results/amem_72_20261208/eval/metrics.json', ROOT/'results/memorybank_72_20261208/eval/metrics.json']
server = None

def status(stage, **extra):
    payload = {'stage':stage, 'time':time.strftime('%Y-%m-%dT%H:%M:%S%z'), **extra}
    tmp=OUT/'status.tmp'; tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n'); os.replace(tmp,OUT/'status.json')
    print(json.dumps(payload,ensure_ascii=False),flush=True)

def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def fingerprints():
    files = sorted((ROOT/'casp_mem').rglob('*.py')) + [ROOT/'scripts/run_benchmark.py', ROOT/'scripts/casp_qwen3_server.py',
            ROOT/'scripts/recover_halumem_update_retrieval.py',ROOT/'eval/evaluate.py',DATA,CONFIG] + BASELINES
    return {str(p.relative_to(ROOT)):digest(p) for p in files}

def check_fingerprints(expected):
    actual = fingerprints()
    if actual != expected:
        changed = sorted(k for k in set(actual)|set(expected) if actual.get(k)!=expected.get(k))
        raise RuntimeError('input or source changed during run: '+', '.join(changed))

def assert_available(port):
    while True:
        running=subprocess.run(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],
                               capture_output=True,text=True,check=True).stdout.strip()
        if not running: break
        status('waiting_for_gpu', port=port, processes=running)
        time.sleep(30)
    with socket.socket() as sock: sock.bind(('127.0.0.1',port))

def start(args, log, env=None):
    global server
    with (OUT/log).open('a',buffering=1) as stream:
        server=subprocess.Popen([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
    return server

def stop():
    global server
    if server is None:return
    if server.poll() is None:
        os.killpg(server.pid,signal.SIGTERM)
        try:server.wait(timeout=40)
        except subprocess.TimeoutExpired:
            os.killpg(server.pid,signal.SIGKILL);server.wait()
    server=None

def ready(port, name):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({})); deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        if server.poll() is not None:raise RuntimeError(f'owned server exited: {server.returncode}')
        listeners=subprocess.run(['ss','-H','-ltnp',f'sport = :{port}'],capture_output=True,text=True,check=True).stdout
        if listeners:
            pids=[int(x) for x in re.findall(r'pid=(\d+)',listeners)]
            if not pids or not all('casp-v2-72-20261209.service' in Path(f'/proc/{pid}/cgroup').read_text() for pid in pids):
                raise RuntimeError(f'port {port} is not owned by this run: {listeners.strip()}')
        try:
            with opener.open(f'http://127.0.0.1:{port}/v1/models',timeout=3) as response:
                if name in [x.get('id') for x in json.load(response).get('data',[])]:return
        except (OSError,ValueError):pass
        time.sleep(2)
    raise RuntimeError(f'owned server readiness timeout on port {port}')

def run(args,log,allow_failure=False):
    with (OUT/log).open('a',buffering=1) as stream:
        code=subprocess.run([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT).returncode
    if code and not allow_failure:raise RuntimeError(f'{log} exited {code}')
    return code

def read_jsonl(path):return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

def interrupted(sig,frame):raise KeyboardInterrupt(f'signal {sig}')
for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)

try:
    import yaml
    samples=read_jsonl(DATA); cfg=yaml.safe_load(CONFIG.read_text())
    if len(samples)!=72 or len({x['id'] for x in samples})!=72 or sum(x.get('source',{}).get('dataset')=='HaluMem-Medium' for x in samples)!=36:
        raise RuntimeError('dataset is not the expected 72 samples')
    if digest(DATA)!=json.loads((OLD/'selection.json').read_text())['sha256'] or cfg['modules'].get('fallback_add') is not True:
        raise RuntimeError('dataset hash or fallback setting mismatch')
    if (OUT/'casp').exists() or (OUT/'casp_eval').exists():raise RuntimeError('run output already exists')
    expected=fingerprints();(OUT/'provenance.json').write_text(json.dumps(expected,ensure_ascii=False,indent=2)+'\n')
    env=os.environ.copy();env.update(CASP_SERVER_LOG=str(OUT/'server_requests.jsonl'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    status('waiting_to_start_8b',total=72);assert_available(18888)
    status('starting_8b',total=72)
    start([PYTHON,'-u','scripts/casp_qwen3_server.py'],'server_8b.log',env);ready(18888,'Qwen3-8B-local')
    status('running_casp',total=72,server_pid=server.pid)
    args=[PYTHON,'-u','scripts/run_benchmark.py','--method','casp','--dataset',DATA,'--config',CONFIG,'--output-dir',OUT/'casp']
    for attempt in range(1,4):
        code=run(args,'casp.log',allow_failure=True)
        if server.poll() is not None:raise RuntimeError('8B service exited during benchmark')
        rows=read_jsonl(OUT/'casp/predictions.jsonl')
        if len(rows)!=72 or {r['sample_id'] for r in rows}!={s['id'] for s in samples}:raise RuntimeError('missing or duplicate prediction IDs')
        fields=('initial_database_readback','database_readback','qa_updated_pred','qa_invariant_before_pred','qa_invariant_after_pred','official_qa_pred')
        incomplete=[r['sample_id'] for r in rows if any(k not in r for k in fields)]
        status('casp_pass_finished',completed=len(rows),total=72,attempt=attempt,exit_code=code,incomplete_ids=incomplete,
               outcomes=dict(collections.Counter(r.get('error_type','success') for r in rows)))
        if not incomplete:break
    if incomplete:raise RuntimeError('incomplete records after three attempts')
    status('stopping_8b',completed=72,total=72);stop();check_fingerprints(expected)
    status('recovering_halumem_retrieval',completed=72,total=72)
    run([PYTHON,'-u','scripts/recover_halumem_update_retrieval.py','--dataset',DATA,'--predictions',OUT/'casp/predictions.jsonl',
         '--source-run',OUT/'casp','--output-dir',OUT/'casp_retrieval','--config',CONFIG,'--method','casp'],'retrieval.log')
    check_fingerprints(expected);status('waiting_to_start_32b',completed=72,total=72);assert_available(18001)
    status('starting_32b',completed=72,total=72)
    start([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001',
           '--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq','--gpu-memory-utilization','0.92',
           '--max-model-len','8192','--enforce-eager'],'server_32b.log',env)
    ready(18001,'Qwen2.5-32B-Instruct-AWQ');status('evaluating_32b',completed=72,total=72,server_pid=server.pid)
    run([PYTHON,'-u','eval/evaluate.py','--run-id','casp_v2_72_20261209','--dataset',DATA,
         '--predictions',OUT/'casp_retrieval/predictions.jsonl','--output-dir',OUT/'casp_eval','--judge-mode','local',
         '--judge-base-url','http://127.0.0.1:18001/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ'],'eval.log')
    if server.poll() is not None:raise RuntimeError('32B service exited during evaluation')
    status('stopping_32b',completed=72,total=72);stop();check_fingerprints(expected)
    metrics=json.loads((OUT/'casp_eval/metrics.json').read_text()); updating=metrics['groups']['source:HaluMem-Medium']['metrics']['halumem_update_correct_rate']
    if any(metrics['diagnostics'].values()) or updating['n_population']!=36 or updating['n_unknown_retrieval']!=0:
        raise RuntimeError('evaluation diagnostics or HaluMem retrieval invalid')
    if updating['n_all'] and not updating['n']:raise RuntimeError('no valid HaluMem update verdicts')
    status('generating_comparison',completed=72,total=72)
    run([PYTHON,OUT/'generate_comparison.py'],'report.log')
    run([PYTHON,'eval/report.py',OUT/'casp_eval/metrics.json',*BASELINES,'--csv',OUT/'report.csv','--markdown',OUT/'report.md'],'report.log')
    status('complete',completed=72,total=72,prediction_exit_code=code,outcomes=dict(collections.Counter(r.get('error_type','success') for r in rows)))
except BaseException as exc:
    stop();status('failed',error=f'{type(exc).__name__}: {exc}')
    raise
