# HaluMem Local Full Baseline Implementation Plan

**Goal:** Run native Mem0 0.1.118 over Medium in dataset order with local Qwen3 and official HaluMem scoring with local Qwen2.5.

**Architecture:** A standalone runner writes one atomic result per completed user. An interrupted user is restarted in its own isolated store; completed users are immutable. Official input and scorer are preserved, and an owned service lifecycle switches models for scoring.

**Constraints:** Do not edit native Mem0, other memory systems, the memory_update_72 dataset, or other users' GPU processes. Match official input handling, acknowledge local API timestamp and instruction differences, record token usage and elapsed time, and use the specified sampling settings.

- [ ] Test completed-user preservation, incomplete-user restart and generated QA-session handling before implementation.
- [ ] Implement isolated native Mem0 runner, response accounting, ordered session processing, official-compatible output and resume validation.
- [ ] Validate real Qwen3 extraction, update, QA and official metric parsing on a small prefix.
- [ ] Validate judge service and automatic transition, then launch the full run with persistent logs and owned-process cleanup.
