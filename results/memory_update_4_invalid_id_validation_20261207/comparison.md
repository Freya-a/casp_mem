# 4 条无效 ID 修复验证

0/1 表示裁判判定失败/成功，N/A 表示裁判结果不可用。

| 样本 | 状态 前→后 | 回读确认 UPDATE | 问答 前→后 | 联合成功 前→后 | 秒 前→后 | 输出 token 前→后 |
| --- | --- | --- | --- | --- | ---: | ---: |
| lme-031748ae | upstream_invalid_id → update_reported | True | 0 → 1 | 0 → 1 | 86.45191600796534 → 209.89311185502447 | 621 → 3344 |
| lme-618f13b2 | upstream_invalid_id → update_reported | True | 0 → 1 | 0 → 1 | 80.17855787201552 → 136.27598785998998 | 627 → 1865 |
| lme-extra-a346bb18 | upstream_invalid_id → casp_gate_rejected | False | 0 → 0 | 0 → 0 | 78.3600259720115 → 217.99177563696867 | 594 → 4316 |
| halu-20-057-000 | upstream_invalid_id → casp_gate_rejected | False | 0 → 0 | 0 → 0 | 67.11154511204222 → 101.69895050104242 | 504 → 1939 |

## lme-031748ae
- 原因：无
- 过滤动作：[{"action": {"id": "2", "text": "Leads a team of five engineers", "event": "DELETE"}, "reason": "out_of_candidate_map_after_repair", "valid_update_id": "0"}]
- 数据库回读：["Enjoying the role and excited about team growth", "Asking about nearby parks or nature reserves suitable for a 6-person group", "Will go with the group hike option", "The user led a team of five engineers in their new role as Senior Software Engineer. The user's manager is named Rachel."]

## lme-618f13b2
- 原因：无
- 过滤动作：[{"action": {"id": "4", "text": "Wore new black Converse six times", "event": "UPDATE", "old_memory": "The user has worn their new black Converse Chuck Taylor All Star sneakers four times."}, "reason": "out_of_candidate_map_after_repair", "valid_update_id": "0"}]
- 数据库回读：["Looking for a good cobbler to fix brown leather boots", "The user has worn their new black Converse Chuck Taylor All Star sneakers six times. The user owns brown leather boots with a loose heel that need repair.", "Thinking of getting a shoe cleaning kit"]

## lme-extra-a346bb18
- 原因：Rejected: semantic scope uncertain
- 过滤动作：[{"action": {"id": "3", "text": "Completed first full marathon in 4h 22min", "event": "UPDATE", "old_memory": "The user's marathon target time was 4 hours and 10 minutes."}, "reason": "out_of_candidate_map_after_repair", "valid_update_id": "0"}]
- 数据库回读：["The user's marathon target time was 4 hours and 10 minutes. The user completed a charity cycling event called \"Pedal for a Purpose\" in February, where they completed 30 miles in 2 hours and 15 minutes."]

## halu-20-057-000
- 原因：Rejected: no reliable conflict seed
- 过滤动作：[{"action": {"id": "2", "text": "Decided to set aside self-help books", "event": "DELETE"}, "reason": "out_of_candidate_map_after_repair", "valid_update_id": "0"}]
- 数据库回读：["Christopher's choice for personal growth was self-help books. Christopher's life goal is to establish a community program for seniors to improve their quality of life and promote reading among them."]
