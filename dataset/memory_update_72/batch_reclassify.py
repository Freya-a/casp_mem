#!/usr/bin/env python3
"""Correct isolated A/B rule violations and run every independent gate again."""
import concurrent.futures,copy,json
import batch_build,pipeline,preannotate
from pathlib import Path
OUT=batch_build.OUT;HERE=batch_build.HERE
ERRORS={'frequency_time_attitude_requires_B','time_frequency_attitude_requires_B'}

def is_reclassifiable(d):
    detail=d.get('detail');return d.get('status')=='quarantined' and d.get('reason')=='mechanical_or_preference_screen' and isinstance(detail,list) and bool(detail) and set(detail)<=ERRORS and d.get('proposed_row',{}).get('scenario_type')=='A'

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    if (OUT/'reclassification_complete.json').exists():raise SystemExit('Already completed')
    long,halu,ldoc,hdoc=batch_build.load_sources();candidates={x['id']:x for x in long+halu};docs={pipeline.LONG:ldoc}
    path=HERE/'candidates/longmemeval_additional.jsonl'
    if path.exists():
        extra=preannotate.read(path);candidates.update({x['id']:x for x in extra});docs['dataset/LongMemEval/longmemeval_s_cleaned.json']=json.loads((pipeline.ROOT/'dataset/LongMemEval/longmemeval_s_cleaned.json').read_text())
    decisions={}
    for path in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if path.exists():
            for d in preannotate.read(path):decisions[d['id']]=d
    items=[d for d in decisions.values() if is_reclassifiable(d) and d['id'] in candidates]
    def process(d):
        c=candidates[d['id']];row=copy.deepcopy(d['proposed_row']);row['scenario_type']='B';row['scenario_reclassification']={'original':'A','reclassified':'B','reason':'time/frequency/attitude mechanical screen; subject to independent consistency audit'}
        row['annotation_method']+='; A to B mechanical correction with independent recheck'
        source=c['source'];doc=docs[source['source_file']] if source['dataset'].startswith('LongMemEval') else hdoc[source['dataset_line_one_based']-1]
        return batch_build.run_candidate(c,doc,row)
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(process,d) for d in items]):
            r=f.result();path=OUT/('extra_decisions.jsonl' if r['id'].startswith('lme-extra-') else 'decisions.jsonl');batch_build.append(path,r);print('RECLASSIFY',r['id'],r['status'],r.get('reason',''),flush=True)
    (OUT/'reclassification_complete.json').write_text(json.dumps({'attempted':len(items),'note':'All reclassified results rechecked; original decisions preserved in JSONL history.'},indent=2)+'\n')
if __name__=='__main__':main()
