# 记忆更新批量实验：使用说明

用户已将 `benchmark.jsonl` 的当前 72 条锁定为正式测试集，不再并入新样本；锁定测试集不改变标注的人工复核状态。正式全量运行须等待用户确认。脚本不启动模型服务。项目的 `config/casp_mem.yaml` 当前配置的是 `Qwen3-8B-local` 服务；本任务不使用 Qwen3-4B。

2026-12-06 真机复测使用的 8B 服务为 `results/memory_update_72_smoke_thinking_20261206/server.py`，与 7/11 pilot 使用的 `results/e2e_repair_20261202/server.py` 仅日志路径不同。该服务根据每个请求的 `chat_template_kwargs.enable_thinking` 开关思考，缺省为关闭；CASP 思考审查返回 `reasoning_content`。它沿用历史设置：每次重置种子 42、采样温度 0.6、top-p 0.95、top-k 20、最多生成 10000 token、总上下文上限 16384；这些服务端固定设置覆盖请求中的温度和 token 上限。CASP 客户端超时为 900 秒。不要误用强制关闭思考的旧 `local_llm_server.py`。该配置不改变 Mem0 内部策略，但与先前非思考冒烟的服务配置不同。

数据库审计将回读文本按字典序排序并编号；过时事实清除的裁判证据必须包含每条编号，否则该项不可评分。排序只消除输入顺序差异；多次独立调用 32B 对相同输入仍可能出现判定波动，应保留裁判证据并检查有效分母。

从项目根目录执行；两种方法使用独立输出目录和数据库：

```bash
.venv-py310/bin/python scripts/run_benchmark.py \
  --method casp \
  --dataset dataset/memory_update_72/benchmark.jsonl \
  --config config/casp_mem.yaml \
  --output-dir results/memory_update_72/casp

.venv-py310/bin/python scripts/run_benchmark.py \
  --method mem0 \
  --dataset dataset/memory_update_72/benchmark.jsonl \
  --config config/casp_mem.yaml \
  --output-dir results/memory_update_72/mem0
```

每次尝试使用独立 user ID，顺序写入旧记忆、按保留问题检索和回答、更新、回读，然后分别检索并回答更新问题、保留问题和来源原始问题。HaluMem 与 LongMemEval 的原始问题均单独生成 `official_qa_pred`；参考答案、金标准和官方 evidence 不作为回答模型的输入。更新前后回答同一个 `qa_invariant.question`。`predictions.jsonl` 可直接被 `eval/evaluate.py` 读取。

输出目录内 `manifest.json` 绑定方法、数据集文件、展开后的配置、运行脚本和适配器哈希；样本检查点存于 `samples/`，每次尝试记录于 `attempts.jsonl`，`predictions.jsonl` 只保留每条样本最新尝试。相同命令续跑会跳过成功条目，失败条目在新的隔离用户下重新执行；数据集、配置或上述代码变化时须使用新目录。单个目录不能被多个运行进程同时使用。

更新因无效记忆 ID 或 CASP 门控拒绝而失败时，运行器恢复该样本用户更新前的向量记录和锚点，并继续回读和回答所有问题；记录仍为 `failed`，`rollback_applied` 标识回滚，更新期间的原始模型响应保存在 `model_calls` 中。已发生的动作及历史日志不会被伪装为未发生；其他更新错误保持失败现场，可能无法采集完整后续问答。恢复只针对隔离用户，不修改 Mem0 的提取和决策逻辑。

`latency_ms` 与 `elapsed_seconds` 来自同一次更新调用的实测时间，不包含前后 QA 或评测裁判。`model_calls` 和 `total_output_tokens` 只统计更新期间底层模型响应实际返回的完成 token；任一调用缺少 usage 时总数为 null，绝不估算。QA 和评测裁判的消耗不混入更新 token。CASP 的 `pred_affected_ids` 仅在实际 patch 的分句去除两端空白后与数据集旧分句的原文及偏移能够无损匹配时提供，否则为 null；逗号等内部切分差异不猜测映射。Mem0 不具备 CASP guard，相关值为 null。数据库回读文本按顺序拼接，用于逐字保留统计。

没有唯一对应旧记录的 UPDATE、没有可用 patch，或分句粒度不能对齐时，范围定位为不可用；报告 Scope F1 时必须同时查看有效分母 `n` 与不可用原因，避免忽略可评分样本的选择偏差。

两份预测文件生成之后，按实际裁判配置运行：

```bash
.venv-py310/bin/python -m eval.evaluate --run-id memory_update_72_casp \
  --dataset dataset/memory_update_72/benchmark.jsonl \
  --predictions results/memory_update_72/casp/predictions.jsonl

.venv-py310/bin/python -m eval.evaluate --run-id memory_update_72_mem0 \
  --dataset dataset/memory_update_72/benchmark.jsonl \
  --predictions results/memory_update_72/mem0/predictions.jsonl
```

默认裁判配置见 `eval/config/eval.yaml`；如选择外部裁判，需自行设置相应服务和密钥环境变量，调用可能产生费用。`eval/evaluate.py` 只评测已有预测，不负责运行 CASP/Mem0。官方 QA 是选定数据子集上的适配指标，不是完整官方基准成绩；LongMemEval 的非 knowledge-update 提示并非逐字复现官方提示，详见 `eval/official_judges/README.md`。

**官方原题的上下文限制：** 部分 HaluMem 官方参考答案包含 `old_memory` 和 `new_evidence` 之外的细节。例如 `halu-14-042-001` 的答案含具体日期，而本实验提供的旧记忆和新话没有该日期。因此官方题分数可能反映输入上下文不足；不能把官方参考 evidence 或答案直接加入模型输入来弥补。若未来需要模拟完整历史对话，应另行设计并核验上下文和时间边界。

离线验证只使用测试替身及本地模拟裁判，例如：

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q \
  tests/test_benchmark_runner.py tests/test_benchmark_eval_integration.py \
  tests/test_benchmark_invariants.py
```
