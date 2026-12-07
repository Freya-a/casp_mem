#!/usr/bin/env python3
"""Check that the HaluMem official QA belongs to the chosen changed fact."""
import concurrent.futures
import batch_build,preannotate
OUT=batch_build.OUT
PROMPT='''Check whether a HaluMem official question/answer is usable for this proposed update. Return JSON {"same_change":"yes|no|uncertain", "answer_supported":"yes|no|uncertain", "reason":"..."}. same_change=yes only when the official evidence's memory point is about the same PERSON and ATTRIBUTE as the old affected fact and new user utterance, and the official question actually tests that fact/change rather than a different topic. The official question may ask negatively or historically, so read it exactly. answer_supported=yes only when the complete official evidence supports the official answer as written; do not change the official answer. Do not infer unknown facts, conflate pay currencies, roles or subject, or ignore temporal scope. If either relationship is unclear, say uncertain. Return only JSON.'''

def accept_official(a):return isinstance(a,dict) and a.get('same_change')=='yes' and a.get('answer_supported')=='yes'

def run(row):
    s=row['source'];payload={'old_affected_clauses':[c['text'] for c in row['old_clauses'] if c['id'] in row['gold_affected_ids']],'new_user_utterance':row['new_evidence'],'official_qa':s['official_qa'],'original_memory_point':s['original_memory_point']}
    try:
        a=batch_build.api(row['id'],'halumem_official_qa_alignment',PROMPT,payload)
        return {'id':row['id'],'status':'accepted' if accept_official(a) else 'quarantined','reason':None if accept_official(a) else 'official_qa_alignment_uncertain_or_no','audit':a}
    except Exception as e:return {'id':row['id'],'status':'api_error','reason':str(e)}

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    sources={}
    for p in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if p.exists():
            for x in preannotate.read(p):sources[x['id']]=x
    old={x['id']:x for x in preannotate.read(OUT/'old_fact_decisions.jsonl')};done={}
    if (OUT/'halu_official_decisions.jsonl').exists():done={x['id']:x for x in preannotate.read(OUT/'halu_official_decisions.jsonl')}
    rows=[sources[sid]['row'] for sid,a in old.items() if a['status']=='accepted' and sid in sources and sources[sid]['status']=='accepted' and sources[sid]['row']['source']['dataset']=='HaluMem-Medium' and not batch_build.is_final_status(done.get(sid,{}).get('status'))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,r) for r in rows]):
            a=f.result();batch_build.append(OUT/'halu_official_decisions.jsonl',a);print('HALU_OFFICIAL',a['id'],a['status'],a.get('reason',''),flush=True)
if __name__=='__main__':main()
