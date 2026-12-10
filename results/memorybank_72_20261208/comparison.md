# 72 条记忆更新四方对比

| 指标 | MemoryBank（适配版） | A-MEM | 原生 Mem0 | 新版 CASP-Mem |
| --- | ---: | ---: | ---: | ---: |
| qa_accuracy | 58.33% (n=72) | 51.39% (n=72) | 50.00% (n=72) | 68.06% (n=72) |
| token_f1 | 0.1842 (n=72) | 0.1830 (n=72) | 0.2590 (n=72) | 0.2604 (n=72) |
| longmemeval_official_qa_accuracy | 77.78% (n=36) | 58.33% (n=36) | 27.78% (n=36) | 63.89% (n=36) |
| halumem_official_correct_rate | 11.11% (n=36) | 8.33% (n=36) | 41.67% (n=36) | 38.89% (n=36) |
| halumem_official_hallucination_rate | 50.00% (n=36) | 50.00% (n=36) | 33.33% (n=36) | 36.11% (n=36) |
| halumem_official_omission_rate | 38.89% (n=36) | 41.67% (n=36) | 25.00% (n=36) | 25.00% (n=36) |
| halumem_update_correct_rate | 22.22% (n=36) | 25.00% (n=36) | 16.67% (n=36) | 16.67% (n=36) |
| halumem_update_hallucination_rate | 0.00% (n=36) | 0.00% (n=36) | 0.00% (n=36) | 0.00% (n=36) |
| halumem_update_omission_rate | 77.78% (n=36) | 63.89% (n=36) | 80.56% (n=36) | 75.00% (n=36) |
| halumem_update_other_rate | 0.00% (n=36) | 11.11% (n=36) | 2.78% (n=36) | 8.33% (n=36) |
| forgetting_rate | 2.78% (n=72) | 1.39% (n=72) | 8.33% (n=72) | 4.17% (n=72) |
| invariant_span_retention | 100.00% (n=72) | 100.00% (n=72) | 93.06% (n=72) | 95.83% (n=72) |
| zero_damage_rate | 100.00% (n=72) | 100.00% (n=72) | 93.06% (n=72) | 95.83% (n=72) |
| scope_precision | N/A (n=0) | N/A (n=0) | N/A (n=0) | 92.59% (n=27) |
| scope_recall | N/A (n=0) | N/A (n=0) | N/A (n=0) | 96.30% (n=27) |
| scope_f1 | N/A (n=0) | N/A (n=0) | N/A (n=0) | 93.83% (n=27) |
| guard_rejected_rate | N/A (n=0) | N/A (n=0) | N/A (n=0) | 38.89% (n=72) |
| output_tokens | 578.0417 (n=72) | 239.7500 (n=72) | 250.3056 (n=72) | 2103.7917 (n=72) |
| elapsed_seconds | 62.7109 (n=72) | 35.5229 (n=72) | 12.1007 (n=72) | 124.3573 (n=72) |
| new_fact_adopted | 100.00% (n=71) | 100.00% (n=72) | 70.83% (n=72) | 91.67% (n=72) |
| outdated_fact_cleared | 9.09% (n=33) | 5.63% (n=71) | 6.45% (n=62) | 35.48% (n=62) |
| coexisting_fact_retained | 98.61% (n=72) | 100.00% (n=72) | 91.30% (n=69) | 95.77% (n=71) |
| joint_update_success | 9.09% (n=33) | 5.63% (n=71) | 6.78% (n=59) | 36.07% (n=61) |

每格 n 为有效分母；不适用或不可用指标为 N/A。HaluMem Updating 还包含 Other 类别。
CFR 为更新前回答正确的保留问题在更新后出错的比例；联合更新成功要求新事实采纳、旧事实清除和共存事实保留三项均通过。
耗时和输出 token 只统计更新阶段；原生 Mem0 是本地 Qwen 适配版，MemoryBank 是轻量适配版。原题指标来自改编子集，不是官方全量基准。
