#!/usr/bin/env python3
"""Run the approved A-MEM evaluation in an owned user service."""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path('/home/shu1004/ld/system/casp_mem_project')
OUT = ROOT / 'results/amem_72_20261208'
DATA = ROOT / 'dataset/memory_update_72/benchmark.jsonl'
PYTHON = ROOT / '.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
BASE = ROOT / 'results/memory_update_72_final_20261207'
EXPECTED_SHA = 'f56ff09eabbfcd2fcb4541ee7593b1c3c07c76cfec242e18ef3d57ca066055bf'
server = None
job = None


def status(stage, **extra):
    p = OUT / 'status.json'
    records = []
    pred = OUT / 'amem/predictions.jsonl'
    if pred.exists():
        records = [json.loads(x) for x in pred.read_text().splitlines() if x.strip()]
    counts = collections.Counter(x.get('status') for x in records)
    value = {'stage': stage, 'updated_at': time.strftime('%Y-%m-%d %H:%M:%S %z'),
             'completed': counts.get('success', 0), 'failed': counts.get('failed', 0), 'total': 72, **extra}
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, p)
    print(json.dumps(value, ensure_ascii=False), flush=True)


def terminate_owned(proc):
    if proc is None or proc.poll() is not None: return
    os.killpg(proc.pid, signal.SIGTERM)
    try: proc.wait(timeout=40)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=15)


def free_gpu():
    result = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,process_name', '--format=csv,noheader'], capture_output=True, text=True, check=True)
    return not result.stdout.strip()


def wait_gpu(stage):
    while not free_gpu():
        status(stage, detail='GPU 有其他计算进程，等待空闲，不会停止它们')
        time.sleep(30)


def port_free(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', port))


def start(args, logname, extra_env=None):
    env = os.environ.copy()
    env.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    if extra_env: env.update(extra_env)
    with (OUT / logname).open('a', buffering=1) as stream:
        return subprocess.Popen([str(x) for x in args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)


def wait_ready(proc, port, model):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        if proc.poll() is not None: raise RuntimeError(f'owned model server exited with {proc.returncode}')
        listeners = subprocess.run(['ss', '-H', '-ltnp', f'sport = :{port}'], capture_output=True, text=True, check=True).stdout
        pids = [int(v) for v in re.findall(r'pid=(\d+)', listeners)]
        if listeners:
            if not pids or any(os.getpgid(pid) != proc.pid for pid in pids):
                raise RuntimeError(f'port {port} is owned by another process')
            try:
                with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=3) as response: data = json.load(response)
                if model in [x.get('id') for x in data.get('data', [])]: return
            except (OSError, ValueError): pass
        time.sleep(3)
    raise RuntimeError(f'owned model server port {port} did not become ready')


def run_job(args, log, stage, model_server):
    global job
    job = start(args, log)
    try:
        while True:
            try: return job.wait(timeout=30)
            except subprocess.TimeoutExpired:
                status(stage)
                if model_server.poll() is not None: raise RuntimeError('owned model server exited during job')
    finally:
        terminate_owned(job)
        job = None


def validate_predictions():
    samples = [json.loads(x) for x in DATA.read_text().splitlines() if x.strip()]
    records = [json.loads(x) for x in (OUT / 'amem/predictions.jsonl').read_text().splitlines() if x.strip()]
    ids = [x.get('sample_id') for x in records]
    if len(samples) != 72 or len(records) != 72 or len(set(ids)) != 72 or set(ids) != {s['id'] for s in samples}:
        raise ValueError('predictions do not contain all 72 distinct samples')
    fields = ('qa_invariant_before_pred', 'qa_updated_pred', 'qa_invariant_after_pred', 'official_qa_pred', 'database_readback', 'total_output_tokens', 'latency_ms')
    bad = [x['sample_id'] for x in records if x.get('status') != 'success' or any(x.get(k) is None for k in fields)]
    if bad: raise ValueError('failed or incomplete predictions: ' + ', '.join(bad))
    for row in records:
        if not isinstance(row['database_readback'], list) or not all(isinstance(x, dict) and isinstance(x.get('memory'), str) for x in row['database_readback']):
            raise ValueError('invalid database readback: ' + row['sample_id'])
    return records


METRICS = [
 ('LongMemEval 原题 QA ↑', 'longmemeval_official_qa_accuracy', 'percent'),
 ('HaluMem Updating C ↑', 'halumem_update_correct_rate', 'percent'),
 ('HaluMem Updating H ↓', 'halumem_update_hallucination_rate', 'percent'),
 ('HaluMem Updating O ↓', 'halumem_update_omission_rate', 'percent'),
 ('HaluMem QA C ↑', 'halumem_official_correct_rate', 'percent'),
 ('HaluMem QA H ↓', 'halumem_official_hallucination_rate', 'percent'),
 ('HaluMem QA O ↓', 'halumem_official_omission_rate', 'percent'),
 ('更新 QA ↑', 'qa_accuracy', 'percent'),
 ('CFR 误伤遗忘率 ↓', 'forgetting_rate', 'percent'),
 ('AUSR 联合更新成功率 ↑', 'joint_update_success', 'percent'),
 ('旧事实清除率 ↑', 'outdated_fact_cleared', 'percent'),
 ('平均更新耗时（秒） ↓', 'elapsed_seconds', 'number'),
 ('平均更新输出 Token ↓', 'output_tokens', 'number'),
]


def build_comparison(datasets):
    lines = ['# 72 条记忆更新实验对比', '', '| 指标 | A-MEM | 原生 Mem0 | 新版 CASP-Mem |', '| --- | ---: | ---: | ---: |']
    for label, key, kind in METRICS:
        values = []
        for data in datasets:
            m = data['groups']['Overall']['metrics'][key]
            val, n = m.get('value'), m.get('n', 0)
            value = 'N/A' if val is None else (f'{val * 100:.2f}%' if kind == 'percent' else f'{val:.2f}')
            values.append(f'{value} (n={n})')
        lines.append('| ' + ' | '.join([label] + values) + ' |')
    lines += ['', 'C/H/O 分别为正确、幻觉和遗漏；各格 n 为有效分母。HaluMem Updating 还存在 Other 类别，C/H/O 不一定合计 100%。',
              'CFR 为更新前保留问题回答正确的样本中，更新后回答错误的比例；AUSR 要求新事实采纳、旧事实清除及共存事实保留三项审计均明确通过。',
              '耗时和输出 Token 仅统计更新阶段的单样本均值，不含种子、QA 和裁判。不同方法的不可评分项和有效分母可能不同。',
              '原生 Mem0 使用项目内适配本地 Qwen 的 0.1.118；CASP 使用新版 fallback_add 配置。原题指标基于该实验改编子集，并非官方全量基准。', '']
    return '\n'.join(lines)


def check_metrics(data):
    inp = data['inputs']
    if inp['dataset_sha256'] != EXPECTED_SHA or inp['judge_resolved_model'] != 'Qwen2.5-32B-Instruct-AWQ' or inp['judge_config'].get('temperature') != 0.0:
        raise ValueError('dataset, judge model, or temperature differs')
    if data['groups']['Overall']['sample_count'] != 72 or any(data['diagnostics'].values()):
        raise ValueError('evaluation has missing, duplicate, or unknown predictions')


def interrupted(signum, frame): raise KeyboardInterrupt('service interrupted')


def main():
    global server
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(sig, interrupted)
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != EXPECTED_SHA: raise ValueError('72-sample dataset hash changed')
    wait_gpu('waiting_for_gpu_8b')
    port_free(18888)
    status('starting_8b')
    server = start([PYTHON, '-u', ROOT/'scripts/casp_qwen3_server.py'], 'server_8b.log', {'CASP_SERVER_LOG': str(OUT/'server_8b_requests.jsonl')})
    try:
        wait_ready(server, 18888, 'Qwen3-8B-local')
        args = [PYTHON, '-u', ROOT/'scripts/run_benchmark.py', '--method', 'amem', '--dataset', DATA,
                '--config', ROOT/'config/casp_mem.yaml', '--output-dir', OUT/'amem']
        for attempt in range(1, 4):
            status('predicting', attempt=attempt)
            code = run_job(args, 'benchmark.log', 'predicting', server)
            if code == 0: break
            if attempt == 3: raise RuntimeError(f'benchmark failed after {attempt} passes, exit {code}')
        validate_predictions()
    finally:
        terminate_owned(server)
        server = None
    wait_gpu('waiting_for_gpu_32b')
    port_free(18001)
    status('starting_32b')
    server = start([VLLM, 'serve', ROOT/'model/Qwen2.5-32B-Instruct-AWQ', '--host', '127.0.0.1', '--port', '18001',
                    '--served-model-name', 'Qwen2.5-32B-Instruct-AWQ', '--quantization', 'awq', '--gpu-memory-utilization', '0.92',
                    '--max-model-len', '8192', '--enforce-eager'], 'server_32b.log')
    try:
        wait_ready(server, 18001, 'Qwen2.5-32B-Instruct-AWQ')
        status('evaluating')
        args = [PYTHON, '-u', ROOT/'eval/evaluate.py', '--run-id', 'amem_72_20261208', '--dataset', DATA,
                '--predictions', OUT/'amem/predictions.jsonl', '--output-dir', OUT/'eval', '--judge-mode', 'local',
                '--judge-base-url', 'http://127.0.0.1:18001/v1', '--judge-model', 'Qwen2.5-32B-Instruct-AWQ']
        if run_job(args, 'eval.log', 'evaluating', server) != 0: raise RuntimeError('evaluation failed')
    finally:
        terminate_owned(server)
        server = None
    paths = [OUT/'eval/metrics.json', BASE/'mem0_eval/metrics.json', BASE/'casp_eval/metrics.json']
    metrics = [json.loads(p.read_text()) for p in paths]
    for m in metrics: check_metrics(m)
    for key in ('judge_prompt_sha256', 'audit_prompt_version', 'halumem_update_prompt_sha256'):
        if len({x['inputs'].get(key) for x in metrics}) != 1: raise ValueError('evaluation versions differ: ' + key)
    (OUT/'comparison.md').write_text(build_comparison(metrics), encoding='utf8')
    status('complete', comparison=str(OUT/'comparison.md'))


if __name__ == '__main__':
    try: main()
    except BaseException as exc:
        terminate_owned(job)
        terminate_owned(server)
        status('failed', error=type(exc).__name__ + ': ' + str(exc))
        raise
