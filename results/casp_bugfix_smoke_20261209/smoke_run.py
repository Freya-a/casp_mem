#!/usr/bin/env python3
"""Run the authorized 8-case smoke experiment using only locally owned services."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
PYTHON = ROOT / '.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
IDS = {'lme-7401057b','lme-8fb83627','lme-852ce960','lme-59524333',
       'halu-14-042-001','halu-10-049-002','halu-18-017-001','halu-12-070-001'}
server = None

def status(stage, **details):
    obj = {'stage': stage, 'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}
    (OUT/'status.json').write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(obj, ensure_ascii=False), flush=True)

def assert_available(port):
    running = subprocess.run(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],
                             check=True, capture_output=True, text=True).stdout.strip()
    if running: raise RuntimeError('GPU has existing compute processes: '+running)
    with socket.socket() as sock: sock.bind(('127.0.0.1', port))

def start(command, log, env=None):
    global server
    with (OUT/log).open('a', buffering=1) as stream:
        server = subprocess.Popen([str(x) for x in command], cwd=ROOT, stdout=stream,
                                  stderr=subprocess.STDOUT, env=env, start_new_session=True)
    return server

def stop():
    global server
    if server is None: return
    if server.poll() is None:
        os.killpg(server.pid, signal.SIGTERM)
        try: server.wait(timeout=40)
        except subprocess.TimeoutExpired:
            os.killpg(server.pid, signal.SIGKILL)
            server.wait()
    server = None

def wait_ready(port, model):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic()+900
    while time.monotonic() < deadline:
        if server.poll() is not None: raise RuntimeError(f'owned server exited: {server.returncode}')
        try:
            with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=3) as response:
                if model in [x.get('id') for x in json.load(response).get('data',[])]: return
        except (OSError,ValueError): pass
        time.sleep(2)
    raise RuntimeError(f'owned server did not become ready on port {port}')

def run(args, log, allow_failed_samples=False):
    with (OUT/log).open('a', buffering=1) as stream:
        code = subprocess.run([str(x) for x in args], cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT).returncode
    if code and not allow_failed_samples: raise RuntimeError(f'{log} exited {code}')
    return code

def interrupted(sig, frame): raise KeyboardInterrupt(f'signal {sig}')
for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(sig, interrupted)

try:
    if (OUT/'casp_eval').exists():
        raise RuntimeError('evaluation output already exists; refusing to overwrite')
    source = ROOT/'dataset/memory_update_72/benchmark.jsonl'
    samples = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    chosen = [row for row in samples if row['id'] in IDS]
    if len(chosen) != 8 or {row['id'] for row in chosen} != IDS: raise RuntimeError('invalid sample selection')
    dataset = OUT/'benchmark_8.jsonl'
    dataset_text = ''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in chosen)
    if dataset.exists() and dataset.read_text() != dataset_text: raise RuntimeError('existing selected dataset differs')
    if not dataset.exists(): dataset.write_text(dataset_text)
    config = OUT/'config.yaml'
    config_bytes = (ROOT/'results/memory_update_72_final_20261207/config.yaml').read_bytes()
    if config.exists() and config.read_bytes() != config_bytes: raise RuntimeError('existing config differs')
    if not config.exists(): config.write_bytes(config_bytes)
    status('starting_8b', samples=8)
    assert_available(18888)
    env = os.environ.copy()
    env.update(CASP_SERVER_LOG=str(OUT/'server_requests.jsonl'), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    start([PYTHON,'-u','scripts/casp_qwen3_server.py'], 'server_8b.log', env)
    wait_ready(18888, 'Qwen3-8B-local')
    status('running_8_samples', server_pid=server.pid)
    code = run([PYTHON,'-u','scripts/run_benchmark.py','--method','casp','--dataset',dataset,
                '--config',config,'--output-dir',OUT/'casp'], 'casp.log', allow_failed_samples=True)
    rows = [json.loads(line) for line in (OUT/'casp/predictions.jsonl').read_text().splitlines() if line.strip()]
    if len(rows)!=8 or {row['sample_id'] for row in rows} != IDS: raise RuntimeError('missing or duplicated predictions')
    status('stopping_8b', exit_code=code, failed=[r['sample_id'] for r in rows if r['status'] != 'success'])
    stop()
    status('starting_32b')
    assert_available(18001)
    start([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001',
           '--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq',
           '--gpu-memory-utilization','0.92','--max-model-len','8192','--enforce-eager'], 'server_32b.log', env)
    wait_ready(18001, 'Qwen2.5-32B-Instruct-AWQ')
    status('evaluating_8_samples', server_pid=server.pid)
    run([PYTHON,'-u','eval/evaluate.py','--run-id','casp_bugfix_smoke_8','--dataset',dataset,
         '--predictions',OUT/'casp/predictions.jsonl','--output-dir',OUT/'casp_eval',
         '--judge-mode','local','--judge-base-url','http://127.0.0.1:18001/v1',
         '--judge-model','Qwen2.5-32B-Instruct-AWQ'], 'casp_eval.log')
    status('stopping_32b')
    stop()
    status('generating_comparison')
    run([PYTHON, OUT/'compare.py'], 'compare.log')
    status('running_offline_tests')
    run([PYTHON, '-m', 'pytest', '-q'], 'pytest.log')
    status('complete', samples=8, prediction_exit_code=code)
except BaseException as exc:
    stop()
    status('failed', error=f'{type(exc).__name__}: {exc}')
    raise
