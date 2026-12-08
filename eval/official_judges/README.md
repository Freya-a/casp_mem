# 裁判来源与适配边界

核对日期：2026-11-30。

## LongMemEval

- 官方文件：[xiaowu0162/LongMemEval `src/evaluation/evaluate_qa.py`](https://github.com/xiaowu0162/LongMemEval/blob/main/src/evaluation/evaluate_qa.py)，核对时 main 上该文件的 Git **blob ID** 是 `4732f3772b04a2b9069121ade304e6320494abc2`。这是文件内容版本，不是提交 SHA；未能取得可靠的提交 SHA。
- 官方的 `get_anscheck_prompt` 为 `knowledge-update` 使用二分类 yes/no 提示，允许正确的新答案和旧信息共同出现；官方脚本判定 `"yes" in eval_response.lower()`，再按问题取均值。其模型表含 `gpt-4o-2024-08-06`、`gpt-4o-mini-2024-07-18` 和本地 Llama；配置温度 0、最多 10 个输出 token。
- 本目录 `longmemeval.py` 保存核对到的知识更新提示文本。文本 SHA-256 为 `183a9b3a6197ec620940f610cdc1207201ec98c1113dd633ea685cfc322fafac`。为了不能把格式错误算成答错，本实现只接受经大小写和末尾句点规范化的 `yes` 或 `no`，否则记裁判失败、下次重试；这与官方解析不同。
- `qa_accuracy` 使用该提示评价新编更新问题。`longmemeval_official_qa_accuracy` 使用 `source.official_qa` 的原始问题与答案，以及预测字段 `official_qa_pred`。knowledge-update 使用上述提示；其他类型使用按问题类型改写的提示，不能声称逐字复现官方评测。数据、裁判模型和严格解析也可能不同，因此结果是本项目改编子集的指标，不是官方全量基准成绩。Token F1、损伤率等也不是 LongMemEval 官方指标。

## HaluMem

- 官方仓库本地检出：`../mem0_halumem_diagnosis/HaluMem`，版本 `718f16ff0c83413b1c86fa83fc13cc1a639871f9`。远程对应 [eval_tools.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/eval_tools.py)、[evaluation.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/evaluation.py)、[llms.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/llms.py)。本地三文件 SHA-256 依次为 `0c08e5ecb8c93945bafc4bd0336bd6c9756b40d175f442ce44aca4a43169ee3b`、`d4c0376a7e59872093564686d77db487ecf8fb5b5ba5f499f8c2ef4e417dba31`、`3944e8133c3777506f2f17971884f18c83ab7379fc3d79d22dfd6a748c0b8547`。
- `EVALUATION_PROMPT_FOR_QUESTION` 需要官方问题、参考答案、**Key Memory Points** 及系统回答，输出 `Correct` / `Hallucination` / `Omission`；`llms.py` 提取 `json` 代码块并解析 JSON；`evaluation.py` 的 `hallucination_qa_ratio(valid)` 是判为 Hallucination 数除以三个合法标签数，另有以全部 QA 为分母的 `hallucination_qa_ratio(all)`。
- `eval/evaluate.py` 对 `source.dataset == "HaluMem-Medium"` 使用保留的官方问题、答案、完整 evidence 中派生的 `key_memory_points`，检查两者是否一致后运行官方提示与 JSON 解析。系统对原题的回答必须单独写在 `official_qa_pred`，不会复用 `qa_updated_pred`。缺字段、证据不一致、预测缺失或裁判格式无效的样本不可用；这些样本仍计入 `all` 分母，不计入 `valid` 分母。空分母输出 null。其他来源不计入 HaluMem 分母。
- 更新阶段采用官方 `EVALUATION_PROMPT_FOR_UPDATE_MEMORY` 和四个标签 `Correct`、`Hallucination`、`Omission`、`Other`；准确率为 `Correct` 的占比。以官方原始更新目标检索最多 10 条记忆，并将带时间戳的结果、更新目标和原始记忆一起送入裁判。`scripts/recover_halumem_update_retrieval.py` 在数据库快照副本上重建检索，先核验每条样本的数据库回读与预测记录一致，原始结果不会被修改。
- 上游仅对检索非空的更新点执行判定；因此更新阶段的 `all` 分母不包含空检索，`valid` 分母还排除裁判格式无效或失败。输出另列样本总数、空检索和未知检索数，不能把缺少检索记录当成空检索。使用本地 32B 裁判的改编子集结果不等于官方全量基准成绩。
- 本项目 pilot 若缺少官方原题和 evidence，仍为不可用。本项目选取的是改编子集，裁判模型由运行配置决定，结果不等同官方全量基准成绩。旧 `qa_updated`、`qa_invariant` 及局部更新指标保持独立。
