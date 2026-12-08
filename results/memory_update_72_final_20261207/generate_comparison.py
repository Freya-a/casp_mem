#!/usr/bin/env python3
import json
from pathlib import Path
p=Path(__file__).resolve().parent
runs=[json.loads((p/name/'metrics.json').read_text()) for name in ('casp_eval','mem0_eval')]
groups=('Overall','source:LongMemEval','source:HaluMem-Medium','A','B','C')
labels={'Overall':'总体','source:LongMemEval':'LongMemEval','source:HaluMem-Medium':'HaluMem-Medium','A':'A 类','B':'B 类','C':'C 类'}
lines=['# 72 条 CASP-Mem 与原生 Mem0 对比','',
       'CASP 为本轮运行且启用 fallback_add；Mem0 复用旧预测和数据库快照。两个方法均使用同一 32B 裁判配置重新评测。',
       'HaluMem 更新阶段使用官方原始更新点与官方提示，按原始更新目标检索前 10 条；本实验是改编子集，不等同官方全量分数。',
       '更新指标的 all 分母只包括检索非空的更新点；有效 n 不含裁判失败。空检索及未知检索分别列出。',
       'confirmed_update 只计 UPDATE 动作且最终回读中同 ID 旧记录发生变化，不能核验的数量单独列出；fallback_add 同时计入保护门拒绝，不计入 UPDATE。','']
for group in groups:
 if not all(group in d['groups'] for d in runs):raise ValueError('missing group '+group)
 a,b=(d['groups'][group] for d in runs)
 if a['sample_count']!=b['sample_count']:raise ValueError('group sizes differ')
 lines += [f"## {labels[group]}（{a['sample_count']} 条）",'', '| 指标 | CASP-Mem | 原生 Mem0 |','| --- | ---: | ---: |']
 def fmt(m):
  val=m.get('value');v='N/A' if val is None else f'{val:.4f}'
  text=f"{v} (有效 n={m['n']})"
  if m.get('n_all') is not None:
   allval=m.get('value_all');text+=f"；all={'N/A' if allval is None else f'{allval:.4f}'} (n={m['n_all']})"
  if m.get('n_population') is not None:
   text+=f"；总数={m['n_population']}，空检索={m['n_empty_retrieval']}，未知检索={m['n_unknown_retrieval']}"
  return text
 for key in a['metrics']:
  if key not in b['metrics']:raise ValueError('missing metric '+key)
  lines.append(f"| {key} | {fmt(a['metrics'][key])} | {fmt(b['metrics'][key])} |")
 for key in a['audit_counts']:
  x=a['audit_counts'][key];y=b['audit_counts'][key]
  lines.append(f"| {key} | {x['count']}/{x['denominator']} | {y['count']}/{y['denominator']} |")
 lines.append('')
lines += ['裁判输出不可解析时记录为不可用，不把不确定值计成错误或正确。HaluMem QA 与更新各自使用其官方原题/目标与提示。',
          '输入数据的人工复核状态见各 metrics.json；时延统计为更新阶段，不含评测。']
(p/'final_comparison.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
print('Wrote',p/'final_comparison.md')
