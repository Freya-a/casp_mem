# 10 条验证：修复前后

旧值取自 72 条原始评测；新值来自本次独立运行。问答和联合成功的 1/0 分别代表裁判判定成功/失败，N/A 表示不可用。

| 样本 | 旧状态 | 新状态 | 真实 UPDATE 旧→新 | 问答 旧→新 | 联合成功 旧→新 | 耗时秒 旧→新 | 输出 token 旧→新 |
|---|---|---|---|---|---|---:|---:|
| lme-dad224aa | casp_gate_rejected | update_reported | False → True | 0 → 1 | 0 → 1 | 193.48 → 307.48 | 5270 → 2325 |
| halu-14-005-000 | casp_gate_rejected | update_reported | False → True | 0 → 1 | 0 → 1 | 100.91 → 175.51 | 2637 → 983 |
| halu-04-060-001 | casp_gate_rejected | update_reported | False → True | 0 → 1 | 0 → 1 | 224.47 → 376.12 | 6286 → 3102 |
| lme-031748ae | upstream_invalid_id | upstream_invalid_id | False → False | 0 → 0 | 0 → 0 | 25.03 → 86.45 | 621 → 621 |
| lme-618f13b2 | upstream_invalid_id | upstream_invalid_id | False → False | 0 → 0 | 0 → 0 | 24.89 → 80.18 | 627 → 627 |
| lme-extra-a346bb18 | upstream_invalid_id | upstream_invalid_id | False → False | 0 → 0 | 0 → 0 | 24.25 → 78.36 | 594 → 594 |
| halu-20-057-000 | upstream_invalid_id | upstream_invalid_id | False → False | 0 → 0 | 0 → 0 | 20.35 → 67.11 | 504 → 504 |
| halu-09-054-001 | casp_gate_rejected | casp_gate_rejected | False → False | 0 → 0 | N/A → N/A | 273.88 → 784.20 | 7623 → 7623 |
| lme-5831f84d | update_reported | update_reported | True → True | 1 → 1 | 1 → 1 | 147.06 → 401.51 | 3899 → 3093 |
| halu-15-059-000 | update_reported | update_reported | True → True | 1 → 0 | 0 → 1 | 215.01 → 348.29 | 5698 → 2508 |

- 平均耗时（秒）：124.93 → 270.52，变化 +116.5%（配对 n=10）。
- 平均输出 token：3375.90 → 2198.00，变化 -34.9%（配对 n=10）。
- 回读确认的实际 UPDATE：2/10 → 5/10。
- 本次 8B 服务在远程中断后重启，前 7 条保留原始结果，后 3 条在独立目录续跑；评测使用统一 32B 裁判。
