#!/usr/bin/env python3
import collections,json
from pathlib import Path
p=Path(__file__).resolve().parent
try:
    s=json.loads((p/'status.json').read_text());print('阶段:',s.get('stage'),'更新时间:',s.get('updated_at'))
    if s.get('error'):print('错误:',s['error'])
except (OSError,ValueError):print('状态尚不可用')
try:
    rows=[json.loads(x) for x in (p/'casp/predictions.jsonl').read_text().splitlines() if x.strip()]
except (OSError,ValueError):rows=[]
print(f'CASP: {len(rows)}/4',dict(collections.Counter(x.get('error_type','success') for x in rows)))
for r in rows:
    print(' ',r['sample_id'],r['status'],r.get('error_type',''),round(r.get('elapsed_seconds',0),1),'秒')
cache=p/'eval/judge_cache.jsonl'
if cache.exists():
    rows=[]
    for line in cache.read_text().splitlines():
        try:rows.append(json.loads(line))
        except ValueError:pass
    print('裁判缓存:',dict(collections.Counter(x.get('status') for x in rows)))
print('结果目录:',p)
