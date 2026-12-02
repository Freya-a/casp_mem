# CASP Rejection Repair Implementation Plan

**Goal:** Repair the confirmed local rejection and invalid batch-ID paths while preserving locked facts and existing safeguards.

**Architecture:** Keep the existing pipeline and Mem0 routing. Constrain model patch output to editable IDs, retry uncertain semantic reviews and invalid action batches once, distinguish grounded temporal changes from genuine conditional splits, and audit list fragments in their complete sentence.

**Spec:** `results/e2e_diagnosis_20261202/diagnosis.md` and the user's additional instructions on temporal attitude updates and route reporting.

**Constraints:** Preserve existing regression tests and safety checks; no global upstream routing redesign; reject unresolved uncertainty, invalid IDs, unsupported changes, and ungrounded conditional splits; preserve user worktree changes.

1. Add failing tests for extra locked patches, retry diagnostics, and safe rejection of missing or invalid patches; implement editable-only model input and explicit retry IDs.
2. Add failing tests for uncertain reviews and grounded temporal attitude changes, plus conditional and ambiguous negative cases; implement bounded model re-review and strict grounded classification.
3. Add failing tests for enumerated locked sentence audit and changed locked characters; use sentence-level semantic hypotheses while retaining character locks and whole-candidate audits.
4. Add failing tests for invalid action IDs before any write, bounded regeneration, and unchanged partial-write propagation; validate batches and repair at most once.
5. Run all regression tests, run the 11 real `Mem0Adapter.add` cases using the same model service and isolated store, then compare each sample with the 2026-12-02 baseline and original Mem0. Distinguish missing upstream UPDATE from CASP rejection and partial batches; include all database readbacks.
