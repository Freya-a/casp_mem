#!/usr/bin/env python3
"""CPU-only, deterministic candidate extraction and mechanical validation."""
import collections, hashlib, json, re
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
LONG='dataset/LongMemEval/longmemeval_s_knowledge_update.json'
HALU='dataset/HaluMem-Medium/HaluMem-Medium.jsonl'
PILOT='dataset/memory_update_pilot/pilot.jsonl'
TRANSITION=re.compile(r'\b(?:changed|switched|shifted|transitioned|updated|replaced|increased|decreased|reduced|increased|now prefers|no longer|from .{2,100} to )\b',re.I)
FREQ=re.compile(r'\b(?:weekly|daily|monthly|annually|twice|once|every (?:other |\d+ |one |two |three )?(?:day|week|month|year)|how often|frequency|attitude|preference|prefers|dislikes|likes)\b',re.I)

def resolve_pointer(doc, pointer):
    if pointer=='': return doc
    if not pointer.startswith('/'): raise ValueError('invalid pointer')
    for item in pointer[1:].split('/'):
        item=item.replace('~1','/').replace('~0','~')
        doc=doc[int(item)] if isinstance(doc,list) else doc[item]
    return doc

def validate_annotation(row):
    errors=[]; old=row.get('old_memory',''); clauses=row.get('old_clauses',[]); affected=row.get('gold_affected_ids',[]); spans=row.get('gold_invariant_spans',[])
    if not isinstance(old,str) or not old or not isinstance(row.get('new_evidence'),str) or not row['new_evidence']: errors.append('missing_memory_or_evidence')
    if row.get('scenario_type') not in 'ABC' or len(row.get('scenario_type',''))!=1: errors.append('invalid_type')
    if not isinstance(clauses,list) or len(clauses)<2: return errors+['insufficient_clauses']
    ids=[]; bounds=[]
    for c in clauses:
        if not isinstance(c,dict): errors.append('invalid_clause');continue
        cid=c.get('id'); ids.append(cid); a=c.get('start_char');b=c.get('end_char_exclusive')
        if not isinstance(cid,str) or type(a)!=int or type(b)!=int or not 0<=a<b<=len(old) or old[a:b]!=c.get('text'): errors.append('invalid_clause_offset')
        else: bounds.append((a,b))
    if len(ids)!=len(set(ids)): errors.append('duplicate_clause_id')
    if any(a[1]>b[0] for a,b in zip(sorted(bounds),sorted(bounds)[1:])): errors.append('overlapping_clauses')
    if not isinstance(affected,list) or not affected or len(affected)!=len(set(affected)) or not set(affected)<=set(ids): errors.append('invalid_affected')
    if not isinstance(spans,list) or not spans: errors.append('missing_invariants');spans=[]
    for s in spans:
        if not isinstance(s,dict): errors.append('invalid_span');continue
        c=next((x for x in clauses if isinstance(x,dict) and x.get('id')==s.get('clause_id')),{});a=s.get('start_char');b=s.get('end_char_exclusive')
        if s.get('clause_id') in affected or type(a)!=int or type(b)!=int or not 0<=a<b<=len(old) or old[a:b]!=s.get('text') or not (c.get('start_char',-1)<=a<b<=c.get('end_char_exclusive',-1)): errors.append('invalid_invariant_span')
    for key in ('qa_updated','qa_invariant'):
        qa=row.get(key); 
        if not isinstance(qa,dict) or any(not isinstance(qa.get(k),str) or not qa[k].strip() for k in ('question','answer')): errors.append('invalid_'+key)
    if row.get('scenario_type')=='A':
        affected_text=' '.join(c.get('text','') for c in clauses if isinstance(c,dict) and c.get('id') in affected)
        type_text=affected_text+' '+row.get('qa_updated',{}).get('question','')
        type_text=re.sub(r'\b(?:daily|weekly|monthly|yearly|annual|annually)\s+(?=(?:income|salary|wages?|earnings|revenue)\b)','',type_text,flags=re.I)
        if FREQ.search(type_text): errors.append('frequency_time_attitude_requires_B')
    return errors

def validate_collection(rows):
    errors=[];ids=set(); keys=set()
    for r in rows:
        if not isinstance(r.get('id'),str) or r['id'] in ids: errors.append('duplicate_or_invalid_id')
        ids.add(r.get('id'));source=r.get('source',{});key=(source.get('dataset'),source.get('source_record_id'),source.get('memory_point_json_pointer',source.get('record_json_pointer')))
        if key in keys: errors.append('duplicate_source_candidate')
        keys.add(key)
    return errors

def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write_rows(path,rows): path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
def user_turns(record,index):
    return [{'json_pointer':f'/{index}/haystack_sessions/{si}/{ti}/content','text':t['content'],'session_index':si,'turn_index':ti,'date':record['haystack_dates'][si]} for si in range(len(record['haystack_sessions'])) if record['haystack_session_ids'][si] in record['answer_session_ids'] for ti,t in enumerate(record['haystack_sessions'][si]) if t.get('role')=='user']
def screen():
    long=json.loads((ROOT/LONG).read_text()); halu=[json.loads(x) for x in (ROOT/HALU).read_text().splitlines() if x.strip()]; pilot=[json.loads(x) for x in (ROOT/PILOT).read_text().splitlines() if x.strip()]
    pilot_long={x['source']['source_record_id']:x['id'] for x in pilot if x['source']['dataset'].startswith('LongMemEval')}
    pilot_halu={(x['source']['source_record_id'],x['source'].get('memory_point_json_pointer')):x['id'] for x in pilot if x['source']['dataset']=='HaluMem-Medium'}
    ls=[];hs=[];counts=collections.Counter()
    for i,r in enumerate(long):
        refs=user_turns(r,i);sessions=sorted({x['session_index'] for x in refs})
        if r.get('question_type')!='knowledge-update' or len(sessions)<2: counts['long_rejected_session_structure']+=1;continue
        old=[x for x in refs if x['session_index']==sessions[0]];new=[x for x in refs if x['session_index']==sessions[-1]]
        s={'dataset':'LongMemEval-S cleaned knowledge-update','source_file':LONG,'source_record_id':r['question_id'],'source_record_index_zero_based':i,'record_json_pointer':f'/{i}','official_qa':{'question':r['question'],'answer':r['answer'],'evidence':None,'key_memory_points':None},'old_source_turns':old,'new_source_turns':new}
        ls.append({'id':'lme-'+r['question_id'],'source':s,'was_pilot':r['question_id'] in pilot_long,'pilot_id':pilot_long.get(r['question_id']),'screen_status':'machine_recall_not_semantically_verified'})
    for line,h in enumerate(halu,1):
        qs=[(si,qi,q) for si,s in enumerate(h['sessions']) for qi,q in enumerate(s.get('questions',[])) if q.get('evidence') and isinstance(q.get('question'),str) and isinstance(q.get('answer'),str)]
        for si,s in enumerate(h['sessions']):
            for pi,p in enumerate(s.get('memory_points',[])):
                if str(p.get('is_update')).lower()!='true' or not p.get('original_memories'): continue
                counts['halu_update_with_original']+=1
                if not TRANSITION.search(p.get('memory_content','')): continue
                counts['halu_transition_signal']+=1
                matches=[(qsi,qi,q) for qsi,qi,q in qs if qsi>=si and any(e.get('memory_content')==p['memory_content'] for e in q['evidence'])]
                turns=[{'json_pointer':f'/sessions/{si}/dialogue/{ti}/content','text':t['content'],'turn_index':ti} for ti,t in enumerate(s.get('dialogue',[])) if t.get('role')=='user' and isinstance(t.get('content'),str)]
                if not matches or not turns: continue
                qsi,qi,q=matches[0];point=f'/sessions/{si}/memory_points/{pi}'
                source={'dataset':'HaluMem-Medium','source_file':HALU,'source_record_id':h['uuid'],'dataset_line_one_based':line,'memory_point_json_pointer':point,'official_question_json_pointer':f'/sessions/{qsi}/questions/{qi}','original_memory_point':p,'old_source_fields':[{'json_pointer':f'{point}/original_memories/{j}','text':v} for j,v in enumerate(p['original_memories'])]+[{'json_pointer':'/persona_info','text':h['persona_info']}],'new_source_turns':turns,'official_qa':{'question':q['question'],'answer':q['answer'],'evidence':q['evidence'],'key_memory_points':[e['memory_content'] for e in q['evidence']],'original_question':q}}
                hs.append({'id':f'halu-{line:02d}-{si:03d}-{pi:03d}','source':source,'was_pilot':(h['uuid'],point) in pilot_halu,'pilot_id':pilot_halu.get((h['uuid'],point)),'screen_status':'machine_recall_not_semantically_verified'})
    allrows=ls+hs;errors=validate_collection(allrows)
    for r in allrows:
        s=r['source'];doc=long if s['dataset'].startswith('LongMemEval') else halu[s['dataset_line_one_based']-1]
        if s['dataset'].startswith('LongMemEval'):
            if resolve_pointer(doc,s['record_json_pointer'])['question_id']!=s['source_record_id']: errors.append(r['id']+':record_pointer')
        else:
            if doc['uuid']!=s['source_record_id'] or resolve_pointer(doc,s['memory_point_json_pointer'])!=s['original_memory_point'] or resolve_pointer(doc,s['official_question_json_pointer'])!=s['official_qa']['original_question']: errors.append(r['id']+':source_pointer')
            for x in s['old_source_fields']:
                if resolve_pointer(doc,x['json_pointer'])!=x['text']: errors.append(r['id']+':old_pointer')
        for x in s['new_source_turns']+s.get('old_source_turns',[]):
            if resolve_pointer(doc,x['json_pointer'])!=x['text']: errors.append(r['id']+':turn_pointer')
    if errors: raise ValueError(errors[:20])
    out=HERE/'candidates';out.mkdir(exist_ok=True);write_rows(out/'longmemeval.jsonl',ls);write_rows(out/'halumem.jsonl',hs)
    summary={'source_sha256':{p:digest(ROOT/p) for p in [LONG,HALU,PILOT]},'long_source_records':len(long),'long_machine_recall':len(ls),'halu_users':len(halu),'halu_machine_recall':len(hs),'halu_per_user':dict(sorted(collections.Counter(x['source']['source_record_id'] for x in hs).items())),'counts':dict(counts),'candidate_duplicates':0,'source_pointer_errors':0,'semantic_quality':'not determined by CPU rules; requires individual review','scenario_counts':'not determined; no mechanical classification','pilot_matches':sum(x['was_pilot'] for x in allrows)}
    (out/'screen_stats.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');return summary
if __name__=='__main__': print(json.dumps(screen(),ensure_ascii=False,indent=2))

def validate_material(candidate, annotation):
    evidence=annotation.get('new_evidence')
    if not isinstance(evidence,str) or not evidence.strip() or not any(evidence in x['text'] for x in candidate['source']['new_source_turns']): return ['new_evidence_not_source_quote']
    return []
