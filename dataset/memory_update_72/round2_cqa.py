#!/usr/bin/env python3
"""Regenerate C updated QA to explicitly test the affected derived relation."""
import concurrent.futures, json, os
import pipeline,preannotate,round2,round2_seeded
from round2 import OUT
IDS=['lme-d7c942c3','lme-c7dc5443','lme-ba61f0b9']

def main():
    if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
    if (OUT/'cqa_results.jsonl').exists():raise SystemExit('C QA trial already exists')
    candidates={x['id']:x for x in preannotate.read(OUT/'candidates.jsonl')}
    round2_seeded.QA_PROMPT+=''' For this C sample, qa_updated MUST explicitly ask about the UPDATED DERIVED RELATION in the second affected clause, not merely repeat a changed direct count or value. The answer must be inferable from the new utterance. Preserve valid historical/invariant QA.'''
    results=[];rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for f in concurrent.futures.as_completed([pool.submit(round2_seeded.process,candidates[i]) for i in IDS]):
            r,row=f.result();results.append(r)
            if row:rows.append(row)
            print(r['id'],r['status'],r['errors'],flush=True)
    pipeline.write_rows(OUT/'cqa_results.jsonl',results);pipeline.write_rows(OUT/'cqa_preannotations.jsonl',rows)
    original=preannotate.read(OUT/'seeded_preannotations.jsonl');replacement={r['id']:r for r in rows}
    pipeline.write_rows(OUT/'review_preannotations.jsonl',[replacement.get(r['id'],r) for r in original])
    calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
    summary=json.loads((OUT/'seeded_summary.json').read_text());summary['cqa_attempts']=len(results);summary['cqa_passed']=len(rows);summary['api_calls']=len(calls);summary['successful_api_calls']=sum(c['status']=='ok' for c in calls);summary['usage']=usage;summary['estimated_cost_cny_undiscounted']=round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6)
    (OUT/'review_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':main()
