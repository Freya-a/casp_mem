#!/usr/bin/env python3
import collections,json
from pathlib import Path
p=Path(__file__).resolve().parent
try:
    status=json.loads((p/'status.json').read_text())
    print('阶段:',status.get('stage'),'更新时间:',status.get('updated_at'))
    if status.get('error'):print('错误:',status['error'])
except (OSError,ValueError):print('后台状态尚不可用')
for label,path in [('中断前保留',p/'completed_before_detach.jsonl'),('后台续跑',p/'remaining_casp/predictions.jsonl')]:
    try: rows=[json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    except (OSError,ValueError): rows=[]
    print(label,':',len(rows),'条',dict(collections.Counter(x.get('error_type','success') for x in rows)))
cache=p/'eval/judge_cache.jsonl'
if cache.exists():
    rows=[]
    for line in cache.read_text().splitlines():
        try:rows.append(json.loads(line))
        except ValueError:pass
    print('裁判缓存:',dict(collections.Counter(x.get('status') for x in rows)))
print('结果目录:',p)
