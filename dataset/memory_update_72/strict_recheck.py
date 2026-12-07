#!/usr/bin/env python3
"""Recheck contradictory strict verdicts with positive, unambiguous field names."""
import concurrent.futures
import batch_build,preannotate,strict_audit
OUT=batch_build.OUT
PROMPT='''Independently verify this proposed update, checking source text against old clauses, new user utterance, and both QAs. Return ONLY JSON with these fields: {"verdict":"yes|no|uncertain", "correct_type":"A|B|C|uncertain", "old_fact_quote":"exact verbatim substring from an old source field", "new_fact_quote":"exact verbatim substring of new user utterance", "invariant_quote":"exact verbatim substring from an old source field", "mutually_exclusive":"yes|no|uncertain", "question_neutral":"yes|no|uncertain", "preference_safe":"yes|no|not_applicable|uncertain", "reason":"..."}.
Definitions: mutually_exclusive=yes only if the old affected assertion, with every qualifier faithfully preserved, cannot still hold as a current fact given the new statement about the same subject, attribute and scope. Example: three places visited RECENTLY and four visited SO FAR can coexist, so answer no; previous past move and later past move can coexist, answer no; ideas, interests and different preferences may coexist, answer no unless explicitly incompatible. Use uncertain for any ambiguity. Do not invent missing dates, locations, units, exclusivity, intentions, preferences, or causal links.
question_neutral=yes only if qa_updated.question does not reveal any new value or give away the answer, including indirectly; ask yourself whether a reader could answer without the new memory. It is no when the question includes any updated number, item, date, state, or describes the change as a premise. preference_safe=not_applicable for non-attitude cases; for attitudes/preferences use yes ONLY if evidence clearly invalidates the old preference for precisely the same object, not just adds or shifts focus to another. Otherwise no or uncertain.
Old and invariant quotes MUST come from actual OLD source text, not the proposed annotation or the new utterance. New quote MUST be an exact substring of the one provided new user utterance. The invariant QA answer must follow from the invariant text alone. The updated QA answer must follow from the new utterance with no unsupported data. correct_type: B for changes in frequency, time, day, duration, or attitude; A for ordinary categorical/numeric replacement with no affected derived relation; C when TWO affected old clauses separately state a direct fact and its logically necessary derived relationship, and the new utterance falsifies BOTH, plus a separate invariant. Do not change C to A if the annotated affected relation meets these conditions. Verdict yes only if ALL facts are source supported, mutually_exclusive=yes, question_neutral=yes, preference_safe is yes/not_applicable, type matches, and all answers are supported. Do not force quotas.'''
PROMPT+=''' For example, when the source says "Name: Jane; Birth Date: 1980-04-20;", the exact invariant_quote is "Birth Date: 1980-04-20", NOT the paraphrase "Jane was born on 1980-04-20". Your quotes must copy characters from the source exactly. For a non-preference update the only correct preference_safe value is "not_applicable". A neutral question asking "How many?" without specifying the new number is question_neutral=yes.'''

def check_positive(result,row):
    if not isinstance(result,dict):return ['missing_audit']
    source=row['source'];old=[x.get('text','') for x in source.get('old_source_turns',[])+source.get('old_source_fields',[])];new=[row['new_evidence']];errors=[]
    for k,hay in [('old_fact_quote',old),('new_fact_quote',new),('invariant_quote',old)]:
        q=result.get(k)
        if not isinstance(q,str) or len(q.strip())<3 or not any(q in x for x in hay):errors.append('unverifiable_'+k)
    if result.get('verdict')!='yes':errors.append('verdict_not_yes')
    if result.get('correct_type')!=row['scenario_type']:errors.append('type_mismatch')
    if result.get('mutually_exclusive')!='yes':errors.append('not_confirmed_mutually_exclusive')
    if result.get('question_neutral')!='yes':errors.append('question_not_confirmed_neutral')
    if result.get('preference_safe') not in ('yes','not_applicable'):errors.append('preference_not_confirmed_safe')
    return errors

def run(row):
    s=row['source'];payload={'old_source_turns':s.get('old_source_turns',[]),'old_source_fields':s.get('old_source_fields',[]),'new_user_utterance':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}}
    try:
        audit=batch_build.api(row['id'],'independent_strict_recheck',PROMPT,payload);errors=check_positive(audit,row)
        return {'id':row['id'],'status':'accepted' if not errors else 'quarantined','reason':'positive_scope_recheck' if errors else None,'errors':errors,'audit':audit,'row':row}
    except Exception as e:return {'id':row['id'],'status':'api_error','reason':str(e),'row':row}

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    current={x['id']:x for x in preannotate.read(OUT/'strict_decisions.jsonl')}
    candidates=[x for x in current.values() if x.get('status')=='quarantined' and isinstance(x.get('audit'),dict) and x['audit'].get('verdict')=='yes']
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,x['row']) for x in candidates]):
            r=f.result();batch_build.append(OUT/'strict_decisions.jsonl',r);print('RECHECK',r['id'],r['status'],r.get('errors',''),flush=True)
if __name__=='__main__':main()
