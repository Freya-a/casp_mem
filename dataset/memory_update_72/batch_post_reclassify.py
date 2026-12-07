#!/usr/bin/env python3
"""Recheck accepted A labels caught by newer B rules, without bypassing gates."""
import concurrent.futures,copy,json
import batch_build,pipeline,preannotate,round2,strict_audit,strict_recheck,qa_alignment,old_fact_audit,halu_official_audit
OUT=batch_build.OUT;HERE=batch_build.HERE

def needs_reclassification(decision):
    row=decision.get('row',{});return decision.get('status')=='accepted' and row.get('scenario_type')=='A' and 'time_frequency_attitude_requires_B' in round2.extra_checks(row)

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    long,halu,ldoc,hdoc=batch_build.load_sources();candidates={x['id']:x for x in long+halu};docs={pipeline.LONG:ldoc}
    for name in ('longmemeval_additional.jsonl','longmemeval_single_session.jsonl'):
        p=HERE/'candidates'/name
        if p.exists():candidates.update({x['id']:x for x in preannotate.read(p)})
    docs['dataset/LongMemEval/longmemeval_s_cleaned.json']=json.loads((pipeline.ROOT/'dataset/LongMemEval/longmemeval_s_cleaned.json').read_text())
    decisions={}
    for p in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if p.exists():
            for x in preannotate.read(p):decisions[x['id']]=x
    work=[x for x in decisions.values() if needs_reclassification(x) and x['id'] in candidates]
    def run(d):
        c=candidates[d['id']];s=c['source'];row=copy.deepcopy(d['row']);row['scenario_type']='B';row['scenario_reclassification']={'original':'A','reclassified':'B','reason':'updated time/frequency/attitude guard; independently rechecked'}
        doc=docs[s['source_file']] if s['dataset'].startswith('LongMemEval') else hdoc[s['dataset_line_one_based']-1]
        result=batch_build.run_candidate(c,doc,row);path=OUT/('extra_decisions.jsonl' if result['id'].startswith(('lme-extra-','lme-single-')) else 'decisions.jsonl');batch_build.append(path,result)
        if result['status']!='accepted':return result
        row=result['row'];gate=strict_audit.run(row);batch_build.append(OUT/'strict_decisions.jsonl',gate)
        if gate['status']=='quarantined' and isinstance(gate.get('audit'),dict) and gate['audit'].get('verdict')=='yes':gate=strict_recheck.run(row);batch_build.append(OUT/'strict_decisions.jsonl',gate)
        if gate['status']!='accepted':return gate
        q=qa_alignment.run(row);batch_build.append(OUT/'qa_alignment.jsonl',q)
        if q['status']!='accepted':return q
        o=old_fact_audit.run(row);batch_build.append(OUT/'old_fact_decisions.jsonl',o)
        if o['status']!='accepted':return o
        if s['dataset']=='HaluMem-Medium':
            h=halu_official_audit.run(row);batch_build.append(OUT/'halu_official_decisions.jsonl',h)
            if h['status']!='accepted':return h
        return {'id':d['id'],'status':'accepted'}
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,d) for d in work]):
            x=f.result();print('POST_RECLASSIFY',x['id'],x['status'],flush=True)
    print('POST_RECLASSIFY_ATTEMPTED',len(work),flush=True)
if __name__=='__main__':main()
