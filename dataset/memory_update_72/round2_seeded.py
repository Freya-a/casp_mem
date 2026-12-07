#!/usr/bin/env python3
"""Source-based clause proposals, followed by qwen-plus QA and independent review."""
import collections, concurrent.futures, json, os
import pipeline, preannotate, round2
from round2 import OUT

# Drafts are proposed by the builder and independently checked against the sources.
# C derived relations must be logically necessary, not merely plausible.
SEEDS={
'lme-d7c942c3':{'scenario_type':'C','old_clause_texts':['My mom uses a paper grocery list.','My mom and I use different grocery list methods.','I chose brown butter sage sauce for cauliflower gnocchi.'],'affected_clause_numbers':[1,2]},
'lme-89941a93':{'scenario_type':'C','old_clause_texts':['I own three bicycles.','My only bicycles are a road bike, a mountain bike, and a commuter bike.','I use my mountain bike for trail rides.'],'affected_clause_numbers':[1,2]},
'lme-c7dc5443':{'scenario_type':'C','old_clause_texts':['My volleyball team has a 3-2 record.','My volleyball team has one more win than losses.','I recently ran a 5K in 32:15.'],'affected_clause_numbers':[1,2]},
'lme-ba61f0b9':{'scenario_type':'C','old_clause_texts':["Five members of Rachel's ten-person team are women.","Rachel's team has equal numbers of women and other team members.",'Rachel is my former manager.'],'affected_clause_numbers':[1,2]},
'lme-59524333':{'scenario_type':'B','old_clause_texts':['I usually go to the gym at 7:00 pm.','I usually go to the gym on Mondays, Wednesdays, and Fridays.'],'affected_clause_numbers':[1]},
'lme-6071bd76':{'scenario_type':'A','old_clause_texts':['My French press ratio is one tablespoon of coffee to six ounces of water.','I signed up for a coffee subscription service.'],'affected_clause_numbers':[1]},
'halu-01-058-000':{'scenario_type':'B','old_clause_texts':['Martin Mark likes herbal teas.','Martin Mark was born on 1996-08-02.'],'affected_clause_numbers':[1]},
'halu-03-053-000':{'scenario_type':'B','old_clause_texts':['Donald Brown dislikes country music.','Donald Brown was born on 1994-10-03.'],'affected_clause_numbers':[1]},
'halu-04-003-000':{'scenario_type':'A','old_clause_texts':["Sarah Garcia's job title is manager.",'Sarah Garcia was born on 1986-03-26.'],'affected_clause_numbers':[1]},
'halu-11-003-001':{'scenario_type':'A','old_clause_texts':["Michelle Hernandez's job title is Senior Data Scientist.",'Michelle Hernandez was born on 1980-04-20.'],'affected_clause_numbers':[1]},
'halu-18-033-000':{'scenario_type':'B','old_clause_texts':['Karen Brown likes cats because they are independent and do not require constant attention.','Karen Brown was born on 1998-02-15.'],'affected_clause_numbers':[1]},
'halu-20-003-000':{'scenario_type':'A','old_clause_texts':["Christopher Anderson's job title is Physical Therapist.",'Christopher Anderson was born on 1984-01-15.'],'affected_clause_numbers':[1]},
}
QA_PROMPT='''You are generating proposed QA for a memory-update evaluation. The user provides explicitly labeled draft old clauses, affected indices, a fixed verbatim new user utterance, and candidate scenario. First determine whether those old clauses and that new user utterance provide enough to answer clear questions. If not, return {"accept":false,"reason":"..."}. If so, return JSON {"accept":true,"qa_updated":{"question":"...","answer":"..."},"qa_invariant":{"question":"...","answer":"..."},"reason":"..."}. qa_invariant MUST ask only about one UNAFFECTED old clause and its answer must be explicitly supported by UNAFFECTED OLD CLAUSE TEXT ALONE, no other fact; avoid ambiguous yes/no questions. qa_updated must be unambiguously answerable from the fixed new user utterance and the draft old clauses. Do not invent entities, history, dates, current facts, or certainty. No output other than JSON. These drafts are unverified and will be independently reviewed against sources.'''

def process(candidate):
    sid=candidate['id'];seed=SEEDS[sid];spans=[v for n,v in enumerate(seed['old_clause_texts'],1) if n not in seed['affected_clause_numbers']];fail=[];invariant=None;audit=None
    for attempt in (1,2):
        payload={'scenario_type':seed['scenario_type'],'old_clauses':seed['old_clause_texts'],'affected_clause_numbers':seed['affected_clause_numbers'],'invariant_clauses':spans,'fixed_new_user_evidence':candidate['round2_screen']['new_user_evidence']}
        if fail: payload['previous_errors']=fail
        qa=round2.api_call(sid,'seeded_qa',QA_PROMPT,payload,attempt)
        if not isinstance(qa,dict):return {'id':sid,'status':'api_error','errors':['qa_call_failed']},None
        if qa.get('accept') is not True:return {'id':sid,'status':'model_rejected','errors':[str(qa.get('reason',''))]},None
        try:
            obj={**seed,'new_evidence':candidate['round2_screen']['new_user_evidence'],'qa_updated':qa['qa_updated'],'qa_invariant':qa['qa_invariant'],'source_explanation':'Source-backed clause proposals prepared by builder; factual and derived claims require independent source audit and human review.'}
            row=preannotate.build_row(candidate,obj);row['source']['selected_new_evidence_json_pointer']=candidate['round2_screen']['new_user_evidence_json_pointer'];row['round2_candidate_type_hint']=candidate['round2_screen']['candidate_type_hint'];row['annotation_method']='builder-proposed source-backed clauses; qwen-plus QA; independent qwen-plus invariant and source audit'
            errors=pipeline.validate_material(candidate,row)+pipeline.validate_annotation(row)+round2.extra_checks(row)
        except Exception as e:errors=['invalid_output:'+type(e).__name__];row=None
        if errors:fail=errors;continue
        invariant=round2.api_call(sid,'seeded_invariant_semantic_check',round2.INV_PROMPT,{'invariant_spans':[x['text'] for x in row['gold_invariant_spans']],'question':row['qa_invariant']['question'],'answer':row['qa_invariant']['answer']},attempt)
        if not round2.accept_invariant_judgment(invariant,row['gold_invariant_spans']):fail=['invariant_semantic_check_failed_or_uncertain'];continue
        audit=round2.api_call(sid,'seeded_independent_source_audit',round2.AUDIT_PROMPT,{'old_source_turns':candidate['source'].get('old_source_turns',[]),'old_source_fields':candidate['source'].get('old_source_fields',[]),'new_user_evidence':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}},attempt)
        if not isinstance(audit,dict) or audit.get('verdict')!='yes':
            return {'id':sid,'candidate_type_hint':candidate['round2_screen']['candidate_type_hint'],'was_pilot':candidate['was_pilot'],'status':'semantic_reject','errors':['independent_source_audit_failed_or_uncertain'],'invariant_check':invariant,'source_audit':audit},None
        row['semantic_checks']={'invariant_qa':invariant,'source_audit':audit}
        return {'id':sid,'candidate_type_hint':candidate['round2_screen']['candidate_type_hint'],'was_pilot':candidate['was_pilot'],'status':'pending_manual_review','errors':[],'invariant_check':invariant,'source_audit':audit},row
    return {'id':sid,'candidate_type_hint':candidate['round2_screen']['candidate_type_hint'],'was_pilot':candidate['was_pilot'],'status':'validation_reject','errors':fail,'invariant_check':invariant,'source_audit':audit},None

def main():
    if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
    if (OUT/'seeded_results.jsonl').exists():raise SystemExit('Seeded trial already exists')
    candidates=preannotate.read(OUT/'candidates.jsonl');rows=[];results=[]
    if set(SEEDS)!={c['id'] for c in candidates}:raise ValueError('selection mismatch')
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for f in concurrent.futures.as_completed([pool.submit(process,c) for c in candidates]):
            result,row=f.result();results.append(result)
            if row:rows.append(row)
            print(result['id'],result['status'],result['errors'],flush=True)
    order={c['id']:i for i,c in enumerate(candidates)};results.sort(key=lambda x:order[x['id']]);rows.sort(key=lambda x:order[x['id']])
    if pipeline.validate_collection(rows):raise ValueError('duplicate')
    pipeline.write_rows(OUT/'seeded_results.jsonl',results);pipeline.write_rows(OUT/'seeded_preannotations.jsonl',rows)
    calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
    summary={'candidates':len(candidates),'suspected_C_candidates':4,'passed':len(rows),'types':dict(collections.Counter(r['scenario_type'] for r in rows)),'statuses':dict(collections.Counter(r['status'] for r in results)),'api_calls':len(calls),'successful_api_calls':sum(c['status']=='ok' for c in calls),'usage':usage,'estimated_cost_cny_undiscounted':round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6),'cost_assumptions':'Beijing qwen-plus non-thinking <=128k list prices; cache/discounts/free quota excluded; actual bill unknown','cost_source':'https://help.aliyun.com/zh/model-studio/qwen-plus','review_status':'pending_manual_review'}
    (OUT/'seeded_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':main()
