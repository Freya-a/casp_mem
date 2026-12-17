#!/usr/bin/env python3
"""Run the Bemula CASP probe with an owned, temporary vLLM server."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results/bemula_probe3_casp_v3_20261217'
CONFIG = ROOT / 'results/bemula_probe3_k20_qprompt_20261214_2353/config.yaml'
VLLM = '/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm'
PYTHON = ROOT / '.venv-py310/bin/python'
SERVER = None
JOB = None
STAGE = 'initializing'


def status(state, **details):
    data = {'state': state, 'stage': STAGE, 'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}
    tmp = OUT / 'status.tmp'
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, OUT / 'status.json')
    print(json.dumps(data, ensure_ascii=False), flush=True)


def stop_owned(process):
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=15)


def interrupt(signum, frame):
    raise KeyboardInterrupt(f'signal {signum}')


def main():
    global SERVER, JOB, STAGE
    OUT.mkdir(parents=True, exist_ok=False)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    env = os.environ.copy()
    for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        env.pop(key, None)
    env.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
               OMP_NUM_THREADS='4', TOKENIZERS_PARALLELISM='false', CUDA_VISIBLE_DEVICES='0',
               CASP_BEMULA_VLLM='1', CASP_BEMULA_JSON_RETRY='1',
               BEMULA_JSON_RETRY_LOG=str(OUT / 'casp/json_retries.jsonl'))
    try:
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', 18888)) == 0:
                raise RuntimeError('port 18888 is already in use')
        STAGE = 'starting_8b'
        status('running')
        command = [VLLM, 'serve', str(ROOT/'model/Qwen3-8B'), '--served-model-name', 'Qwen3-8B-local',
                   '--host', '127.0.0.1', '--port', '18888', '--dtype', 'bfloat16',
                   '--max-model-len', '16384', '--gpu-memory-utilization', '0.75', '--max-num-seqs', '4',
                   '--enable-prefix-caching', '--enable-prompt-tokens-details', '--reasoning-parser', 'qwen3',
                   '--default-chat-template-kwargs', '{"enable_thinking": false}']
        with (OUT/'server_8b.log').open('w') as log:
            SERVER = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        status('running', server_pid=SERVER.pid)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            if SERVER.poll() is not None:
                raise RuntimeError(f'8B server exited with code {SERVER.returncode}')
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open('http://127.0.0.1:18888/v1/models', timeout=2) as result:
                    if any(x['id'] == 'Qwen3-8B-local' for x in json.load(result)['data']):
                        break
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(2)
        else:
            raise TimeoutError('8B server startup timed out')
        STAGE = 'casp_inference'
        worker_env = {**env, 'CUDA_VISIBLE_DEVICES': ''}
        command = [str(PYTHON), '-u', str(ROOT/'scripts/run_bemula.py'), '--method', 'casp',
                   '--dataset', str(ROOT/'dataset/Bemula_probe3'), '--config', str(CONFIG),
                   '--output-dir', str(OUT/'casp'), '--retrieval-limit', '20', '--query-prompt', 'on',
                   '--concurrency', '4']
        with (OUT/'casp_inference.log').open('w') as log:
            JOB = subprocess.Popen(command, cwd=ROOT, env=worker_env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        status('running', server_pid=SERVER.pid, job_pid=JOB.pid)
        started = time.monotonic()
        while JOB.poll() is None:
            if SERVER.poll() is not None:
                raise RuntimeError(f'8B server exited with code {SERVER.returncode}')
            time.sleep(2)
        code = JOB.returncode
        JOB = None
        if code:
            raise RuntimeError(f'CASP inference exited with code {code}')
        elapsed = round(time.monotonic() - started, 2)
        STAGE = 'stopping_8b'
        status('running', inference_seconds=elapsed)
        stop_owned(SERVER)
        SERVER = None
        STAGE = 'complete'
        status('complete', inference_seconds=elapsed, predictions=str(OUT/'casp/predictions.jsonl'))
    except BaseException as exc:
        stop_owned(JOB)
        stop_owned(SERVER)
        status('failed', error=repr(exc), traceback=traceback.format_exc())
        raise


if __name__ == '__main__':
    main()
