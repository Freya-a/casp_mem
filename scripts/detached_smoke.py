#!/usr/bin/env python3
"""Run and resume an isolated real-model smoke benchmark under a user service."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TRANSIENT_ERRORS = ('apiconnectionerror', 'connection error', 'connection refused',
                    'connection reset', 'timed out', 'timeout', 'service unavailable')


def read_jsonl(path):
    if not path.exists():
        return []
    result = []
    for line in path.read_text(encoding='utf8', errors='replace').splitlines():
        try:
            result.append(json.loads(line))
        except json.JSONDecodeError:
            # A process may have been interrupted halfway through its last line.
            continue
    return result


def collect_completed(folders, expected):
    expected = set(expected)
    result = {}
    for folder in map(Path, folders):
        for row in read_jsonl(folder / 'predictions.jsonl'):
            if not isinstance(row, dict) or row.get('sample_id') not in expected:
                continue
            if row.get('status') not in {'success', 'failed'} or not isinstance(row.get('database_readback'), list):
                continue
            if any(error in str(row.get('error', '')).lower() for error in TRANSIENT_ERRORS):
                continue
            result[row['sample_id']] = (row, folder)
    return result


def next_batch(expected, completed, priority):
    pending = [sample_id for sample_id in expected if sample_id not in completed]
    preferred = [sample_id for sample_id in pending if sample_id in set(priority)]
    return preferred or pending


def write_combined(dest, expected, completed):
    missing = [sample_id for sample_id in expected if sample_id not in completed]
    if missing:
        raise ValueError('missing samples: ' + ', '.join(missing))
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    predictions = ''.join(json.dumps(completed[i][0], ensure_ascii=False) + '\n' for i in expected)
    events = []
    for sample_id in expected:
        source = completed[sample_id][1]
        for event in read_jsonl(source / 'trace.jsonl'):
            if isinstance(event, dict) and event.get('sample_id') == sample_id:
                events.append({**event, 'run_source': str(source)})
    for name, content in [('predictions.jsonl', predictions),
                          ('trace.jsonl', ''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in events))]:
        temporary = dest / (name + '.tmp')
        temporary.write_text(content, encoding='utf8')
        temporary.replace(dest / name)
    return dest


def write_status(folder, **values):
    temporary = folder / 'status.json.tmp'
    temporary.write_text(json.dumps({'updated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **values},
                                    ensure_ascii=False, indent=2), encoding='utf8')
    temporary.replace(folder / 'status.json')


def verify_sources(folder):
    subprocess.run(['sha256sum', '-c', str(folder / 'input_hashes.sha256')], cwd=ROOT, check=True)
    diff = subprocess.run(['git', 'diff', '--binary', '--', 'casp_mem', 'tests', 'README.md'], cwd=ROOT,
                          check=True, stdout=subprocess.PIPE).stdout
    expected = (folder / 'worktree_diff.sha256').read_text().split()[0]
    if hashlib.sha256(diff).hexdigest() != expected:
        raise RuntimeError('tracked source diff changed since the seed run')


def wait_for_server(process, timeout=180, port=18888):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'model server exited during startup: {process.returncode}')
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            connection.request('GET', '/v1/models')
            if connection.getresponse().status == 200:
                return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(2)
    raise RuntimeError('model server did not become ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True)
    parser.add_argument('--seed-run', required=True)
    parser.add_argument('--server-script', required=True)
    parser.add_argument('--provenance-dir', required=True)
    parser.add_argument('--priority', nargs='*', default=[])
    args = parser.parse_args()
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    seed = Path(args.seed_run).resolve()
    provenance = Path(args.provenance_dir).resolve()
    env = dict(os.environ, NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
               TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4')
    expected = [row['id'] for row in read_jsonl(ROOT / 'dataset/memory_update_pilot/smoke.jsonl')]
    if len(expected) != 11 or len(set(expected)) != 11:
        raise RuntimeError('expected exactly 11 distinct smoke samples')
    if not set(args.priority) <= set(expected):
        raise ValueError('priority contains unknown sample IDs')
    write_status(output, state='preflight', completed=0, total=len(expected))
    try:
        verify_sources(provenance)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        write_status(output, state='blocked', reason=f'source verification failed: {exc}', completed=0, total=len(expected))
        return 0
    with (output / 'regression.log').open('w', encoding='utf8') as log:
        check = subprocess.run([sys.executable, '-m', 'pytest', 'tests', '-q'], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    if check.returncode:
        write_status(output, state='blocked', reason='regression tests failed; see regression.log', completed=0, total=len(expected))
        return 0
    folders = lambda: [seed, *sorted(output.glob('end-to-end-*'))]
    completed = collect_completed(folders(), expected)
    if len(completed) == len(expected):
        combined = write_combined(output / 'combined', expected, completed)
        subprocess.run([sys.executable, str(ROOT / 'results/e2e_repair_20261202/compare.py'), str(combined)], cwd=ROOT, check=True)
        write_status(output, state='complete', completed=len(completed), total=len(expected), combined=str(combined))
        return 0
    write_status(output, state='starting_model', completed=len(completed), total=len(expected), remaining=[i for i in expected if i not in completed])
    with (output / 'server.log').open('a', encoding='utf8') as server_log:
        server = subprocess.Popen([sys.executable, '-u', str(Path(args.server_script).resolve())], cwd=ROOT, env=env,
                                  stdout=server_log, stderr=subprocess.STDOUT)
        try:
            wait_for_server(server)
            attempts = 0
            while True:
                verify_sources(provenance)
                completed = collect_completed(folders(), expected)
                remaining = [i for i in expected if i not in completed]
                if not remaining:
                    break
                batch = next_batch(expected, completed, args.priority)
                attempts += 1
                if attempts > 3:
                    write_status(output, state='blocked', reason='three attempts did not produce all readbacks',
                                 completed=len(completed), total=len(expected), remaining=remaining)
                    return 0
                with (output / f'runner-attempt-{attempts}.log').open('a', encoding='utf8') as log:
                    runner = subprocess.Popen([sys.executable, '-u', str(ROOT / 'scripts/run_smoke.py'), '--mode', 'end-to-end',
                                               '--ids', *batch, '--output-dir', str(output)], cwd=ROOT, env=env,
                                              stdout=log, stderr=subprocess.STDOUT)
                    while runner.poll() is None:
                        completed = collect_completed(folders(), expected)
                        write_status(output, state='running', completed=len(completed), total=len(expected),
                                     remaining=[i for i in expected if i not in completed], attempt=attempts,
                                     runner_pid=runner.pid, server_pid=server.pid)
                        if server.poll() is not None:
                            runner.terminate()
                            runner.wait(timeout=30)
                            raise RuntimeError('model server exited while running')
                        time.sleep(5)
                    if runner.returncode:
                        raise RuntimeError(f'smoke runner exited with {runner.returncode}')
            combined = write_combined(output / 'combined', expected, completed)
            subprocess.run([sys.executable, str(ROOT / 'results/e2e_repair_20261202/compare.py'), str(combined)], cwd=ROOT, check=True)
            write_status(output, state='complete', completed=len(completed), total=len(expected), combined=str(combined),
                         report=str(ROOT / 'results/e2e_repair_20261202/comparison.md'),
                         readback=str(ROOT / 'results/e2e_repair_20261202/database_readback.md'))
            return 0
        finally:
            server.terminate()
            try:
                server.wait(timeout=30)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    sys.exit(main())
