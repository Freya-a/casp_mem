#!/usr/bin/env python3
"""Compare the eight recorded cases using the repository's existing metrics."""
import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BEFORE = ROOT/'results/memory_update_72_final_20261207'
samples = [json.loads(x) for x in (HERE/'benchmark_8.jsonl').read_text().splitlines() if x.strip()]
ids = [s['id'] for s in samples]
old_predictions = {x['sample_id']:x for x in map(json.loads,(BEFORE/'casp/predictions.jsonl').read_text().splitlines())}
new_predictions = {x['sample_id']:x for x in map(json.loads,(HERE/'casp/predictions.jsonl').read_text().splitlines())}
old_metrics = {x['id']:x for x in json.loads((BEFORE/'casp_eval/metrics.json').read_text())['per_sample']}
new_metrics = {x['id']:x for x in json.loads((HERE/'casp_eval/metrics.json').read_text())['per_sample']}
if not all(all(i in data for i in ids) for data in (old_predictions,new_predictions,old_metrics,new_metrics)):
    raise ValueError('incomplete comparison')

def events(p):
    result = p.get('result') or {}
    return {'status':p.get('status'), 'fallback_add':p.get('fallback_add',False),
            'fallback_on_error':result.get('fallback_on_error',False),
            'error':p.get('error') or result.get('guard_reason'),
            'events':[{'event':e.get('event'), 'memory':e.get('memory'), 'reason':e.get('reason'),
                       'delete_guard_event':e.get('delete_guard_event')} for e in result.get('results',[])],
            'retained_deletes':result.get('retained_deletes',[]), 'rollback_applied':p.get('rollback_applied',False)}

def official(row):
    return row['values']['longmemeval_official_qa_accuracy'] if row['source']=='LongMemEval' else row['halumem_official_result']

keys = ['qa_accuracy','forgetting_rate','invariant_span_retention','zero_damage_rate',
        'new_fact_adopted','outdated_fact_cleared','coexisting_fact_retained','joint_update_success']
def aggregate(rows, key):
    values = [v for row in rows for v in (row['span_values'] if key=='invariant_span_retention' else [row['values'].get(key)]) if v is not None]
    return {'numerator':sum(values),'n':len(values),'value':sum(values)/len(values) if values else None}

out = {'definitions':{'CFR':'forgetting_rate: fraction of eligible previously correct invariant QA answers that became wrong',
        'AUSR':'joint_update_success', 'invariant_exact_match':'invariant_span_retention; exact match per annotated span',
        'coexisting_facts_retained':'coexisting_fact_retained (repository field)'}, 'per_sample':[], 'aggregate':{}}
for i in ids:
    item={'id':i}
    for label, predictions, metrics in [('before',old_predictions,old_metrics),('after',new_predictions,new_metrics)]:
        p,r=predictions[i],metrics[i]
        item[label]={'action':events(p),'qa_updated_pred':p.get('qa_updated_pred'),
                     'official_qa_pred':p.get('official_qa_pred'),'official_qa_result':official(r),
                     **{k:r['values'].get(k) for k in keys},'unavailable_reasons':r.get('unavailable_reasons',{})}
    out['per_sample'].append(item)
for key in keys:
    out['aggregate'][key] = {'before':aggregate([old_metrics[i] for i in ids],key),
                             'after':aggregate([new_metrics[i] for i in ids],key)}
(HERE/'comparison.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
lines=['# CASP 8-case comparison','',
       'Original metrics are reused from the stored run. Null means unavailable; CFR and AUSR use the repository denominators.', '',
       '| ID | Before action | After action | Updated QA before → after | Original QA before → after | CFR before → after | AUSR before → after |',
       '|---|---|---|---|---|---|---|']
def action(x):
    a=x['action']; ev=','.join(str(e['delete_guard_event'] or e['event']) for e in a['events']) or '-'
    return ('fallback_add ' if a['fallback_add'] else '')+ev+(' (rollback)' if a['rollback_applied'] else '')
def val(x):return 'NA' if x is None else str(x)
for row in out['per_sample']:
    b,a=row['before'],row['after']
    lines.append(f"| {row['id']} | {action(b)} | {action(a)} | {val(b['qa_accuracy'])} → {val(a['qa_accuracy'])} | {val(b['official_qa_result'])} → {val(a['official_qa_result'])} | {val(b['forgetting_rate'])} → {val(a['forgetting_rate'])} | {val(b['joint_update_success'])} → {val(a['joint_update_success'])} |")
lines += ['', '| Metric | Before (numerator/n) | After (numerator/n) |','|---|---|---|']
for key,pair in out['aggregate'].items():
    def f(x):return f"{x['numerator']}/{x['n']}" if x['n'] else 'NA (n=0)'
    lines.append(f"| {key} | {f(pair['before'])} | {f(pair['after'])} |")
(HERE/'comparison.md').write_text('\n'.join(lines)+'\n')
print('wrote comparison.json and comparison.md')
