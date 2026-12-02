# 裁判来源与适配边界

核对日期：2026-11-30。

## LongMemEval

- 官方文件：[xiaowu0162/LongMemEval `src/evaluation/evaluate_qa.py`](https://github.com/xiaowu0162/LongMemEval/blob/main/src/evaluation/evaluate_qa.py)，核对时 main 上该文件的 Git **blob ID** 是 `4732f3772b04a2b9069121ade304e6320494abc2`。这是文件内容版本，不是提交 SHA；未能取得可靠的提交 SHA。
- 官方的 `get_anscheck_prompt` 为 `knowledge-update` 使用二分类 yes/no 提示，允许正确的新答案和旧信息共同出现；官方脚本判定 `"yes" in eval_response.lower()`，再按问题取均值。其模型表含 `gpt-4o-2024-08-06`、`gpt-4o-mini-2024-07-18` 和本地 Llama；配置温度 0、最多 10 个输出 token。
- 本目录 `longmemeval.py` 保存核对到的知识更新提示文本。文本 SHA-256 为 `183a9b3a6197ec620940f610cdc1207201ec98c1113dd633ea685cfc322fafac`。为了不能把格式错误算成答错，本实现只接受经大小写和末尾句点规范化的 `yes` 或 `no`，否则记裁判失败、下次重试；这与官方解析不同。
- 提示用于本项目**新编的**更新问题和保留问题，后者也不是官方 knowledge-update 问题；可使用提示做语义评测，但数据、裁判模型和解析均可能不同，因此所有输出都是试跑集**改编评测**，不是官方 LongMemEval 基准成绩。Token F1、损伤率等也不是 LongMemEval 官方指标。

## HaluMem

- 官方仓库本地检出：`../mem0_halumem_diagnosis/HaluMem`，版本 `718f16ff0c83413b1c86fa83fc13cc1a639871f9`。远程对应 [eval_tools.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/eval_tools.py)、[evaluation.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/evaluation.py)、[llms.py](https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/llms.py)。本地三文件 SHA-256 依次为 `0c08e5ecb8c93945bafc4bd0336bd6c9756b40d175f442ce44aca4a43169ee3b`、`d4c0376a7e59872093564686d77db487ecf8fb5b5ba5f499f8c2ef4e417dba31`、`3944e8133c3777506f2f17971884f18c83ab7379fc3d79d22dfd6a748c0b8547`。
- `EVALUATION_PROMPT_FOR_QUESTION` 需要官方问题、参考答案、**Key Memory Points** 及系统回答，输出 `Correct` / `Hallucination` / `Omission`；`llms.py` 提取 `json` 代码块并解析 JSON；`evaluation.py` 的 `hallucination_qa_ratio(valid)` 是判为 Hallucination 数除以三个合法标签数，另有以全部 QA 为分母的 `hallucination_qa_ratio(all)`。
- 本项目 pilot QA 为新编问题，未提供该官方 QA 的 Key Memory Points 和完整官方任务输入。不能将生成的旧记忆、新证据或参考答案直接冒充官方 Key Memory Points，也不能将错误率当幻觉率。故 `halumem_official_hallucination_rate` 全部标为不可用；若以后补齐且核实适配，还需实现并验证官方 JSON 提取、分类、分母及裁判配置，才能报告对应口径。
