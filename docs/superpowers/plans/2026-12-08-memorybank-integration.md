# MemoryBank integration implementation plan

**Goal:** Add the approved adapted MemoryBank baseline without contacting models during development.

**Architecture:** A lightweight backend implements the existing benchmark contract with a per-attempt JSON store, CPU sentence embeddings, OpenAI-compatible summaries and answers, and the upstream forgetting formula. The runner records complete readback and HaluMem retrieval.

**Constraints:** Preserve running A-MEM and GPU processes; no model calls or model loads in tests; do not change installed packages; same-day clock, original `exp(-t / 5 * S)` formula; original facts and all stored summaries in audit.

**Spec:** User-approved assessment in this conversation.

### Task 1: Offline contract tests

**Files:** `tests/test_memorybank.py`.

- [x] Write isolated mock tests for seed/readback, all summary records, isolation, reinforcement, original formula, evaluator and HaluMem fields, and errors.
- [x] Run them and confirm the missing implementation fails.

### Task 2: Implement and wire backend

**Files:** `scripts/memorybank_backend.py`, `scripts/run_benchmark.py`.

- [x] Implement persistent attempt store and injected model/embedding interfaces; retain upstream prompts and formula.
- [x] Register method, source hashes, and HaluMem update retrieval; avoid changing A-MEM behavior.
- [x] Run offline mock tests; fix failures.

### Task 3: Verify and report

- [x] Run the safe offline suite with network and model loads guarded; compare pip-freeze hash to the initial snapshot.
- [x] Review diff and A-MEM status; report without starting a smoke test.
