#!/usr/bin/env python3
"""Run the local HaluMem generation and official judging in sequence."""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT.parent / 'mem0_halumem_diagnosis/HaluMem/eval/evaluation.py'
RUN = ROOT / 'results/halumem_full_mem0_20261210'
PYTHON = ROOT / '.venv-py310/bin/python'
SCORER_PYTHON = Path('/home/shu1004/anaconda3/envs/mem0_halumem/bin/python')
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/python')


def check_scores(data):
    for group in ('memory_integrity', 'memory_accuracy', 'memory_extraction_f1', 'memory_update', 'question_answering'):
        if group not in data['overall_score']:
            raise ValueError(f'Missing metric: {group}')
    for group, key, allowed in (
        ('memory_integrity_records', 'memory_integrity_score', {0, 1, 2}),
        ('memory_accuracy_records', 'memory_accuracy_score', {0, 1, 2}),
        ('memory_update_records', 'memory_update_type', {'Correct', 'Hallucination', 'Omission', 'Other'}),
        ('question_answering_records', 'result_type', {'Correct', 'Hallucination', 'Omission'}),
    ):
        if not data[group] or any(record.get(key) not in allowed for record in data[group]):
            raise ValueError(f'Missing or invalid official judgements: {group}')


def wait_ready(process, port):
    for _ in range(600):
        if process.poll() is not None:
            raise RuntimeError(f'Model server exited with {process.returncode}')
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=2) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(1)
    raise TimeoutError('Model service did not become ready')


def launch(command, log, env, port):
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', port)) == 0:
            raise RuntimeError(f'Port {port} already in use')
    out = log.open('a')
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                               stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    out.close()
    try:
        wait_ready(process, port)
    except BaseException:
        stop(process)
        raise
    return process


def stop(process):
    if process and process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for key in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='4',
               CASP_SERVER_LOG=str(RUN / 'qwen3_requests.jsonl'))
    status = RUN / 'pipeline_status.json'
    service = None
    try:
        status.write_text(json.dumps({'stage': 'smoke_validation'})+'\n')
        service = launch([str(PYTHON), '-u', 'scripts/halumem_qwen3_server.py'], RUN / 'qwen3_server.log', env, 18888)
        smoke = RUN / 'smoke_background_v2'
        if not (smoke / 'official_smoke_judgements.json').exists():
            command = [str(PYTHON), '-u', 'scripts/halumem_full_local.py', '--output', str(smoke), '--users', '1', '--sessions', '5']
            if (smoke / 'run.json').exists():
                command.append('--resume')
            subprocess.run(command, cwd=ROOT, env=env, check=True)
            subprocess.run([str(SCORER_PYTHON), '-u', 'scripts/halumem_smoke_score.py', str(smoke)], cwd=ROOT, env=env, check=True)
        status.write_text(json.dumps({'stage': 'generation'})+'\n')
        command = [str(PYTHON), '-u', 'scripts/halumem_full_local.py', '--output', str(RUN / 'full')]
        if (RUN / 'full/run.json').exists():
            command.append('--resume')
        subprocess.run(command, cwd=ROOT, env=env, check=True)
        stop(service)
        service = None
        status.write_text(json.dumps({'stage': 'starting_judge'})+'\n')
        judge = ROOT / 'model/Qwen2.5-32B-Instruct-AWQ'
        service = launch([str(VLLM), '-m', 'vllm.entrypoints.openai.api_server', '--model', str(judge),
                          '--served-model-name', 'Qwen2.5-32B-Instruct-AWQ', '--host', '127.0.0.1',
                          '--port', '18889', '--max-model-len', '8192', '--gpu-memory-utilization', '0.92',
                          '--enforce-eager'], RUN / 'judge_server.log', env, 18889)
        evaluation = RUN / 'evaluation'
        target = evaluation / 'results/memzero-full'
        target.mkdir(parents=True, exist_ok=True)
        source = RUN / 'full/memzero_eval_results.jsonl'
        dest = target / 'memzero_eval_results.jsonl'
        if dest.exists() and dest.read_bytes() != source.read_bytes():
            raise ValueError('Existing scoring input differs')
        if not dest.exists():
            shutil.copyfile(source, dest)
        cache = target / 'tmp2'
        if cache.exists():
            for file in cache.glob('*.json'):
                try:
                    obj = json.loads(file.read_text())
                    for key in ('memory_integrity_records', 'memory_accuracy_records', 'memory_update_records', 'question_answering_records'):
                        if key not in obj:
                            raise ValueError('Incomplete cache')
                except (ValueError, OSError):
                    file.unlink()
        env.update(OPENAI_API_KEY='local-only', OPENAI_BASE_URL='http://127.0.0.1:18889/v1',
                   OPENAI_MODEL='Qwen2.5-32B-Instruct-AWQ', OPENAI_TEMPERATURE='0.0', OPENAI_MAX_TOKENS='1024',
                   OPENAI_TIMEOUT='600', RETRY_TIMES='3', WAIT_TIME_LOWER='1', WAIT_TIME_UPPER='5')
        status.write_text(json.dumps({'stage': 'official_scoring'})+'\n')
        subprocess.run([str(SCORER_PYTHON), '-u', str(OFFICIAL), '--frame', 'memzero', '--version', 'full'],
                       cwd=evaluation, env=env, check=True)
        result = target / 'memzero_eval_stat_result.json'
        check_scores(json.loads(result.read_text()))
        status.write_text(json.dumps({'stage': 'completed', 'official_result': str(result)})+'\n')
    except BaseException as exc:
        status.write_text(json.dumps({'stage': 'failed', 'error': str(exc)})+'\n')
        raise
    finally:
        stop(service)


if __name__ == '__main__':
    main()
