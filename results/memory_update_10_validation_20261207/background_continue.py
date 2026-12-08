#!/usr/bin/env python3
"""Resume remaining samples in isolation, judge, report, and stop only owned servers."""
import csv, hashlib, json, os, re, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT=Path('/home/shu1004/ld/system/casp_mem_project')
OUT=ROOT/'results/memory_update_10_validation_20261207'
OLD=ROOT/'results/memory_update_72_full_20261206'
PYTHON=ROOT/'.venv-py310/bin/python'
VLLM=Path('/home/shu1004/anaconda3/envs/emem_vllm/bin/vllm')
UNIT='casp-memory-update-10-20261207.service'
server=None

def status(stage, **extra):
    data={'stage':stage,'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),**extra}
    dest=OUT/'status.json';tmp=dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,dest)
    print(json.dumps(data,ensure_ascii=False),flush=True)

def assert_idle():
    p=subprocess.run(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True,capture_output=True,check=True)
    if p.stdout.strip():raise RuntimeError('GPU has an existing compute process; no service started: '+p.stdout.strip())

def assert_port_free(port):
    with socket.socket() as s:
        s.bind(('127.0.0.1',port))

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

def belongs_to_unit(pid):
    try:return UNIT in Path(f'/proc/{pid}/cgroup').read_text()
    except OSError:return False

def wait_ready(p,port,expected,seconds=900):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if p.poll() is not None:raise RuntimeError(f'owned server exited with {p.returncode}')
        listeners=subprocess.run(['ss','-H','-ltnp',f'sport = :{port}'],capture_output=True,text=True,check=True).stdout
        if listeners:
            pids=[int(x) for x in re.findall(r'pid=(\d+)',listeners)]
            if not pids or not all(belongs_to_unit(pid) for pid in pids):
                raise RuntimeError(f'port {port} is occupied by a process outside this task')
            try:
                with opener.open(f'http://127.0.0.1:{port}/v1/models',timeout=3) as response:
                    models=json.load(response)
                if expected in [x.get('id') for x in models.get('data',[])]:return
            except (OSError,ValueError):pass
        time.sleep(2)
    raise RuntimeError(f'owned server on port {port} did not become ready')

def run(args,log):
    with (OUT/log).open('a',buffering=1) as stream:
        return subprocess.run([str(x) for x in args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT).returncode

def jsonl(path):return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

def validate(rows,samples):
    ids=[x.get('sample_id') for x in rows]
    expected=[x['id'] for x in samples]
    if len(ids)!=len(expected) or len(set(ids))!=len(ids) or set(ids)!=set(expected):raise RuntimeError('missing, duplicate or unexpected predictions')
    fields=('database_readback','qa_updated_pred','qa_invariant_before_pred','qa_invariant_after_pred','official_qa_pred')
    incomplete=[x['sample_id'] for x in rows if any(k not in x for k in fields)]
    if incomplete:raise RuntimeError(f'incomplete sample fields: {incomplete}')

def write_comparison():
    old_m={x['id']:x for x in json.loads((OLD/'casp_eval/metrics.json').read_text())['per_sample']}
    new_data=json.loads((OUT/'eval/metrics.json').read_text());new_m={x['id']:x for x in new_data['per_sample']}
    if any(new_data['diagnostics'].values()):raise RuntimeError('evaluation contains prediction diagnostics')
    old_p={x['sample_id']:x for x in jsonl(OLD/'casp/predictions.jsonl')}
    new_p={x['sample_id']:x for x in jsonl(OUT/'predictions.jsonl')}
    selection=json.loads((OUT/'selection.json').read_text())['selection']
    columns=['sample_id','selection_group','old_status','new_status','old_real_update','new_real_update','old_qa','new_qa','old_joint','new_joint','old_seconds','new_seconds','old_tokens','new_tokens','new_error']
    rows=[]
    def actual_update(p,m):
        if m['operation_status']!='update_reported' or p.get('rollback_applied'):return False
        original=p.get('initial_database_readback') or []
        if len(original)!=1:return False
        after=[v for v in p.get('database_readback',[]) if v.get('id')==original[0].get('id')]
        return len(after)==1 and after[0].get('memory')!=original[0].get('memory')
    for item in selection:
        i=item['sample_id'];a,b=old_m[i],new_m[i];pa,pb=old_p[i],new_p[i]
        rows.append({'sample_id':i,'selection_group':item['selection_group'],'old_status':a['operation_status'],'new_status':b['operation_status'],
            'old_real_update':actual_update(pa,a),'new_real_update':actual_update(pb,b),
            'old_qa':a['values']['qa_accuracy'],'new_qa':b['values']['qa_accuracy'],
            'old_joint':a['values']['joint_update_success'],'new_joint':b['values']['joint_update_success'],
            'old_seconds':pa.get('elapsed_seconds'),'new_seconds':pb.get('elapsed_seconds'),
            'old_tokens':pa.get('total_output_tokens'),'new_tokens':pb.get('total_output_tokens'),'new_error':pb.get('error','')})
    with (OUT/'comparison.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns);w.writeheader();w.writerows(rows)
    def fmt(v):return 'N/A' if v is None else str(v)
    lines=['# 10 条验证：修复前后','', '旧值取自 72 条原始评测；新值来自本次独立运行。问答和联合成功的 1/0 分别代表裁判判定成功/失败，N/A 表示不可用。','',
           '| 样本 | 旧状态 | 新状态 | 真实 UPDATE 旧→新 | 问答 旧→新 | 联合成功 旧→新 | 耗时秒 旧→新 | 输出 token 旧→新 |',
           '|---|---|---|---|---|---|---:|---:|']
    for r in rows:
        pair=lambda a,b:f'{fmt(r[a])} → {fmt(r[b])}'
        lines.append(f"| {r['sample_id']} | {r['old_status']} | {r['new_status']} | {pair('old_real_update','new_real_update')} | {pair('old_qa','new_qa')} | {pair('old_joint','new_joint')} | {r['old_seconds']:.2f} → {r['new_seconds']:.2f} | {pair('old_tokens','new_tokens')} |")
    lines.append('')
    for label,k1,k2 in [('耗时（秒）','old_seconds','new_seconds'),('输出 token','old_tokens','new_tokens')]:
        valid=[r for r in rows if isinstance(r[k1],(int,float)) and isinstance(r[k2],(int,float))]
        if valid:
            a=sum(r[k1] for r in valid)/len(valid);b=sum(r[k2] for r in valid)/len(valid)
            lines.append(f'- 平均{label}：{a:.2f} → {b:.2f}，变化 {(b/a-1)*100:+.1f}%（配对 n={len(valid)}）。')
    lines.append(f"- 回读确认的实际 UPDATE：{sum(r['old_real_update'] for r in rows)}/{len(rows)} → {sum(r['new_real_update'] for r in rows)}/{len(rows)}。")
    lines.append('- 本次 8B 服务在远程中断后重启，前 7 条保留原始结果，后 3 条在独立目录续跑；评测使用统一 32B 裁判。')
    (OUT/'comparison.md').write_text('\n'.join(lines)+'\n',encoding='utf8')

def interrupted(sig,frame):raise KeyboardInterrupt(f'signal {sig}')
for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)

try:
    samples=jsonl(OUT/'benchmark.jsonl');first=jsonl(OUT/'completed_before_detach.jsonl');remaining=jsonl(OUT/'remaining.jsonl')
    if len(samples)!=10 or len(first)!=7 or len(remaining)!=3:raise RuntimeError('unexpected checkpoint counts')
    assert_idle();assert_port_free(18888)
    status('starting_8b',completed=7,total=10)
    env=os.environ.copy();env['CASP_SERVER_LOG']=str(OUT/'server_requests_background.jsonl')
    p=start([PYTHON,'-u','scripts/casp_qwen3_server.py'],'server_8b_background.log',env)
    wait_ready(p,18888,'Qwen3-8B-local')
    status('running_remaining',completed=7,total=10)
    code=run([PYTHON,'-u','scripts/run_benchmark.py','--method','casp','--dataset',OUT/'remaining.jsonl','--config',OUT/'config.yaml','--output-dir',OUT/'remaining_casp'],'remaining_casp.log')
    if p.poll() is not None:raise RuntimeError('8B server exited while running samples')
    later=jsonl(OUT/'remaining_casp/predictions.jsonl');validate(later,remaining)
    combined=first+later;validate(combined,samples)
    ordered={x['sample_id']:x for x in combined}
    tmp=OUT/'predictions.jsonl.tmp';tmp.write_text(''.join(json.dumps(ordered[s['id']],ensure_ascii=False)+'\n' for s in samples));os.replace(tmp,OUT/'predictions.jsonl')
    status('stopping_8b',completed=10,total=10,runner_exit_code=code);stop_server()
    assert_idle();assert_port_free(18001)
    status('starting_32b',completed=10,total=10)
    p=start([VLLM,'serve',ROOT/'model/Qwen2.5-32B-Instruct-AWQ','--host','127.0.0.1','--port','18001','--served-model-name','Qwen2.5-32B-Instruct-AWQ','--quantization','awq','--gpu-memory-utilization','0.92','--max-model-len','8192','--enforce-eager'],'server_32b.log')
    wait_ready(p,18001,'Qwen2.5-32B-Instruct-AWQ')
    status('evaluating',completed=10,total=10)
    code=run([PYTHON,'-u','eval/evaluate.py','--run-id','memory_update_10_validation_casp','--dataset',OUT/'benchmark.jsonl','--predictions',OUT/'predictions.jsonl','--output-dir',OUT/'eval','--judge-mode','local','--judge-base-url','http://127.0.0.1:18001/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ'],'eval.log')
    if code or p.poll() is not None:raise RuntimeError(f'judge/evaluation failed, exit={code}')
    status('stopping_32b',completed=10,total=10);stop_server()
    status('generating_report',completed=10,total=10)
    code=run([PYTHON,'eval/report.py',OUT/'eval/metrics.json','--csv',OUT/'report.csv','--markdown',OUT/'report.md'],'report.log')
    if code:raise RuntimeError(f'report generation failed: {code}')
    write_comparison()
    status('complete',completed=10,total=10,comparison=str(OUT/'comparison.md'))
except BaseException as exc:
    try:stop_server()
    finally:status('failed',error=f'{type(exc).__name__}: {exc}')
    raise
