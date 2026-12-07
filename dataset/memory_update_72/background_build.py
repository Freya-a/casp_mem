#!/usr/bin/env python3
"""Resume and consolidate the authorized CPU/API-only build after disconnect."""
import fcntl, json, os, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
BATCH = HERE / 'batch'
STATUS = BATCH / 'background_status.json'

def status(phase, **extra):
    row={'phase':phase,'pid':os.getpid(),'updated_at_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),**extra}
    tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n');tmp.replace(STATUS)
    print(json.dumps(row,ensure_ascii=False),flush=True)

def live(pid):
    try:
        stat=Path(f'/proc/{pid}/stat').read_text().split()
        return stat[2] != 'Z'
    except (FileNotFoundError,ProcessLookupError):return False

def run(name):
    status(name)
    subprocess.run([sys.executable,'-u',str(HERE/name)],cwd=PROJECT,env=os.environ,check=True)

def read(path):
    if not path.exists():return []
    with path.open(encoding='utf8') as f:return [json.loads(line) for line in f if line.strip()]

def merge(stage,mapping,allowed=None):
    marker=BATCH/f'merged_{stage}.json'
    if marker.exists():return
    details={}
    for src,dst in mapping.items():
        rows=read(BATCH/stage/src)
        if allowed is not None and src not in ('calls.jsonl','atomic_repairs.jsonl'):
            rows=[x for x in rows if x.get('id') in allowed and (src!='decisions.jsonl' or x.get('row',{}).get('atomic_invariant_revision'))]
        if rows:
            with (BATCH/dst).open('a',encoding='utf8') as f:
                for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
                f.flush();os.fsync(f.fileno())
        details[src]=len(rows)
    marker.write_text(json.dumps(details,ensure_ascii=False,indent=2)+'\n')
    print('MERGED',stage,details,flush=True)

def main():
    BATCH.mkdir(exist_ok=True)
    lock=(BATCH/'background.lock').open('w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit('A background supervisor is already running')
    if not os.environ.get('DASHSCOPE_API_KEY'):
        for line in Path('/home/shu1004/ld/system/.env.server.medium-full').read_text().splitlines():
            k,sep,v=line.partition('=')
            if sep and k.strip().removeprefix('export ').strip()=='DASHSCOPE_API_KEY':
                os.environ['DASHSCOPE_API_KEY']=v.strip().strip("\"'");break
    if not os.environ.get('DASHSCOPE_API_KEY'):raise RuntimeError('DASHSCOPE_API_KEY missing')
    try:
        old=[int(x) for x in sys.argv[1:]]
        status('waiting_for_existing_workers',workers=old)
        while any(live(pid) for pid in old):time.sleep(10)
        # Both stages are resumable: rerun to finish any interruption.
        run('batch_semantic_stage.py')
        run('batch_refill.py')
        merge('single_stage',{x:x for x in ('calls.jsonl','extra_decisions.jsonl','strict_decisions.jsonl','qa_alignment.jsonl','old_fact_decisions.jsonl')})
        merge('semantic_stage',{x:x for x in ('calls.jsonl','decisions.jsonl','strict_decisions.jsonl','qa_alignment.jsonl','old_fact_decisions.jsonl','halu_official_decisions.jsonl')})
        atomic=read(BATCH/'atomic_stage/atomic_repairs.jsonl')
        accepted={x['id'] for x in atomic if x.get('status')=='accepted'}
        merge('atomic_stage',{x:x for x in ('calls.jsonl','atomic_repairs.jsonl','decisions.jsonl','strict_decisions.jsonl','qa_alignment.jsonl','old_fact_decisions.jsonl','halu_official_decisions.jsonl')},accepted)
        run('batch_post_reclassify.py')
        run('batch_refill.py')
        run('batch_finalize.py')
        summary=json.loads((HERE/'summary.json').read_text())
        status('complete',target_met=summary['target_met'],groups=summary['groups'],quarantined=summary['quarantined'],estimated_cost_cny_undiscounted=summary['estimated_cost_cny_undiscounted'])
    except Exception as exc:
        status('failed',error_type=type(exc).__name__,message=str(exc))
        raise

if __name__=='__main__':main()
