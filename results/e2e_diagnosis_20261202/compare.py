#!/usr/bin/env python3
"""Make an auditable status and original-record readback table; not a semantic grader."""
import json
from collections import defaultdict
from pathlib import Path

root = Path(__file__).parent
casp_dir = next(root.glob('end-to-end-*'))
native_dir = next(root.glob('native-*'))
def read(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
casp = {x['sample_id']: x for x in read(casp_dir / 'predictions.jsonl')}
native = {x['sample_id']: x for x in read(native_dir / 'predictions.jsonl')}
old_ids = {}
for event in read(casp_dir / 'trace.jsonl'):
    if event.get('kind') == 'retrieval':
        row = casp.get(event['sample_id'])
        for hit in event['hits']:
            if row and hit.get('memory') == row['old_memory']:
                old_ids.setdefault(event['sample_id'], hit['id'])

def cell(row, mid):
    if not row:
        return '未完成'
    actions = row.get('result', {}).get('results', row.get('completed_actions', []))
    counts = defaultdict(int)
    for a in actions:
        counts[a.get('event', '?')] += 1
    status = row['status'] + (': ' + row['error'] if row.get('error') else '')
    ops = ', '.join(f'{k}×{v}' for k, v in counts.items()) or '无已报告动作'
    matches = [x['memory'] for x in row.get('database_readback', []) if x['id'] == mid]
    if mid is None:
        matches = [x['memory'] for x in row.get('database_readback', []) if x['memory'] == row['old_memory']]
        original = matches[0] if matches else '初始 ID 未记录，需查轨迹/存储'
    else:
        original = matches[0] if matches else '原 ID 未找到'
    return (status + '<br>' + ops + '<br>原 ID 回读：' + original).replace('|', '\\|').replace('\n', ' ')

lines = ['# 11 条端到端原始记录回读对照', '',
         '同一 Qwen3-8B 服务，独立 Qdrant/SQLite 和用户；表中成功是接口状态，并非语义评分。'
         '完整新增记录、部分动作与请求见各自 predictions.jsonl 和 trace.jsonl。', '',
         '| 样本 | CASP | 复制版原生 Mem0 |', '|---|---|---|']
rows = read(Path(__file__).parents[2] / 'dataset/memory_update_pilot/smoke.jsonl')
for row in rows:
    sid = row['id']
    n = native.get(sid)
    lines.append(f'| {sid} | {cell(casp.get(sid), old_ids.get(sid))} | {cell(n, n.get("initial_id") if n else None)} |')
(root / 'comparison.md').write_text('\n'.join(lines) + '\n')

details = ['# 11 条样本的完整数据库回读', '',
           '每条均为独立用户；标记“原记录”的 ID 来自初始写入或同内容的检索命中。'
           '下列内容是数据库回读，不等于人工语义评分。']
for row in rows:
    sid = row['id']
    details.extend(['', '## ' + sid, '', '**原始记忆：** ' + row['old_memory']])
    for title, result, mid in [('CASP', casp.get(sid), old_ids.get(sid)),
                               ('原生 Mem0', native.get(sid), native.get(sid, {}).get('initial_id'))]:
        details.extend(['', '### ' + title, ''])
        if not result:
            details.append('未完成。')
            continue
        details.append('状态：' + result['status'] + (('；' + result['error']) if result.get('error') else ''))
        details.append('')
        for item in result.get('database_readback', []):
            marker = '（原记录）' if item['id'] == mid else ''
            details.append('- ' + marker + item['memory'].replace('\n', ' '))
(root / 'database_readback.md').write_text('\n'.join(details) + '\n')
