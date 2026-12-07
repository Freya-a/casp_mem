#!/usr/bin/env python3
"""Recall potential local updates within an official LongMemEval answer session."""
import argparse,collections,concurrent.futures,json,re
from pathlib import Path
import batch_build,batch_extra_long,pipeline,preannotate
ROOT=pipeline.ROOT;HERE=batch_build.HERE;OUT=batch_build.OUT;SOURCE=batch_extra_long.SOURCE
MARKER=re.compile(r'\b(?:used to|changed|switch(?:ed)?|no longer|instead|now|new|recently|increased|decreased|different|update(?:d)?|before|previously)\b',re.I)

def to_candidate(r,index):
    if r['question_type'] not in ('single-session-user','single-session-assistant','single-session-preference','temporal-reasoning') or '_abs' in r['question_id'] or len(r['answer_session_ids'])!=1:return None
    try:session=r['haystack_session_ids'].index(r['answer_session_ids'][0])
    except ValueError:return None
    turns=[{'json_pointer':f'/{index}/haystack_sessions/{session}/{ti}/content','text':t['content'],'session_index':session,'turn_index':ti,'date':r['haystack_dates'][session]} for ti,t in enumerate(r['haystack_sessions'][session]) if t.get('role')=='user' and isinstance(t.get('content'),str)]
    if len(turns)<4:return None
    cut=len(turns)//2;old,new=turns[:cut],turns[cut:]
    if not MARKER.search(' '.join(x['text'] for x in new)):return None
    return {'id':'lme-single-'+r['question_id'],'source':{'dataset':'LongMemEval-S cleaned','source_file':SOURCE,'source_record_id':r['question_id'],'source_record_index_zero_based':index,'record_json_pointer':f'/{index}','original_question_type':r['question_type'],'single_session_split':'old user turns precede new user turns','official_qa':{'question':r['question'],'answer':r['answer'],'evidence':None,'key_memory_points':None},'old_source_turns':old,'new_source_turns':new},'was_pilot':False,'pilot_id':None,'screen_status':'same_session_machine_recall_not_semantically_verified'}

def screen():
    doc=json.loads((ROOT/SOURCE).read_text(encoding='utf8'));rows=[c for i,r in enumerate(doc) if (c:=to_candidate(r,i)) is not None]
    rows.sort(key=batch_extra_long.priority);pipeline.write_rows(HERE/'candidates/longmemeval_single_session.jsonl',rows)
    stats={'source_file':SOURCE,'source_sha256':pipeline.digest(ROOT/SOURCE),'machine_recall':len(rows),'by_question_type':dict(collections.Counter(x['source']['original_question_type'] for x in rows)),'note':'Old and new are sequential user turns in the same source session; every claimed conflict still requires semantic proof.'}
    (HERE/'candidates/longmemeval_single_session_stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n');return rows,doc,stats

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--screen-only',action='store_true');args=parser.parse_args();candidates,doc,stats=screen();print(json.dumps(stats,ensure_ascii=False),flush=True)
    if args.screen_only:return
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    path=OUT/'extra_decisions.jsonl';done={x['id']:x for x in preannotate.read(path)};pending=[c for c in candidates if not batch_build.is_final_status(done.get(c['id'],{}).get('status'))]
    for i in range(0,len(pending),20):
        chunk=pending[i:i+20]
        with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
            for f in concurrent.futures.as_completed([pool.submit(batch_build.run_candidate,c,doc) for c in chunk]):
                r=f.result();batch_build.append(path,r);done[r['id']]=r;print('SINGLE',r['id'],r['status'],r.get('reason',''),flush=True)
        print('SINGLE_PROGRESS',dict(collections.Counter(x['status'] for k,x in done.items() if k.startswith('lme-single-'))),flush=True)
        if any(done[c['id']]['status']=='api_error' for c in chunk):print('API error; stop for safe resume',flush=True);break
if __name__=='__main__':main()
