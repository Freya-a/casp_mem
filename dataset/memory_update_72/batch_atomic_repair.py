#!/usr/bin/env python3
"""Narrow oversized persona invariants to a supported birth fact and re-audit."""
import collections,concurrent.futures,copy,re
import batch_build,pipeline,preannotate,round2,strict_audit,strict_recheck,qa_alignment,old_fact_audit,halu_official_audit
OUT=batch_build.OUT

def birth_fact(persona):
    name=re.search(r'\bName:\s*([^;]+)',persona);dob=re.search(r'\bBirth Date:\s*(\d{4}-\d{2}-\d{2})\b',persona)
    return (name.group(1).strip(),dob.group(1)) if name and dob else None

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    _,halu,_,users=batch_build.load_sources();candidates={x['id']:x for x in halu};decisions={x['id']:x for x in preannotate.read(OUT/'decisions.jsonl')};done=set()
    if (OUT/'atomic_repairs.jsonl').exists():done={x['id'] for x in preannotate.read(OUT/'atomic_repairs.jsonl')}
    # Cap repairs and keep one per user. These are reconstructed persona facts,
    # not a claim that they occurred in one original memory sentence.
    choices=[];seen=set()
    for sid,d in sorted(decisions.items()):
        if sid in done or d.get('status')!='accepted' or sid not in candidates:continue
        row=d['row'];s=row['source'];uid=s['source_record_id'];clauses=row['old_clauses'];affected=row['gold_affected_ids'];unaffected=[c for c in clauses if c['id'] not in affected]
        if uid in seen or len(affected)!=1 or len(unaffected)!=1 or not (batch_build.overloaded_clause(unaffected[0]['text']) or batch_build.time_sensitive_invariant(row)):continue
        if sid in qa_alignment.MANUAL_HOLDS or batch_build.pref_coexistence_risk(row) or batch_build.monetary_amount_mislabeled_b(row) or batch_build.new_fact_leak_risk(row['qa_updated']['question'],row['new_evidence'],row['old_memory']) or round2.extra_checks(row):continue
        persona=next((x['text'] for x in s.get('old_source_fields',[]) if x.get('json_pointer')=='/persona_info'),'');fact=birth_fact(persona)
        if not fact:continue
        seen.add(uid);choices.append((candidates[sid],row,fact))
        if len(choices)>=6:break
    def process(item):
        c,old,(name,dob)=item;sid=c['id'];direct=next(x['text'] for x in old['old_clauses'] if x['id'] in old['gold_affected_ids']);obj={'scenario_type':old['scenario_type'],'old_clause_texts':[direct,f'{name} was born on {dob}.'],'affected_clause_numbers':[1],'new_evidence':old['new_evidence'],'qa_updated':old['qa_updated'],'qa_invariant':{'question':f'What is {name}\'s date of birth?','answer':dob},'source_explanation':old.get('annotation_note','')}
        row=preannotate.build_row(c,obj);row['source']['selected_new_evidence_json_pointer']=old['source']['selected_new_evidence_json_pointer'];row['annotation_method']='builder narrowed overlong persona invariant to source-supported birth date; all model and mechanical checks rerun';row['atomic_invariant_revision']={'original_invariant_spans':old['gold_invariant_spans'],'source_json_pointer':'/persona_info','reason':'replace multiple volatile attributes in one clause with one independently sourced stable fact'}
        doc=users[c['source']['dataset_line_one_based']-1];d=batch_build.run_candidate(c,doc,row);stages=[('decision',d)]
        if d['status']!='accepted':return {'id':sid,'status':'quarantined','stage':'initial','detail':d}
        row=d['row'];strict=strict_audit.run(row);stages.append(('strict',strict))
        if strict['status']=='quarantined' and isinstance(strict.get('audit'),dict) and strict['audit'].get('verdict')=='yes':strict=strict_recheck.run(row);stages.append(('strict',strict))
        if strict['status']!='accepted':return {'id':sid,'status':'quarantined','stage':'strict','detail':strict}
        for label,fn in [('qa',qa_alignment.run),('old',old_fact_audit.run),('official',halu_official_audit.run)]:
            result=fn(row);stages.append((label,result))
            if result['status']!='accepted':return {'id':sid,'status':'quarantined','stage':label,'detail':result}
        paths={'decision':'decisions.jsonl','strict':'strict_decisions.jsonl','qa':'qa_alignment.jsonl','old':'old_fact_decisions.jsonl','official':'halu_official_decisions.jsonl'}
        for label,record in stages:batch_build.append(OUT/paths[label],record)
        return {'id':sid,'status':'accepted','atomic_invariant_revision':row['atomic_invariant_revision']}
    with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(process,x) for x in choices]):
            result=f.result();batch_build.append(OUT/'atomic_repairs.jsonl',result);print('ATOMIC_REPAIR',result['id'],result['status'],result.get('stage',''),flush=True)
    print('ATOMIC_REPAIR_ATTEMPTED',len(choices),flush=True)
if __name__=='__main__':main()
