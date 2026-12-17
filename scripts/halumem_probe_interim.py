"""Pause our in-memory A-MEM, score completed methods, then resume the run.

The stopped A-MEM process is the checkpoint: the machine must remain running.
Only the explicitly verified process groups from this run are signalled.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.halumem_probe_supervisor import PYTHON, atomic, command, free_gpu, launch, stop


def env_config():
    env = os.environ.copy()
    for key in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'OPENROUTER_API_KEY',
                'CASP_BEMULA_VLLM', 'CASP_BEMULA_JSON_RETRY'):
        env.pop(key, None)
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
               NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4', PYTHONUNBUFFERED='1')
    return env


def judge_env(env):
    out = env.copy()
    out.update(OPENAI_API_KEY='local-only', OPENAI_BASE_URL='http://127.0.0.1:8000/v1',
               OPENAI_MODEL='Qwen2.5-32B-Instruct-AWQ', OPENAI_TEMPERATURE='0.0',
               OPENAI_MAX_TOKENS='1024', OPENAI_TIMEOUT='600', RETRY_TIMES='3',
               WAIT_TIME_LOWER='1', WAIT_TIME_UPPER='5')
    return out


def verify_pid(pid, marker, cgroup):
    path = Path('/proc') / str(pid)
    if marker not in (path/'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace'):
        raise RuntimeError(f'PID {pid} is not the expected {marker}')
    if cgroup not in (path/'cgroup').read_text():
        raise RuntimeError(f'PID {pid} is outside this run\'s service')


def metrics_idle():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:18888/metrics', timeout=3) as f:
        data = f.read().decode()
    found = []
    for line in data.splitlines():
        if line.startswith(('vllm:num_requests_running{', 'vllm:num_requests_waiting{')):
            found.append(float(line.rsplit(' ', 1)[-1]))
    if len(found) < 2:
        raise RuntimeError('cannot verify model request queue')
    return all(x == 0 for x in found)


def wait_gpu_free(server_pgid):
    for _ in range(60):
        output = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True)
        ids = [int(x.strip()) for x in output.splitlines() if x.strip()]
        if not ids:
            return
        # Never signal any GPU process here; only wait for the owned group.
        for pid in ids:
            try: pgid = os.getpgid(pid)
            except ProcessLookupError: continue
            if pgid != server_pgid:
                raise RuntimeError(f'another GPU compute process appeared: {pid}; left untouched')
        time.sleep(1)
    raise TimeoutError('our 8B process did not release the GPU')


def make_preliminary(root):
    times = json.loads((root/'inference_times.json').read_text())
    comparisons = {}
    for method in ('mem0', 'casp'):
        path = root/method/'official_scoring/results/memzero-probe/memzero_eval_stat_result.json'
        data = json.loads(path.read_text())
        score = data['overall_score']
        comparisons[method] = {
            'extraction_recall':score['memory_integrity']['recall(all)'],
            'extraction_accuracy':score['memory_accuracy']['weighted_accuracy(all)'],
            'false_memory_resistance':score['memory_accuracy']['interference_accuracy(all)'],
            'update_correct':score['memory_update']['correct_update_memory_ratio(all)'],
            'update_hallucination':score['memory_update']['hallucination_update_memory_ratio(all)'],
            'update_omission':score['memory_update']['omission_update_memory_ratio(all)'],
            'qa_correct':score['question_answering']['correct_qa_ratio(all)'],
            'qa_hallucination':score['question_answering']['hallucination_qa_ratio(all)'],
            'qa_omission':score['question_answering']['omission_qa_ratio(all)'],
            'inference_seconds':times[method]['seconds'],
            'records': {key:len(data[key]) for key in ('memory_integrity_records','memory_accuracy_records',
                                                       'memory_update_records','question_answering_records')},
            'invalid_judgements': {key:sum(item.get(field) is None for item in data[key]) for key,field in (
                ('memory_integrity_records','memory_integrity_score'), ('memory_accuracy_records','memory_accuracy_score'),
                ('memory_update_records','memory_update_type'), ('question_answering_records','result_type'))}}
    user = json.loads(next((root/'casp/users').glob('*.json')).read_text())
    events = collections.Counter(); stages = collections.Counter(); statuses = collections.Counter()
    for s in user['sessions']:
        for entry in ((s.get('method_add_result') or {}).get('action_audit') or {}).get('actions', []):
            ev = (entry.get('action') or {}).get('event'); st = entry.get('status'); statuses[st] += 1
            if ev in ('ADD','UPDATE','DELETE'):
                events['proposed_'+ev] += 1
                if st == 'written': events['written_'+ev] += 1
            if st == 'noop_unchanged': events['noop_unchanged'] += 1
            if st == 'rejected': stages[entry.get('stage','unknown')] += 1
    reviews = []
    for p in (root/'casp/work').glob('*/scope_review.jsonl'):
        reviews += [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    thinking = sum(r.get('thinking') is True for r in reviews)
    audit = {'actions':dict(events), 'rejected_stages':dict(stages), 'action_statuses':dict(statuses),
             'scope_requests':len(reviews), 'thinking_requests':thinking,
             'thinking_request_ratio':thinking/len(reviews) if reviews else None,
             'failed_scope_requests':sum(r.get('status') == 'failed' for r in reviews),
             'skipped_sessions':sum(bool(s.get('skipped_inference_error')) for s in user['sessions'])}
    result = {'comparison':comparisons, 'casp_audit':audit,
              'note':'Official all denominators; FMR is interference_accuracy(all). Counts cover recorded action-audit entries.'}
    atomic(root/'interim_comparison.json', result)
    return result


def state_of(pid):
    p=Path('/proc')/str(pid)/'stat'
    if not p.exists(): return None
    return p.read_text().split(') ',1)[1].split()[0]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--supervisor', type=int, required=True)
    parser.add_argument('--runner', type=int, required=True)
    parser.add_argument('--worker', type=int, required=True)
    parser.add_argument('--server', type=int, required=True)
    args=parser.parse_args()
    root=args.root.resolve(); control=root/'interim_control'; control.mkdir(exist_ok=False)
    cgroup='halumem-probe1-20261215-continue.service'
    for pid, marker in ((args.supervisor,'halumem_probe_supervisor.py'), (args.runner,'run_halumem_probe.py'),
                        (args.worker,'halumem_probe_worker.py'), (args.server,'vllm.entrypoints.openai.api_server')):
        verify_pid(pid, marker, cgroup)
    if any(os.getpgid(pid) != args.supervisor for pid in (args.supervisor,args.runner,args.worker)):
        raise RuntimeError('probe processes are not in the expected dedicated process group')
    if os.getpgid(args.server) != args.server:
        raise RuntimeError('8B server does not own its process group')
    status={'stage':'pausing', 'supervisor':args.supervisor, 'runner':args.runner, 'worker':args.worker,
            'server':args.server, 'scored':[], 'completed':['mem0','casp'], 'paused_state':'live_processes'}
    def publish():
        atomic(control/'status.json', status)
        atomic(root/'status.json', {**status, 'controller':'interim_control', 'order':['mem0','casp','amem','lightmem','memorybank']})
    publish()
    paused=False; server=None; replacement=None
    env=env_config()
    try:
        for _ in range(20):
            os.killpg(args.supervisor, signal.SIGSTOP)
            paused=True
            if all(state_of(pid) in ('T','t') for pid in (args.supervisor,args.runner,args.worker)) and metrics_idle():
                break
            os.killpg(args.supervisor, signal.SIGCONT); paused=False
            time.sleep(2)
        else:
            raise RuntimeError('could not pause at an idle model request boundary')
        partial=next((root/'amem/work').glob('*/partial_result.json'))
        status.update(stage='stopping_8b', paused_sessions=len(json.loads(partial.read_text())['sessions']),
                      pause_epoch=time.time())
        publish()
        os.killpg(args.server, signal.SIGTERM)
        wait_gpu_free(args.server)
        status.update(stage='starting_32b', eight_b_stopped=True)
        publish()
        server=launch('Qwen2.5-32B-Instruct-AWQ',8000,control/'vllm_32b_initial.log',env,judge=True)
        for method in ('mem0','casp'):
            status.update(stage='initial_scoring', method=method)
            publish()
            command([str(PYTHON),'-u','scripts/run_halumem_probe.py','--mode','score','--method',method,
                     '--workers','6','--output-dir',str(root/method)],control/(method+'_scoring.log'),judge_env(env))
            status['scored'].append(method)
            publish()
        make_preliminary(root)
        status.update(stage='initial_scoring_completed', interim_comparison=str(root/'interim_comparison.json'))
        publish()
        stop(server); server=None
        status['stage']='restarting_8b'
        publish()
        replacement=launch('Qwen3-8B',18888,control/'vllm_8b_resumed.log',env)
        status.update(stage='inference', method='amem', resumed_epoch=time.time())
        publish()
        # Leave the old supervisor stopped; resume only the exact A-MEM processes.
        os.kill(args.worker, signal.SIGCONT)
        os.kill(args.runner, signal.SIGCONT)
        while True:
            state=state_of(args.runner)
            if state is None or state == 'Z': break
            if replacement.poll() is not None:
                raise RuntimeError('replacement 8B server exited during A-MEM')
            time.sleep(5)
        amem_output=root/'amem/memzero_eval_results.jsonl'
        if not amem_output.exists():
            raise RuntimeError('resumed A-MEM ended without a complete result; inspect amem_inference.log')
        times=json.loads((root/'inference_times.json').read_text())
        prior=max(0,status['pause_epoch']-(root/'amem/run.json').stat().st_mtime)
        resumed=max(0,time.time()-status['resumed_epoch'])
        times['amem']={'seconds':prior+resumed, 'prior_seconds_estimated':prior, 'resumed_seconds':resumed}
        atomic(root/'inference_times.json',times)
        # End the old, still stopped supervisor after its A-MEM child has exited.
        os.kill(args.supervisor,signal.SIGTERM)
        os.kill(args.supervisor,signal.SIGCONT)
        paused=False
        for _ in range(40):
            if state_of(args.supervisor) in (None,'Z'): break
            time.sleep(.5)
        else: raise RuntimeError('old supervisor did not exit')
        status['completed']=['mem0','casp','amem']
        for method in ('lightmem','memorybank'):
            status.update(stage='inference',method=method)
            publish()
            started=time.monotonic()
            command([str(PYTHON),'-u','scripts/run_halumem_probe.py','--mode','run','--method',method,
                     '--output-dir',str(root/method)],root/(method+'_inference.log'),env)
            times[method]={'seconds':time.monotonic()-started}
            atomic(root/'inference_times.json',times)
            status['completed'].append(method)
        stop(replacement); replacement=None
        status['stage']='starting_final_32b'; publish()
        server=launch('Qwen2.5-32B-Instruct-AWQ',8000,control/'vllm_32b_final.log',env,judge=True)
        for method in ('amem','lightmem','memorybank'):
            status.update(stage='final_scoring',method=method); publish()
            command([str(PYTHON),'-u','scripts/run_halumem_probe.py','--mode','score','--method',method,
                     '--workers','6','--output-dir',str(root/method)],control/(method+'_scoring.log'),judge_env(env))
            status['scored'].append(method)
        stop(server); server=None
        from scripts.halumem_probe_summary import summarize
        summarize(root)
        status.update(stage='completed',method=None,comparison=str(root/'comparison.json'))
    except BaseException as exc:
        status.update(stage='failed', error=f'{type(exc).__name__}: {exc}',
                      amem_processes_paused=paused)
        raise
    finally:
        stop(server)
        stop(replacement)
        publish()


if __name__=='__main__': main()
