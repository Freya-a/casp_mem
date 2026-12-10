# LightMem Integration Implementation Plan

**Goal:** Add the LightMem baseline and verify two isolated samples with local models.

**Architecture:** A main-environment backend uses a JSON-lines subprocess in LightMem's own Python 3.10 environment. Each attempt owns its Qdrant storage; the worker inserts the exact seed, processes evidence with compression, constructs the update queue, runs offline consolidation, and exposes complete database readback and scored retrieval.

**Constraints:** Preserve the existing main virtual environment and unrelated work. Use the downloaded LightMem commit, Qwen3-Embedding-0.6B (1024 dimensions), Qwen3-8B and the Qwen2.5-32B-AWQ judge; never run the 72-sample benchmark. Do not stop pre-existing services.

1. Save the main environment package baseline and `pip check`; install LightMem and cache LLMLingua-2 and tiktoken in the isolated environment. Stop if downloads fail.
2. Add failing offline tests for the worker protocol, exact seed and readback, timestamps, queue thresholds, failure propagation and per-attempt isolation; implement the worker, bridge and runner registration with source provenance.
3. Run focused tests and the complete offline suite; compare the main environment package inventory and `pip check` with the baseline.
4. Run only `lme-01493427` and `halu-14-005-000` using deterministic local inference and the local judge. Record actual queue scores, readbacks and errors; terminate only services started by this task.
