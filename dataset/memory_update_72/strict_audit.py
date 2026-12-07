#!/usr/bin/env python3
"""Adversarial consistency gate for source-scope, coexisting facts and leakage."""
import collections, concurrent.futures, json, re
from pathlib import Path
import batch_build,pipeline,preannotate

OUT=batch_build.OUT
PROMPT='''You are an independent adversarial reviewer for a high-quality dataset. Test whether the proposed local memory update can be wrong; be conservative. Return ONLY JSON: {"verdict":"yes|no|uncertain","correct_type":"A|B|C|uncertain","old_fact_quote":"exact contiguous quote from an old source field","new_fact_quote":"exact contiguous quote from new_user_utterance","invariant_quote":"exact contiguous quote from an old source field","old_fact_may_still_hold":true|false,"new_value_exposed_in_question":true|false,"preference_coexistence_possible":true|false,"reason":"..."}.
A YES requires every one of these: old quote explicitly supports the old affected fact with all qualifiers (e.g. recently vs lifetime, plan vs completed, person, place, date, frequency, units, and subject); the new user quote actually contradicts the SAME scoped old fact as a current assertion; an old statement about history is allowed to remain historically true, but its OLD CURRENT assertion cannot remain true under the new evidence; one-off events and recurring habits can coexist unless explicit same event or direct correction; city and suburb may overlap unless explicit conflict; old 3 restaurants recently and new 4 restaurants ever can both be true, and thus do NOT constitute a valid update; preferences may coexist unless user directly rejects old preference for same object. If there is any possibility the unqualified old current fact still holds, or any missing qualifier / unsupported inference, set old_fact_may_still_hold true and verdict no/uncertain. The invariant source quote must support the actual invariant clause and QA unambiguously. The question must NOT contain the updated fact/value or provide clues that reveal its answer. Answer must be supported by the new quote. All new evidence is exclusively the provided user utterance. Strict classification: A direct non-temporal numeric/object/role replacement; B any change in frequency, weekday, time, duration or attitude/preferences, irrespective of numeric form; C only when changing a fact also invalidates a logically necessary separately stated relation, with at least one unaffected fact. Historical change in counts or job title alone is A, not B. A model-produced source annotation or official question is not user evidence. An estimated current quality or interested exploration is not an explicit replacement. Return uncertain if missing source evidence, if ambiguity exists or if unable to quote each fact. NEVER change type to satisfy a target.'''

def strict_result_errors(result,row):
    if not isinstance(result,dict):return ['audit_missing']
    errors=[];src=row.get('source',{});old=[x.get('text','') for x in src.get('old_source_turns',[])+src.get('old_source_fields',[])];new=row.get('new_evidence','')
    for key,texts in [('old_fact_quote',old),('new_fact_quote',[new]),('invariant_quote',old)]:
        q=result.get(key)
        if not isinstance(q,str) or len(q.strip())<3 or not any(q in text for text in texts):errors.append('unverifiable_'+key)
    if result.get('verdict')!='yes':errors.append('strict_verdict_not_yes')
    for k in ('old_fact_may_still_hold','new_value_exposed_in_question','preference_coexistence_possible'):
        if result.get(k) is not False:errors.append(k)
    if row.get('scenario_type') and result.get('correct_type')!=row['scenario_type']:errors.append('strict_classification_mismatch')
    return errors

def run(row):
    source=row['source'];payload={'old_source_turns':source.get('old_source_turns',[]),'old_source_fields':source.get('old_source_fields',[]),'new_user_utterance':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}}
    try:
        verdict=batch_build.api(row['id'],'adversarial_scope_audit',PROMPT,payload);errs=strict_result_errors(verdict,row)
        return {'id':row['id'],'status':'accepted' if not errs else 'quarantined','reason':'strict_scope_audit' if errs else None,'errors':errs,'audit':verdict,'row':row}
    except Exception as e:return {'id':row['id'],'status':'api_error','reason':str(e),'row':row}

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    latest={}
    for path in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if path.exists():
            for x in preannotate.read(path):latest[x['id']]=x
    targets=[x['row'] for x in latest.values() if x.get('status')=='accepted']
    done={}
    if (OUT/'strict_decisions.jsonl').exists():
        for x in preannotate.read(OUT/'strict_decisions.jsonl'):done[x['id']]=x
    pending=[r for r in targets if not batch_build.is_final_status(done.get(r['id'],{}).get('status'))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,r) for r in pending]):
            x=f.result();batch_build.append(OUT/'strict_decisions.jsonl',x);done[x['id']]=x;print(x['id'],x['status'],x.get('errors',''),flush=True)
    print('STRICT',dict(collections.Counter(x['status'] for x in done.values())),flush=True)
if __name__=='__main__':main()
