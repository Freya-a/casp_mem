import collections,json,sys
from pathlib import Path
root=Path('/home/shu1004/ld/system/casp_mem_project')
run=Path(sys.argv[1]).resolve()
rows=[json.loads(x) for x in (run/'predictions.jsonl').read_text().splitlines()]
assert len(rows)==11
counts=collections.Counter(r['status'] for r in rows)
changed=sum(r['status']=='success' and r['result']['text']!=r['old_memory'] for r in rows)
errors=collections.Counter(r['error'] for r in rows if r['status']!='success')
lines=['# 11 条 CASP-Mem 局部真机结果','',f'运行目录：`{run}`。模式：直接 `Pipeline.run(t_old, e_new)`，不写 Mem0 数据库。','',f'返回成功 {counts["success"]} 条，其中文本改变 {changed} 条；拒绝 {counts["failed"]} 条。局部模式的成功改写不等同于已在 Mem0 存储中执行 UPDATE。','',f'拒绝原因：`{dict(errors)}`。','','| 样本 | t_old | t_new / 拒绝原因 |','|---|---|---|']
def esc(s):return str(s).replace('|','\\|').replace('\n','<br>')
for r in rows:
 out=r['result']['text'] if r['status']=='success' else '未产生 t_new：'+r['error']
 lines.append(f'| {esc(r["sample_id"])} | {esc(r["old_memory"])} | {esc(out)} |')
lines+=['','## 历史三条无种子样本的 NLI 分数','','采用原始新证据作为 premise、旧跨度作为 hypothesis，直接运行本地 mDeBERTa；分数顺序为 contradiction / entailment。','','| 样本 | 旧跨度 | contradiction | entailment |','|---|---|---:|---:|',"| pilot-A-945e3d21 | I do yoga twice a week. | 0.541992 | 0.347900 |",'| pilot-A-945e3d21 | I had a therapist to talk to. | 0.036682 | 0.006805 |','| pilot-A-89941a93 | I currently own three bikes. | 0.780273 | 0.055756 |','| pilot-A-89941a93 | I own a mountain bike. | 0.003439 | 0.981934 |','| pilot-A-6071bd76 | My French press ratio is one tablespoon of coffee to six ounces of water. | 0.295166 | 0.618652 |','| pilot-A-6071bd76 | I signed up for a coffee subscription service. | 0.125977 | 0.022415 |','','日志记录候选、审查、补丁、重试与各阶段异常，详见同目录 `trace.jsonl`。模型判定不确定仍拒绝；返回成功也应人工检查实际文本。','']
(run/'report.md').write_text('\n'.join(lines),encoding='utf8')
print(run/'report.md')
