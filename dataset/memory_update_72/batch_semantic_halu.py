#!/usr/bin/env python3
"""Recall HaluMem update/official-QA pairs with similar, nonidentical evidence text."""
import collections,json,re
from pathlib import Path
import pipeline,preannotate
HERE=Path(__file__).resolve().parent
STOP={'user','their','from','with','that','this','have','they','after','about','which','where','what','been','into','current','updated','change','changed','during','through','because','recently','memory','original','prefers','preference','status'}

def tokens(text):return {x for x in re.findall(r'[a-z0-9]+',text.lower()) if len(x)>=4 and x not in STOP}

def user_candidates(user,line,existing,pilot=None):
    pilot=pilot or {};questions=[]
    for qi,s in enumerate(user['sessions']):
        for qj,q in enumerate(s.get('questions',[])):
            if not isinstance(q.get('question'),str) or not isinstance(q.get('answer'),str) or not q.get('evidence'):continue
            for ev in q['evidence']:
                if isinstance(ev.get('memory_content'),str):questions.append((qi,qj,q,tokens(ev['memory_content'])))
    result=[]
    for si,s in enumerate(user['sessions']):
        turns=[{'json_pointer':f'/sessions/{si}/dialogue/{ti}/content','text':t['content'],'turn_index':ti} for ti,t in enumerate(s.get('dialogue',[])) if t.get('role')=='user' and isinstance(t.get('content'),str)]
        if not turns:continue
        for pi,p in enumerate(s.get('memory_points',[])):
            ident=f'halu-{line:02d}-{si:03d}-{pi:03d}'
            if ident in existing or str(p.get('is_update')).lower()!='true' or not p.get('original_memories'):continue
            words=tokens(p.get('memory_content',''));best=None
            for qi,qj,q,other in questions:
                if qi<si or not words or not other:continue
                overlap=len(words&other);score=2*overlap/(len(words)+len(other))
                if overlap>=4 and score>=.7 and (best is None or score>best[0]):best=(score,qi,qj,q)
            if not best:continue
            score,qi,qj,q=best;point=f'/sessions/{si}/memory_points/{pi}';key=(user['uuid'],point)
            source={'dataset':'HaluMem-Medium','source_file':pipeline.HALU,'source_record_id':user['uuid'],'dataset_line_one_based':line,'memory_point_json_pointer':point,'official_question_json_pointer':f'/sessions/{qi}/questions/{qj}','original_memory_point':p,'official_evidence_relation':{'method':'lexical_recall_only','token_f1':round(score,4),'semantic_alignment':'pending_independent_audit'},'old_source_fields':[{'json_pointer':f'{point}/original_memories/{j}','text':v} for j,v in enumerate(p['original_memories'])]+[{'json_pointer':'/persona_info','text':user['persona_info']}],'new_source_turns':turns,'official_qa':{'question':q['question'],'answer':q['answer'],'evidence':q['evidence'],'key_memory_points':[e['memory_content'] for e in q['evidence']],'original_question':q}}
            result.append({'id':ident,'source':source,'was_pilot':key in pilot,'pilot_id':pilot.get(key),'screen_status':'similar_official_evidence_recall_not_semantically_verified'})
    return result

def main():
    existing={x['id'] for name in ('halumem.jsonl','halumem_additional.jsonl') for x in preannotate.read(HERE/'candidates'/name)};p=preannotate.read(pipeline.ROOT/pipeline.PILOT);pilot={(x['source']['source_record_id'],x['source'].get('memory_point_json_pointer')):x['id'] for x in p if x['source']['dataset']=='HaluMem-Medium'}
    users=preannotate.read(pipeline.ROOT/pipeline.HALU);rows=[]
    for i,u in enumerate(users,1):rows.extend(user_candidates(u,i,existing,pilot))
    pipeline.write_rows(HERE/'candidates/halumem_similar_evidence.jsonl',rows)
    stats={'source_sha256':pipeline.digest(pipeline.ROOT/pipeline.HALU),'additional_candidates':len(rows),'per_user':dict(sorted(collections.Counter(x['source']['dataset_line_one_based'] for x in rows).items())),'threshold':'at least four shared meaningful tokens and token F1 >= 0.70','note':'Lexical association is not truth; official question, complete evidence and its relation to the update must pass independent semantic audit.'}
    (HERE/'candidates/halumem_similar_evidence_stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n');print(json.dumps(stats,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
