#!/usr/bin/env python3
"""Resumable CPU/API-only benchmark construction with explicit quarantine."""
import collections, concurrent.futures, copy, json, os, re, threading, time, urllib.error, urllib.request
from pathlib import Path
import pipeline, preannotate, round2

HERE=Path(__file__).resolve().parent
OUT=HERE/'batch'
TARGET_LONG=60
TARGET_HALU=60
USER_GOAL=3
WORKERS=10
LOCK=threading.Lock()
APIKEY=os.environ.get('DASHSCOPE_API_KEY','')

GEN='''Create a rigorous memory update PRE-ANNOTATION; return JSON only. Input is one source record with user old and new turns. Choose exactly ONE pointer from new_source_turns as new_turn_pointer; it MUST explicitly state an actual current replacement of the same user's/same entity's old fact, not merely add a related fact, infer future actions, repeat system memory, or describe a possibly coexisting preference. If insufficient or ambiguous return {"accept":false,"reason":"..."}. Older facts must be supported by old_source_turns or original_memories; persona_info may support an independent invariant. Official HaluMem QA is preserved but its evidence is NOT new user evidence. Return {"accept":true,"scenario_type":"A|B","new_turn_pointer":"/exact/pointer/to/content","old_changed_fact":"A short declarative sentence stating one old fact superseded by the new user turn.","old_unaffected_fact":"A DIFFERENT short declarative sentence that remains true, sourced from old material.","qa_updated":{"question":"A question about the new fact without revealing the answer or updated value","answer":"The supported new answer"},"qa_invariant":{"question":"A question answerable from old_unaffected_fact alone","answer":"supported answer"},"source_explanation":"quote old source supporting each fact and explain contradiction"}. Both old_changed_fact and old_unaffected_fact MUST be present and independently supported. Both are facts and must NOT be questions. No new or old fact may be invented. A: direct replacement of an attribute. ALL changes of time, duration, weekday, schedule, frequency, attitude or preference MUST be B, never A. Reject if two alleged preferences can both remain true. Do not generate derived C in this task. Strictly avoid stating the new fact or new value anywhere in qa_updated.question, including as a premise. No markdown.'''
CONSISTENCY='''You are a conservative independent memory benchmark auditor. Return JSON ONLY: {"verdict":"yes|no|uncertain", "preference_coexistence":"no|possible|uncertain", "question_leaks_updated_value":true|false, "reason":"..."}. Verdict yes ONLY IF: (1) old affected statement AND independent unaffected statement are factual, atomic, declarative and supported by the OLD source; (2) the fixed new user statement clearly contradicts/replaces the same subject AND same attribute at a later time; it is not an addition, plan, mere refinement, or potentially coexisting preference; (3) invariant fact remains valid; (4) updated QA answer is supported by the actual user utterance with no invented content and question is answerable without containing updated information; (5) temporal/weekday/frequency/attitude/preference changes are B and never A; (6) if C, there are two affected clauses: direct old fact and a distinct logically necessary derived relationship made false, plus an independent invariant. For attitude/preference, set preference_coexistence to possible or uncertain if the user might still hold both old and new preferences, even if their focus changes; for an explicit incompatible reversal set no; for non-preferences set no. Set question_leaks_updated_value true if the question itself tells the reader any changed/new value, fact, count, relation, or date needed to answer it, even indirectly. If unsure verdict uncertain. No leniency for target counts.'''
INV=round2.INV_PROMPT


def is_final_status(status):return status in ('accepted','quarantined')

def is_truncated_response(error):
    return isinstance(error,ValueError) and str(error)=='truncated_response'

def lock_evidence(candidate,doc,pointer):
    matches=[x for x in candidate['source']['new_source_turns'] if x.get('json_pointer')==pointer]
    if len(matches)!=1:raise ValueError('new pointer not in allowed user turns')
    return round2.verified_user_quote(doc,pointer,matches[0]['text'])

def answer_leaks(question,answer):
    if not isinstance(question,str) or not isinstance(answer,str):return True
    a=answer.strip().casefold().rstrip('.! ');q=question.casefold()
    if len(a)>3 and a not in ('true','false','yes','no') and re.search(r'(?<!\w)'+re.escape(a)+r'(?!\w)',q):return True
    numeric=re.findall(r'(?<!\w)\d+(?:[,.:-]\d+)*(?!\w)',a)
    return any(re.search(r'(?<!\w)'+re.escape(n)+r'(?!\w)',q) for n in numeric)

def new_fact_leak_risk(question,evidence,old_memory):
    def nums(text):return set(re.findall(r'(?<!\w)\d+(?:[,.:-]\d+)*(?!\w)',text))
    return bool(nums(question)&(nums(evidence)-nums(old_memory)))

def overloaded_clause(text):
    patterns=(r'\b(?:born|birth date)\b',r'\b(?:resid\w*|lives? in|location)\b',r'\b(?:degree|bachelor|master|ph\.?d)\b',r'\b(?:personality|mbti|entp|intj|entj)\b',r'\b(?:male|female|gender)\b',r'\b\d+[- ]year[- ]old\b')
    return len(text)>250 or sum(bool(re.search(p,text,re.I)) for p in patterns)>=2

def time_sensitive_invariant(row):
    return any(re.search(r'\b(?:age(?:d)?\s+\d+|\d+[- ]years?[- ]old|\d+\s+years?\s+of\s+age|current age)\b',s.get('text',''),re.I) for s in row.get('gold_invariant_spans',[]))

def monetary_amount_mislabeled_b(row):
    if row.get('scenario_type')!='B':return False
    affected=' '.join(c.get('text','') for c in row.get('old_clauses',[]) if c.get('id') in row.get('gold_affected_ids',[]));question=row.get('qa_updated',{}).get('question','')
    return bool(re.search(r'\b(?:daily|weekly|monthly|yearly|annual)\s+(?:income|salary|wages?|earnings|revenue)\b',affected,re.I) and re.search(r'\b(?:income|salary|wages?|earnings|revenue)\b',question,re.I) and not re.search(r'\b(?:how often|frequency|pay(?:ment)? schedule|weekly or monthly)\b',question,re.I))

def internal_metadata_question(question):
    return bool(re.search(r'\b(?:according to|based on|in)\s+(?:(?:the|her|his|their|my|your)\s+)?(?:(?:recorded|provided|original|new|updated|old)\s+)?(?:persona information|persona|user utterance|source record|memory annotation)\b',question,re.I))

def has_intervening_official_update(user,source):
    first=int(source['memory_point_json_pointer'].split('/')[2]);last=int(source['official_question_json_pointer'].split('/')[2]);original=source['original_memory_point'].get('memory_content','')
    if not original:return True
    return any(str(point.get('is_update')).lower()=='true' and any(original in str(memory) for memory in point.get('original_memories',[])) for session in user['sessions'][first+1:last+1] for point in session.get('memory_points',[]))

def accept_consistency(result):
    return isinstance(result,dict) and result.get('verdict')=='yes' and result.get('preference_coexistence')=='no' and result.get('question_leaks_updated_value') is False

def pref_coexistence_risk(row):
    affected=' '.join(c.get('text','') for c in row.get('old_clauses',[]) if c.get('id') in row.get('gold_affected_ids',[]))
    if not re.search(r'\b(?:lik(?:e|es|ed|ing)|lov(?:e|es|ed|ing)|dislik(?:e|es|ed|ing)|hat(?:e|es|ed|ing)|prefer(?:s|red|ring)?|preferences?|enjoy(?:s|ed|ing)?|attitudes?)\b',affected,re.I):return False
    ev=row.get('new_evidence','')
    if re.search(r'\b(?:dislik(?:e|es|ed|ing)|hat(?:e|es|ed|ing))\b',affected,re.I):
        pattern=r"\b(?:no longer (?:dislike|hate)|used to (?:dislike|hate)|couldn't stand|now (?:like|love|enjoy)|previously disliked)\b"
    else:
        pattern=r"\b(?:no longer (?:like|love|enjoy|prefer)|don't (?:like|love|enjoy|prefer)|do not (?:like|love|enjoy|prefer)|doesn't (?:like|love|enjoy|prefer)|does not (?:like|love|enjoy|prefer)|stopped (?:liking|enjoying)|now (?:dislike|hate))\b"
    return not bool(re.search(pattern,ev,re.I))

def append(path,obj):
    with LOCK:
        with path.open('a',encoding='utf8') as f:f.write(json.dumps(obj,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())

def api(sid,purpose,system,payload):
    if not APIKEY:raise RuntimeError('DASHSCOPE_API_KEY missing')
    body={'model':'qwen-plus','temperature':0,'max_tokens':1800,'enable_thinking':False,'response_format':{'type':'json_object'},'messages':[{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}]}
    for attempt in range(1,4):
        req=urllib.request.Request(preannotate.BASE,data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+APIKEY});log={'sample_id':sid,'purpose':purpose,'attempt':attempt,'request_body':body,'requested_model':'qwen-plus'};started=time.time()
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=120) as resp:result=json.load(resp)
            log['response']=result;log['usage']=result.get('usage');log['returned_model']=result.get('model');choice=result['choices'][0]
            if choice.get('finish_reason')!='stop':raise ValueError('truncated_response')
            parsed=json.loads(choice['message']['content']);log['parsed']=parsed;log['status']='ok';return parsed
        except Exception as e:
            log.update({'status':'error','error_type':type(e).__name__,'http_status':getattr(e,'code',None),'error':str(e)[:300]})
            if is_truncated_response(e):return {'accept':False,'verdict':'uncertain','reason':'truncated_response'}
            if getattr(e,'code',None) not in (429,500,502,503,504) or attempt==3:raise RuntimeError(f'{purpose}: {type(e).__name__} HTTP {getattr(e,"code",None)}') from e
        finally:
            log['elapsed_seconds']=round(time.time()-started,3);append(OUT/'calls.jsonl',log)
        time.sleep(2**attempt)

def make_row(candidate,obj,doc):
    ptr=obj['new_turn_pointer'];evidence=lock_evidence(candidate,doc,ptr)
    seed={'scenario_type':obj['scenario_type'],'old_clause_texts':[obj['old_changed_fact'],obj['old_unaffected_fact']],'affected_clause_numbers':[1], 'new_evidence':evidence,'qa_updated':obj['qa_updated'],'qa_invariant':obj['qa_invariant'],'source_explanation':obj.get('source_explanation','')}
    row=preannotate.build_row(candidate,seed);row['source']['selected_new_evidence_json_pointer']=ptr;row['annotation_method']='qwen-plus source-grounded preannotation, role-verified evidence, independent consistency and invariant judges';row['review_status']='pending_manual_review';return row

def verify_candidate_source(candidate,doc):
    s=candidate['source']
    if s['dataset'].startswith('LongMemEval'):
        if pipeline.resolve_pointer(doc,s['record_json_pointer'])['question_id']!=s['source_record_id']:raise ValueError('long record pointer mismatch')
    else:
        if doc.get('uuid')!=s['source_record_id'] or pipeline.resolve_pointer(doc,s['memory_point_json_pointer'])!=s['original_memory_point']:raise ValueError('halu point mismatch')
        q=pipeline.resolve_pointer(doc,s['official_question_json_pointer']);qa=s['official_qa']
        if q!=qa['original_question'] or q['evidence']!=qa['evidence'] or qa['key_memory_points']!=[x['memory_content'] for x in q['evidence']]:raise ValueError('official QA mismatch')
        for x in s['old_source_fields']:
            if pipeline.resolve_pointer(doc,x['json_pointer'])!=x['text']:raise ValueError('old source pointer mismatch')
    for x in s.get('old_source_turns',[])+s['new_source_turns']:
        round2.verified_user_quote(doc,x['json_pointer'],x['text'])

def run_candidate(candidate,doc,prebuilt=None):
    sid=candidate['id'];result={'id':sid,'source_dataset':candidate['source']['dataset'],'source_record_id':candidate['source']['source_record_id'],'was_pilot':candidate.get('was_pilot',False)}
    if candidate['source']['dataset']=='HaluMem-Medium':result.update({'dataset_line_one_based':candidate['source']['dataset_line_one_based'],'memory_point_json_pointer':candidate['source']['memory_point_json_pointer']})
    try:
        verify_candidate_source(candidate,doc)
        if prebuilt is None:
            obj=api(sid,'preannotation',GEN,{'source':candidate['source']})
            if not isinstance(obj,dict) or obj.get('accept') is not True:return {**result,'status':'quarantined','reason':'model_rejected_or_uncertain','detail':str(obj.get('reason','') if isinstance(obj,dict) else '')[:1500]}
            try:row=make_row(candidate,obj,doc)
            except Exception as e:return {**result,'status':'quarantined','reason':'invalid_model_output_or_source_pointer','detail':str(e)[:1000]}
        else:
            row=copy.deepcopy(prebuilt);ptr=row['source']['selected_new_evidence_json_pointer'];evidence=lock_evidence(candidate,doc,ptr)
            if row['new_evidence']!=evidence:return {**result,'status':'quarantined','reason':'pilot_evidence_mismatch'}
            row['annotation_method']+='; batch rechecked';row['review_status']='pending_manual_review'
        errors=pipeline.validate_annotation(row)+pipeline.validate_material(candidate,row)+round2.extra_checks(row)
        if candidate['source']['dataset']=='HaluMem-Medium' and has_intervening_official_update(doc,candidate['source']):errors.append('intervening_update_before_official_question')
        if answer_leaks(row.get('qa_updated',{}).get('question'),row.get('qa_updated',{}).get('answer')):errors.append('updated_question_leaks_answer')
        if new_fact_leak_risk(row['qa_updated']['question'],row['new_evidence'],row['old_memory']):errors.append('updated_question_reveals_new_number')
        if any(overloaded_clause(c['text']) for c in row['old_clauses']):errors.append('overloaded_compound_clause')
        if time_sensitive_invariant(row):errors.append('time_sensitive_age_invariant')
        if monetary_amount_mislabeled_b(row):errors.append('money_amount_mislabeled_B')
        if any(internal_metadata_question(row[k]['question']) for k in ('qa_updated','qa_invariant')):errors.append('question_mentions_internal_source_metadata')
        if pref_coexistence_risk(row):errors.append('potentially_coexisting_preferences')
        if errors:return {**result,'status':'quarantined','reason':'mechanical_or_preference_screen','detail':errors,'proposed_row':row}
        audit=api(sid,'consistency',CONSISTENCY,{'old_source_turns':candidate['source'].get('old_source_turns',[]),'old_source_fields':candidate['source'].get('old_source_fields',[]),'new_user_utterance':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}})
        if not accept_consistency(audit):return {**result,'status':'quarantined','reason':'consistency_or_leak_or_coexistence','detail':audit,'proposed_row':row}
        qa=row['qa_invariant'];inv=api(sid,'invariant_semantic_check',INV,{'invariant_spans':[x['text'] for x in row['gold_invariant_spans']],'question':qa['question'],'answer':qa['answer']})
        if not round2.accept_invariant_judgment(inv,row['gold_invariant_spans']):return {**result,'status':'quarantined','reason':'invariant_qa_unsupported_or_uncertain','detail':inv,'proposed_row':row}
        row['batch_checks']={'consistency':audit,'invariant_qa':inv,'evidence_role_and_pointer':'verified'}
        return {**result,'status':'accepted','row':row}
    except RuntimeError as e:return {**result,'status':'api_error','reason':str(e)}
    except Exception as e:return {**result,'status':'quarantined','reason':'source_or_unexpected_validation_error','detail':str(e)[:1200]}

def h_priority(c):
    txt=c['source']['original_memory_point']['memory_content'].lower()
    dialogue=' '.join(t['text'] for t in c['source']['new_source_turns']).lower()
    stop={'the','and','from','with','that','this','have','has','been','their','about','updated','status','after','into','more','user','memory'}
    words={w for w in re.findall(r'[a-z]{4,}',txt) if w not in stop}
    overlap=sum(bool(re.search(r'\b'+re.escape(w)+r'\b',dialogue)) for w in words)
    explicit=bool(re.search(r'\b(?:used to|no longer|now|switch(?:ed)?|changed|instead|previously|transition(?:ed)?|promot(?:ed|ion)|retir(?:ed|ement)|laid off|moved|increased|decreased|rather than|replaced|quit)\b',dialogue))
    nums=re.findall(r'\b\d[\d,.]*\b',txt)
    evidence_signal=explicit or any(n in dialogue for n in nums)
    return (not evidence_signal,-min(overlap,12),0 if re.search(r'\b(job_title|employment_status|company_name|retired|promot)\b',txt) else 1,c['id'])

def load_sources():
    long=preannotate.read(HERE/'candidates/longmemeval.jsonl');halu=preannotate.read(HERE/'candidates/halumem.jsonl');ldoc=json.loads((pipeline.ROOT/pipeline.LONG).read_text(encoding='utf8'));hdoc=preannotate.read(pipeline.ROOT/pipeline.HALU)
    for filename in ('halumem_additional.jsonl','halumem_similar_evidence.jsonl'):
        additional=HERE/'candidates'/filename
        if additional.exists():halu+=preannotate.read(additional)
    # Abstention questions do not supply an updated-answer reference. The final two
    # records duplicate contexts already present; exact/near duplicates are removed.
    seen=set();valid=[]
    for c in long:
        src=c['source'];r=ldoc[src['source_record_index_zero_based']]
        if '_abs' in c['id']:continue
        key=tuple(sorted(re.sub(r'_\d+$','',s) for s in r['answer_session_ids']))
        if key in seen:continue
        seen.add(key);valid.append(c)
    halu.sort(key=h_priority)
    return valid,halu,ldoc,hdoc

def run_wave(tasks,ldoc,hdoc,results):
    def one(c,pre):
        d=ldoc if c['source']['dataset'].startswith('LongMemEval') else hdoc[c['source']['dataset_line_one_based']-1]
        return run_candidate(c,d,pre)
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for f in concurrent.futures.as_completed([pool.submit(one,c,pre) for c,pre in tasks]):
            r=f.result();append(OUT/'decisions.jsonl',r);results[r['id']]=r
            print(r['id'],r['status'],r.get('reason',''),flush=True)

def materialize(results,long,halu):
    acc=[v['row'] for v in results.values() if v.get('status')=='accepted'];quar=[v for v in results.values() if v.get('status')=='quarantined'];api_errors=[v for v in results.values() if v.get('status')=='api_error']
    l=[r for r in acc if r['source']['dataset'].startswith('LongMemEval')][:TARGET_LONG]
    hs=[r for r in acc if r['source']['dataset']=='HaluMem-Medium']
    counts=collections.Counter();h=[]
    for r in sorted(hs,key=lambda x:(x['source']['dataset_line_one_based'],x['id'])):
        user=r['source']['source_record_id'];
        if counts[user]<3 and len(h)<TARGET_HALU:h.append(r);counts[user]+=1
    for r in hs:
        if len(h)>=TARGET_HALU:break
        if r not in h:h.append(r);counts[r['source']['source_record_id']]+=1
    rows=l+h;errs=pipeline.validate_collection(rows)
    if errs:raise ValueError(errs)
    pipeline.write_rows(HERE/'benchmark.jsonl',rows);pipeline.write_rows(HERE/'quarantine.jsonl',quar);pipeline.write_rows(OUT/'api_errors.jsonl',api_errors)
    calls=preannotate.read(OUT/'calls.jsonl') if (OUT/'calls.jsonl').exists() else [];usage={k:sum((x.get('usage') or {}).get(k,0) or 0 for x in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')}
    groups={}
    for name,group in [('LongMemEval',l),('HaluMem-Medium',h),('overall',rows)]:groups[name]={'total':len(group),'types':{t:sum(r['scenario_type']==t for r in group) for t in 'ABC'}}
    summ={'target':{'LongMemEval':TARGET_LONG,'HaluMem-Medium':TARGET_HALU},'groups':groups,'source_shortfall':{'LongMemEval':max(0,TARGET_LONG-len(l)),'HaluMem-Medium':max(0,TARGET_HALU-len(h))},'C_count':sum(r['scenario_type']=='C' for r in rows),'C_reference_40_shortfall_not_quota':max(0,40-sum(r['scenario_type']=='C' for r in rows)),'halumem_per_user':dict(counts),'halumem_users':len(counts),'pilot_included':sum(bool(r.get('was_pilot')) for r in rows),'quarantined':len(quar),'api_errors':len(api_errors),'decisions':len(results),'api_calls':len(calls),'successful_calls':sum(x.get('status')=='ok' for x in calls),'usage':usage,'estimated_cost_cny_undiscounted':round((usage['prompt_tokens']*.8+usage['completion_tokens']*2)/1_000_000,6),'cost_source':'https://help.aliyun.com/zh/model-studio/qwen-plus','cost_note':'Beijing qwen-plus non-thinking <=128k list price, no caching/discounts/free quota; actual billed cost unavailable','review_status':'pending_manual_review','long_eligible_source_records_after_abstention_and_duplicate_removal':len(long),'halumem_machine_recall_candidates':len(halu)}
    (HERE/'summary.json').write_text(json.dumps(summ,ensure_ascii=False,indent=2)+'\n');return summ

def main():
    if not APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    OUT.mkdir(exist_ok=True);long,halu,ldoc,hdoc=load_sources();allc={x['id']:x for x in long+halu}
    results={}
    if (OUT/'decisions.jsonl').exists():
        for r in preannotate.read(OUT/'decisions.jsonl'):results[r['id']]=r
    pilots={x['id']:x for x in preannotate.read(HERE/'round2/review_checked.jsonl') if x['scenario_type']=='C' and x.get('was_pilot')}
    # Recheck trial C before bulk A/B, do not trust prior admission automatically.
    todo=[(allc[sid],row) for sid,row in pilots.items() if sid in allc and not is_final_status(results.get(sid,{}).get('status'))]
    if todo:run_wave(todo,ldoc,hdoc,results)
    todo=[(c,None) for c in long if not is_final_status(results.get(c['id'],{}).get('status'))]
    # Process all eligible LongMemEval sources. Excess passing rows are retained in
    # decisions and selected deterministically only up to 60 in materialize().
    for i in range(0,len(todo),20):
        run_wave(todo[i:i+20],ldoc,hdoc,results);print('PROGRESS',json.dumps(materialize(results,long,halu)['groups'],ensure_ascii=False),flush=True)
    byuser=collections.defaultdict(list)
    for c in halu:byuser[c['source']['dataset_line_one_based']].append(c)
    # One candidate per user per wave; preference is given to three distinct sessions.
    for goal in (3,60):
        while True:
            chosen=[]
            for user in range(1,21):
                accepted=[r for r in results.values() if r.get('status')=='accepted' and r.get('dataset_line_one_based')==user]
                if len(accepted)>=goal:continue
                used_sessions={r['row']['source']['memory_point_json_pointer'].split('/')[2] for r in accepted}
                for c in byuser[user]:
                    sid=c['id'];session=c['source']['memory_point_json_pointer'].split('/')[2]
                    if sid in results or session in used_sessions:continue
                    chosen.append((c,None));break
            if not chosen:break
            current=sum(r.get('status')=='accepted' and r.get('dataset_line_one_based') is not None for r in results.values())
            if current>=TARGET_HALU:break
            run_wave(chosen,ldoc,hdoc,results);s=materialize(results,long,halu);print('PROGRESS',json.dumps({'groups':s['groups'],'users':s['halumem_users'],'quarantine':s['quarantined']},ensure_ascii=False),flush=True)
            if any(results[c['id']]['status']=='api_error' for c,_ in chosen):print('Stopping after API errors to avoid repeated failure',flush=True);break
        if sum(r.get('status')=='accepted' and r.get('dataset_line_one_based') is not None for r in results.values())>=TARGET_HALU:break
    print('FINAL',json.dumps(materialize(results,long,halu),ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':main()
