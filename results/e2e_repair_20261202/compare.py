#!/usr/bin/env python3
"""Compare the fixed run with the frozen CASP and native baseline readbacks."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
BEFORE = ROOT / 'results/e2e_diagnosis_20261202/end-to-end-20261202T091956-48d59481'
native_runs = sorted(OUT.glob('native-*'))
NATIVE = native_runs[-1] if native_runs else ROOT / 'results/e2e_diagnosis_20261202/native-20261202T092517-716570ff'
AFTER = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(OUT.glob('end-to-end-*'))[-1]

def read(path):
    if not path.exists(): return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

def load(folder, native=False):
    records = {r['sample_id']: r for r in read(folder / 'predictions.jsonl')}
    traces = {}
    ids = {}
    for event in read(folder / 'trace.jsonl'):
        sid = event.get('sample_id')
        traces.setdefault(sid, []).append(event)
        if event.get('kind') == 'retrieval' and sid in records:
            for hit in event['hits']:
                if hit.get('memory') == records[sid]['old_memory']:
                    ids.setdefault(sid, hit['id'])
    if native:
        ids = {sid: row.get('initial_id') for sid, row in records.items()}
    return records, traces, ids

before, before_trace, before_ids = load(BEFORE)
after, after_trace, after_ids = load(AFTER)
native, native_trace, native_ids = load(NATIVE, True)

def original(row, mid):
    if not row: return '未完成'
    values = [x['memory'] for x in row.get('database_readback', []) if x.get('id') == mid]
    return values[0] if values else ('原 ID 未记录' if mid is None else '原记录已删除')

def status(row):
    if not row: return '未完成'
    error = row.get('error')
    return row['status'] + ((': ' + error) if error else '')

def route(row, trace):
    if not row: return '未完成'
    actions = row.get('result', {}).get('results', row.get('completed_actions', []))
    retained = [a for a in actions if a.get('event') == 'RETAIN']
    if any(x.get('kind') == 'pipeline_stage' and x.get('stage') == 'detect' for x in trace):
        if row.get('error', '').startswith('Rejected:'): return 'CASP 局部管线拒绝'
        if row.get('error', '').startswith('PartialBatchError'): return '进入局部管线；批次部分失败'
        if retained: return 'CASP 局部拒绝，删除保护 RETAIN：' + str(retained[0].get('reason', ''))
        return '进入 CASP 局部管线'
    if any('casp_mem/pipeline.py' in x.get('traceback', '') for x in trace):
        return 'CASP 局部管线失败'
    if row.get('error'): return '局部管线前失败（见状态）'
    if retained: return '删除保护 RETAIN：' + str(retained[0].get('reason', ''))
    responses = [x.get('response', '') for x in trace if x.get('kind') == 'action_decision']
    if responses:
        try:
            text = responses[-1].strip()
            if text.startswith('```'): text = text.split('\n', 1)[1].rsplit('```', 1)[0]
            actions = json.loads(text).get('memory', [])
            if not any(a.get('event') in {'UPDATE', 'DELETE'} for a in actions):
                return '上游未路由 UPDATE／DELETE'
            return '上游决策含 UPDATE／DELETE；未观察到局部管线'
        except (ValueError, TypeError, AttributeError):
            pass
    return '未观察到局部管线'

rows = read(ROOT / 'dataset/memory_update_pilot/smoke.jsonl')
lines = ['# 修复前后端到端对照', '',
         '修复前及修复后为同模型、同设置的独立运行；原生是上一轮同设置的独立对照。'
         '接口成功不代表语义正确，原生状态包含运行器捕获的内部动作错误。完整数据库记录见 database_readback.md。', '',
         '| 样本 | 修复前 CASP | 修复后 CASP | 修复后路径 | 修复前原记录回读 | 修复后原记录回读 | 原生对照原记录回读 | 原生对照状态 |', '|---|---|---|---|---|---|---|---|']
for row in rows:
    sid = row['id']
    cells = [sid, status(before.get(sid)), status(after.get(sid)), route(after.get(sid), after_trace.get(sid, [])),
             original(before.get(sid), before_ids.get(sid)), original(after.get(sid), after_ids.get(sid)),
             original(native.get(sid), native_ids.get(sid)), status(native.get(sid))]
    lines.append('| ' + ' | '.join(c.replace('|', '\\|').replace('\n', ' ') for c in cells) + ' |')
lines += ['', '## 结果解释与边界', '',
          '- 接口 success 不是语义成功：未路由 UPDATE、删除保护 RETAIN 和批次部分写入须结合全部回读判断。',
          '- 健身样本中新证据的周二会议与通常健身时间之间可能存在条件歧义，最终解释需要人工复核。',
          '- 低矛盾分数下的未提及词检查和模型语义审查是保守启发式，不是事实保留的形式化证明，可能误拒。',
          '- 同一句中混有可编辑跨度和锁定碎片时仍可能因碎片 NLI 审计产生保守拒绝；未降低相关安全检查。',
          '- 每条仅运行一次；修复前、修复后和同轮原生均采用相同本地模型服务设置及独立用户和数据库。']
(OUT / 'comparison.md').write_text('\n'.join(lines) + '\n')

details = ['# 逐样本完整数据库回读', '', '原记录通过初始 ID 或同内容检索命中识别；新增记录也全部列出。']
for row in rows:
    sid = row['id']
    details += ['', '## ' + sid, '', '**原始记忆：** ' + row['old_memory']]
    for name, source, ids in [('修复前 CASP', before, before_ids), ('修复后 CASP', after, after_ids), ('原生 Mem0 对照', native, native_ids)]:
        result = source.get(sid)
        details += ['', '### ' + name, '', '状态：' + status(result), '']
        if result is None:
            details.append('未完成。')
            continue
        for memory in result.get('database_readback', []):
            marker = '（原记录）' if memory.get('id') == ids.get(sid) else ''
            details.append('- ' + marker + memory['memory'].replace('\n', ' '))
(OUT / 'database_readback.md').write_text('\n'.join(details) + '\n')
