#!/usr/bin/env python3
"""Own the 4-case model lifecycle; preserve all results even on model rejection."""
import csv, json, os, re, signal, socket, subprocess, threading, time, urllib.request
from pathlib import Path

ROOT=Path('/home/shu1004/ld/system/casp_mem_project')
OUT=ROOT/'results/memory_update_4_invalid_id_validation_20261207'
BASE=ROOT/'results/memory_update_10_validation_20261207'
PYTHON=ROOT/'.venv-py310/bin/python'
VLLM=Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
UNIT='casp-invalid-id-four-20261207.service'
server=None
monitor_stop=threading.Event()
monitor=None

def status(stage,**extra):
    payload={'stage':stage,'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),**extra}
    path=OUT/'status.json';tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,path)
    print(json.dumps(payload,ensure_ascii=False),flush=True)

def assert_idle():
    proc=subprocess.run(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True,capture_output=True,check=True)
    if proc.stdout.strip():raise RuntimeError('GPU has existing compute process; service was not started: '+proc.stdout.strip())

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

def sample_gpu():
    args=['nvidia-smi','--query-gpu=timestamp,name,utilization.gpu,memory.used,clocks.current.sm,clocks.current.memory,clocks_throttle_reasons.active,temperature.gpu,power.draw','--format=csv,noheader,nounits']
    with (OUT/'gpu_8b_telemetry.csv').open('a',buffering=1) as f:
        if f.tell()==0:f.write('timestamp,name,utilization_gpu_percent,memory_used_mib,sm_clock_mhz,memory_clock_mhz,clock_event_mask,temperature_c,power_w\n')
        while not monitor_stop.is_set():
            try:
                p=subprocess.run(args,text=True,capture_output=True,check=True,timeout=5)
                f.write(p.stdout)
            except (OSError,subprocess.SubprocessError) as exc:
                print('GPU telemetry error:',exc,flush=True)
            monitor_stop.wait(3)

def stop_monitor():
    monitor_stop.set()
    if monitor is not None:monitor.join(timeout=8)

def run(args,log):
    with (OUT/log).open('a',buffering=1) as stream:
        return subprocess.run([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT).returncode

def read_jsonl(path):return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

def verify(rows,samples):
    ids=[x.get('sample_id') for x in rows];expected=[x['id'] for x in samples]
    if len(rows)!=4 or len(set(ids))!=4 or set(ids)!=set(expected):raise RuntimeError('missing, duplicated, or unknown sample records')
    fields=('database_readback','qa_updated_pred','qa_invariant_before_pred','qa_invariant_after_pred','official_qa_pred')
    bad=[x['sample_id'] for x in rows if any(k not in x for k in fields)]
    if bad:raise RuntimeError('incomplete prediction records: '+str(bad))

def compare():
    before={x['sample_id']:x for x in read_jsonl(BASE/'predictions.jsonl')}
    after={x['sample_id']:x for x in read_jsonl(OUT/'casp/predictions.jsonl')}
    old_m={x['id']:x for x in json.loads((BASE/'eval/metrics.json').read_text())['per_sample']}
    result=json.loads((OUT/'eval/metrics.json').read_text())
    if any(result['diagnostics'].values()):raise RuntimeError('evaluation contains prediction mismatches')
    new_m={x['id']:x for x in result['per_sample']}
    samples=read_jsonl(OUT/'benchmark.jsonl')
    rows=[]
    for sample in samples:
        i=sample['id'];a,b=before[i],after[i];ma,mb=old_m[i],new_m[i]
        original=b['initial_database_readback'][0]
        seed=[v for v in b['database_readback'] if v.get('id')==original.get('id')]
        actual=(mb['operation_status']=='update_reported' and not b.get('rollback_applied') and len(seed)==1 and seed[0].get('memory')!=original.get('memory'))
        filtered=(b.get('result') or {}).get('filtered_invalid_actions',b.get('filtered_invalid_actions',[]))
        rows.append({'sample_id':i,'old_status':ma['operation_status'],'new_status':mb['operation_status'],
                     'real_update':actual,'old_qa':ma['values']['qa_accuracy'],'new_qa':mb['values']['qa_accuracy'],
                     'old_joint':ma['values']['joint_update_success'],'new_joint':mb['values']['joint_update_success'],
                     'old_seconds':a.get('elapsed_seconds'),'new_seconds':b.get('elapsed_seconds'),
                     'old_tokens':a.get('total_output_tokens'),'new_tokens':b.get('total_output_tokens'),
                     'filtered_actions':json.dumps(filtered,ensure_ascii=False),'new_error':b.get('error',''),
                     'database_readback':json.dumps([v.get('memory') for v in b['database_readback']],ensure_ascii=False)})
    with (OUT/'comparison.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    def fmt(x):return 'N/A' if x is None else str(x)
    lines=['# 4 条无效 ID 修复验证','','0/1 表示裁判判定失败/成功，N/A 表示裁判结果不可用。','','| 样本 | 状态 前→后 | 回读确认 UPDATE | 问答 前→后 | 联合成功 前→后 | 秒 前→后 | 输出 token 前→后 |','| --- | --- | --- | --- | --- | ---: | ---: |']
    for r in rows:
        lines.append(f"| {r['sample_id']} | {r['old_status']} → {r['new_status']} | {r['real_update']} | {fmt(r['old_qa'])} → {fmt(r['new_qa'])} | {fmt(r['old_joint'])} → {fmt(r['new_joint'])} | {fmt(r['old_seconds'])} → {fmt(r['new_seconds'])} | {fmt(r['old_tokens'])} → {fmt(r['new_tokens'])} |")
    for r in rows:
        lines += ['',f"## {r['sample_id']}",f"- 原因：{r['new_error'] or '无'}",f"- 过滤动作：{r['filtered_actions']}",f"- 数据库回读：{r['database_readback']}"]
    (OUT/'comparison.md').write_text('\n'.join(lines)+'\n',encoding='utf8')

def interrupted(sig,frame):raise KeyboardInterrupt(f'signal {sig}')
for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)

try:
    samples=read_jsonl(OUT/'benchmark.jsonl')
    if len(samples)!=4:raise RuntimeError('dataset must contain exactly four samples')
    assert_idle();assert_port_free(18888)
    status('starting_8b',completed=0,total=4)
    monitor=threading.Thread(target=sample_gpu,daemon=True);monitor.start()
    env=os.environ.copy();env['CASP_SERVER_LOG']=str(OUT/'server_requests.jsonl')
    p=start([PYTHON,'-u','scripts/casp_qwen3_server.py'],'server_8b.log',env)
    wait_ready(p,18888,'Qwen3-8B-local')
    status('running_casp',completed=0,total=4)
    code=run([PYTHON,'-u','scripts/run_benchmark.py','--method','casp','--dataset',OUT/'benchmark.jsonl','--config',OUT/'config.yaml','--output-dir',OUT/'casp'],'casp.log')
    if p.poll() is not None:raise RuntimeError('8B service exited during benchmark')
    records=read_jsonl(OUT/'casp/predictions.jsonl');verify(records,samples)
    status('stopping_8b',completed=4,total=4,runner_exit_code=code);stop_server();stop_monitor()
    assert_idle();assert_port_free(18001)
    status('starting_32b',completed=4,total=4)
    p=start([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001','--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq','--gpu-memory-utilization','0.92','--max-model-len','8192','--enforce-eager'],'server_32b.log')
    wait_ready(p,18001,'Qwen2.5-32B-Instruct-AWQ')
    status('evaluating',completed=4,total=4)
    code=run([PYTHON,'-u','eval/evaluate.py','--run-id','memory_update_4_invalid_id_casp','--dataset',OUT/'benchmark.jsonl','--predictions',OUT/'casp/predictions.jsonl','--output-dir',OUT/'eval','--judge-mode','local','--judge-base-url','http://127.0.0.1:18001/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ'],'eval.log')
    if code or p.poll() is not None:raise RuntimeError(f'judge/evaluation failed, exit={code}')
    status('stopping_32b',completed=4,total=4);stop_server()
    status('generating_report',completed=4,total=4)
    code=run([PYTHON,'eval/report.py',OUT/'eval/metrics.json','--csv',OUT/'report.csv','--markdown',OUT/'report.md'],'report.log')
    if code:raise RuntimeError(f'report generation failed: {code}')
    compare()
    status('complete',completed=4,total=4,comparison=str(OUT/'comparison.md'))
except BaseException as exc:
    try:stop_server()
    finally:
        stop_monitor();status('failed',error=f'{type(exc).__name__}: {exc}')
    raise
