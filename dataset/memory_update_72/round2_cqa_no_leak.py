#!/usr/bin/env python3
"""Generate C-relation questions that do not reveal updated values in the question."""
import concurrent.futures,json,os
import pipeline,preannotate,round2,round2_seeded
from round2 import OUT
IDS=['lme-d7c942c3','lme-c7dc5443','lme-ba61f0b9']

def main():
 if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
 if (OUT/'cqa_no_leak_results.jsonl').exists():raise SystemExit('Already exists')
 candidates={x['id']:x for x in preannotate.read(OUT/'candidates.jsonl')}
 round2_seeded.QA_PROMPT+=''' For C, qa_updated MUST ask about the CURRENT DERIVED RELATION from the second affected old clause. NEVER reveal the new record, numbers, changed facts, or the answer in the question itself; ask the relation in a neutral way, such as asking whether two quantities are equal or how many more wins than losses there are, without specifying the outcome. The answer must be supported by the fixed new utterance.'''
 results=[];rows=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
  for f in concurrent.futures.as_completed([pool.submit(round2_seeded.process,candidates[i]) for i in IDS]):
   r,row=f.result();results.append(r)
   if row:rows.append(row)
   print(r['id'],r['status'],r['errors'],flush=True)
 pipeline.write_rows(OUT/'cqa_no_leak_results.jsonl',results);pipeline.write_rows(OUT/'cqa_no_leak_preannotations.jsonl',rows)
 original=preannotate.read(OUT/'review_preannotations.jsonl');replacement={x['id']:x for x in rows}
 pipeline.write_rows(OUT/'final_review_preannotations.jsonl',[replacement.get(x['id'],x) for x in original])
 calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
 summary=json.loads((OUT/'review_summary.json').read_text());summary['cqa_no_leak_attempts']=len(results);summary['cqa_no_leak_passed']=len(rows);summary['api_calls']=len(calls);summary['successful_api_calls']=sum(c['status']=='ok' for c in calls);summary['usage']=usage;summary['estimated_cost_cny_undiscounted']=round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6)
 (OUT/'final_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
