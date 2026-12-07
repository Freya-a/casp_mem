# 72 条记忆更新实验对比

每项格式为：数值（有效分母 n）；空值表示不可用。详细不可用原因见 CSV 和 metrics.json。

## Overall（样本数 72）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.4167 (n=72) | 0.5000 (n=72) |
| token_f1 | 0.2040 (n=72) | 0.2590 (n=72) |
| longmemeval_official_qa_accuracy | 0.3056 (n=36) | 0.2778 (n=36) |
| halumem_official_correct_rate | 0.2778 (n=36) | 0.4167 (n=36) |
| halumem_official_hallucination_rate | 0.4722 (n=36) | 0.3333 (n=36) |
| halumem_official_omission_rate | 0.2500 (n=36) | 0.2500 (n=36) |
| forgetting_rate | 0.0278 (n=72) | 0.0833 (n=72) |
| invariant_span_retention | 0.9583 (n=72) | 0.9306 (n=72) |
| zero_damage_rate | 0.9583 (n=72) | 0.9306 (n=72) |
| scope_precision | 0.8889 (n=18) | N/A (n=0) |
| scope_recall | 0.9444 (n=18) | N/A (n=0) |
| scope_f1 | 0.9074 (n=18) | N/A (n=0) |
| guard_rejected_rate | 0.4286 (n=63) | N/A (n=0) |
| output_tokens | 2088.8472 (n=72) | 250.3056 (n=72) |
| elapsed_seconds | 79.7090 (n=72) | 12.1007 (n=72) |
| new_fact_adopted | 0.5139 (n=72) | 0.7083 (n=72) |
| outdated_fact_cleared | 0.1875 (n=64) | 0.0635 (n=63) |
| coexisting_fact_retained | 0.8261 (n=69) | 0.8986 (n=69) |
| joint_update_success | 0.1967 (n=61) | 0.0667 (n=60) |
| upstream_no_update | 18/72 | 19/72 |
| upstream_invalid_id | 9/72 | 21/72 |
| casp_gate_rejected | 27/72 | 0/72 |
| update_reported | 18/72 | 32/72 |
| unknown | 0/72 | 0/72 |
| upstream_no_update_or_invalid_id | 27/72 | 40/72 |
| judge_failure_or_uncertain | 11/72 | 12/72 |

## source:LongMemEval（样本数 36）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.3333 (n=36) | 0.2778 (n=36) |
| token_f1 | 0.1313 (n=36) | 0.1395 (n=36) |
| longmemeval_official_qa_accuracy | 0.3056 (n=36) | 0.2778 (n=36) |
| halumem_official_correct_rate | N/A (n=0) | N/A (n=0) |
| halumem_official_hallucination_rate | N/A (n=0) | N/A (n=0) |
| halumem_official_omission_rate | N/A (n=0) | N/A (n=0) |
| forgetting_rate | 0.0278 (n=36) | 0.0833 (n=36) |
| invariant_span_retention | 0.9444 (n=36) | 0.9444 (n=36) |
| zero_damage_rate | 0.9444 (n=36) | 0.9444 (n=36) |
| scope_precision | 0.9091 (n=11) | N/A (n=0) |
| scope_recall | 1.0000 (n=11) | N/A (n=0) |
| scope_f1 | 0.9394 (n=11) | N/A (n=0) |
| guard_rejected_rate | 0.5357 (n=28) | N/A (n=0) |
| output_tokens | 2532.5556 (n=36) | 301.7778 (n=36) |
| elapsed_seconds | 97.4007 (n=36) | 12.1447 (n=36) |
| new_fact_adopted | 0.3889 (n=36) | 0.4722 (n=36) |
| outdated_fact_cleared | 0.2188 (n=32) | 0.0303 (n=33) |
| coexisting_fact_retained | 0.7143 (n=35) | 0.8000 (n=35) |
| joint_update_success | 0.2258 (n=31) | 0.0312 (n=32) |
| upstream_no_update | 2/36 | 2/36 |
| upstream_invalid_id | 8/36 | 19/36 |
| casp_gate_rejected | 15/36 | 0/36 |
| update_reported | 11/36 | 15/36 |
| unknown | 0/36 | 0/36 |
| upstream_no_update_or_invalid_id | 10/36 | 21/36 |
| judge_failure_or_uncertain | 5/36 | 4/36 |

## source:HaluMem-Medium（样本数 36）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.5000 (n=36) | 0.7222 (n=36) |
| token_f1 | 0.2767 (n=36) | 0.3785 (n=36) |
| longmemeval_official_qa_accuracy | N/A (n=0) | N/A (n=0) |
| halumem_official_correct_rate | 0.2778 (n=36) | 0.4167 (n=36) |
| halumem_official_hallucination_rate | 0.4722 (n=36) | 0.3333 (n=36) |
| halumem_official_omission_rate | 0.2500 (n=36) | 0.2500 (n=36) |
| forgetting_rate | 0.0278 (n=36) | 0.0833 (n=36) |
| invariant_span_retention | 0.9722 (n=36) | 0.9167 (n=36) |
| zero_damage_rate | 0.9722 (n=36) | 0.9167 (n=36) |
| scope_precision | 0.8571 (n=7) | N/A (n=0) |
| scope_recall | 0.8571 (n=7) | N/A (n=0) |
| scope_f1 | 0.8571 (n=7) | N/A (n=0) |
| guard_rejected_rate | 0.3429 (n=35) | N/A (n=0) |
| output_tokens | 1645.1389 (n=36) | 198.8333 (n=36) |
| elapsed_seconds | 62.0174 (n=36) | 12.0566 (n=36) |
| new_fact_adopted | 0.6389 (n=36) | 0.9444 (n=36) |
| outdated_fact_cleared | 0.1562 (n=32) | 0.1000 (n=30) |
| coexisting_fact_retained | 0.9412 (n=34) | 1.0000 (n=34) |
| joint_update_success | 0.1667 (n=30) | 0.1071 (n=28) |
| upstream_no_update | 16/36 | 17/36 |
| upstream_invalid_id | 1/36 | 2/36 |
| casp_gate_rejected | 12/36 | 0/36 |
| update_reported | 7/36 | 17/36 |
| unknown | 0/36 | 0/36 |
| upstream_no_update_or_invalid_id | 17/36 | 19/36 |
| judge_failure_or_uncertain | 6/36 | 8/36 |

## A（样本数 44）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.5000 (n=44) | 0.5909 (n=44) |
| token_f1 | 0.2432 (n=44) | 0.3240 (n=44) |
| longmemeval_official_qa_accuracy | 0.5000 (n=16) | 0.3750 (n=16) |
| halumem_official_correct_rate | 0.2857 (n=28) | 0.4286 (n=28) |
| halumem_official_hallucination_rate | 0.4643 (n=28) | 0.2857 (n=28) |
| halumem_official_omission_rate | 0.2500 (n=28) | 0.2857 (n=28) |
| forgetting_rate | 0.0227 (n=44) | 0.0909 (n=44) |
| invariant_span_retention | 0.9545 (n=44) | 0.9318 (n=44) |
| zero_damage_rate | 0.9545 (n=44) | 0.9318 (n=44) |
| scope_precision | 0.9231 (n=13) | N/A (n=0) |
| scope_recall | 1.0000 (n=13) | N/A (n=0) |
| scope_f1 | 0.9487 (n=13) | N/A (n=0) |
| guard_rejected_rate | 0.3571 (n=42) | N/A (n=0) |
| output_tokens | 1793.0455 (n=44) | 236.0000 (n=44) |
| elapsed_seconds | 69.2096 (n=44) | 12.6274 (n=44) |
| new_fact_adopted | 0.6136 (n=44) | 0.8409 (n=44) |
| outdated_fact_cleared | 0.2821 (n=39) | 0.0811 (n=37) |
| coexisting_fact_retained | 0.9048 (n=42) | 0.9524 (n=42) |
| joint_update_success | 0.2973 (n=37) | 0.0857 (n=35) |
| upstream_no_update | 14/44 | 15/44 |
| upstream_invalid_id | 2/44 | 6/44 |
| casp_gate_rejected | 15/44 | 0/44 |
| update_reported | 13/44 | 23/44 |
| unknown | 0/44 | 0/44 |
| upstream_no_update_or_invalid_id | 16/44 | 21/44 |
| judge_failure_or_uncertain | 7/44 | 9/44 |

## B（样本数 26）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.3077 (n=26) | 0.3846 (n=26) |
| token_f1 | 0.1366 (n=26) | 0.1566 (n=26) |
| longmemeval_official_qa_accuracy | 0.1667 (n=18) | 0.2222 (n=18) |
| halumem_official_correct_rate | 0.2500 (n=8) | 0.3750 (n=8) |
| halumem_official_hallucination_rate | 0.5000 (n=8) | 0.5000 (n=8) |
| halumem_official_omission_rate | 0.2500 (n=8) | 0.1250 (n=8) |
| forgetting_rate | 0.0385 (n=26) | 0.0769 (n=26) |
| invariant_span_retention | 0.9615 (n=26) | 0.9231 (n=26) |
| zero_damage_rate | 0.9615 (n=26) | 0.9231 (n=26) |
| scope_precision | 0.8000 (n=5) | N/A (n=0) |
| scope_recall | 0.8000 (n=5) | N/A (n=0) |
| scope_f1 | 0.8000 (n=5) | N/A (n=0) |
| guard_rejected_rate | 0.5789 (n=19) | N/A (n=0) |
| output_tokens | 2560.3846 (n=26) | 277.3462 (n=26) |
| elapsed_seconds | 96.5753 (n=26) | 11.4607 (n=26) |
| new_fact_adopted | 0.3462 (n=26) | 0.4615 (n=26) |
| outdated_fact_cleared | 0.0435 (n=23) | 0.0417 (n=24) |
| coexisting_fact_retained | 0.7200 (n=25) | 0.8000 (n=25) |
| joint_update_success | 0.0455 (n=22) | 0.0435 (n=23) |
| upstream_no_update | 3/26 | 3/26 |
| upstream_invalid_id | 7/26 | 15/26 |
| casp_gate_rejected | 11/26 | 0/26 |
| update_reported | 5/26 | 8/26 |
| unknown | 0/26 | 0/26 |
| upstream_no_update_or_invalid_id | 10/26 | 18/26 |
| judge_failure_or_uncertain | 4/26 | 3/26 |

## C（样本数 2）

| 指标 | CASP | Mem0 |
| --- | ---: | ---: |
| qa_accuracy | 0.0000 (n=2) | 0.0000 (n=2) |
| token_f1 | 0.2174 (n=2) | 0.1613 (n=2) |
| longmemeval_official_qa_accuracy | 0.0000 (n=2) | 0.0000 (n=2) |
| halumem_official_correct_rate | N/A (n=0) | N/A (n=0) |
| halumem_official_hallucination_rate | N/A (n=0) | N/A (n=0) |
| halumem_official_omission_rate | N/A (n=0) | N/A (n=0) |
| forgetting_rate | 0.0000 (n=2) | 0.0000 (n=2) |
| invariant_span_retention | 1.0000 (n=2) | 1.0000 (n=2) |
| zero_damage_rate | 1.0000 (n=2) | 1.0000 (n=2) |
| scope_precision | N/A (n=0) | N/A (n=0) |
| scope_recall | N/A (n=0) | N/A (n=0) |
| scope_f1 | N/A (n=0) | N/A (n=0) |
| guard_rejected_rate | 0.5000 (n=2) | N/A (n=0) |
| output_tokens | 2466.5000 (n=2) | 213.5000 (n=2) |
| elapsed_seconds | 91.4358 (n=2) | 8.8318 (n=2) |
| new_fact_adopted | 0.5000 (n=2) | 1.0000 (n=2) |
| outdated_fact_cleared | 0.0000 (n=2) | 0.0000 (n=2) |
| coexisting_fact_retained | 0.5000 (n=2) | 1.0000 (n=2) |
| joint_update_success | 0.0000 (n=2) | 0.0000 (n=2) |
| upstream_no_update | 1/2 | 1/2 |
| upstream_invalid_id | 0/2 | 0/2 |
| casp_gate_rejected | 1/2 | 0/2 |
| update_reported | 0/2 | 1/2 |
| unknown | 0/2 | 0/2 |
| upstream_no_update_or_invalid_id | 1/2 | 1/2 |
| judge_failure_or_uncertain | 0/2 | 0/2 |
