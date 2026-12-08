#!/usr/bin/env python3
import collections, json
from pathlib import Path
p=Path(__file__).resolve().parent
state=p/'status.json'
if state.exists():
    print('运行状态:', json.dumps(json.loads(state.read_text()),ensure_ascii=False))
else:
    print('运行状态: 尚未启动')
results=p/'casp/predictions.jsonl'
if results.exists():
    rows=[json.loads(line) for line in results.read_text().splitlines() if line.strip()]
    print(f'CASP 样本: {len(rows)}/72；状态: {dict(collections.Counter(r.get("status") for r in rows))}；fallback_add: {sum(r.get("fallback_add") is True for r in rows)}')
for method in ('casp','mem0'):
    cache=p/f'{method}_eval/judge_cache.jsonl'
    if cache.exists():
        rows=[json.loads(line) for line in cache.read_text().splitlines() if line.strip()]
        print(f'{method} 裁判缓存记录: {len(rows)} 条（包含重试，并非样本数）')
report=p/'final_comparison.md'
if report.exists(): print('最终报告:',report)
print('详细日志:',p)
