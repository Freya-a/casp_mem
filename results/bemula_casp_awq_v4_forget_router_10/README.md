# CASP v4 Bemula 10 组实验

备注：修复方法，跑了bemula10组结果，效果还行。

本次记录包含 10 个实例、375 条预测；评分记录包含 220 个评分项目。CASP 的 Bemula Score 为 0.1941，同次对比记录中 Mem0 为 0.0719。具体指标和分项见 `comparison_mem0.json` 与 `score_deepseek_flash/metrics.json`；这是 10 组小样本结果。

`manifest.json` 保存实例、数据集、配置与运行脚本的哈希；`predictions.jsonl` 和 `score_deepseek_flash/items.jsonl` 保存预测和评分条目。实验清单中的 `scripts/run_bemula.py` 和 `scripts/run_benchmark.py` 哈希与此版本提交中的文件一致，但清单没有记录全部方法源码的哈希，因此不能据此确认实验运行时的所有方法代码均与此标签完全相同。模型、数据集及运行环境仍需按实验配置准备。
