#!/usr/bin/env python3
"""Discover potential update pairs from other LongMemEval question types."""
import argparse,collections,hashlib,json,re
from pathlib import Path
import batch_build,pipeline,preannotate
ROOT=pipeline.ROOT
HERE=Path(__file__).resolve().parent
OUT=batch_build.OUT
SOURCE='dataset/LongMemEval/longmemeval_s_cleaned.json'

def to_candidate(record,index):
    if record['question_type'] not in ('multi-session','temporal-reasoning') or record['question_id'].endswith('_abs'):return None
    refs=pipeline.user_turns(record,index);sessions=sorted({r['session_index'] for r in refs})
    if len(sessions)<2:return None
    old=[x for x in refs if x['session_index']==sessions[0]];new=[x for x in refs if x['session_index']==sessions[-1]]
    if not old or not new:return None
    return {'id':'lme-extra-'+record['question_id'],'source':{'dataset':'LongMemEval-S cleaned','source_file':SOURCE,'source_record_id':record['question_id'],'source_record_index_zero_based':index,'record_json_pointer':f'/{index}','original_question_type':record['question_type'],'official_qa':{'question':record['question'],'answer':record['answer'],'evidence':None,'key_memory_points':None},'old_source_turns':old,'new_source_turns':new},'was_pilot':False,'pilot_id':None,'screen_status':'additional_machine_recall_not_semantically_verified'}

def priority(c):
    s=c['source'];q=s['official_qa']['question'].lower();t=' '.join(x['text'] for x in s['new_source_turns']).lower()
    return (0 if re.search(r'\b(?:changed|currently|current|now|previous|previously|before|after|increase|decrease|instead|compared|first|last|earlier|later)\b',q) else 1,0 if re.search(r'\b(?:used to|now|switched|changed|instead|no longer|previously|increased|decreased|recently|more than|less than)\b',t) else 1,c['id'])

def screen():
    rows=json.loads((ROOT/SOURCE).read_text(encoding='utf8'));existing=preannotate.read(HERE/'candidates/longmemeval.jsonl');seen=set()
    # Hash literal paired old/new user turns to prevent exact repeated conversations.
    def key(c):return hashlib.sha256(json.dumps([[x['text'] for x in c['source']['old_source_turns']],[x['text'] for x in c['source']['new_source_turns']]],ensure_ascii=False).encode()).hexdigest()
    for c in existing:seen.add(key(c))
    out=[];dup=0
    for i,r in enumerate(rows):
        c=to_candidate(r,i)
        if c is None:continue
        fingerprint=key(c)
        if fingerprint in seen:dup+=1;continue
        seen.add(fingerprint);out.append(c)
    out.sort(key=priority);pipeline.write_rows(HERE/'candidates/longmemeval_additional.jsonl',out)
    stats={'source_file':SOURCE,'source_sha256':pipeline.digest(ROOT/SOURCE),'original_records':len(rows),'additional_machine_recall':len(out),'exact_duplicate_session_pairs_removed':dup,'by_question_type':dict(collections.Counter(c['source']['original_question_type'] for c in out)),'note':'Not semantically verified. Answer sessions are discovery only; each suggested update must pass evidence and consistency checks.'}
    (HERE/'candidates/longmemeval_additional_stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n');return out,rows,stats

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--screen-only',action='store_true');args=parser.parse_args()
    candidates,doc,stats=screen();print(json.dumps(stats,ensure_ascii=False),flush=True)
    if args.screen_only:return
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    decision_path=OUT/'extra_decisions.jsonl';done={}
    if decision_path.exists():
        for x in preannotate.read(decision_path):done[x['id']]=x
    pending=[c for c in candidates if not batch_build.is_final_status(done.get(c['id'],{}).get('status'))]
    import concurrent.futures
    for i in range(0,len(pending),20):
        chunk=pending[i:i+20]
        with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
            for f in concurrent.futures.as_completed([pool.submit(batch_build.run_candidate,c,doc) for c in chunk]):
                result=f.result();batch_build.append(decision_path,result);done[result['id']]=result;print(result['id'],result['status'],result.get('reason',''),flush=True)
        print('EXTRA_PROGRESS',dict(collections.Counter(x['status'] for x in done.values())),flush=True)
        if any(done[c['id']]['status']=='api_error' for c in chunk):print('API errors: stopping for safe resume',flush=True);break
        # Gather a healthy surplus for the stricter post-audit, then stop.
        old=preannotate.read(OUT/'decisions.jsonl');initial=sum(x.get('status')=='accepted' and x.get('source_dataset','').startswith('LongMemEval') for x in old)
        if initial+sum(x['status']=='accepted' for x in done.values())>=100:break
if __name__=='__main__':main()
