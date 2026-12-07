#!/usr/bin/env python3
"""Audit the existing quarantine and review queues without network or mutations."""
import collections,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
def read(path):
 with path.open(encoding='utf8') as f:return [json.loads(x) for x in f if x.strip()]
q=read(HERE/'quarantine.jsonl');accepted=read(HERE/'benchmark.jsonl');users=read(ROOT/'dataset/HaluMem-Medium/HaluMem-Medium.jsonl');errors=read(HERE/'batch/api_errors_final.jsonl')
counts=collections.defaultdict(collections.Counter);sub=collections.defaultdict(collections.Counter);queue=[];user_q=collections.defaultdict(list)
for x in q:
 sid=x['id'];source='HaluMem-Medium' if sid.startswith('halu-') else 'LongMemEval' if sid.startswith('lme-') else 'unknown';reason=x.get('reason','unknown');counts[source][reason]+=1
 uid=int(sid.split('-')[1]) if source=='HaluMem-Medium' else None
 if uid:user_q[uid].append(x)
 d=x.get('detail');dct=d if isinstance(d,dict) else {};audit=dct.get('audit') if isinstance(dct.get('audit'),dict) else {};err=dct.get('errors',[]) if isinstance(dct.get('errors',[]),list) else []
 detail=err if isinstance(d,dict) else d if isinstance(d,list) else []
 if isinstance(detail,list):sub[reason].update(str(e) for e in detail)
 group=None
 if reason=='strict_audit_quarantined' and set(err)=={'unverifiable_invariant_quote'} and audit.get('verdict')=='yes':group='strict_invariant_quote_only'
 elif reason=='qa_alignment_quarantined' and err==['question_neutral_not_yes'] and audit.get('targets_changed_fact')=='yes' and audit.get('answer_matches_new')=='yes':group='qa_neutrality_only'
 elif reason=='final_validation_failure' and isinstance(d,list) and d and set(d)<={'money_amount_mislabeled_B','question_mentions_internal_source_metadata'}:group='classification_or_metadata_only'
 if group:
  row=x.get('proposed_row',{});queue.append({'id':sid,'source':source,'user_line':uid,'queue_reason':group,'scenario_type':row.get('scenario_type'),'recorded_errors':detail,'old_memory':row.get('old_memory'),'new_evidence':row.get('new_evidence'),'qa_updated':row.get('qa_updated'),'qa_invariant':row.get('qa_invariant'),'old_source_fields':row.get('source',{}).get('old_source_fields',[]),'old_source_turns':row.get('source',{}).get('old_source_turns',[]),'audit':audit})
covered={x['source']['source_record_id'] for x in accepted if x['source']['dataset']=='HaluMem-Medium'}
missing=[]
for i,user in enumerate(users,1):
 if user['uuid'] not in covered:
  u=user_q[i];missing.append({'user_line':i,'uuid':user['uuid'],'quarantined':len(u),'reasons':dict(collections.Counter(x['reason'] for x in u)),'priority_review_ids':[x['id'] for x in queue if x['user_line']==i]})
result={'quarantine_total':len(q),'reasons_by_source':{k:dict(v.most_common()) for k,v in counts.items()},'subreasons_nonexclusive':{k:dict(v.most_common()) for k,v in sub.items()},'missing_halu_users':missing,'priority_review':{'count':len(queue),'by_reason':dict(collections.Counter(x['queue_reason'] for x in queue)),'by_source':dict(collections.Counter(x['source'] for x in queue)),'note':'Review leads only: no estimate of eventual acceptance. Later gates may be missing; overlapping user sessions, invalid local truth, source issues and conflicts must be checked manually.'},'api_errors':[{'id':x['id'],'reason':x.get('reason')} for x in errors]}
(HERE/'quarantine_analysis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(HERE/'quarantine_review_queue.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in queue),encoding='utf8')
print(json.dumps({'totals':{k:sum(v.values()) for k,v in counts.items()},'priority':result['priority_review'],'missing':missing,'api_errors':result['api_errors']},ensure_ascii=False,indent=2))
