#!/usr/bin/env python3
import collections, json
from pathlib import Path
p=Path(__file__).resolve().parent
try:
    status=json.loads((p/'status.json').read_text());print('阶段:',status.get('stage'),'更新时间:',status.get('updated_at'))
    if status.get('error'):print('错误:',status['error'])
except (OSError,ValueError):print('状态暂不可用')
for method in ('casp','mem0'):
    f=p/method/'predictions.jsonl'; rows=[]
    if f.exists():
        for line in f.read_text().splitlines():
            try:rows.append(json.loads(line))
            except ValueError:pass
    counts=collections.Counter(x.get('error_type','success') for x in rows)
    print(f'{method.upper()}: {len(rows)}/72',dict(counts))
    cache=p/(method+'_eval')/'judge_cache.jsonl'
    if cache.exists():
        judgments=[]
        for line in cache.read_text().splitlines():
            try:judgments.append(json.loads(line))
            except ValueError:pass
        print('  裁判缓存:',dict(collections.Counter(x.get('status') for x in judgments)))
print('结果目录:',p)
