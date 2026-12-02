# 11 条 CASP-Mem 局部真机结果

运行目录：`/home/shu1004/ld/system/casp_mem_project/results/smoke_local_resume_20261201/combined`。模式：直接 `Pipeline.run(t_old, e_new)`，不写 Mem0 数据库。

返回成功 3 条，其中文本改变 3 条；拒绝 8 条。局部模式的成功改写不等同于已在 Mem0 存储中执行 UPDATE。

拒绝原因：`{'Rejected: semantic scope uncertain': 2, 'Rejected: patches must cover affected spans exactly once': 4, 'Rejected: invalid patch mode': 1, 'Rejected: locked span fails local window audit': 1}`。

| 样本 | t_old | t_new / 拒绝原因 |
|---|---|---|
| pilot-A-945e3d21 | I do yoga twice a week. I had a therapist to talk to. | 未产生 t_new：Rejected: semantic scope uncertain |
| pilot-A-89941a93 | I currently own three bikes. I own a mountain bike. | I currently own four bikes. I own a mountain bike. |
| pilot-A-031748ae | I lead a team of four engineers. My role is Senior Software Engineer. | I lead a team of five engineers. My role is Senior Software Engineer. |
| pilot-A-6071bd76 | My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service. | 未产生 t_new：Rejected: semantic scope uncertain |
| pilot-A-c6853660 | My morning coffee limit is one cup. I use a darker roast for coffee. | 未产生 t_new：Rejected: patches must cover affected spans exactly once |
| pilot-A-halumem-20-25-1 | Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15. | 未产生 t_new：Rejected: invalid patch mode |
| pilot-B-59524333 | I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays. | 未产生 t_new：Rejected: locked span fails local window audit |
| pilot-B-f685340e | I play tennis with my friends weekly. I play tennis with my friends at the local park. | 未产生 t_new：Rejected: patches must cover affected spans exactly once |
| pilot-B-2698e78f | I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries. | 未产生 t_new：Rejected: patches must cover affected spans exactly once |
| pilot-C-ba61f0b9 | Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager. | 未产生 t_new：Rejected: patches must cover affected spans exactly once |
| pilot-C-d7c942c3 | My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi. | My mom uses the same grocery list app as me. My mom and I use the same grocery list app. I chose brown butter sage sauce for cauliflower gnocchi. |

## 历史三条无种子样本的 NLI 分数

采用原始新证据作为 premise、旧跨度作为 hypothesis，直接运行本地 mDeBERTa；分数顺序为 contradiction / entailment。

| 样本 | 旧跨度 | contradiction | entailment |
|---|---|---:|---:|
| pilot-A-945e3d21 | I do yoga twice a week. | 0.541992 | 0.347900 |
| pilot-A-945e3d21 | I had a therapist to talk to. | 0.036682 | 0.006805 |
| pilot-A-89941a93 | I currently own three bikes. | 0.780273 | 0.055756 |
| pilot-A-89941a93 | I own a mountain bike. | 0.003439 | 0.981934 |
| pilot-A-6071bd76 | My French press ratio is one tablespoon of coffee to six ounces of water. | 0.295166 | 0.618652 |
| pilot-A-6071bd76 | I signed up for a coffee subscription service. | 0.125977 | 0.022415 |

日志记录候选、审查、补丁、重试与各阶段异常，详见同目录 `trace.jsonl`。模型判定不确定仍拒绝；返回成功也应人工检查实际文本。
