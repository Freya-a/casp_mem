#!/usr/bin/env python3
"""Start one owned vLLM server and a resumable Bemula CASP run."""
import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import json

ROOT = Path(__file__).resolve().parents[1]
VLLM = '/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm'
PYTHON = ROOT / '.venv-py310/bin/python'
CONFIG = ROOT / 'results/bemula_probe3_k20_qprompt_20261214_2353/config.yaml'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=50)
    parser.add_argument('--instance-concurrency', type=int, default=2)
    parser.add_argument('--action-concurrency', type=int, default=4)
    parser.add_argument('--gpu-memory-utilization', type=float, default=0.75)
    parser.add_argument('--max-num-seqs', type=int, default=4)
    parser.add_argument('--judge-profile', choices=['deepseek-flash'])
    args = parser.parse_args()
    if not 1 <= args.limit <= 50 or min(args.instance_concurrency, args.action_concurrency, args.max_num_seqs) < 1 or not 0 < args.gpu_memory_utilization < 1:
        parser.error('invalid limit or concurrency or GPU memory utilization')
    if args.judge_profile and not os.environ.get('DEEPSEEK_API_KEY'):
        parser.error('DEEPSEEK_API_KEY must be set before starting inference with scoring')
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
               OMP_NUM_THREADS='4', TOKENIZERS_PARALLELISM='false', CUDA_VISIBLE_DEVICES='0',
               CASP_BEMULA_VLLM='1', CASP_BEMULA_JSON_RETRY='1',
               BEMULA_JSON_RETRY_LOG=str(out / 'json_retries.jsonl'))
    (out / 'casp').mkdir(exist_ok=True)
    # The runner requires a clean output directory before writing its manifest.
    env['BEMULA_JSON_RETRY_LOG'] = str(out / 'casp' / 'json_retries.jsonl')
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', 18888)) == 0:
            raise RuntimeError('port 18888 is already in use; no process was changed')
    cmd = [VLLM, 'serve', str(ROOT / 'model/Qwen3-8B'), '--served-model-name', 'Qwen3-8B-local',
           '--host', '127.0.0.1', '--port', '18888', '--dtype', 'bfloat16', '--max-model-len', '16384',
           '--gpu-memory-utilization', str(args.gpu_memory_utilization), '--max-num-seqs', str(args.max_num_seqs),
           '--enable-prefix-caching', '--enable-prompt-tokens-details', '--reasoning-parser', 'qwen3',
           '--default-chat-template-kwargs', '{"enable_thinking": false}']
    server = None
    job = None
    def interrupt(signum, frame):
        raise KeyboardInterrupt(f'signal {signum}')
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    try:
        with (out / 'server_8b.log').open('a') as log:
            server = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        print(f'owned server pid={server.pid}', flush=True)
        deadline = time.monotonic() + 600
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            if server.poll() is not None: raise RuntimeError(f'vLLM exited: {server.returncode}')
            try:
                with opener.open('http://127.0.0.1:18888/v1/models', timeout=2) as response:
                    if any(x['id'] == 'Qwen3-8B-local' for x in json.load(response)['data']): break
            except (OSError, ValueError, KeyError): pass
            time.sleep(2)
        else: raise TimeoutError('vLLM startup timed out')
        command = [str(PYTHON), '-u', str(ROOT / 'scripts/run_bemula.py'), '--method', 'casp',
                   '--config', str(CONFIG), '--output-dir', str(out / 'casp'), '--limit', str(args.limit),
                   '--retrieval-limit', '20', '--query-prompt', 'on', '--concurrency', str(args.action_concurrency),
                   '--instance-concurrency', str(args.instance_concurrency)]
        job = subprocess.Popen(command, cwd=ROOT, env={**env, 'CUDA_VISIBLE_DEVICES': ''}, start_new_session=True)
        while job.poll() is None:
            if server.poll() is not None: raise RuntimeError(f'vLLM exited: {server.returncode}')
            time.sleep(2)
        if job.returncode: raise RuntimeError(f'runner exited: {job.returncode}')
    finally:
        for process in (job, server):
            if process is not None and process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try: process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
    if args.judge_profile:
        subprocess.run([str(PYTHON), '-m', 'eval.bemula_evaluate', '--run-dir', str(out / 'casp'),
                        '--dataset', str(ROOT / 'dataset/Bemula'), '--judge-profile', args.judge_profile,
                        '--output-dir', str(out / 'casp/score_deepseek_flash')],
                       cwd=ROOT, env=env, check=True)


if __name__ == '__main__': main()
