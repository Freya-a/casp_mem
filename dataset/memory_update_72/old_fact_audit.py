#!/usr/bin/env python3
"""Blind old-source-only entailment check for every proposed old clause."""
import concurrent.futures
import batch_build,preannotate
OUT=batch_build.OUT
PROMPT='''You are an evidence entailment checker. You receive ONLY old source text and proposed old memory clauses; you do not know the new evidence. Check EACH clause independently. Return JSON {"claims":[{"id":"c1","supported":"yes|no|uncertain","quotes":["exact verbatim contiguous substring from old source"],"reason":"..."}, ...]}. Include exactly one item per clause, same IDs. Say supported=yes only if the ENTIRE clause, including person, event, date, location, quantities, scope and qualifiers, is explicitly stated or follows with logical necessity from the old source. A quote must appear exactly in one old source field, not be a paraphrase. A question, hope, plan or hypothetical is not a completed event. Buying something on January 15 does NOT mean it arrived on January 15. A recent example does not imply all-time counts. A name or date must refer to the correct person. For a C derived relationship only, a logically necessary mathematical or comparison inference from complete quoted premises is allowed; include all needed exact source quotations. For all other ambiguous or missing facts use no/uncertain. Do NOT assume a proposed fact is true because it appears in a memory clause. Return JSON only.'''

def check_claims(result,row):
    claims=result.get('claims') if isinstance(result,dict) else None
    if not isinstance(claims,list):return ['missing_claims']
    source=row['source'];texts=[x.get('text','') for x in source.get('old_source_turns',[])+source.get('old_source_fields',[])];errors=[]
    ids=[c['id'] for c in row['old_clauses']];got=[x.get('id') for x in claims if isinstance(x,dict)]
    if len(got)!=len(ids) or set(got)!=set(ids) or len(set(got))!=len(got):return ['claim_id_mismatch']
    for claim in claims:
        cid=claim['id'];quotes=claim.get('quotes')
        if claim.get('supported')!='yes':errors.append('unsupported_'+cid);continue
        if not isinstance(quotes,list) or not quotes or any(not isinstance(q,str) or len(q.strip())<3 or not any(q in text for text in texts) for q in quotes):errors.append('invalid_source_quote_'+cid)
    return errors

def run(row):
    s=row['source'];payload={'old_source_turns':s.get('old_source_turns',[]),'old_source_fields':s.get('old_source_fields',[]),'scenario_type':row['scenario_type'],'clauses':row['old_clauses']}
    try:
        result=batch_build.api(row['id'],'old_facts_entailment',PROMPT,payload);errors=check_claims(result,row)
        return {'id':row['id'],'status':'accepted' if not errors else 'quarantined','reason':'old_fact_not_proven' if errors else None,'errors':errors,'audit':result}
    except Exception as e:return {'id':row['id'],'status':'api_error','reason':str(e)}

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    src={}
    for p in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if p.exists():
            for x in preannotate.read(p):src[x['id']]=x
    qa={x['id']:x for x in preannotate.read(OUT/'qa_alignment.jsonl')}
    done={}
    if (OUT/'old_fact_decisions.jsonl').exists():done={x['id']:x for x in preannotate.read(OUT/'old_fact_decisions.jsonl')}
    rows=[src[sid]['row'] for sid,a in qa.items() if a['status']=='accepted' and sid in src and src[sid]['status']=='accepted' and not batch_build.is_final_status(done.get(sid,{}).get('status'))]
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run,r) for r in rows]):
            x=f.result();batch_build.append(OUT/'old_fact_decisions.jsonl',x);print('OLD_AUDIT',x['id'],x['status'],x.get('errors',x.get('reason','')),flush=True)
if __name__=='__main__':main()
