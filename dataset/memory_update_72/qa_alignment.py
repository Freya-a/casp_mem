#!/usr/bin/env python3
"""Independently ensure updated QA tests the actual changed fact and official LME target."""
import concurrent.futures,re
import batch_build,preannotate
OUT=batch_build.OUT
PROMPT='''Audit ONLY whether the proposed updated QA actually evaluates the changed fact. Return JSON {"targets_changed_fact":"yes|no|uncertain", "answer_matches_new":"yes|no|uncertain", "question_neutral":"yes|no|uncertain", "official_qa_same_update":"yes|no|uncertain|not_applicable", "reason":"..."}.
The OLD affected fact is obsolete/current-before-update. The NEW user utterance is the only source for the updated answer. targets_changed_fact=yes only if qa_updated asks about the changed attribute in its NEW state, not why the user changed, not about the old value, not some unrelated state, not a date added from metadata, and not a past historical event. answer_matches_new=yes only when the answer is fully and directly supported by the new utterance and actually reflects the new value; no outside assumption. question_neutral=yes only when the question does not reveal or presuppose the actual new fact/value. 
For LongMemEval, official_qa_same_update=yes only if the original official question asks about the SAME entity and SAME changed attribute and its original reference answer is correct given the new user utterance; unrelated questions, historical-only questions or answers requiring other sessions are no or uncertain. Example: if official question is "Which company does Rachel work for?" but the proposed update/QA is about a guitar, answer no. For HaluMem official_qa_same_update=not_applicable. Be conservative; any ambiguity is uncertain. Return JSON only.'''
PROMPT+=''' For a valid C case only, the proposed updated QA may ask about a necessary derived relation while the official question asks the underlying direct fact; regard these as the same underlying update if the official reference is also supported by the new utterance.'''
MANUAL_HOLDS={'lme-6aeb4375':'old count qualified as recently, new count as so far; both may coexist','lme-830ce83f':'past relocation to Chicago and later suburban move can both be true; suburban location is not necessarily outside Chicago','lme-9ea5eabc':'old evidence says a recent Hawaii trip, not necessarily the most recent','halu-15-020-001':'preference for matcha and preference for regular green tea can coexist','halu-06-051-000':'a positive experience with one rodent does not prove the old generalized dislike is gone','halu-01-058-000':'being drawn to other drinks does not establish that the earlier tea preference has ended','halu-18-033-000':'preferring interactive cats does not necessarily invalidate liking independent cats'}
MANUAL_HOLDS['lme-41698283']='the user calls the lens new, but the selected utterance does not establish that it was purchased'

def historical_only(q):
    q=q.lower()
    return bool(re.search(r'\b(?:previously|previous|formerly|earlier|originally|before|used to|prior to|initially)\b',q) and not re.search(r'\b(?:now|current|currently|today|new|after)\b',q))

def audit_errors(audit,is_long):
    if not isinstance(audit,dict):return ['missing_qa_audit']
    errors=[]
    for k in ('targets_changed_fact','answer_matches_new','question_neutral'):
        if audit.get(k)!='yes':errors.append(k+'_not_yes')
    if is_long and audit.get('official_qa_same_update')!='yes':errors.append('official_qa_not_same_update')
    if not is_long and audit.get('official_qa_same_update')!='not_applicable':errors.append('unexpected_halumem_official_alignment')
    return errors

def run(row):
    sid=row['id'];q=row['qa_updated']['question'];is_long=row['source']['dataset'].startswith('LongMemEval')
    if sid in MANUAL_HOLDS:return {'id':sid,'status':'quarantined','reason':'manual_scope_or_preference_hold','detail':MANUAL_HOLDS[sid]}
    if historical_only(q):return {'id':sid,'status':'quarantined','reason':'updated_qa_asks_only_old_state'}
    source=row['source'];payload={'old_affected_clauses':[c['text'] for c in row['old_clauses'] if c['id'] in row['gold_affected_ids']],'new_user_utterance':row['new_evidence'],'qa_updated':row['qa_updated'],'dataset':source['dataset']}
    if is_long:payload['official_qa']=source['official_qa']
    try:
        a=batch_build.api(sid,'updated_qa_alignment',PROMPT,payload);errs=audit_errors(a,is_long)
        return {'id':sid,'status':'accepted' if not errs else 'quarantined','reason':'updated_qa_alignment' if errs else None,'errors':errs,'audit':a}
    except Exception as e:return {'id':sid,'status':'api_error','reason':str(e)}

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    source={}
    for p in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if p.exists():
            for x in preannotate.read(p):source[x['id']]=x
    strict={x['id']:x for x in preannotate.read(OUT/'strict_decisions.jsonl')}
    done={}
    if (OUT/'qa_alignment.jsonl').exists():done={x['id']:x for x in preannotate.read(OUT/'qa_alignment.jsonl')}
    rows=[source[k]['row'] for k,v in strict.items() if v['status']=='accepted' and k in source and source[k]['status']=='accepted' and not batch_build.is_final_status(done.get(k,{}).get('status'))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,row) for row in rows]):
            a=f.result();batch_build.append(OUT/'qa_alignment.jsonl',a);print('QA_AUDIT',a['id'],a['status'],a.get('errors',a.get('reason','')),flush=True)
if __name__=='__main__':main()
