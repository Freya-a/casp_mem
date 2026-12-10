#!/usr/bin/env python3
"""Compare all available metrics and groups for the requested five runs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
PATHS = {
    'CASP v2': OUT/'casp_eval/metrics.json',
    'CASP 旧版': ROOT/'results/memory_update_72_final_20261207/casp_eval/metrics.json',
    'Mem0': ROOT/'results/memory_update_72_final_20261207/mem0_eval/metrics.json',
    'A-MEM': ROOT/'results/amem_72_20261208/eval/metrics.json',
    'MemoryBank': ROOT/'results/memorybank_72_20261208/eval/metrics.json',
}
runs = {name:json.loads(path.read_text()) for name,path in PATHS.items()}
hashes = {d['inputs']['dataset_sha256'] for d in runs.values()}
if len(hashes)!=1: raise ValueError('dataset hash mismatch across runs')
for key in ('judge_prompt_sha256','audit_prompt_version','halumem_update_prompt_sha256'):
    if len({d['inputs'].get(key) for d in runs.values()}) != 1: raise ValueError(f'{key} mismatch across runs')
if any(d['groups']['Overall']['sample_count'] != 72 or any(d['diagnostics'].values()) for d in runs.values()):
    raise ValueError('incomplete run or invalid predictions')
groups = ['Overall','source:LongMemEval','source:HaluMem-Medium','A','B','C']
lines = ['# 72 条 CASP-Mem 五方完整指标对比','',
         '五组使用同一数据集及本地 32B 裁判口径；旧组复用原有评测结果。每格 n 为有效分母。',
         'HaluMem 更新指标 all 分母排除空检索；原题指标来自改编子集。',
         'CFR 为 forgetting_rate；AUSR 为 joint_update_success。耗时和 token 为更新阶段均值。','']
names = list(runs)
def fmt(m):
    value = m.get('value')
    text = 'N/A' if value is None else f'{value:.4f}'
    text += f" (n={m['n']})"
    if m.get('n_all') is not None:
        x=m.get('value_all'); text += f"; all={'N/A' if x is None else f'{x:.4f}'} (n={m['n_all']})"
    if m.get('n_population') is not None:
        text += f"; 总={m['n_population']}, 空={m['n_empty_retrieval']}, 未知={m['n_unknown_retrieval']}"
    return text
for group in groups:
    blocks = [d['groups'][group] for d in runs.values()]
    if len({b['sample_count'] for b in blocks})!=1: raise ValueError(f'group mismatch: {group}')
    lines += [f"## {group} (n={blocks[0]['sample_count']})",'',
              '| 指标 | '+' | '.join(names)+' |', '| --- |'+' ---: |'*len(names)]
    metrics = list(blocks[0]['metrics'])
    for metric in metrics:
        lines.append('| '+metric+' | '+' | '.join(fmt(b['metrics'][metric]) for b in blocks)+' |')
    lines += ['', '| 动作与审计计数 | '+' | '.join(names)+' |', '| --- |'+' ---: |'*len(names)]
    keys = sorted(set().union(*(b.get('audit_counts',{}) for b in blocks)))
    for key in keys:
        cells=[]
        for b in blocks:
            v=b.get('audit_counts',{}).get(key)
            cells.append('N/A' if v is None else f"{v['count']}/{v['denominator']}")
        lines.append('| '+key+' | '+' | '.join(cells)+' |')
    lines.append('')
(OUT/'comparison.md').write_text('\n'.join(lines)+'\n')
print('wrote',OUT/'comparison.md')
