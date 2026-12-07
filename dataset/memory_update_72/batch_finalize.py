#!/usr/bin/env python3
"""Materialize only independently audited records; preserve all exclusions."""
import collections, copy, json, re
from pathlib import Path
import batch_build,pipeline,preannotate,round2,strict_audit,qa_alignment,old_fact_audit,halu_official_audit
HERE=Path(__file__).resolve().parent;OUT=batch_build.OUT

def balanced_halu(rows,limit):
    groups=collections.defaultdict(list)
    for r in rows:groups[r['source']['source_record_id']].append(r)
    for group in groups.values():group.sort(key=lambda r:(r.get('scenario_type')!='B',r['id']))
    out=[]
    while len(out)<limit:
        progress=False
        for user in sorted(groups):
            if groups[user] and len(out)<limit:out.append(groups[user].pop(0));progress=True
        if not progress:break
    return out

def final_checks(row,docs):
    errors=pipeline.validate_annotation(row)+round2.extra_checks(row)
    ptr=row['source'].get('selected_new_evidence_json_pointer');src=row['source'];doc=docs[src['source_file']]
    if src['dataset']=='HaluMem-Medium':doc=doc[src['dataset_line_one_based']-1]
    try:
        if round2.verified_user_quote(doc,ptr,row['new_evidence'])!=row['new_evidence']:errors.append('source_user_quote_mismatch')
        if src['dataset']=='HaluMem-Medium':
            official=pipeline.resolve_pointer(doc,src['official_question_json_pointer'])
            qa=src['official_qa']
            if official!=qa['original_question'] or official['evidence']!=qa['evidence'] or qa['key_memory_points']!=[x['memory_content'] for x in official['evidence']]:errors.append('official_qa_mismatch')
        else:
            rec=pipeline.resolve_pointer(doc,src['record_json_pointer']);qa=src['official_qa']
            if rec['question_id']!=src['source_record_id'] or rec['question']!=qa['question'] or rec['answer']!=qa['answer']:errors.append('long_official_qa_mismatch')
    except Exception as e:errors.append('source_pointer_failure:'+type(e).__name__)
    if batch_build.answer_leaks(row['qa_updated']['question'],row['qa_updated']['answer']):errors.append('question_leak')
    if batch_build.new_fact_leak_risk(row['qa_updated']['question'],row['new_evidence'],row['old_memory']):errors.append('question_reveals_new_number')
    if any(batch_build.overloaded_clause(c['text']) for c in row['old_clauses']):errors.append('overloaded_compound_clause')
    if batch_build.time_sensitive_invariant(row):errors.append('time_sensitive_age_invariant')
    if batch_build.monetary_amount_mislabeled_b(row):errors.append('money_amount_mislabeled_B')
    if any(batch_build.internal_metadata_question(row[k]['question']) for k in ('qa_updated','qa_invariant')):errors.append('question_mentions_internal_source_metadata')
    if batch_build.pref_coexistence_risk(row):errors.append('potential_coexisting_preferences')
    if src['dataset']=='HaluMem-Medium' and batch_build.has_intervening_official_update(doc,src):errors.append('intervening_update_before_official_question')
    if not round2.accept_invariant_judgment(row['batch_checks']['invariant_qa'],row['gold_invariant_spans']):errors.append('invalid_invariant_judgment')
    if not batch_build.accept_consistency(row['batch_checks']['consistency']):errors.append('invalid_consistency_judgment')
    return errors

def main():
    # Verify inputs are the exact files used during CPU discovery.
    hashes=json.loads((HERE/'candidates/screen_stats.json').read_text())['source_sha256'];extra=json.loads((HERE/'candidates/longmemeval_additional_stats.json').read_text());hashes[extra['source_file']]=extra['source_sha256']
    for path,expected in hashes.items():
        if pipeline.digest(pipeline.ROOT/path)!=expected:raise ValueError('source hash changed: '+path)
    docs={pipeline.LONG:json.loads((pipeline.ROOT/pipeline.LONG).read_text()),extra['source_file']:json.loads((pipeline.ROOT/extra['source_file']).read_text()),pipeline.HALU:preannotate.read(pipeline.ROOT/pipeline.HALU)}
    decisions={}
    for path in (OUT/'decisions.jsonl',OUT/'extra_decisions.jsonl'):
        if path.exists():
            for d in preannotate.read(path):decisions[d['id']]=d
    strict={}
    if (OUT/'strict_decisions.jsonl').exists():
        for d in preannotate.read(OUT/'strict_decisions.jsonl'):strict[d['id']]=d
    qa_checks={}
    if (OUT/'qa_alignment.jsonl').exists():qa_checks={d['id']:d for d in preannotate.read(OUT/'qa_alignment.jsonl')}
    old_checks={}
    if (OUT/'old_fact_decisions.jsonl').exists():old_checks={d['id']:d for d in preannotate.read(OUT/'old_fact_decisions.jsonl')}
    halu_checks={}
    if (OUT/'halu_official_decisions.jsonl').exists():halu_checks={d['id']:d for d in preannotate.read(OUT/'halu_official_decisions.jsonl')}
    trials={x['id'] for x in preannotate.read(HERE/'round2/candidates.jsonl')};trial1={x['id'] for x in preannotate.read(HERE/'candidates/trial_selection.jsonl')}
    pilot_refs={x['id']:x.get('pilot_id') for x in preannotate.read(HERE/'candidates/longmemeval.jsonl')+preannotate.read(HERE/'candidates/halumem.jsonl') if x.get('was_pilot')}
    for filename in ('halumem_additional.jsonl','halumem_similar_evidence.jsonl'):
        path=HERE/'candidates'/filename
        if path.exists():pilot_refs.update({x['id']:x.get('pilot_id') for x in preannotate.read(path) if x.get('was_pilot')})
    valid=[];quarantine=[];api_errors=[];seen=set();source_sessions=set()
    ordered=sorted(decisions.items(),key=lambda pair:(not (pair[1].get('status')=='accepted' and pair[1].get('row',{}).get('scenario_type')=='B'),pair[0]))
    for sid,decision in ordered:
        if sid in qa_alignment.MANUAL_HOLDS:
            quarantine.append({'id':sid,'status':'quarantined','reason':'manual_scope_or_preference_hold','detail':qa_alignment.MANUAL_HOLDS[sid],'prior_decision':decision});continue
        if decision.get('status')!='accepted':
            if decision.get('status')=='api_error':api_errors.append(decision)
            else:quarantine.append(decision)
            continue
        gate=strict.get(sid)
        if not gate or gate.get('status')!='accepted':
            quarantine.append({'id':sid,'status':'quarantined','reason':'strict_audit_'+(gate.get('status','missing') if gate else 'missing'),'detail':gate,'proposed_row':decision['row']});continue
        row=copy.deepcopy(decision['row']);row['batch_checks']['strict_scope_audit']=gate['audit']
        qagate=qa_checks.get(sid)
        if not qagate or qagate.get('status')!='accepted':
            quarantine.append({'id':sid,'status':'quarantined','reason':'qa_alignment_'+(qagate.get('status','missing') if qagate else 'missing'),'detail':qagate,'proposed_row':row});continue
        oldgate=old_checks.get(sid)
        if not oldgate or oldgate.get('status')!='accepted' or old_fact_audit.check_claims(oldgate.get('audit'),row):
            quarantine.append({'id':sid,'status':'quarantined','reason':'old_fact_entailment_'+(oldgate.get('status','missing') if oldgate else 'missing'),'detail':oldgate,'proposed_row':row});continue
        row['batch_checks']['qa_alignment']=qagate['audit'];row['batch_checks']['old_fact_entailment']=oldgate['audit']
        if row['source']['dataset']=='HaluMem-Medium':
            hgate=halu_checks.get(sid)
            if not hgate or hgate.get('status')!='accepted' or not halu_official_audit.accept_official(hgate.get('audit')):
                quarantine.append({'id':sid,'status':'quarantined','reason':'halumem_official_qa_alignment_'+(hgate.get('status','missing') if hgate else 'missing'),'detail':hgate,'proposed_row':row});continue
            row['batch_checks']['halumem_official_qa_alignment']=hgate['audit']
        errs=final_checks(row,docs)
        if errs:quarantine.append({'id':sid,'status':'quarantined','reason':'final_validation_failure','detail':errs,'proposed_row':row});continue
        old=re.sub(r'\s+',' ',row['old_memory']).casefold().strip();new=re.sub(r'\s+',' ',row['new_evidence']).casefold().strip();fingerprint=(old,new)
        if fingerprint in seen:quarantine.append({'id':sid,'status':'quarantined','reason':'duplicate_memory_and_evidence','proposed_row':row});continue
        if row['source']['dataset']=='HaluMem-Medium':
            event=(row['source']['source_record_id'],row['source']['memory_point_json_pointer'].split('/')[2])
            if event in source_sessions:quarantine.append({'id':sid,'status':'quarantined','reason':'duplicate_halu_user_session','proposed_row':row});continue
            source_sessions.add(event)
        seen.add(fingerprint);row['was_trial']=sid in trials or sid in trial1
        if row.get('was_pilot'):row['pilot_id']=pilot_refs.get(sid)
        if row['source']['dataset'].startswith('LongMemEval'):
            row['source']['original_dataset_label']=row['source']['dataset'];row['source']['dataset']='LongMemEval'
        valid.append(row)
    l=[r for r in valid if r['source']['dataset']=='LongMemEval'];h=[r for r in valid if r['source']['dataset']=='HaluMem-Medium']
    # Prior trial C rows are not privileged beyond already passing the same gates.
    l.sort(key=lambda r:r['id']);h.sort(key=lambda r:r['id']);selected_l=l[:60];selected_h=balanced_halu(h,60);rows=selected_l+selected_h
    if pipeline.validate_collection(rows):raise ValueError('duplicate annotation or source ID')
    chosen={x['id'] for x in rows};reserve=[x for x in valid if x['id'] not in chosen]
    pipeline.write_rows(HERE/'benchmark.jsonl',rows);pipeline.write_rows(HERE/'quarantine.jsonl',quarantine);pipeline.write_rows(OUT/'reserve.jsonl',reserve);pipeline.write_rows(OUT/'api_errors_final.jsonl',api_errors)
    calls=preannotate.read(OUT/'calls.jsonl');usage={k:sum((x.get('usage') or {}).get(k,0) or 0 for x in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')};groups={}
    for name,data in [('LongMemEval',selected_l),('HaluMem-Medium',selected_h),('overall',rows)]:groups[name]={'total':len(data),'types':{t:sum(r['scenario_type']==t for r in data) for t in 'ABC'}}
    user_count=collections.Counter(r['source']['source_record_id'] for r in selected_h)
    target_met=len(selected_l)==60 and len(selected_h)==60
    stats={'target':{'LongMemEval':60,'HaluMem-Medium':60},'target_met':target_met,'build_status':'machine_screened_pending_manual_review' if target_met else 'incomplete_machine_screened_pending_manual_review','groups':groups,'source_shortfall':{'LongMemEval':max(0,60-len(selected_l)),'HaluMem-Medium':max(0,60-len(selected_h))},'C_count':sum(r['scenario_type']=='C' for r in rows),'C_reference_40_shortfall_not_quota':max(0,40-sum(r['scenario_type']=='C' for r in rows)),'halumem_users':len(user_count),'halumem_per_user':dict(user_count),'pilot_included':sum(bool(r.get('was_pilot')) for r in rows),'trial_included':sum(bool(r.get('was_trial')) for r in rows),'quarantined':len(quarantine),'reserved_passing':len(reserve),'api_errors':len(api_errors),'decisions':len(decisions),'strict_audits':len(strict),'api_calls':len(calls),'successful_calls':sum(x.get('status')=='ok' for x in calls),'usage':usage,'estimated_cost_cny_undiscounted':round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6),'cost_source':'https://help.aliyun.com/zh/model-studio/qwen-plus','cost_note':'Beijing qwen-plus non-thinking <=128k list price; excludes cache/discount/free quota; actual billed cost unknown','review_status':'pending_manual_review','source_sha256':hashes,'additional_candidate_discovery':extra}
    stats['quarantine_by_reason']=dict(collections.Counter(x.get('reason','unknown') for x in quarantine))
    for name in ('longmemeval_single_session_stats','halumem_additional_stats','halumem_similar_evidence_stats'):
        path=HERE/'candidates'/f'{name}.json'
        if path.exists():stats[name]=json.loads(path.read_text())
    (HERE/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n');print(json.dumps(stats,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
