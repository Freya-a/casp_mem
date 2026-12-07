#!/usr/bin/env python3
"""Expand HaluMem recall without assuming is_update means true replacement."""
import collections,json
from pathlib import Path
import pipeline,preannotate
HERE=Path(__file__).resolve().parent

def user_candidates(user,line,existing,pilot=None):
    pilot=pilot or {};qs=[(si,qi,q) for si,s in enumerate(user['sessions']) for qi,q in enumerate(s.get('questions',[])) if q.get('evidence') and isinstance(q.get('question'),str) and isinstance(q.get('answer'),str)];rows=[]
    for si,s in enumerate(user['sessions']):
        turns=[{'json_pointer':f'/sessions/{si}/dialogue/{ti}/content','text':t['content'],'turn_index':ti} for ti,t in enumerate(s.get('dialogue',[])) if t.get('role')=='user' and isinstance(t.get('content'),str)]
        if not turns:continue
        for pi,p in enumerate(s.get('memory_points',[])):
            if str(p.get('is_update')).lower()!='true' or not p.get('original_memories'):continue
            ident=f'halu-{line:02d}-{si:03d}-{pi:03d}'
            if ident in existing:continue
            matches=[(qsi,qi,q) for qsi,qi,q in qs if qsi>=si and any(e.get('memory_content')==p.get('memory_content') for e in q['evidence'])]
            if not matches:continue
            qsi,qi,q=matches[0];point=f'/sessions/{si}/memory_points/{pi}';key=(user['uuid'],point)
            source={'dataset':'HaluMem-Medium','source_file':pipeline.HALU,'source_record_id':user['uuid'],'dataset_line_one_based':line,'memory_point_json_pointer':point,'official_question_json_pointer':f'/sessions/{qsi}/questions/{qi}','original_memory_point':p,'old_source_fields':[{'json_pointer':f'{point}/original_memories/{j}','text':v} for j,v in enumerate(p['original_memories'])]+[{'json_pointer':'/persona_info','text':user['persona_info']}],'new_source_turns':turns,'official_qa':{'question':q['question'],'answer':q['answer'],'evidence':q['evidence'],'key_memory_points':[e['memory_content'] for e in q['evidence']],'original_question':q}}
            rows.append({'id':ident,'source':source,'was_pilot':key in pilot,'pilot_id':pilot.get(key),'screen_status':'expanded_machine_recall_not_semantically_verified'})
    return rows

def main():
    old=preannotate.read(HERE/'candidates/halumem.jsonl');existing={x['id'] for x in old};p=preannotate.read(pipeline.ROOT/pipeline.PILOT);pilot={(x['source']['source_record_id'],x['source'].get('memory_point_json_pointer')):x['id'] for x in p if x['source']['dataset']=='HaluMem-Medium'}
    users=preannotate.read(pipeline.ROOT/pipeline.HALU);rows=[]
    for i,u in enumerate(users,1):rows.extend(user_candidates(u,i,existing,pilot))
    if pipeline.validate_collection(old+rows):raise ValueError('duplicate candidate')
    pipeline.write_rows(HERE/'candidates/halumem_additional.jsonl',rows)
    stats={'source_file':pipeline.HALU,'source_sha256':pipeline.digest(pipeline.ROOT/pipeline.HALU),'previous_candidates':len(old),'additional_candidates':len(rows),'per_user':dict(sorted(collections.Counter(x['source']['dataset_line_one_based'] for x in rows).items())),'note':'Recall only. Is-update, original memories, user dialogue, and exact official evidence match do NOT prove a local replacement.'}
    (HERE/'candidates/halumem_additional_stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n');print(json.dumps(stats,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
