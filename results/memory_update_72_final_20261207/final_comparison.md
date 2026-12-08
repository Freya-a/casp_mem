# 72 条 CASP-Mem 与原生 Mem0 对比

CASP 为本轮运行且启用 fallback_add；Mem0 复用旧预测和数据库快照。两个方法均使用同一 32B 裁判配置重新评测。
HaluMem 更新阶段使用官方原始更新点与官方提示，按原始更新目标检索前 10 条；本实验是改编子集，不等同官方全量分数。
更新指标的 all 分母只包括检索非空的更新点；有效 n 不含裁判失败。空检索及未知检索分别列出。
confirmed_update 只计 UPDATE 动作且最终回读中同 ID 旧记录发生变化，不能核验的数量单独列出；fallback_add 同时计入保护门拒绝，不计入 UPDATE。

## 总体（72 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.6806 (有效 n=72) | 0.5000 (有效 n=72) |
| token_f1 | 0.2604 (有效 n=72) | 0.2590 (有效 n=72) |
| longmemeval_official_qa_accuracy | 0.6389 (有效 n=36) | 0.2778 (有效 n=36) |
| halumem_official_correct_rate | 0.3889 (有效 n=36)；all=0.3889 (n=36) | 0.4167 (有效 n=36)；all=0.4167 (n=36) |
| halumem_official_hallucination_rate | 0.3611 (有效 n=36)；all=0.3611 (n=36) | 0.3333 (有效 n=36)；all=0.3333 (n=36) |
| halumem_official_omission_rate | 0.2500 (有效 n=36)；all=0.2500 (n=36) | 0.2500 (有效 n=36)；all=0.2500 (n=36) |
| halumem_update_correct_rate | 0.1667 (有效 n=36)；all=0.1667 (n=36)；总数=36，空检索=0，未知检索=0 | 0.1667 (有效 n=36)；all=0.1667 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | 0.0000 (有效 n=36)；all=0.0000 (n=36)；总数=36，空检索=0，未知检索=0 | 0.0000 (有效 n=36)；all=0.0000 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_omission_rate | 0.7500 (有效 n=36)；all=0.7500 (n=36)；总数=36，空检索=0，未知检索=0 | 0.8056 (有效 n=36)；all=0.8056 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_other_rate | 0.0833 (有效 n=36)；all=0.0833 (n=36)；总数=36，空检索=0，未知检索=0 | 0.0278 (有效 n=36)；all=0.0278 (n=36)；总数=36，空检索=0，未知检索=0 |
| forgetting_rate | 0.0417 (有效 n=72) | 0.0833 (有效 n=72) |
| invariant_span_retention | 0.9583 (有效 n=72) | 0.9306 (有效 n=72) |
| zero_damage_rate | 0.9583 (有效 n=72) | 0.9306 (有效 n=72) |
| scope_precision | 0.9259 (有效 n=27) | N/A (有效 n=0) |
| scope_recall | 0.9630 (有效 n=27) | N/A (有效 n=0) |
| scope_f1 | 0.9383 (有效 n=27) | N/A (有效 n=0) |
| guard_rejected_rate | 0.3889 (有效 n=72) | N/A (有效 n=0) |
| output_tokens | 2103.7917 (有效 n=72) | 250.3056 (有效 n=72) |
| elapsed_seconds | 124.3573 (有效 n=72) | 12.1007 (有效 n=72) |
| new_fact_adopted | 0.9167 (有效 n=72) | 0.7083 (有效 n=72) |
| outdated_fact_cleared | 0.3548 (有效 n=62) | 0.0645 (有效 n=62) |
| coexisting_fact_retained | 0.9577 (有效 n=71) | 0.9130 (有效 n=69) |
| joint_update_success | 0.3607 (有效 n=61) | 0.0678 (有效 n=59) |
| upstream_no_update | 17/72 | 19/72 |
| upstream_invalid_id | 0/72 | 21/72 |
| casp_gate_rejected | 28/72 | 0/72 |
| fallback_add | 22/72 | 0/72 |
| update_reported | 27/72 | 32/72 |
| unknown | 0/72 | 0/72 |
| upstream_no_update_or_invalid_id | 17/72 | 40/72 |
| confirmed_update | 27/72 | 4/72 |
| confirmed_update_unknown | 0/72 | 0/72 |
| judge_failure_or_uncertain | 11/72 | 13/72 |

## LongMemEval（36 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.6944 (有效 n=36) | 0.2778 (有效 n=36) |
| token_f1 | 0.1874 (有效 n=36) | 0.1395 (有效 n=36) |
| longmemeval_official_qa_accuracy | 0.6389 (有效 n=36) | 0.2778 (有效 n=36) |
| halumem_official_correct_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_official_hallucination_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_official_omission_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_update_correct_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_omission_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_other_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| forgetting_rate | 0.0556 (有效 n=36) | 0.0833 (有效 n=36) |
| invariant_span_retention | 0.9444 (有效 n=36) | 0.9444 (有效 n=36) |
| zero_damage_rate | 0.9444 (有效 n=36) | 0.9444 (有效 n=36) |
| scope_precision | 0.9412 (有效 n=17) | N/A (有效 n=0) |
| scope_recall | 1.0000 (有效 n=17) | N/A (有效 n=0) |
| scope_f1 | 0.9608 (有效 n=17) | N/A (有效 n=0) |
| guard_rejected_rate | 0.4722 (有效 n=36) | N/A (有效 n=0) |
| output_tokens | 2738.7778 (有效 n=36) | 301.7778 (有效 n=36) |
| elapsed_seconds | 164.2597 (有效 n=36) | 12.1447 (有效 n=36) |
| new_fact_adopted | 0.9444 (有效 n=36) | 0.4722 (有效 n=36) |
| outdated_fact_cleared | 0.4000 (有效 n=30) | 0.0303 (有效 n=33) |
| coexisting_fact_retained | 0.9444 (有效 n=36) | 0.8286 (有效 n=35) |
| joint_update_success | 0.4000 (有效 n=30) | 0.0312 (有效 n=32) |
| upstream_no_update | 2/36 | 2/36 |
| upstream_invalid_id | 0/36 | 19/36 |
| casp_gate_rejected | 17/36 | 0/36 |
| fallback_add | 15/36 | 0/36 |
| update_reported | 17/36 | 15/36 |
| unknown | 0/36 | 0/36 |
| upstream_no_update_or_invalid_id | 2/36 | 21/36 |
| confirmed_update | 17/36 | 2/36 |
| confirmed_update_unknown | 0/36 | 0/36 |
| judge_failure_or_uncertain | 6/36 | 4/36 |

## HaluMem-Medium（36 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.6667 (有效 n=36) | 0.7222 (有效 n=36) |
| token_f1 | 0.3333 (有效 n=36) | 0.3785 (有效 n=36) |
| longmemeval_official_qa_accuracy | N/A (有效 n=0) | N/A (有效 n=0) |
| halumem_official_correct_rate | 0.3889 (有效 n=36)；all=0.3889 (n=36) | 0.4167 (有效 n=36)；all=0.4167 (n=36) |
| halumem_official_hallucination_rate | 0.3611 (有效 n=36)；all=0.3611 (n=36) | 0.3333 (有效 n=36)；all=0.3333 (n=36) |
| halumem_official_omission_rate | 0.2500 (有效 n=36)；all=0.2500 (n=36) | 0.2500 (有效 n=36)；all=0.2500 (n=36) |
| halumem_update_correct_rate | 0.1667 (有效 n=36)；all=0.1667 (n=36)；总数=36，空检索=0，未知检索=0 | 0.1667 (有效 n=36)；all=0.1667 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | 0.0000 (有效 n=36)；all=0.0000 (n=36)；总数=36，空检索=0，未知检索=0 | 0.0000 (有效 n=36)；all=0.0000 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_omission_rate | 0.7500 (有效 n=36)；all=0.7500 (n=36)；总数=36，空检索=0，未知检索=0 | 0.8056 (有效 n=36)；all=0.8056 (n=36)；总数=36，空检索=0，未知检索=0 |
| halumem_update_other_rate | 0.0833 (有效 n=36)；all=0.0833 (n=36)；总数=36，空检索=0，未知检索=0 | 0.0278 (有效 n=36)；all=0.0278 (n=36)；总数=36，空检索=0，未知检索=0 |
| forgetting_rate | 0.0278 (有效 n=36) | 0.0833 (有效 n=36) |
| invariant_span_retention | 0.9722 (有效 n=36) | 0.9167 (有效 n=36) |
| zero_damage_rate | 0.9722 (有效 n=36) | 0.9167 (有效 n=36) |
| scope_precision | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| scope_recall | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| scope_f1 | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| guard_rejected_rate | 0.3056 (有效 n=36) | N/A (有效 n=0) |
| output_tokens | 1468.8056 (有效 n=36) | 198.8333 (有效 n=36) |
| elapsed_seconds | 84.4548 (有效 n=36) | 12.0566 (有效 n=36) |
| new_fact_adopted | 0.8889 (有效 n=36) | 0.9444 (有效 n=36) |
| outdated_fact_cleared | 0.3125 (有效 n=32) | 0.1034 (有效 n=29) |
| coexisting_fact_retained | 0.9714 (有效 n=35) | 1.0000 (有效 n=34) |
| joint_update_success | 0.3226 (有效 n=31) | 0.1111 (有效 n=27) |
| upstream_no_update | 15/36 | 17/36 |
| upstream_invalid_id | 0/36 | 2/36 |
| casp_gate_rejected | 11/36 | 0/36 |
| fallback_add | 7/36 | 0/36 |
| update_reported | 10/36 | 17/36 |
| unknown | 0/36 | 0/36 |
| upstream_no_update_or_invalid_id | 15/36 | 19/36 |
| confirmed_update | 10/36 | 2/36 |
| confirmed_update_unknown | 0/36 | 0/36 |
| judge_failure_or_uncertain | 5/36 | 9/36 |

## A 类（44 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.7045 (有效 n=44) | 0.5909 (有效 n=44) |
| token_f1 | 0.3012 (有效 n=44) | 0.3240 (有效 n=44) |
| longmemeval_official_qa_accuracy | 0.7500 (有效 n=16) | 0.3750 (有效 n=16) |
| halumem_official_correct_rate | 0.3929 (有效 n=28)；all=0.3929 (n=28) | 0.4286 (有效 n=28)；all=0.4286 (n=28) |
| halumem_official_hallucination_rate | 0.3571 (有效 n=28)；all=0.3571 (n=28) | 0.2857 (有效 n=28)；all=0.2857 (n=28) |
| halumem_official_omission_rate | 0.2500 (有效 n=28)；all=0.2500 (n=28) | 0.2857 (有效 n=28)；all=0.2857 (n=28) |
| halumem_update_correct_rate | 0.1429 (有效 n=28)；all=0.1429 (n=28)；总数=28，空检索=0，未知检索=0 | 0.1429 (有效 n=28)；all=0.1429 (n=28)；总数=28，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | 0.0000 (有效 n=28)；all=0.0000 (n=28)；总数=28，空检索=0，未知检索=0 | 0.0000 (有效 n=28)；all=0.0000 (n=28)；总数=28，空检索=0，未知检索=0 |
| halumem_update_omission_rate | 0.7857 (有效 n=28)；all=0.7857 (n=28)；总数=28，空检索=0，未知检索=0 | 0.8214 (有效 n=28)；all=0.8214 (n=28)；总数=28，空检索=0，未知检索=0 |
| halumem_update_other_rate | 0.0714 (有效 n=28)；all=0.0714 (n=28)；总数=28，空检索=0，未知检索=0 | 0.0357 (有效 n=28)；all=0.0357 (n=28)；总数=28，空检索=0，未知检索=0 |
| forgetting_rate | 0.0455 (有效 n=44) | 0.0909 (有效 n=44) |
| invariant_span_retention | 0.9545 (有效 n=44) | 0.9318 (有效 n=44) |
| zero_damage_rate | 0.9545 (有效 n=44) | 0.9318 (有效 n=44) |
| scope_precision | 0.9412 (有效 n=17) | N/A (有效 n=0) |
| scope_recall | 1.0000 (有效 n=17) | N/A (有效 n=0) |
| scope_f1 | 0.9608 (有效 n=17) | N/A (有效 n=0) |
| guard_rejected_rate | 0.3182 (有效 n=44) | N/A (有效 n=0) |
| output_tokens | 1747.5682 (有效 n=44) | 236.0000 (有效 n=44) |
| elapsed_seconds | 107.0555 (有效 n=44) | 12.6274 (有效 n=44) |
| new_fact_adopted | 0.9091 (有效 n=44) | 0.8409 (有效 n=44) |
| outdated_fact_cleared | 0.4211 (有效 n=38) | 0.0833 (有效 n=36) |
| coexisting_fact_retained | 1.0000 (有效 n=43) | 0.9524 (有效 n=42) |
| joint_update_success | 0.4324 (有效 n=37) | 0.0882 (有效 n=34) |
| upstream_no_update | 13/44 | 15/44 |
| upstream_invalid_id | 0/44 | 6/44 |
| casp_gate_rejected | 14/44 | 0/44 |
| fallback_add | 10/44 | 0/44 |
| update_reported | 17/44 | 23/44 |
| unknown | 0/44 | 0/44 |
| upstream_no_update_or_invalid_id | 13/44 | 21/44 |
| confirmed_update | 17/44 | 2/44 |
| confirmed_update_unknown | 0/44 | 0/44 |
| judge_failure_or_uncertain | 7/44 | 10/44 |

## B 类（26 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.6923 (有效 n=26) | 0.3846 (有效 n=26) |
| token_f1 | 0.1966 (有效 n=26) | 0.1566 (有效 n=26) |
| longmemeval_official_qa_accuracy | 0.6111 (有效 n=18) | 0.2222 (有效 n=18) |
| halumem_official_correct_rate | 0.3750 (有效 n=8)；all=0.3750 (n=8) | 0.3750 (有效 n=8)；all=0.3750 (n=8) |
| halumem_official_hallucination_rate | 0.3750 (有效 n=8)；all=0.3750 (n=8) | 0.5000 (有效 n=8)；all=0.5000 (n=8) |
| halumem_official_omission_rate | 0.2500 (有效 n=8)；all=0.2500 (n=8) | 0.1250 (有效 n=8)；all=0.1250 (n=8) |
| halumem_update_correct_rate | 0.2500 (有效 n=8)；all=0.2500 (n=8)；总数=8，空检索=0，未知检索=0 | 0.2500 (有效 n=8)；all=0.2500 (n=8)；总数=8，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | 0.0000 (有效 n=8)；all=0.0000 (n=8)；总数=8，空检索=0，未知检索=0 | 0.0000 (有效 n=8)；all=0.0000 (n=8)；总数=8，空检索=0，未知检索=0 |
| halumem_update_omission_rate | 0.6250 (有效 n=8)；all=0.6250 (n=8)；总数=8，空检索=0，未知检索=0 | 0.7500 (有效 n=8)；all=0.7500 (n=8)；总数=8，空检索=0，未知检索=0 |
| halumem_update_other_rate | 0.1250 (有效 n=8)；all=0.1250 (n=8)；总数=8，空检索=0，未知检索=0 | 0.0000 (有效 n=8)；all=0.0000 (n=8)；总数=8，空检索=0，未知检索=0 |
| forgetting_rate | 0.0385 (有效 n=26) | 0.0769 (有效 n=26) |
| invariant_span_retention | 0.9615 (有效 n=26) | 0.9231 (有效 n=26) |
| zero_damage_rate | 0.9615 (有效 n=26) | 0.9231 (有效 n=26) |
| scope_precision | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| scope_recall | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| scope_f1 | 0.9000 (有效 n=10) | N/A (有效 n=0) |
| guard_rejected_rate | 0.5000 (有效 n=26) | N/A (有效 n=0) |
| output_tokens | 2678.7308 (有效 n=26) | 277.3462 (有效 n=26) |
| elapsed_seconds | 153.5160 (有效 n=26) | 11.4607 (有效 n=26) |
| new_fact_adopted | 0.9231 (有效 n=26) | 0.4615 (有效 n=26) |
| outdated_fact_cleared | 0.2727 (有效 n=22) | 0.0417 (有效 n=24) |
| coexisting_fact_retained | 0.8846 (有效 n=26) | 0.8400 (有效 n=25) |
| joint_update_success | 0.2727 (有效 n=22) | 0.0435 (有效 n=23) |
| upstream_no_update | 3/26 | 3/26 |
| upstream_invalid_id | 0/26 | 15/26 |
| casp_gate_rejected | 13/26 | 0/26 |
| fallback_add | 11/26 | 0/26 |
| update_reported | 10/26 | 8/26 |
| unknown | 0/26 | 0/26 |
| upstream_no_update_or_invalid_id | 3/26 | 18/26 |
| confirmed_update | 10/26 | 2/26 |
| confirmed_update_unknown | 0/26 | 0/26 |
| judge_failure_or_uncertain | 4/26 | 3/26 |

## C 类（2 条）

| 指标 | CASP-Mem | 原生 Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.0000 (有效 n=2) | 0.0000 (有效 n=2) |
| token_f1 | 0.1905 (有效 n=2) | 0.1613 (有效 n=2) |
| longmemeval_official_qa_accuracy | 0.0000 (有效 n=2) | 0.0000 (有效 n=2) |
| halumem_official_correct_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_official_hallucination_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_official_omission_rate | N/A (有效 n=0)；all=N/A (n=0) | N/A (有效 n=0)；all=N/A (n=0) |
| halumem_update_correct_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_hallucination_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_omission_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| halumem_update_other_rate | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 | N/A (有效 n=0)；all=N/A (n=0)；总数=0，空检索=0，未知检索=0 |
| forgetting_rate | 0.0000 (有效 n=2) | 0.0000 (有效 n=2) |
| invariant_span_retention | 1.0000 (有效 n=2) | 1.0000 (有效 n=2) |
| zero_damage_rate | 1.0000 (有效 n=2) | 1.0000 (有效 n=2) |
| scope_precision | N/A (有效 n=0) | N/A (有效 n=0) |
| scope_recall | N/A (有效 n=0) | N/A (有效 n=0) |
| scope_f1 | N/A (有效 n=0) | N/A (有效 n=0) |
| guard_rejected_rate | 0.5000 (有效 n=2) | N/A (有效 n=0) |
| output_tokens | 2466.5000 (有效 n=2) | 213.5000 (有效 n=2) |
| elapsed_seconds | 125.9342 (有效 n=2) | 8.8318 (有效 n=2) |
| new_fact_adopted | 1.0000 (有效 n=2) | 1.0000 (有效 n=2) |
| outdated_fact_cleared | 0.0000 (有效 n=2) | 0.0000 (有效 n=2) |
| coexisting_fact_retained | 1.0000 (有效 n=2) | 1.0000 (有效 n=2) |
| joint_update_success | 0.0000 (有效 n=2) | 0.0000 (有效 n=2) |
| upstream_no_update | 1/2 | 1/2 |
| upstream_invalid_id | 0/2 | 0/2 |
| casp_gate_rejected | 1/2 | 0/2 |
| fallback_add | 1/2 | 0/2 |
| update_reported | 0/2 | 1/2 |
| unknown | 0/2 | 0/2 |
| upstream_no_update_or_invalid_id | 1/2 | 1/2 |
| confirmed_update | 0/2 | 0/2 |
| confirmed_update_unknown | 0/2 | 0/2 |
| judge_failure_or_uncertain | 0/2 | 0/2 |

裁判输出不可解析时记录为不可用，不把不确定值计成错误或正确。HaluMem QA 与更新各自使用其官方原题/目标与提示。
输入数据的人工复核状态见各 metrics.json；时延统计为更新阶段，不含评测。
