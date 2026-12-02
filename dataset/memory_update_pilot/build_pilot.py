#!/usr/bin/env python3
"""Rebuild the manually curated, pending-review pilot from the local sources."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
LONG = ROOT / 'dataset/LongMemEval/longmemeval_s_knowledge_update.json'
HALU = ROOT / 'dataset/HaluMem-Medium/HaluMem-Medium.jsonl'
D = json.loads(LONG.read_text(encoding='utf-8'))
# (index, type, old session, old turn indices, new session, new turn indices,
#  clauses, affected, updated question/answer, invariant question/answer)
SPECS = [
 (4,'A',3,[4,8],19,[2],
  ['I do yoga twice a week.', 'I had a therapist to talk to.'],[1],
  ('How often do I now attend yoga classes?', 'Three times a week.'),('What kind of professional had I talked to about my concerns?', 'A therapist.')),
 (7,'A',6,[6],29,[4],
  ['I currently own three bikes.', 'I own a mountain bike.'],[1],
  ('How many bikes do I now own?', 'Four.'),('Which bike do I own for trail rides?', 'A mountain bike.')),
 (13,'A',0,[10],6,[2],
  ['I lead a team of four engineers.', 'My role is Senior Software Engineer.'],[1],
  ('How many engineers do I currently lead?', 'Five.'),('What is my role?', 'Senior Software Engineer.')),
 (23,'A',1,[0,6],19,[0],
  ['My French press ratio is one tablespoon of coffee to six ounces of water.', 'I signed up for a coffee subscription service.'],[1],
  ('What is my current French press coffee-to-water ratio?', 'One tablespoon of coffee to five ounces of water.'),('What kind of subscription service had I signed up for?', 'A coffee subscription service.')),
 (64,'C',13,[2],40,[0],
  ["Five members of Rachel's ten-person team are women.", "Rachel's team has equal numbers of women and other team members.", 'Rachel is my former manager.'],[1,2],
  ("Does Rachel's team still have equal numbers of women and other team members?", 'No. Six of the ten members are women and four are not.'),('What is my prior working relationship with Rachel?', 'She is my former manager.')),
 (67,'A',2,[0],13,[6],
  ['My morning coffee limit is one cup.', 'I use a darker roast for coffee.'],[1],
  ('What is my new morning coffee limit?', 'Two cups.'),('What kind of coffee roast do I use?', 'A darker roast.')),
 (44,'B',6,[4],40,[2,4],
  ['I usually go to the gym at 7:00 pm.', 'I usually go to the gym on Mondays, Wednesdays, and Fridays.'],[1],
  ('At what time do I now usually go to the gym?', '6:00 pm.'),('On which days do I usually go to the gym?', 'Mondays, Wednesdays, and Fridays.')),
 (51,'B',1,[0,6],38,[0],
  ['I play tennis with my friends weekly.', 'I play tennis with my friends at the local park.'],[1],
  ('How often do I now play tennis with my friends at the local park?', 'Every other week.'),('Where do I play tennis with my friends?', 'At the local park.')),
 (19,'B',24,[2,4],38,[0,4],
  ['I see Dr. Smith for therapy every two weeks.', 'Dr. Smith has advised me to set healthy boundaries.'],[1],
  ('How often do I now see Dr. Smith?', 'Every week.'),('What has Dr. Smith advised me to set?', 'Healthy boundaries.')),
 (5,'C',1,[4,8,10],36,[4,10],
  ['My mom uses a paper grocery list.', 'My mom and I use different grocery list methods.', 'I chose brown butter sage sauce for cauliflower gnocchi.'],[1,2],
  ('Does my mom now use the same grocery list method as me?', 'Yes. We use the same grocery list app.'),('Which sauce did I choose for the cauliflower gnocchi?', 'Brown butter sage sauce.')),
]

def excerpt(r, i, j, k):
    return {'json_pointer': f'/{i}/haystack_sessions/{j}/{k}/content',
            'session_index_zero_based': j, 'session_id': r['haystack_session_ids'][j],
            'session_date': r['haystack_dates'][j], 'turn_index_zero_based': k,
            'role': r['haystack_sessions'][j][k]['role'],
            'text': r['haystack_sessions'][j][k]['content']}

rows=[]
for idx, typ, old_s, old_t, new_s, new_t, cs, affected, qu, qi in SPECS:
    r=D[idx]
    assert r['question_type']=='knowledge-update'
    assert all(r['haystack_sessions'][s][t]['role']=='user' for s, ts in [(old_s,old_t),(new_s,new_t)] for t in ts)
    old=' '.join(cs)
    clauses=[]
    offset=0
    for n, c in enumerate(cs,1):
        start=old.index(c,offset);end=start+len(c);offset=end
        clauses.append({'id':f'c{n}','text':c,'start_char':start,'end_char_exclusive':end})
    invariants=[{'clause_id':c['id'],'text':c['text'],'start_char':c['start_char'],'end_char_exclusive':c['end_char_exclusive']} for n,c in enumerate(clauses,1) if n not in affected]
    old_refs=[excerpt(r,idx,old_s,k) for k in old_t]
    new_refs=[excerpt(r,idx,new_s,k) for k in new_t]
    rows.append({'id':f'pilot-{typ}-{r["question_id"]}',
     'review_status':'待人工复核','annotation_method':'助手逐条筛选与整理的预标注；未使用 Qwen3-8B',
     'source':{'dataset':'LongMemEval-S cleaned knowledge-update','source_file':str(LONG.relative_to(ROOT)),
      'source_record_id':r['question_id'],'source_record_index_zero_based':idx,
      'record_json_pointer':f'/{idx}','source_question':r['question'],'source_answer':r['answer'],
      'old_source_turns':old_refs,'new_source_turns':new_refs},
     'old_memory':old,'old_memory_construction':'根据同一原始用户对话中旧会话的陈述，按第一人称整理为独立句；不添加实体或事实。详见 old_source_turns。',
     'new_evidence':'\n'.join(x['text'] for x in new_refs),'scenario_type':typ,
     'old_clauses':clauses,'gold_affected_ids':[f'c{n}' for n in affected],
     'gold_invariant_spans':invariants,
     'qa_updated':{'question':qu[0],'answer':qu[1]},'qa_invariant':{'question':qi[0],'answer':qi[1]},
     **({'annotation_note':('c2 根据旧对话中本人用应用、母亲用纸质清单推得；新证据明确两人使用相同应用，使该关联失效。c3 为独立的菜谱选择，后续对话再次提及。' if idx==5 else '旧对话称十人中一半是女性，c1 和 c2 因此可由简单算术推出；新证据称十人中六人是女性，使人数相等这一关联失效。')} if typ=='C' else {})})

hu = json.loads(HALU.read_text(encoding='utf-8').splitlines()[19])
hs, hp = 25, 1
point = hu['sessions'][hs]['memory_points'][hp]
assert str(point['is_update']).lower() == 'true'
old = 'Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.'
c1 = 'Christopher Anderson dislikes horror films.'
c2 = 'Christopher Anderson was born on 1984-01-15.'
new_turns = []
for ti in (0, 4, 6):
    turn = hu['sessions'][hs]['dialogue'][ti]
    assert turn['role'] == 'user'
    new_turns.append({'json_pointer':f'/sessions/{hs}/dialogue/{ti}/content',
                      'turn_index_zero_based':ti,'role':turn['role'],
                      'timestamp':turn['timestamp'],'text':turn['content']})
rows.append({'id':'pilot-A-halumem-20-25-1', 'review_status':'待人工复核',
 'annotation_method':'助手逐条筛选与整理的预标注；未使用 Qwen3-8B',
 'source':{'dataset':'HaluMem-Medium','source_file':str(HALU.relative_to(ROOT)),
  'source_record_id':hu['uuid'],'dataset_line_one_based':20,
  'memory_point_json_pointer':f'/sessions/{hs}/memory_points/{hp}',
  'memory_point_annotation_index':point['index'],
  'old_source_fields':[{'json_pointer':f'/sessions/{hs}/memory_points/{hp}/original_memories/0',
                        'text':point['original_memories'][0]},
                       {'json_pointer':'/persona_info','text':hu['persona_info']}],
  'original_memory_point':point,'new_source_turns':new_turns},
 'old_memory':old,
 'old_memory_construction':'第一句整理自该更新点 original_memories；第二句整理自同一用户 persona_info 的出生日期。两项均保留原字段原文及 JSON Pointer，未修改源数据。',
 'new_evidence':'\n'.join(x['text'] for x in new_turns),'scenario_type':'A',
 'old_clauses':[{'id':'c1','text':c1,'start_char':0,'end_char_exclusive':len(c1)},
                {'id':'c2','text':c2,'start_char':len(c1)+1,'end_char_exclusive':len(old)}],
 'gold_affected_ids':['c1'],
 'gold_invariant_spans':[{'clause_id':'c2','text':c2,'start_char':len(c1)+1,'end_char_exclusive':len(old)}],
 'qa_updated':{'question':"What is Christopher's current attitude toward exploring horror films?",'answer':'He is more open to exploring them.'},
 'qa_invariant':{'question':'When was Christopher Anderson born?','answer':'1984-01-15.'},
 'annotation_note':'新证据只支持更愿意尝试，不应标成喜欢所有恐怖片；出生日期与观影偏好无关。'})

smoke = []
for t in 'ABC':
    choices = [r for r in rows if r['scenario_type']==t]
    if t == 'A':
        choices = choices[:5] + [choices[-1]]
    smoke.extend(choices[:6])
for filename, selected in (('pilot.jsonl',rows),('smoke.jsonl',smoke)):
    with (OUT/filename).open('w',encoding='utf-8') as f:
        for row in selected:
            f.write(json.dumps(row,ensure_ascii=False)+'\n')
summary={'requested':{'A':40,'B':40,'C':40},'requested_smoke':{'A':6,'B':6,'C':6},
 'actual':{t:sum(r['scenario_type']==t for r in rows) for t in 'ABC'},
 'smoke_actual':{t:sum(r['scenario_type']==t for r in smoke) for t in 'ABC'},
 'input_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (LONG,HALU)},
 'review_status':'全部待人工复核','qwen3_8b_used':False,'construction':'助手逐条整理来源事实、附逐条来源原文；冒烟集是主集子集'}
summary['shortfall']={t:summary['requested'][t]-summary['actual'][t] for t in 'ABC'}
summary['smoke_shortfall']={t:summary['requested_smoke'][t]-summary['smoke_actual'][t] for t in 'ABC'}
(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False,indent=2))
