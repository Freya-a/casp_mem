"""Recover a stalled official score without losing paused A-MEM state.

Uses the already-running, explicitly verified judge. Judgements are cached by
halumem_official_resumable. The old stalled scoring process remains untouched
until both replacement score files have been produced successfully.
"""
import argparse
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

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.halumem_probe_supervisor import PYTHON, atomic, command, free_gpu, launch, stop
from scripts.halumem_probe_interim import env_config, judge_env, make_preliminary, state_of, verify_pid


def verified_judge():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:8000/v1/models',timeout=3) as f: data=json.load(f)
    if not any(x.get('id')=='Qwen2.5-32B-Instruct-AWQ' for x in data.get('data', [])):
        raise RuntimeError('unexpected judge at port 8000')


def copy_score(root, recovery, method):
    source=recovery/method/'results/memzero-probe'
    dest=root/method/'official_scoring/results/memzero-probe'
    dest.mkdir(parents=True,exist_ok=True)
    for relative in ('memzero_eval_stat_result.json',):
        src=source/relative
        if not src.is_file():raise RuntimeError(f'missing score file: {src}')
        tmp=dest/(relative+'.recovery.tmp')
        shutil.copy2(src,tmp);os.replace(tmp,dest/relative)
    # The official cache includes the full per-user judgement records.
    (dest/'tmp2').mkdir(exist_ok=True)
    for src in (source/'tmp2').glob('*.json'):
        tmp=dest/'tmp2'/(src.name+'.recovery.tmp')
        shutil.copy2(src,tmp);os.replace(tmp,dest/'tmp2'/src.name)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--prior-controller',type=int,required=True)
    p.add_argument('--stalled-scorer',type=int,required=True)
    p.add_argument('--judge-server',type=int,required=True)
    p.add_argument('--supervisor',type=int,required=True)
    p.add_argument('--runner',type=int,required=True)
    p.add_argument('--worker',type=int,required=True)
    args=p.parse_args();root=args.root.resolve();recovery=root/'recovery_control';recovery.mkdir(exist_ok=False)
    old_unit='halumem-probe1-20261215-interim.service'; amem_unit='halumem-probe1-20261215-continue.service'
    for pid,marker in ((args.prior_controller,'halumem_probe_interim.py'),(args.stalled_scorer,'run_halumem_probe.py'),
                       (args.judge_server,'vllm.entrypoints.openai.api_server')):
        verify_pid(pid,marker,old_unit)
    for pid,marker in ((args.supervisor,'halumem_probe_supervisor.py'),(args.runner,'run_halumem_probe.py'),
                       (args.worker,'halumem_probe_worker.py')):
        verify_pid(pid,marker,amem_unit)
        if state_of(pid) not in ('T','t'):raise RuntimeError(f'paused process {pid} is not stopped')
    verified_judge()
    status={'stage':'recovery_scoring','method':'mem0','completed':['mem0','casp'],
            'scored':[],'paused_sessions':3,'paused_state':'live_processes','controller':'recovery_control'}
    def publish():
        atomic(recovery/'status.json',status)
        atomic(root/'status.json',{**status,'order':['mem0','casp','amem','lightmem','memorybank']})
    env=env_config();publish();replacement=None;judge=None
    try:
        for method in ('mem0','casp'):
            status.update(stage='recovery_scoring',method=method);publish()
            source=root/method/'memzero_eval_results.jsonl'
            command([str(PYTHON),'-u','scripts/halumem_official_resumable.py',
                     '--source',str(source),'--staging',str(recovery/method),
                     '--method',method,'--workers','6'],recovery/(method+'_scoring.log'),judge_env(env))
            status['scored'].append(method);publish()
        # Only now stop the stalled scorer and its controller, both belonging
        # to our previous unit. Their unpersisted results were already redone.
        os.kill(args.prior_controller,signal.SIGSTOP)
        os.kill(args.stalled_scorer,signal.SIGTERM)
        os.kill(args.prior_controller,signal.SIGCONT)
        for _ in range(120):
            if state_of(args.prior_controller) in (None,'Z'):break
            time.sleep(.5)
        else:raise RuntimeError('old scoring controller did not exit')
        # Wait for its own 32B server to release the device; never touch others.
        for _ in range(60):
            try: free_gpu();break
            except RuntimeError:time.sleep(1)
        else:raise RuntimeError('GPU is not free after old controller stopped')
        for method in ('mem0','casp'):copy_score(root,recovery,method)
        make_preliminary(root)
        status.update(stage='initial_scoring_completed',method=None,interim_comparison=str(root/'interim_comparison.json'));publish()
        replacement=launch('Qwen3-8B',18888,recovery/'vllm_8b_resumed.log',env)
        status.update(stage='inference',method='amem',resumed_epoch=time.time());publish()
        os.kill(args.worker,signal.SIGCONT);os.kill(args.runner,signal.SIGCONT)
        while True:
            if state_of(args.runner) in (None,'Z'):break
            if replacement.poll() is not None:raise RuntimeError('8B server exited while A-MEM was running')
            time.sleep(5)
        if not (root/'amem/memzero_eval_results.jsonl').exists():
            raise RuntimeError('A-MEM exited without completing; inspect amem_inference.log')
        prior_status=json.loads((root/'interim_control/status.json').read_text())
        times=json.loads((root/'inference_times.json').read_text())
        prior=max(0,prior_status['pause_epoch']-(root/'amem/run.json').stat().st_mtime)
        resumed=max(0,time.time()-status['resumed_epoch'])
        times['amem']={'seconds':prior+resumed,'prior_seconds_estimated':prior,'resumed_seconds':resumed}
        atomic(root/'inference_times.json',times)
        os.kill(args.supervisor,signal.SIGTERM);os.kill(args.supervisor,signal.SIGCONT)
        for _ in range(40):
            if state_of(args.supervisor) in (None,'Z'):break
            time.sleep(.5)
        else:raise RuntimeError('old inference supervisor did not exit')
        status['completed'].append('amem')
        for method in ('lightmem','memorybank'):
            status.update(stage='inference',method=method);publish()
            started=time.monotonic()
            command([str(PYTHON),'-u','scripts/run_halumem_probe.py','--mode','run','--method',method,
                     '--output-dir',str(root/method)],root/(method+'_inference.log'),env)
            times[method]={'seconds':time.monotonic()-started};atomic(root/'inference_times.json',times)
            status['completed'].append(method);publish()
        stop(replacement);replacement=None
        status.update(stage='starting_final_32b',method=None);publish()
        judge=launch('Qwen2.5-32B-Instruct-AWQ',8000,recovery/'vllm_32b_final.log',env,judge=True)
        for method in ('amem','lightmem','memorybank'):
            status.update(stage='final_scoring',method=method);publish()
            command([str(PYTHON),'-u','scripts/halumem_official_resumable.py',
                     '--source',str(root/method/'memzero_eval_results.jsonl'),
                     '--staging',str(recovery/method),'--method',method,'--workers','6'],
                    recovery/(method+'_scoring.log'),judge_env(env))
            copy_score(root,recovery,method);status['scored'].append(method);publish()
        stop(judge);judge=None
        from scripts.halumem_probe_summary import summarize
        summarize(root)
        status.update(stage='completed',method=None,comparison=str(root/'comparison.json'))
    except BaseException as exc:
        status.update(stage='failed',error=f'{type(exc).__name__}: {exc}',
                      amem_state={str(pid):state_of(pid) for pid in (args.supervisor,args.runner,args.worker)})
        raise
    finally:
        stop(judge);stop(replacement);publish()

if __name__=='__main__':main()
