#!/usr/bin/env python3
"""Try remaining HaluMem candidates against the strict gate, balanced by user."""
import collections,concurrent.futures,json
import batch_build,pipeline,preannotate,strict_audit,strict_recheck,qa_alignment,old_fact_audit,halu_official_audit
OUT=batch_build.OUT

def next_candidate(candidates,processed,used_sessions):
    for c in candidates:
        session=c['source']['memory_point_json_pointer'].split('/')[2]
        if c['id'] not in processed and session not in used_sessions:return c
    return None

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    _,halu,_,docs=batch_build.load_sources();byuser=collections.defaultdict(list)
    for c in halu:byuser[c['source']['dataset_line_one_based']].append(c)
    decisions={x['id']:x for x in preannotate.read(OUT/'decisions.jsonl')};strict={x['id']:x for x in preannotate.read(OUT/'strict_decisions.jsonl')}
    qa={x['id']:x for x in preannotate.read(OUT/'qa_alignment.jsonl')};old={x['id']:x for x in preannotate.read(OUT/'old_fact_decisions.jsonl')}
    official={x['id']:x for x in preannotate.read(OUT/'halu_official_decisions.jsonl')}
    def eligible():
        rows=[x['row'] for sid,x in strict.items() if x['status']=='accepted' and x['row']['source']['dataset']=='HaluMem-Medium' and qa.get(sid,{}).get('status')=='accepted' and old.get(sid,{}).get('status')=='accepted' and official.get(sid,{}).get('status')=='accepted']
        out=[];seen=set()
        for row in sorted(rows,key=lambda r:(r['scenario_type']!='B',r['id'])):
            if row['id'] in qa_alignment.MANUAL_HOLDS:continue
            if batch_build.pref_coexistence_risk(row) or batch_build.new_fact_leak_risk(row['qa_updated']['question'],row['new_evidence'],row['old_memory']) or any(batch_build.overloaded_clause(c['text']) for c in row['old_clauses']) or batch_build.time_sensitive_invariant(row) or batch_build.monetary_amount_mislabeled_b(row):continue
            if any(batch_build.internal_metadata_question(row[k]['question']) for k in ('qa_updated','qa_invariant')):continue
            if batch_build.has_intervening_official_update(docs[row['source']['dataset_line_one_based']-1],row['source']):continue
            event=(row['source']['source_record_id'],row['source']['memory_point_json_pointer'].split('/')[2])
            if event not in seen:seen.add(event);out.append(row)
        return out
    for target in (3,60):
        while True:
            passed=eligible()
            if len(passed)>=60:break
            counts=collections.Counter(x['source']['dataset_line_one_based'] for x in passed);chosen=[]
            for u in range(1,21):
                if counts[u]>=target:continue
                used={x['source']['memory_point_json_pointer'].split('/')[2] for x in passed if x['source']['dataset_line_one_based']==u}
                c=next_candidate(byuser[u],set(decisions),used)
                if c:chosen.append(c)
            if not chosen:break
            new=[]
            with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                for f in concurrent.futures.as_completed([pool.submit(batch_build.run_candidate,c,docs[c['source']['dataset_line_one_based']-1]) for c in chosen]):
                    r=f.result();decisions[r['id']]=r;batch_build.append(OUT/'decisions.jsonl',r)
                    if r['status']=='accepted':new.append(r['row'])
                    print('REFILL',r['id'],r['status'],r.get('reason',''),flush=True)
            if new:
                strict_rows=[];recheck_rows=[]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(strict_audit.run,r) for r in new]):
                        x=f.result();strict[x['id']]=x;batch_build.append(OUT/'strict_decisions.jsonl',x);print('REFILL_STRICT',x['id'],x['status'],flush=True)
                        if x['status']=='accepted':strict_rows.append(x['row'])
                        elif x['status']=='quarantined' and isinstance(x.get('audit'),dict) and x['audit'].get('verdict')=='yes':recheck_rows.append(x['row'])
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(strict_recheck.run,r) for r in recheck_rows]):
                        x=f.result();strict[x['id']]=x;batch_build.append(OUT/'strict_decisions.jsonl',x);print('REFILL_RECHECK',x['id'],x['status'],flush=True)
                        if x['status']=='accepted':strict_rows.append(x['row'])
                qa_rows=[]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(qa_alignment.run,r) for r in strict_rows]):
                        x=f.result();qa[x['id']]=x;batch_build.append(OUT/'qa_alignment.jsonl',x)
                        if x['status']=='accepted':qa_rows.append(decisions[x['id']]['row'])
                official_rows=[]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(old_fact_audit.run,r) for r in qa_rows]):
                        x=f.result();old[x['id']]=x;batch_build.append(OUT/'old_fact_decisions.jsonl',x);print('REFILL_OLD',x['id'],x['status'],flush=True)
                        if x['status']=='accepted':official_rows.append(decisions[x['id']]['row'])
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(halu_official_audit.run,r) for r in official_rows]):
                        x=f.result();official[x['id']]=x;batch_build.append(OUT/'halu_official_decisions.jsonl',x);print('REFILL_HALU_OFFICIAL',x['id'],x['status'],flush=True)
            if any(decisions[c['id']]['status']=='api_error' for c in chosen):print('API error, stopping refill',flush=True);return
            passed=eligible();print('REFILL_PROGRESS',len(passed),dict(collections.Counter(x['source']['dataset_line_one_based'] for x in passed)),flush=True)
        if len(eligible())>=60:break
if __name__=='__main__':main()
