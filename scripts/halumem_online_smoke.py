"""Start only our vLLM process, run a bounded one-minute probe smoke, then stop it."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / '.venv-py310/bin/python'
VLLM = Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/python')
METHODS = ('mem0', 'amem', 'lightmem', 'memorybank', 'casp')


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--jobs', nargs='+', choices=(*METHODS, 'schema', 'run_smoke'), default=[*METHODS, 'schema', 'run_smoke'])
    args = parser.parse_args()
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2',
               NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               TOKENIZERS_PARALLELISM='false')
    cmd = [str(VLLM), '-m', 'vllm.entrypoints.openai.api_server', '--model', str(ROOT/'model/Qwen3-8B'),
           '--served-model-name', 'Qwen3-8B-local', '--host', '127.0.0.1', '--port', '18888',
           '--enable-prefix-caching', '--reasoning-parser', 'qwen3',
           '--default-chat-template-kwargs', '{"enable_thinking":false}', '--max-model-len', '8192',
           '--max-num-seqs', '8', '--gpu-memory-utilization', '0.80', '--enforce-eager']
    server = None
    jobs = {}
    files = []
    report = {'service': 'starting', 'jobs': {}}
    try:
        with socket.create_connection(('127.0.0.1', 18888), timeout=1):
            raise RuntimeError('port 18888 is occupied; refusing to start or stop it')
    except (ConnectionRefusedError, TimeoutError):
        pass
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        log = (out/'vllm.log').open('w'); files.append(log)
        server = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic()+180
        while True:
            if server.poll() is not None:
                raise RuntimeError(f'vLLM exited with {server.returncode}; see vllm.log')
            try:
                with opener.open('http://127.0.0.1:18888/v1/models', timeout=1) as response:
                    models = json.load(response)
                if any(row.get('id') == 'Qwen3-8B-local' for row in models.get('data', [])):
                    break
            except (urllib.error.URLError, TimeoutError):
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError('vLLM failed to start within 180 seconds')
            time.sleep(1)
        report['service'] = 'ready'
        print('vLLM ready; starting 60-second online window', flush=True)
        commands = {method: [str(PYTHON), '-u', 'scripts/run_halumem_probe.py', '--mode', 'smoke',
                            '--method', method, '--output-dir', str(out/method)] for method in METHODS}
        commands['schema'] = [str(PYTHON), '-u', 'scripts/halumem_schema_smoke.py']
        commands['run_smoke'] = [str(PYTHON), '-u', 'scripts/run_smoke.py', '--mode', 'local',
                                 '--old', 'Likes tea.', '--evidence', 'Likes coffee.', '--output-dir', str(out/'run_smoke')]
        commands = {name: commands[name] for name in args.jobs}
        for name, command in commands.items():
            log = (out/(name+'.log')).open('w'); files.append(log)
            jobs[name] = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                          start_new_session=True)
        deadline = time.monotonic()+60
        while time.monotonic() < deadline and any(proc.poll() is None for proc in jobs.values()):
            time.sleep(0.5)
        for name, proc in jobs.items():
            if proc.poll() is None:
                report['jobs'][name] = {'status':'timeout'}
                stop(proc)
            else:
                report['jobs'][name] = {'status':'success' if proc.returncode == 0 else 'failed', 'exit_code':proc.returncode}
        # run_smoke reports case failures inside its prediction file, with exit status 0.
        predictions = list((out/'run_smoke').glob('*/predictions.jsonl'))
        if report['jobs'].get('run_smoke', {}).get('status') == 'success':
            if len(predictions) != 1 or any(json.loads(line).get('status') != 'success' for line in predictions[0].read_text().splitlines() if line.strip()):
                report['jobs']['run_smoke']['status'] = 'failed_case'
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        print(report['error'], flush=True)
    finally:
        for proc in jobs.values(): stop(proc)
        stop(server)
        for file in files: file.close()
        report['service_stopped'] = server is None or server.poll() is not None
        (out/'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n')
        print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if report.get('service') == 'ready' and all(x['status']=='success' for x in report['jobs'].values()) and len(report['jobs'])==len(args.jobs) else 1


if __name__ == '__main__':
    raise SystemExit(main())
