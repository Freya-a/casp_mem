#!/usr/bin/env python3
"""Independently vet lexical official-evidence recalls in isolated stage logs."""
import concurrent.futures,os
from pathlib import Path
import batch_build,pipeline,preannotate,strict_audit,strict_recheck,qa_alignment,old_fact_audit,halu_official_audit

HERE=Path(__file__).resolve().parent

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    stage=HERE/'batch/semantic_stage';stage.mkdir(exist_ok=True);batch_build.OUT=stage;batch_build.WORKERS=4
    candidates=preannotate.read(HERE/'candidates/halumem_similar_evidence.jsonl');users=preannotate.read(pipeline.ROOT/pipeline.HALU);done={}
    if (stage/'decisions.jsonl').exists():done={x['id']:x for x in preannotate.read(stage/'decisions.jsonl')}
    work=[c for c in candidates if not batch_build.is_final_status(done.get(c['id'],{}).get('status'))]
    def run(c):
        uid=c['id'];d=batch_build.run_candidate(c,users[c['source']['dataset_line_one_based']-1]);batch_build.append(stage/'decisions.jsonl',d)
        if d['status']!='accepted':return d
        row=d['row'];s=strict_audit.run(row);batch_build.append(stage/'strict_decisions.jsonl',s)
        if s['status']=='quarantined' and isinstance(s.get('audit'),dict) and s['audit'].get('verdict')=='yes':s=strict_recheck.run(row);batch_build.append(stage/'strict_decisions.jsonl',s)
        if s['status']!='accepted':return s
        for name,fn in (('qa_alignment.jsonl',qa_alignment.run),('old_fact_decisions.jsonl',old_fact_audit.run),('halu_official_decisions.jsonl',halu_official_audit.run)):
            x=fn(row);batch_build.append(stage/name,x)
            if x['status']!='accepted':return x
        return {'id':uid,'status':'accepted_all_gates'}
    for i in range(0,len(work),20):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for f in concurrent.futures.as_completed([pool.submit(run,c) for c in work[i:i+20]]):
                x=f.result();print('SEMANTIC_H',x['id'],x['status'],flush=True)
        print('SEMANTIC_PROGRESS',min(i+20,len(work)),'/',len(work),flush=True)
if __name__=='__main__':main()
