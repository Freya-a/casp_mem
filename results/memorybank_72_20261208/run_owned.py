#!/usr/bin/env python3
"""Run the authorized MemoryBank experiment only while GPU 0 is unoccupied."""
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
OUT = ROOT / 'results/memorybank_72_20261208'
DATA = ROOT / 'dataset/memory_update_72/benchmark.jsonl'
PYTHON = ROOT / '.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
BASE = ROOT / 'results/memory_update_72_final_20261207'
AMEM = ROOT / 'results/amem_72_20261208'
DATA_SHA = 'f56ff09eabbfcd2fcb4541ee7593b1c3c07c76cfec242e18ef3d57ca066055bf'
SMOKE_IDS = {'lme-01493427', 'halu-14-005-000'}
owned_server = None
owned_job = None


def atomic_json(path, value):
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    os.replace(tmp, path)


def status(stage, **extra):
    path = OUT / 'full/predictions.jsonl'
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    counts = collections.Counter(x.get('status') for x in rows)
    value = {'stage': stage, 'updated_at': time.strftime('%Y-%m-%d %H:%M:%S %z'),
             'completed': counts.get('success', 0), 'failed': counts.get('failed', 0),
             'total': 72, **extra}
    atomic_json(OUT / 'status.json', value)
    print(json.dumps(value, ensure_ascii=False), flush=True)


def owned_stop(proc):
    if proc is None or proc.poll() is not None:
        return
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=40)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=15)


def gpu_available():
    apps = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,process_name,used_memory',
                           '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True).stdout.strip()
    info = subprocess.run(['nvidia-smi', '-i', '0', '--query-gpu=memory.free,utilization.gpu',
                           '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True).stdout.strip()
    free, util = [int(x.strip()) for x in info.split(',')]
    return not apps and free >= 22000 and util <= 5, apps, free, util


def wait_gpu(stage):
    stable = 0
    while stable < 2:
        available, apps, free, util = gpu_available()
        stable = stable + 1 if available else 0
        status(stage, gpu_free_mib=free, gpu_util_percent=util,
               compute_processes=apps.splitlines() if apps else [], consecutive_idle_checks=stable)
        if stable < 2:
            time.sleep(30)


def port_free(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', port))


def start(args, logfile, extra_env=None):
    env = os.environ.copy()
    env.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false',
               OMP_NUM_THREADS='4')
    if extra_env:
        env.update(extra_env)
    with (OUT / logfile).open('a', encoding='utf8', buffering=1) as log:
        return subprocess.Popen([str(x) for x in args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def wait_ready(proc, port, model):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'owned server exited during startup: {proc.returncode}')
        listeners = subprocess.run(['ss', '-H', '-ltnp', f'sport = :{port}'], capture_output=True,
                                   text=True, check=True).stdout
        pids = [int(v) for v in re.findall(r'pid=(\d+)', listeners)]
        if listeners:
            if not pids or any(os.getpgid(pid) != proc.pid for pid in pids):
                raise RuntimeError(f'port {port} belongs to another process')
            try:
                with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=3) as response:
                    if model in [x.get('id') for x in json.load(response).get('data', [])]:
                        return
            except (OSError, ValueError):
                pass
        time.sleep(3)
    raise RuntimeError(f'owned server did not become ready on port {port}')


def run_job(args, logfile, stage):
    global owned_job
    owned_job = start(args, logfile)
    try:
        while True:
            try:
                return owned_job.wait(timeout=30)
            except subprocess.TimeoutExpired:
                status(stage, server_pid=owned_server.pid, job_pid=owned_job.pid)
                if owned_server.poll() is not None:
                    raise RuntimeError('owned model server exited during job')
    finally:
        owned_stop(owned_job)
        owned_job = None


def validate(path, samples):
    rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines() if line.strip()]
    wanted = {s['id']: s for s in samples}
    if len(rows) != len(wanted) or {r.get('sample_id') for r in rows} != set(wanted):
        raise ValueError('missing, duplicate or unexpected prediction IDs')
    for r in rows:
        s = wanted[r['sample_id']]
        if r.get('status') != 'success':
            raise ValueError(f"{s['id']} failed in {r.get('failed_phase')}: {r.get('error')}")
        if any(not isinstance(r.get(k), str) or not r[k].strip() for k in
               ('qa_invariant_before_pred', 'qa_updated_pred', 'qa_invariant_after_pred', 'official_qa_pred')):
            raise ValueError(f"{s['id']} has missing QA fields")
        init, db = r.get('initial_database_readback'), r.get('database_readback')
        if not isinstance(init, list) or len(init) != 1 or init[0].get('memory') != s['old_memory']:
            raise ValueError(f"{s['id']} has invalid initial readback")
        if not isinstance(db, list) or len(db) != 6 or any(not isinstance(x.get('memory'), str) or not x['memory'].strip() for x in db):
            raise ValueError(f"{s['id']} has invalid full readback")
        if {x.get('kind') for x in db} != {'history', 'summary', 'personality', 'overall_history', 'overall_personality'}:
            raise ValueError(f"{s['id']} has incomplete memory kinds")
        if [x['memory'] for x in db if x['kind'] == 'history'] != [s['old_memory'], s['new_evidence']]:
            raise ValueError(f"{s['id']} is missing stored raw text")
        state = path.parent / 'memorybank_attempts' / r['user_id'] / 'memory.json'
        saved = json.loads(state.read_text(encoding='utf8'))
        # Search can subsequently reinforce history; compare content and identity, not strength.
        if [(x['id'], x['memory'], x['kind']) for x in saved['records']] != [(x['id'], x['memory'], x['kind']) for x in db]:
            raise ValueError(f"{s['id']} readback disagrees with persisted records")
        if r.get('updated_memory') != '\n'.join(x['memory'] for x in db):
            raise ValueError(f"{s['id']} has inconsistent updated_memory")
        calls = r.get('model_calls')
        if not isinstance(calls, list) or len(calls) != 4 or any(type(c.get('output_tokens')) is not int or c['output_tokens'] < 0 for c in calls):
            raise ValueError(f"{s['id']} has incomplete update-call usage")
        if r.get('total_output_tokens') != sum(c['output_tokens'] for c in calls):
            raise ValueError(f"{s['id']} has incorrect token total")
        point = s.get('source', {}).get('original_memory_point', {})
        if s.get('source', {}).get('dataset') == 'HaluMem-Medium' and point.get('memory_content'):
            retrieval = r.get('halumem_update_retrieval') or {}
            if retrieval.get('query') != point['memory_content'] or not isinstance(retrieval.get('hits'), list):
                raise ValueError(f"{s['id']} has invalid HaluMem retrieval")
            if any(not x.get('memory') or not x.get('timestamp') for x in retrieval['hits']):
                raise ValueError(f"{s['id']} has invalid HaluMem hits")
    return rows


def comparison():
    paths = [OUT/'eval/metrics.json', AMEM/'eval/metrics.json', BASE/'mem0_eval/metrics.json', BASE/'casp_eval/metrics.json']
    datasets = [json.loads(p.read_text(encoding='utf8')) for p in paths]
    for d in datasets:
        inp = d['inputs']
        if inp.get('dataset_sha256') != DATA_SHA or inp.get('judge_resolved_model') != 'Qwen2.5-32B-Instruct-AWQ' or inp.get('judge_config', {}).get('temperature') != 0.0:
            raise ValueError('incompatible evaluation inputs')
        if d['groups']['Overall']['sample_count'] != 72 or any(d['diagnostics'].values()):
            raise ValueError('evaluation diagnostics or sample count invalid')
    for key in ('judge_prompt_sha256', 'audit_prompt_version', 'halumem_update_prompt_sha256'):
        if len({d['inputs'].get(key) for d in datasets}) != 1:
            raise ValueError('evaluation versions differ: ' + key)
    metrics = [d['groups']['Overall']['metrics'] for d in datasets]
    keys = list(metrics[0])
    lines = ['# 72 条记忆更新四方对比', '', '| 指标 | MemoryBank（适配版） | A-MEM | 原生 Mem0 | 新版 CASP-Mem |', '| --- | ---: | ---: | ---: | ---: |']
    counts = {'output_tokens', 'elapsed_seconds', 'token_f1'}
    for key in keys:
        values = []
        for group in metrics:
            item = group.get(key, {})
            value = item.get('value')
            formatted = 'N/A' if value is None else (f'{value:.4f}' if key in counts else f'{value * 100:.2f}%')
            values.append(f"{formatted} (n={item.get('n', 0)})")
        lines.append('| ' + ' | '.join([key] + values) + ' |')
    lines += ['', '每格 n 为有效分母；不适用或不可用指标为 N/A。HaluMem Updating 还包含 Other 类别。',
              'CFR 为更新前回答正确的保留问题在更新后出错的比例；联合更新成功要求新事实采纳、旧事实清除和共存事实保留三项均通过。',
              '耗时和输出 token 只统计更新阶段；原生 Mem0 是本地 Qwen 适配版，MemoryBank 是轻量适配版。原题指标来自改编子集，不是官方全量基准。', '']
    (OUT/'comparison.md').write_text('\n'.join(lines), encoding='utf8')


def interrupted(signum, frame):
    raise KeyboardInterrupt('received signal ' + str(signum))


def main():
    global owned_server
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupted)
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != DATA_SHA:
        raise ValueError('dataset hash changed')
    samples = [json.loads(x) for x in DATA.read_text(encoding='utf8').splitlines() if x.strip()]
    smoke = [s for s in samples if s['id'] in SMOKE_IDS]
    if len(samples) != 72 or len(smoke) != 2:
        raise ValueError('invalid dataset or smoke IDs')
    (OUT/'smoke_dataset.jsonl').write_text(''.join(json.dumps(s, ensure_ascii=False)+'\n' for s in smoke), encoding='utf8')
    wait_gpu('waiting_for_gpu_8b')
    port_free(18888)
    if not gpu_available()[0]:
        raise RuntimeError('GPU became occupied before 8B startup')
    status('starting_8b')
    owned_server = start([PYTHON, '-u', ROOT/'scripts/casp_qwen3_server.py'], 'server_8b.log',
                         {'CASP_SERVER_LOG': str(OUT/'server_8b_requests.jsonl')})
    try:
        wait_ready(owned_server, 18888, 'Qwen3-8B-local')
        def benchmark(dataset, output, logfile, stage):
            status(stage, server_pid=owned_server.pid)
            return run_job([PYTHON, '-u', ROOT/'scripts/run_benchmark.py', '--method', 'memorybank',
                            '--dataset', dataset, '--config', ROOT/'config/casp_mem.yaml', '--output-dir', output], logfile, stage)
        if benchmark(OUT/'smoke_dataset.jsonl', OUT/'smoke', 'smoke.log', 'smoke') != 0:
            raise RuntimeError('two-sample smoke failed; full run was not started')
        validate(OUT/'smoke/predictions.jsonl', smoke)
        status('smoke_passed', server_pid=owned_server.pid)
        for attempt in range(1, 4):
            status('predicting', attempt=attempt, server_pid=owned_server.pid)
            if benchmark(DATA, OUT/'full', 'benchmark.log', 'predicting') == 0:
                break
            if attempt == 3:
                raise RuntimeError('full benchmark failed after three attempts')
        validate(OUT/'full/predictions.jsonl', samples)
    finally:
        owned_stop(owned_server)
        owned_server = None
    wait_gpu('waiting_for_gpu_32b')
    port_free(18001)
    if not gpu_available()[0]:
        raise RuntimeError('GPU became occupied before 32B startup')
    status('starting_32b')
    owned_server = start([VLLM, 'serve', ROOT/'model/Qwen2.5-32B-Instruct-AWQ', '--host', '127.0.0.1', '--port', '18001',
                          '--served-model-name', 'Qwen2.5-32B-Instruct-AWQ', '--quantization', 'awq',
                          '--gpu-memory-utilization', '0.92', '--max-model-len', '8192', '--enforce-eager'], 'server_32b.log')
    try:
        wait_ready(owned_server, 18001, 'Qwen2.5-32B-Instruct-AWQ')
        status('evaluating', server_pid=owned_server.pid)
        args = [PYTHON, '-u', ROOT/'eval/evaluate.py', '--run-id', 'memorybank_72_20261208', '--dataset', DATA,
                '--predictions', OUT/'full/predictions.jsonl', '--output-dir', OUT/'eval', '--judge-mode', 'local',
                '--judge-base-url', 'http://127.0.0.1:18001/v1', '--judge-model', 'Qwen2.5-32B-Instruct-AWQ']
        if run_job(args, 'eval.log', 'evaluating') != 0:
            raise RuntimeError('32B evaluation failed')
    finally:
        owned_stop(owned_server)
        owned_server = None
    comparison()
    status('complete', comparison=str(OUT/'comparison.md'))


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        owned_stop(owned_job)
        owned_stop(owned_server)
        status('failed', error=type(exc).__name__ + ': ' + str(exc))
        raise
