#!/usr/bin/env python3
"""Run the new CASP experiment and judge it against stored Mem0 predictions."""
import collections, hashlib, json, os, re, signal, socket, subprocess, time, urllib.request
from pathlib import Path

ROOT=Path('/home/shu1004/ld/system/casp_mem_project')
OUT=ROOT/'results/memory_update_72_final_20261207'
DATA=ROOT/'dataset/memory_update_72/benchmark.jsonl'
PYTHON=ROOT/'.venv-py310/bin/python'
VLLM=Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
UNIT='casp-memory-final-72-20261207.service'
server=None

def status(stage,**extra):
    obj={'stage':stage,'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),**extra}
    dest=OUT/'status.json';tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,dest)
    print(json.dumps(obj,ensure_ascii=False),flush=True)

def assert_idle():
    proc=subprocess.run(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True,capture_output=True,check=True)
    if proc.stdout.strip():raise RuntimeError('GPU has existing compute process; model service not started: '+proc.stdout.strip())

def assert_port_free(port):
    with socket.socket() as sock:sock.bind(('127.0.0.1',port))

def start(args,log,env=None):
    global server
    with (OUT/log).open('a',buffering=1) as stream:
        server=subprocess.Popen([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
    return server

def stop_server():
    global server
    p=server
    if p is None:return
    if p.poll() is None:
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(timeout=40)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL);p.wait()
    server=None

def wait_ready(p,port,expected,seconds=900):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if p.poll() is not None:raise RuntimeError(f'owned server exited: {p.returncode}')
        listeners=subprocess.run(['ss','-H','-ltnp',f'sport = :{port}'],capture_output=True,text=True,check=True).stdout
        if listeners:
            pids=[int(x) for x in re.findall(r'pid=(\d+)',listeners)]
            def own(pid):
                try:return UNIT in Path(f'/proc/{pid}/cgroup').read_text()
                except OSError:return False
            if not pids or not all(own(i) for i in pids):raise RuntimeError(f'port {port} belongs to another process')
            try:
                with opener.open(f'http://127.0.0.1:{port}/v1/models',timeout=3) as response:models=json.load(response)
                if expected in [x.get('id') for x in models.get('data',[])]:return
            except (OSError,ValueError):pass
        time.sleep(2)
    raise RuntimeError(f'owned server port {port} timed out')

def run(args,log):
    with (OUT/log).open('a',buffering=1) as stream:
        return subprocess.run([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT).returncode

def read_jsonl(path):return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

def validate(rows,samples):
    ids=[x.get('sample_id') for x in rows];expected=[x['id'] for x in samples]
    if len(rows)!=len(expected) or len(set(ids))!=len(ids) or set(ids)!=set(expected):raise RuntimeError('missing, duplicated or unknown prediction IDs')
    fields=('initial_database_readback','database_readback','qa_updated_pred','qa_invariant_before_pred','qa_invariant_after_pred','official_qa_pred')
    return [x['sample_id'] for x in rows if any(k not in x for k in fields)]

def inspect_metrics(path):
    data=json.loads(path.read_text());d=data['diagnostics']
    if any(d.values()):raise RuntimeError('evaluation contains prediction mismatches: '+str(d))
    m=data['groups']['source:HaluMem-Medium']['metrics']['halumem_update_correct_rate']
    if m['n_population']!=36 or m['n_unknown_retrieval']!=0:raise RuntimeError('HaluMem retrieval missing or invalid: '+str(m))
    if m['n_all'] and not m['n']:raise RuntimeError('HaluMem update judging has no valid verdicts')
    return {'valid':m['n'],'eligible':m['n_all'],'empty':m['n_empty_retrieval']}

def interrupted(sig,frame):raise KeyboardInterrupt(f'signal {sig}')
for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)

try:
    import yaml
    samples=read_jsonl(DATA);cfg=yaml.safe_load((OUT/'config.yaml').read_text())
    if len(samples)!=72 or sum(x.get('source',{}).get('dataset')=='HaluMem-Medium' for x in samples)!=36 or cfg['modules'].get('fallback_add') is not True:
        raise RuntimeError('dataset or fallback config does not match the requested experiment')
    meta=json.loads((OUT/'selection.json').read_text())
    if hashlib.sha256(DATA.read_bytes()).hexdigest()!=meta['sha256']:raise RuntimeError('dataset changed')
    baseline=read_jsonl(OUT/'mem0_retrieval/predictions.jsonl')
    if validate(baseline,samples):raise RuntimeError('reused Mem0 predictions incomplete')
    assert_idle();assert_port_free(18888)
    status('starting_8b',completed=0,total=72)
    env=os.environ.copy();env['CASP_SERVER_LOG']=str(OUT/'server_requests.jsonl')
    p=start([PYTHON,'-u','scripts/casp_qwen3_server.py'],'server_8b.log',env)
    wait_ready(p,18888,'Qwen3-8B-local')
    status('running_casp',completed=0,total=72)
    args=[PYTHON,'-u','scripts/run_benchmark.py','--method','casp','--dataset',DATA,'--config',OUT/'config.yaml','--output-dir',OUT/'casp']
    code=None
    for attempt in range(1,4):
        code=run(args,'casp.log')
        if p.poll() is not None:raise RuntimeError('8B service exited during benchmark')
        rows=read_jsonl(OUT/'casp/predictions.jsonl');incomplete=validate(rows,samples)
        status('casp_pass_finished',completed=len(rows),total=72,attempt=attempt,runner_exit_code=code,incomplete_ids=incomplete,
               outcomes=dict(collections.Counter(x.get('error_type','success') for x in rows)))
        if not incomplete:break
    if incomplete:raise RuntimeError('incomplete records after three passes: '+str(incomplete))
    status('stopping_8b',completed=72,total=72);stop_server()
    status('recovering_casp_update_retrieval',completed=72,total=72)
    code=run([PYTHON,'-u','scripts/recover_halumem_update_retrieval.py','--dataset',DATA,'--predictions',OUT/'casp/predictions.jsonl',
              '--source-run',OUT/'casp','--output-dir',OUT/'casp_retrieval','--config',OUT/'config.yaml','--method','casp'],'casp_retrieval.log')
    if code:raise RuntimeError(f'CASP update retrieval reconstruction failed: {code}')
    assert_idle();assert_port_free(18001)
    status('starting_32b',completed=72,total=72)
    p=start([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001','--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq','--gpu-memory-utilization','0.92','--max-model-len','8192','--enforce-eager'],'server_32b.log')
    wait_ready(p,18001,'Qwen2.5-32B-Instruct-AWQ')
    for method in ('casp','mem0'):
        status('evaluating_'+method,completed=72,total=72)
        code=run([PYTHON,'-u','eval/evaluate.py','--run-id','memory_update_72_final_'+method,'--dataset',DATA,
                  '--predictions',OUT/(method+'_retrieval')/'predictions.jsonl','--output-dir',OUT/(method+'_eval'),
                  '--judge-mode','local','--judge-base-url','http://127.0.0.1:18001/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ'],method+'_eval.log')
        if code or p.poll() is not None:raise RuntimeError(f'{method} judge/evaluation failed, exit={code}')
        status('evaluated_'+method,completed=72,total=72,updating_denominators=inspect_metrics(OUT/(method+'_eval')/'metrics.json'))
    status('stopping_32b',completed=72,total=72);stop_server()
    status('generating_report',completed=72,total=72)
    code=run([PYTHON,'eval/report.py',OUT/'casp_eval/metrics.json',OUT/'mem0_eval/metrics.json','--csv',OUT/'report.csv','--markdown',OUT/'report.md'],'report.log')
    if code:raise RuntimeError(f'report generation failed: {code}')
    code=run([PYTHON,OUT/'generate_comparison.py'],'report.log')
    if code:raise RuntimeError(f'comparison generation failed: {code}')
    status('complete',completed=72,total=72,comparison=str(OUT/'final_comparison.md'))
except BaseException as exc:
    try:stop_server()
    finally:status('failed',error=f'{type(exc).__name__}: {exc}')
    raise
