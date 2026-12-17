# 实验结果

`full/` 保存目前已有的运行记录。`run-8af605d425f4435a994d547f6fdafe57.json` 记录了一次因为模型路径缺失而失败的启动，不是成功的实验结果；`mem0_internal/config.json` 是该次运行留下的内部配置。数据库和后续可能包含敏感记忆的运行数据需在发布前自行检查。

## 2026-12-17 探针快照

仓库保存了 `bemula_probe3_casp_v3_20261217` 和 `halumem_probe1_casp_concurrent_20261217` 的主要预测、评分和运行信息；运行数据库、模型权重和部分中间缓存未纳入。它们是小样本探针，不代表完整基准评测。

HaluMem 的 `run.json` 记录了实际运行时的配置和源码 SHA-256；其中 `fidelity_guard.py`、`mem0_adapter.py`、`patch_generator.py`、`pipeline.py` 和 `run_benchmark.py` 的哈希与 `casp-v3.0.0` 快照不同，不能将该次评分视为对标签代码的精确验证。记录的推理模型是 `Qwen3-8B`，不是 AWQ；切换 AWQ 后的结果需要单独记录和评估。
