"""Summarize completed Bemula runs using persisted audits and read-only stores."""
import collections
import json
import pickle
import sqlite3
from pathlib import Path


def read_jsonl(path):
    path=Path(path)
    return [json.loads(x) for x in path.read_text(encoding='utf8').splitlines() if x.strip()] if path.exists() else []


def summarize_actions(records):
    counts={event:{'written':0,'skipped':0,'unprocessed':0,'unknown':0,'stages':{k:0 for k in ('step2','patch_check','step4','delete_guard')},'statuses':{}} for event in ('ADD','UPDATE','DELETE')}
    for row in records:
        audit=row.get('action_audit')
        if not isinstance(audit,dict):continue
        for entry in audit.get('actions',[]):
            if not isinstance(entry,dict):continue
            event=(entry.get('action') or {}).get('event');status=entry.get('status','unknown')
            if event not in counts:continue
            item=counts[event];item['statuses'][status]=item['statuses'].get(status,0)+1
            if status=='written':item['written']+=1
            elif status=='pending':item['unprocessed']+=1;item['skipped']+=1
            elif status=='rejected' or status.startswith('skipped_'):item['skipped']+=1
            else:item['unknown']+=1
            stage=entry.get('stage')
            if stage in item['stages'] and status!='written':item['stages'][stage]+=1
    return counts


def parent_counts(run_dir):
    run_dir=Path(run_dir);rows=read_jsonl(run_dir/'retrieval_audit.jsonl')
    pairs=collections.defaultdict(set)
    for row in rows:
        key=(row.get('instance_id'),row.get('variant'))
        if key[0] and key[1] in ('control','forget') and row.get('user_id'):pairs[key].add(row['user_id'])
    if len(pairs)!=6 or any(len(ids)!=1 for ids in pairs.values()):
        raise ValueError('expected exactly six unambiguous completed instance/variant users')
    users={next(iter(ids)):key for key,ids in pairs.items()}
    if len(users)!=6:raise ValueError('user ID reused across variants')
    path=(run_dir/'memory_qdrant/collection/memory/storage.sqlite').resolve()
    con=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)
    totals=collections.Counter()
    try:
        for blob, in con.execute('select point from points'):
            point=pickle.loads(blob);uid=point.payload.get('user_id')
            if uid in users:totals[uid]+=1
    finally:con.close()
    details=[{'instance_id':key[0],'variant':key[1],'user_id':uid,'parents':totals[uid]} for uid,key in sorted(users.items(),key=lambda item:item[1])]
    return {'total':sum(x['parents'] for x in details),'by_variant':details}
