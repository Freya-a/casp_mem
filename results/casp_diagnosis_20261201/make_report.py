import json
from pathlib import Path
from collections import Counter
root=Path('/home/shu1004/ld/system/casp_mem_project')
folder=next((root/'results/casp_diagnosis_20261201').glob('final-*'))
rows=list(map(json.loads,(folder/'predictions.jsonl').read_text().splitlines()))
assert len(rows)==11 and len({r['sample_id'] for r in rows})==11
notes=json.loads((folder/'manual_observations.json').read_text())
assert set(notes)=={r['sample_id'] for r in rows}
out=['# CASP-Mem 修复后真机重跑：逐条记录','', '本报告中的观察是基于源证据和完整回读的初步人工核对，不是经人工审核的金标准或 32B 裁判结果。实际动作完整记录于 predictions.jsonl；模型最终结构、解析和校验记录于 trace.jsonl。','']
for r in rows:
 sid=r['sample_id'];obs=notes[sid];actions=(r.get('actual_update_result') or {}).get('results',[])
 out += [f'## {sid}','',f"- 运行状态：{r['status']}；异常：{r['error'] or '无'}", f"- 证据要求：{obs['expected']}",f"- 目标事实是否反映：{obs['new']}",f"- 待保留事实：{'；'.join(r['old_facts_to_preserve'])}；回读核对：{obs['old']}",f"- 是否遗留冲突：{obs['conflict']}",f"- 是否完成可验证的替换：{obs['replacement']}", '', '**旧记忆**', '', r['old_memory'], '', '**新证据原文**', '', r['new_evidence'], '', '**返回动作及原因**', '']
 if not actions:out.append('- 没有返回动作；部分完成动作如有见下方及 JSONL。')
 for a in actions:out.append('- '+json.dumps(a,ensure_ascii=False))
 if r.get('completed_actions'):out.append('- 部分完成：'+json.dumps(r['completed_actions'],ensure_ascii=False))
 out += ['', '**完整数据库回读**', '']
 for m in r.get('database_readback') or []:out.append('- '+json.dumps(m,ensure_ascii=False))
 if r.get('database_readback') is None:out.append('- 回读失败：'+str(r.get('readback_error')))
 out.append('')
(folder/'report.md').write_text('\n'.join(out)+'\n',encoding='utf8')
print(folder/'report.md')
