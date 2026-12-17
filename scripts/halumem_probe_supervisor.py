"""Sequential isolated HaluMem probe with owned vLLM service lifetimes."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT/'.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/python')
METHODS = ('mem0', 'casp', 'amem', 'lightmem', 'memorybank')


def atomic(path, data):
    path = Path(path)
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def free_gpu():
    output = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True)
    if output.strip():
        raise RuntimeError('GPU has an existing compute process; refusing to start a model service: ' + output.strip())


def stop(proc):
    if proc is None or proc.poll() is not None: return
    try: os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError: return
    try: proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError: pass
        proc.wait(timeout=20)


def launch(model, port, log_path, env, *, judge=False):
    free_gpu()
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', port)) == 0:
            raise RuntimeError(f'port {port} already in use')
    model_path = ROOT/'model'/model
    cmd = [str(VLLM), '-m', 'vllm.entrypoints.openai.api_server', '--model', str(model_path),
           '--served-model-name', model if judge else 'Qwen3-8B-local', '--host', '127.0.0.1',
           '--port', str(port), '--enable-prefix-caching', '--max-model-len', '8192' if judge else '24576',
           '--gpu-memory-utilization', '0.92' if judge else '0.80', '--enforce-eager']
    if not judge:
        cmd += ['--max-num-seqs', '2', '--reasoning-parser', 'qwen3',
                '--default-chat-template-kwargs', '{"enable_thinking":false}']
    with log_path.open('a') as log:
        process = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        deadline = time.monotonic()+600
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f'model server exited: {process.returncode}; see {log_path}')
            try:
                with opener.open(f'http://127.0.0.1:{port}/v1/models', timeout=2) as response:
                    data = json.load(response)
                expected = model if judge else 'Qwen3-8B-local'
                if any(x.get('id') == expected for x in data.get('data', [])): return process
            except (urllib.error.URLError, TimeoutError): pass
            time.sleep(1)
        raise TimeoutError(f'model server {model} failed readiness')
    except BaseException:
        stop(process)
        raise


def command(cmd, log_path, env):
    with log_path.open('a') as log:
        return subprocess.run(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--resume-mem0-from', type=Path)
    parser.add_argument('--resume-completed-from', type=Path)
    parser.add_argument('--resume-amem-checkpoint', type=Path)
    args = parser.parse_args()
    root = args.output_dir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    for key in ('http_proxy','https_proxy','HTTP_PROXY','HTTPS_PROXY','OPENROUTER_API_KEY',
                'CASP_BEMULA_VLLM','CASP_BEMULA_JSON_RETRY'):
        env.pop(key, None)
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
               NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4', PYTHONUNBUFFERED='1')
    status = {'stage':'starting_8b', 'order': list(METHODS), 'completed': [], 'pid':os.getpid(),
              '8b_max_model_len': 24576}
    times = {}
    if args.resume_completed_from:
        previous = args.resume_completed_from.resolve()
        prior_status = json.loads((previous/'status.json').read_text())
        if prior_status.get('completed') != ['mem0', 'casp']:
            raise ValueError('source does not contain exactly the first two completed methods')
        prior_times = json.loads((previous/'inference_times.json').read_text())
        for method in ('mem0', 'casp'):
            src = previous/method
            rows = [json.loads(line) for line in (src/'memzero_eval_results.jsonl').read_text().splitlines() if line.strip()]
            if len(rows) != 1 or len(rows[0].get('sessions', [])) != 65:
                raise ValueError(f'invalid completed output for {method}')
            shutil.copytree(src, root/method)
            times[method] = prior_times[method]
            status['completed'].append(method)
        status['resumed_completed_from'] = str(previous)
        status['previous_8b_max_model_len'] = 8192
        atomic(root/'inference_times.json', times)
        if (previous/'interim_comparison.json').is_file():
            shutil.copy2(previous/'interim_comparison.json', root/'interim_comparison.json')

    service = None
    def interrupted(signum, frame):
        raise KeyboardInterrupt(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    atomic(root/'status.json', status)
    try:
        service = launch('Qwen3-8B', 18888, root/'vllm_8b.log', env)
        for method in METHODS:
            if method in status['completed']:
                continue
            status.update(stage='inference', method=method)
            atomic(root/'status.json', status)
            started = time.monotonic()
            cmd = [str(PYTHON), '-u', 'scripts/run_halumem_probe.py', '--mode', 'run', '--method', method,
                   '--output-dir', str(root/method)]
            if method == 'mem0' and args.resume_mem0_from:
                cmd += ['--resume-from-partial', str(args.resume_mem0_from.resolve())]
            if method == 'amem' and args.resume_amem_checkpoint:
                cmd += ['--resume-amem-checkpoint', str(args.resume_amem_checkpoint.resolve())]
            command(cmd, root/(method+'_inference.log'), env)
            continuation_seconds = time.monotonic()-started
            previous_seconds = 0
            if method == 'mem0' and args.resume_mem0_from:
                previous_seconds = max(0, (args.resume_mem0_from/'mem0_inference.log').stat().st_mtime -
                                       (args.resume_mem0_from/'mem0/run.json').stat().st_mtime)
            times[method] = {'seconds': continuation_seconds + previous_seconds,
                             'continuation_seconds': continuation_seconds,
                             'checkpoint_prior_estimated_seconds': previous_seconds,
                             'partial_checkpoint': str(args.resume_mem0_from.resolve()) if method == 'mem0' and args.resume_mem0_from else None}
            atomic(root/'inference_times.json', times)
            status['completed'].append(method)
            atomic(root/'status.json', status)
        status.update(stage='stopping_8b', method=None)
        atomic(root/'status.json', status)
        stop(service); service = None
        status['stage'] = 'starting_32b'
        atomic(root/'status.json', status)
        # A different process may have started using the GPU meanwhile; never stop it.
        service = launch('Qwen2.5-32B-Instruct-AWQ', 8000, root/'vllm_32b.log', env, judge=True)
        env.update(OPENAI_API_KEY='local-only', OPENAI_BASE_URL='http://127.0.0.1:8000/v1',
                   OPENAI_MODEL='Qwen2.5-32B-Instruct-AWQ', OPENAI_TEMPERATURE='0.0',
                   OPENAI_MAX_TOKENS='1024', OPENAI_TIMEOUT='600', RETRY_TIMES='3',
                   WAIT_TIME_LOWER='1', WAIT_TIME_UPPER='5')
        status['scored'] = []
        for method in METHODS:
            result = root/method/'official_scoring/results/memzero-probe/memzero_eval_stat_result.json'
            if result.is_file():
                status['scored'].append(method)
                continue
            status.update(stage='scoring', method=method)
            atomic(root/'status.json', status)
            staging = root/'resumable_scoring'/method
            command([str(PYTHON), '-u', 'scripts/halumem_official_resumable.py',
                     '--source', str(root/method/'memzero_eval_results.jsonl'), '--staging', str(staging),
                     '--method', method, '--workers', '6'], root/(method+'_scoring.log'), env)
            result.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging/'results/memzero-probe/memzero_eval_stat_result.json', result)
            status['scored'].append(method)
            atomic(root/'status.json', status)
        stop(service); service = None
        from scripts.halumem_probe_summary import summarize
        summarize(root)
        status.update(stage='completed', method=None, comparison=str(root/'comparison.json'))
    except BaseException as exc:
        status.update(stage='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        stop(service)
        atomic(root/'status.json', status)


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
