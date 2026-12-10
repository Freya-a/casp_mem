# CASP 8-case comparison

Original metrics are reused from the stored run. Null means unavailable; CFR and AUSR use the repository denominators.

| ID | Before action | After action | Updated QA before → after | Original QA before → after | CFR before → after | AUSR before → after |
|---|---|---|---|---|---|---|
| lme-59524333 | fallback_add ADD | fallback_add ADD | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| lme-7401057b | - (rollback) | fallback_add ADD | 0 → 1 | 0 → 1 | 0 → 0 | 0 → 0 |
| lme-852ce960 | fallback_add ADD | fallback_add ADD | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| lme-8fb83627 | - (rollback) | fallback_add ADD | 0 → 1 | 0 → 1 | 0 → 0 | 0 → 0 |
| halu-14-042-001 | RETAIN,ADD,ADD,ADD (rollback) | RETAIN,ADD,ADD,ADD | 0 → 1 | Hallucination → Hallucination | 0 → 0 | 0 → NA |
| halu-10-049-002 | - (rollback) | fallback_add ADD | 0 → 0 | Omission → Omission | 0 → 0 | 0 → 0 |
| halu-18-017-001 | - (rollback) | UPDATE,ADD,ADD | 0 → 1 | Hallucination → Omission | 0 → 0 | 0 → 1 |
| halu-12-070-001 | - (rollback) | fallback_add ADD | 0 → 0 | Hallucination → Omission | 0 → 0 | 0 → 0 |

| Metric | Before (numerator/n) | After (numerator/n) |
|---|---|---|
| qa_accuracy | 0/8 | 4/8 |
| forgetting_rate | 0/8 | 0/8 |
| invariant_span_retention | 8/8 | 8/8 |
| zero_damage_rate | 8/8 | 8/8 |
| new_fact_adopted | 2/8 | 8/8 |
| outdated_fact_cleared | 0/8 | 1/7 |
| coexisting_fact_retained | 6/8 | 8/8 |
| joint_update_success | 0/8 | 1/7 |
