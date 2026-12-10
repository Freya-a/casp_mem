# A-MEM Integration Implementation Plan

> Implement inline with isolated Python environment and test-first verification.

**Goal:** Add an A-MEM baseline to the existing benchmark and verify two samples with the real models.

**Architecture:** A main-environment backend communicates through a JSON-lines subprocess with an A-MEM worker using its own virtual environment and sample-specific Chroma database. The existing runner controls sample lifecycle and evaluator-compatible output.

**Constraints:** Preserve the main environment and existing CASP/Mem0 code/results; do not touch other GPU processes; use Qwen3-8B and Qwen2.5-32B-AWQ; run only two samples pending approval for the 72-sample run.

1. Record baseline tests; create isolated Python environment with CPU embeddings and install dependencies without changing main environment.
2. Write failing tests for subprocess lifecycle, sample isolation, prediction contract and failure handling; implement the bridge and A-MEM worker; bind A-MEM sources and configuration into its run manifest.
3. Run complete offline test suite and exercise the real worker without a model service; fix verified defects.
4. Select one sample from each source; run them with the 8B service and evaluate using the 32B judge, sequentially if GPU memory requires it. Validate all required fields, full readback, and supported metrics.
5. Report evidence and limitations; await explicit approval before the full run.
