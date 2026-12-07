#!/usr/bin/env python3
"""Bounded round-two preannotation, using source-locked evidence and independent judges."""
import collections, concurrent.futures, json, os, re, threading, time, urllib.request
from pathlib import Path
import pipeline, preannotate

HERE=Path(__file__).resolve().parent
OUT=HERE/'round2'
SPECS=[
 ('lme-d7c942c3',4,'C','My mother used paper while I used an app; now she uses my app. Check whether the difference/sameness relationship necessarily changes.'),
 ('lme-89941a93',4,'C','Initially three named bikes; now four named bikes including a newly purchased hybrid. Check whether the exhaustive membership relationship changes.'),
 ('lme-c7dc5443',0,'C','A volleyball record changes from 3-2 to 5-2; check whether a derived wins-minus-losses margin changes, without assuming anything beyond the record.'),
 ('lme-ba61f0b9',0,'C','Ten-person team changes from half women to six women; check whether the equality of women and other members changes.'),
 ('lme-59524333',4,'B','Gym time changes; frozen rule B.'),
 ('lme-6071bd76',0,'A','French press coffee-to-water ratio changes; inspect whether a local factual replacement is supported.'),
 ('halu-01-058-000',0,'B','Beverage preference changed; only record what the new user statement supports.'),
 ('halu-03-053-000',0,'B','Country music attitude changes; do not generalize beyond what is stated.'),
 ('halu-04-003-000',0,'A','Job title changed with promotion.'),
 ('halu-11-003-001',0,'A','Role changed during company transition; inspect same-subject evidence.'),
 ('halu-18-033-000',6,'B','Cat preference shift; check full user statement and old source.'),
 ('halu-20-003-000',0,'A','Job title changed with promotion.'),
]
B_PATTERN=re.compile(r'\b(?:time|times|duration|hour|hours|minute|minutes|second|seconds|weekly|daily|monthly|yearly|annually|twice|once|frequency|how often|how long|attitude|preferences?|prefer(?:s|red|ring)?|dislik(?:e|es|ed|ing)|lik(?:e|es|ed|ing)|enjoy(?:s|ed|ing)?|thursdays?|fridays?|mondays?|tuesdays?|wednesdays?|saturdays?|sundays?|morning|evening|night|\d{1,2}:\d{2}|every (?:other |\d+ |one |two |three )?(?:day|week|month|year))\b',re.I)
LOG_LOCK=threading.Lock()

def extra_checks(row):
    errors=[];clauses=row.get('old_clauses',[]); affected=row.get('gold_affected_ids',[])
    if any('?' in c.get('text','') or re.match(r'^\s*(?:what|who|which|where|when|why|how|do|does|did|can|could|would|is|are|am)\b',c.get('text',''),re.I) for c in clauses): errors.append('question_clause')
    text=' '.join(c.get('text','') for c in clauses if c.get('id') in affected)+' '+row.get('qa_updated',{}).get('question','')
    # A fixed pay period is a qualifier on the money amount, not itself an
    # evolving frequency. Genuine pay-period changes still need semantic audit.
    text=re.sub(r'\b(?:daily|weekly|monthly|yearly|annual|annually)\s+(?=(?:income|salary|wages?|earnings|revenue)\b)','',text,flags=re.I)
    if row.get('scenario_type')=='A' and B_PATTERN.search(text): errors.append('time_frequency_attitude_requires_B')
    if row.get('scenario_type')=='C' and len(set(affected))<2: errors.append('C_requires_direct_and_derived_affected_clauses')
    return errors

def verified_user_quote(doc,pointer,expected):
    if not pointer.endswith('/content'): raise ValueError('not content pointer')
    turn=pipeline.resolve_pointer(doc,pointer.rsplit('/',1)[0]);text=pipeline.resolve_pointer(doc,pointer)
    if not isinstance(turn,dict) or turn.get('role')!='user' or not isinstance(text,str) or not text.strip() or text!=expected: raise ValueError('new evidence is not the exact referenced user turn')
    return text

def accept_invariant_judgment(result,spans):
    quote=result.get('support_quote') if isinstance(result,dict) else None
    return isinstance(result,dict) and result.get('verdict')=='yes' and isinstance(quote,str) and bool(quote.strip()) and any(quote in s.get('text','') for s in spans)

def load_selection():
    long=preannotate.read(HERE/'candidates/longmemeval.jsonl');halu=preannotate.read(HERE/'candidates/halumem.jsonl');lookup={x['id']:x for x in long+halu}
    ldoc=json.loads((pipeline.ROOT/pipeline.LONG).read_text(encoding='utf8'));hdoc=preannotate.read(pipeline.ROOT/pipeline.HALU)
    rows=[]
    for ident,idx,scenario,hint in SPECS:
        c=lookup[ident];s=c['source']; matches=[x for x in s['new_source_turns'] if x['turn_index']==idx]
        if len(matches)!=1: raise ValueError(ident+': invalid new turn selection')
        turn=matches[0]; doc=ldoc if s['dataset'].startswith('LongMemEval') else hdoc[s['dataset_line_one_based']-1]
        quote=verified_user_quote(doc,turn['json_pointer'],turn['text'])
        rows.append({**c,'round2_screen':{'candidate_type_hint':scenario,'relation_hint':hint,'new_user_evidence':quote,'new_user_evidence_json_pointer':turn['json_pointer'],'status':'source_role_and_text_verified_semantic_review_pending'}})
    if len(rows)!=12 or len({x['id'] for x in rows})!=12 or pipeline.validate_collection(rows):raise ValueError('invalid selection')
    return rows

GEN_PROMPT='''You are preannotating a local memory update. Return a single JSON object, no markdown. Source-derived old user turns or HaluMem original_memories/persona_info establish old facts. The supplied round2_screen.new_user_evidence is the ONLY new evidence: it is a full verbatim user turn already fixed by the caller. Do not add facts from the official question or from any other new dialogue turn. If it does not clearly change the same subject and attribute, return {"accept":false,"reason":"..."}. No forced category or imagined relationship. Strict priority: ALL changes of time, duration, weekday, frequency, or attitude/preference are B, NEVER A or C. A is direct factual replacement otherwise. C requires both an old explicit fact and a separate logically necessary OLD derived relation affected by the update, plus another independent retained fact. Relation hints are hypotheses, not evidence; only use them if logically supported and naturally useful. Keep source facts temporal when appropriate.
If acceptable return {"accept":true,"reason":"...","scenario_type":"A|B|C","old_clause_texts":["old affected declarative fact.","old independent retained declarative fact."],"affected_clause_numbers":[1],"qa_updated":{"question":"...","answer":"..."},"qa_invariant":{"question":"...","answer":"..."},"source_explanation":"specific old source quotes, new evidence and any derived relation"}. For C use at least three independent sentences, with BOTH direct fact and derived relation listed as affected, and at least one additional unaffected sentence. Every old_clause_text is a declarative factual assertion, never a question; split facts into atomic clauses. Each unaffected clause must be actually supported by old sources, not an entire persona. The invariant answer must be directly and unambiguously supported by the unaffected clause text alone; do not require information from other sources or the updated clause. Answers and questions must be uniquely supported by the given clauses and evidence.'''
INV_PROMPT='''Independently check whether the answer to the question is explicitly and unambiguously supported solely by the provided invariant_spans. Do not assume anything else, do not use outside knowledge except straightforward language comprehension. Check yes/no questions and the relationship between question and answer, not just whether the answer word occurs. If any material part of the answer is unsupported, contradicted, the question is ill-posed or uncertain, verdict must be no or uncertain. Return ONLY JSON {"verdict":"yes|no|uncertain","support_quote":"an exact contiguous substring from an invariant span, or empty string","reason":"brief rationale"}.'''
AUDIT_PROMPT='''Independently audit a proposed memory update against source and the fixed new evidence. Reply JSON only: {"verdict":"yes|no|uncertain","reason":"...","issues":[...]}. Say yes only if every item holds: all old clauses are atomic declarative facts, not questions, explicitly supported by old source or (for a derived C relation) logically entailed by it; old affected facts and relation actually change under the one supplied new user utterance and refer to same subject and same attribute, without inventing; all invariant spans are independent from the changed facts and remain supported; updated QA is answerable from the fixed new evidence and relevant source without unsupported inference; ALL time/duration/frequency/weekday/attitude/preference changes are B; C contains an affected directly sourced fact and a separately affected necessary derived relation that really becomes false, plus another independent unaffected fact; A contains neither B nor C. Be conservative about dates and one-off versus recurring events. Treat the type hint as a hypothesis, not a fact. If uncertain return uncertain.'''

def api_call(sid,purpose,system,payload,attempt):
    body={'model':'qwen-plus','temperature':0,'max_tokens':2200,'enable_thinking':False,'response_format':{'type':'json_object'},'messages':[{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}]}
    request=urllib.request.Request(preannotate.BASE,data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']})
    log={'sample_id':sid,'purpose':purpose,'attempt':attempt,'model_requested':'qwen-plus','request_body':body};start=time.time()
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=120) as resp:result=json.load(resp)
        log['response']=result;log['usage']=result.get('usage');log['model_returned']=result.get('model')
        choice=result['choices'][0]
        if choice.get('finish_reason')!='stop':raise ValueError('truncated')
        data=json.loads(choice['message']['content']);log['parsed']=data;log['status']='ok';return data
    except Exception as e:
        log.update({'status':'error','error_type':type(e).__name__,'http_status':getattr(e,'code',None),'error':str(e)[:300]});return None
    finally:
        log['elapsed_seconds']=round(time.time()-start,3)
        with LOG_LOCK:
            with (OUT/'calls.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(log,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())

def process(candidate):
    sid=candidate['id'];failures=[];state='blocked';out=None;invariant=None;audit=None
    for attempt in (1,2):
        payload={'candidate':candidate,'previous_validation_errors':failures} if failures else {'candidate':candidate}
        obj=api_call(sid,'preannotation',GEN_PROMPT,payload,attempt)
        if not isinstance(obj,dict):state='api_error';break
        if obj.get('accept') is not True:state='model_rejected';failures=['model_rejected: '+str(obj.get('reason',''))];break
        try:
            obj['new_evidence']=candidate['round2_screen']['new_user_evidence'];row=preannotate.build_row(candidate,obj)
            row['source']['selected_new_evidence_json_pointer']=candidate['round2_screen']['new_user_evidence_json_pointer']
            row['round2_candidate_type_hint']=candidate['round2_screen']['candidate_type_hint'];row['annotation_method']='qwen-plus round2, source-locked evidence, independent semantic checks'
            errors=pipeline.validate_material(candidate,row)+pipeline.validate_annotation(row)+extra_checks(row)
        except Exception as e: errors=['invalid_output: '+type(e).__name__];row=None
        if errors:failures=errors;state='mechanical_reject';continue
        invariant=api_call(sid,'invariant_semantic_check',INV_PROMPT,{'invariant_spans':[x['text'] for x in row['gold_invariant_spans']],'question':row['qa_invariant']['question'],'answer':row['qa_invariant']['answer']},attempt)
        if not accept_invariant_judgment(invariant,row['gold_invariant_spans']): failures=['invariant_semantic_check_failed_or_uncertain'];state='semantic_reject';continue
        audit=api_call(sid,'independent_source_audit',AUDIT_PROMPT,{'old_source_turns':candidate['source'].get('old_source_turns',[]),'old_source_fields':candidate['source'].get('old_source_fields',[]),'new_user_evidence':row['new_evidence'],'annotation':{k:row[k] for k in ('scenario_type','old_clauses','gold_affected_ids','gold_invariant_spans','qa_updated','qa_invariant')}},attempt)
        if not isinstance(audit,dict) or audit.get('verdict')!='yes':failures=['independent_source_audit_failed_or_uncertain: '+str(audit.get('reason','') if isinstance(audit,dict) else 'no response')];state='semantic_reject';continue
        row['semantic_checks']={'invariant_qa':invariant,'source_audit':audit};state='pending_manual_review';out=row;break
    return {'id':sid,'candidate_type_hint':candidate['round2_screen']['candidate_type_hint'],'was_pilot':candidate['was_pilot'],'status':state,'errors':failures if state!='pending_manual_review' else [],'invariant_check':invariant,'source_audit':audit},out

def main():
    if not os.environ.get('DASHSCOPE_API_KEY'):raise SystemExit('DASHSCOPE_API_KEY required')
    OUT.mkdir(exist_ok=True)
    if (OUT/'calls.jsonl').exists():raise SystemExit('Round2 has calls; refusing duplicate API calls')
    selection=load_selection();pipeline.write_rows(OUT/'candidates.jsonl',selection)
    results=[];rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for future in concurrent.futures.as_completed([pool.submit(process,c) for c in selection]):
            result,row=future.result();results.append(result)
            if row:rows.append(row)
            print(result['id'],result['status'],result['errors'],flush=True)
    order={x['id']:i for i,x in enumerate(selection)};results.sort(key=lambda x:order[x['id']]);rows.sort(key=lambda x:order[x['id']])
    if pipeline.validate_collection(rows):raise ValueError('duplicate rows')
    pipeline.write_rows(OUT/'results.jsonl',results);pipeline.write_rows(OUT/'preannotations.jsonl',rows)
    calls=preannotate.read(OUT/'calls.jsonl');summ={'candidates':len(selection),'suspected_C_candidates':sum(x['round2_screen']['candidate_type_hint']=='C' for x in selection),'successful_preannotations':len(rows),'types':dict(collections.Counter(r['scenario_type'] for r in rows)),'statuses':dict(collections.Counter(r['status'] for r in results)),'calls':len(calls),'successful_calls':sum(c['status']=='ok' for c in calls),'usage':{k:sum((c.get('usage') or {}).get(k,0) or 0 for c in calls) for k in ('prompt_tokens','completion_tokens','total_tokens')},'human_review':'pending','actual_billed_cost':None}
    summ['estimated_cost_cny_undiscounted']=round((summ['usage']['prompt_tokens']*.8+summ['usage']['completion_tokens']*2)/1_000_000,6);summ['cost_assumptions']='qwen-plus Beijing non-thinking input <=128k; list prices 0.8/2 CNY per million tokens, no cache, discounts or free quota; actual bill may differ';summ['cost_source']='https://help.aliyun.com/zh/model-studio/qwen-plus'
    (OUT/'summary.json').write_text(json.dumps(summ,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summ,ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':main()
