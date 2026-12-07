#!/usr/bin/env python3
"""Remove answer leakage from derived QA and re-audit the revised rows."""
import collections, concurrent.futures, json, os
import pipeline,preannotate,round2
from round2 import OUT
QUESTIONS={'lme-ba61f0b9':"How do the numbers of women and other team members on Rachel's team compare?",'lme-c7dc5443':"How do the Net Ninjas' wins compare with their losses?"}

def check(candidate,row):
 sid=row['id'];before=row['qa_updated']['question'];row['qa_updated']['question']=QUESTIONS[sid];row['annotation_method']+='; updated QA question edited by builder to remove answer leakage'
 row['qa_updated_question_revision']={'previous_question':before,'reason':'remove updated facts from question','method':'builder_edit'}
 payload={'old_source_turns':candidate['source'].get('old_source_turns',[]),'old_source_fields':candidate['source'].get('old_source_fields',[]),'new_user_evidence':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}}
 audit=round2.api_call(sid,'edited_c_question_source_audit',round2.AUDIT_PROMPT,payload,1)
 if not isinstance(audit,dict) or audit.get('verdict')!='yes':return {'id':sid,'status':'semantic_reject','source_audit':audit},None
 row['semantic_checks']['source_audit_after_question_revision']=audit
 return {'id':sid,'status':'pending_manual_review','source_audit':audit},row

def main():
 if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
 if (OUT/'cqa_question_revision_results.jsonl').exists():raise SystemExit('Already exists')
 candidates={x['id']:x for x in preannotate.read(OUT/'candidates.jsonl')};rows={x['id']:x for x in preannotate.read(OUT/'final_review_preannotations.jsonl')};results=[];changed=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
  for f in concurrent.futures.as_completed([pool.submit(check,candidates[k],rows[k]) for k in QUESTIONS]):
   result,row=f.result();results.append(result)
   if row:changed.append(row)
   print(result['id'],result['status'],flush=True)
 pipeline.write_rows(OUT/'cqa_question_revision_results.jsonl',results);pipeline.write_rows(OUT/'cqa_question_revision_preannotations.jsonl',changed)
 final=preannotate.read(OUT/'final_review_preannotations.jsonl');byid={x['id']:x for x in changed};pipeline.write_rows(OUT/'review_for_user.jsonl',[byid.get(x['id'],x) for x in final])
 calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
 summ=json.loads((OUT/'final_summary.json').read_text());summ['question_revisions_attempted']=len(results);summ['question_revisions_passed']=len(changed);summ['api_calls']=len(calls);summ['successful_api_calls']=sum(c['status']=='ok' for c in calls);summ['usage']=usage;summ['estimated_cost_cny_undiscounted']=round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6)
 (OUT/'review_for_user_summary.json').write_text(json.dumps(summ,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summ,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
