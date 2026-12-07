#!/usr/bin/env python3
"""Quarantine ambiguous trial rows and verify one clarified C answer."""
import json,os
import pipeline,preannotate,round2
from round2 import OUT
HOLD={'lme-c7dc5443':'latest leakage-free C QA failed independent audit; prior derived QA reveals updated score','halu-01-058-000':'liking herbal tea can coexist with attraction to other beverages','halu-18-033-000':'liking independent cats can coexist with preference for interactive breeds'}

def main():
 if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
 if (OUT/'review_checked.jsonl').exists():raise SystemExit('Already exists')
 selection={x['id']:x for x in preannotate.read(OUT/'candidates.jsonl')};rows=preannotate.read(OUT/'review_for_user.jsonl');target=next(x for x in rows if x['id']=='lme-ba61f0b9')
 old=target['qa_updated']['answer'];target['qa_updated']['answer']='There are two more women than other team members.'
 target['qa_updated_answer_revision']={'previous_answer':old,'reason':'state direction of comparison explicitly','method':'builder_edit'}
 s=selection[target['id']]['source'];payload={'old_source_turns':s.get('old_source_turns',[]),'old_source_fields':s.get('old_source_fields',[]),'new_user_evidence':target['new_evidence'],'annotation':{k:target[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}}
 audit=round2.api_call(target['id'],'edited_c_answer_source_audit',round2.AUDIT_PROMPT,payload,1);target['semantic_checks']['source_audit_after_answer_revision']=audit
 if not isinstance(audit,dict) or audit.get('verdict')!='yes':HOLD[target['id']]='clarified C answer failed independent source audit'
 kept=[r for r in rows if r['id'] not in HOLD];pipeline.write_rows(OUT/'review_checked.jsonl',kept)
 results=preannotate.read(OUT/'seeded_results.jsonl');manual={'quarantined_after_machine_pass':HOLD,'initially_blocked':{x['id']:x['errors'] for x in results if x['status']!='pending_manual_review'},'clarified_answer_audit':audit,'note':'These are provisional reviewer flags; retained rows are still pending user review.'}
 (OUT/'manual_findings.json').write_text(json.dumps(manual,ensure_ascii=False,indent=2)+'\n')
 calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
 summary={'candidates':12,'suspected_C_candidates':4,'initial_seeded_machine_pass':len(rows),'manual_quarantined_after_machine_pass':len(HOLD),'retained_for_user_review':len(kept),'retained_types':{t:sum(x['scenario_type']==t for x in kept) for t in 'ABC'},'api_calls':len(calls),'successful_api_calls':sum(x['status']=='ok' for x in calls),'usage':usage,'estimated_cost_cny_undiscounted':round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6),'cost_source':'https://help.aliyun.com/zh/model-studio/qwen-plus','cost_assumptions':'Beijing qwen-plus non-thinking <=128k, no cache/free quota/discounts; actual bill unknown','review_status':'pending_manual_review'}
 (OUT/'checked_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
