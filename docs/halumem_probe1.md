# HaluMem_probe1

`scripts/run_halumem_probe.py` accepts `--method mem0|amem|lightmem|memorybank|casp`. Each method needs a separate output directory. Its manifest binds the method, effective configuration, dataset, and implementation hashes; a completed user is checkpointed and `--resume` requires the same manifest. The runner writes `memzero_eval_results.jsonl`, which can be scored separately with `--mode score` and the same dataset/output directory.

The probe uses Qwen3-8B at `http://127.0.0.1:18888/v1`, local Qwen3-Embedding-0.6B with its named `query` prompt, and retrieval limit 20 for both questions and update evaluation. `--mode dry-run` reads and validates the one-user dataset without a model service. `--mode smoke` creates an isolated output directory, writes one short factual clause from the first session, and checks one retrieval; it is not a complete probe or evaluation.

CASP runs use up to four concurrent read/inference tasks by default; override with `--concurrency N`. This applies to fact embedding/retrieval, independent action-batch requests, preflight inference for distinct UPDATE/DELETE targets, and per-session evaluation retrieval/QA. Results are collected in input order. Qdrant/SQLite/anchor mutations remain serial in action order, and the retrieval limit and query prompts are unchanged. Other probe methods retain their prior serial query behavior.

Example full CASP probe followed by DeepSeek Flash scoring (requires Qwen3-8B already serving at port 18888; this command does not start or stop it):

```bash
cd /home/shu1004/ld/system/casp_mem_project
RUN=results/halumem_probe1_casp_concurrent_20261217/casp
.venv-py310/bin/python scripts/run_halumem_probe.py --dataset dataset/HaluMem_probe1 \
  --mode run --method casp --output-dir "$RUN" --concurrency 4
env -u http_proxy -u https_proxy -u all_proxy \
  .venv-py310/bin/python scripts/run_halumem_probe.py --dataset dataset/HaluMem_probe1 \
  --mode score --method casp --output-dir "$RUN" --judge-profile deepseek-flash --workers 6
```

## 裁判切换

推理完成并生成 `memzero_eval_results.jsonl` 后，在项目根目录执行以下命令。评分入口本身不启动或停止任何 GPU 服务；本地 Qwen 需事先自行准备 `127.0.0.1:8000/v1`。默认 profile 是 `qwen`，保留已有的 `OPENAI_*` 配置行为。以下示例使用新版 CASP 的输出目录：

```bash
cd /home/shu1004/ld/system/casp_mem_project
export OPENAI_BASE_URL=http://127.0.0.1:8000/v1 OPENAI_MODEL=Qwen2.5-32B-Instruct-AWQ
export OPENAI_API_KEY=local-only OPENAI_TEMPERATURE=0 OPENAI_MAX_TOKENS=1024 OPENAI_TIMEOUT=600
export RETRY_TIMES=3 WAIT_TIME_LOWER=1 WAIT_TIME_UPPER=5
.venv-py310/bin/python scripts/run_halumem_probe.py --mode score --method casp \
  --output-dir results/halumem_probe1_casp_final_20261216/casp --judge-profile qwen --workers 6
```

DeepSeek 使用环境变量 `DEEPSEEK_API_KEY`；若未设置，依次读取项目和上一级目录里的 `.env`、`.env.server.medium-full`。不会改动 `DASHSCOPE_API_KEY`。使用 OpenAI 兼容接口、非思考模式和 JSON 模式；评测结果及断点缓存保存在 `official_scoring_deepseek_flash`，与 Qwen 评分分开。它调用远程服务，不检查 GPU 显存，也不启动 32B。当前服务器的大写代理变量指向可用代理，小写代理变量指向的端口未监听；以下命令仅在评分进程中移除冲突的小写变量，保留大写代理：

```bash
env -u http_proxy -u https_proxy -u all_proxy \
  .venv-py310/bin/python scripts/run_halumem_probe.py --mode score --method casp \
  --output-dir results/halumem_probe1_casp_final_20261216/casp --judge-profile deepseek-flash --workers 6
```

如需使用可续跑的独立评分入口，也可调用 `scripts/halumem_official_resumable.py --source <memzero_eval_results.jsonl> --staging <独立目录> --method casp --judge-profile deepseek-flash --workers 6`；Qwen 和 DeepSeek 必须使用不同的 staging 目录。不同裁判可能产生不同评分，不应把两者的缓存或结果当作同一次评测。

The method-specific adapters reuse the existing benchmark implementations without changing their normal scripts. Mem0 receives role-preserving session messages; CASP-Mem, A-MEM, and MemoryBank receive role-labeled dialogue text. LightMem's existing worker accepts user text only and retains its existing synthetic timestamp and offline update behavior. These input and timestamp differences are part of the recorded method behavior, not proof of strict equivalence between the methods. MemoryBank's probe adapter raises its completion cap to 1024 to avoid truncated summaries.

For an isolated verification that starts and stops its own service, use `scripts/halumem_online_smoke.py --output-dir <new-directory>`. It checks that the port is free, launches vLLM with prefix caching and the Qwen3 reasoning parser, runs at most 60 seconds of online requests, and stops its own process group. The service needs sufficient free GPU memory; it does not manage unrelated GPU processes. A full probe requires a separately running compatible vLLM service, including schema support and `--reasoning-parser qwen3` for thinking responses.
