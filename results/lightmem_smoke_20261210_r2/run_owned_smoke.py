"""Run exactly the two LightMem samples with owned local services."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
PYTHON = ROOT / '.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
server = None
child = None

def status(stage, **details):
    value = {'stage': stage, 'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}
    (OUT / 'status.json').write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(value, ensure_ascii=False), flush=True)

def available(port):
    running = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,used_memory', '--format=csv,noheader'],
                             capture_output=True, text=True, check=True).stdout.strip()
    if running: raise RuntimeError('GPU already has compute processes: ' + running)
    with socket.socket() as sock: sock.bind(('127.0.0.1', port))

def start(args, name, env):
    global server
    with (OUT / name).open('a', buffering=1) as stream:
        server = subprocess.Popen([str(x) for x in args], cwd=ROOT, env=env,
                                  stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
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
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        if server.poll() is not None: raise RuntimeError(f'owned server exited: {server.returncode}')
        try:
            with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=3) as response:
                if model in [x.get('id') for x in json.load(response).get('data', [])]: return
        except (OSError, ValueError): pass
        time.sleep(2)
    raise RuntimeError(f'owned server not ready on port {port}')

def run(args, name):
    global child
    with (OUT / name).open('a', buffering=1) as stream:
        child = subprocess.Popen([str(x) for x in args], cwd=ROOT, env=env,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        try: code = child.wait()
        finally: child = None
    if code: raise RuntimeError(f'{name} exited {code}')

def interrupted(sig, frame):
    if child is not None and child.poll() is None:
        os.killpg(child.pid, signal.SIGTERM)
    raise KeyboardInterrupt(f'signal {sig}')

for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(sig, interrupted)
env = os.environ.copy()
env.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost', HF_HUB_OFFLINE='1',
           TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4',
           CASP_SERVER_LOG=str(OUT / 'server_8b_requests.jsonl'))
try:
    if (OUT / 'predictions').exists() or (OUT / 'evaluation').exists():
        raise RuntimeError('refusing to overwrite previous smoke outputs')
    available(18889)
    status('starting_8b')
    start([PYTHON, '-u', OUT / 'qwen3_greedy_server.py'], 'server_8b.log', env)
    wait_ready(18889, 'Qwen3-8B-local')
    status('running_samples', server_pid=server.pid)
    run([PYTHON, '-u', 'scripts/run_benchmark.py', '--method', 'lightmem',
         '--dataset', OUT / 'benchmark_2.jsonl', '--config', OUT / 'config.yaml',
         '--output-dir', OUT / 'predictions'], 'runner.log')
    rows = [json.loads(x) for x in (OUT / 'predictions/predictions.jsonl').read_text().splitlines() if x.strip()]
    if len(rows) != 2 or {r['sample_id'] for r in rows} != {'lme-01493427', 'halu-14-005-000'} or any(r['status'] != 'success' for r in rows):
        raise RuntimeError('missing or failed smoke predictions')
    for r in rows:
        print(json.dumps({'sample_id': r['sample_id'], 'queue_scores': r['result']['queue_scores']}, ensure_ascii=False), flush=True)
    status('stopping_8b')
    stop()
    available(18002)
    status('starting_32b')
    start([VLLM, 'serve', ROOT / 'model/Qwen2.5-32B-Instruct-AWQ', '--host', '127.0.0.1', '--port', '18002',
           '--served-model-name', 'Qwen2.5-32B-Instruct-AWQ', '--quantization', 'awq',
           '--gpu-memory-utilization', '0.92', '--max-model-len', '8192', '--enforce-eager'], 'server_32b.log', env)
    wait_ready(18002, 'Qwen2.5-32B-Instruct-AWQ')
    status('evaluating_samples', server_pid=server.pid)
    run([PYTHON, '-u', 'eval/evaluate.py', '--run-id', 'lightmem_smoke_2', '--dataset', OUT / 'benchmark_2.jsonl',
         '--predictions', OUT / 'predictions/predictions.jsonl', '--output-dir', OUT / 'evaluation',
         '--judge-mode', 'local', '--judge-base-url', 'http://127.0.0.1:18002/v1',
         '--judge-model', 'Qwen2.5-32B-Instruct-AWQ'], 'evaluation.log')
    status('stopping_32b')
    stop()
    status('complete', samples=2)
except BaseException as exc:
    stop()
    status('failed', error=f'{type(exc).__name__}: {exc}')
    raise
