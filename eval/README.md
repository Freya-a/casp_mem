# 离线评测

评测只读取标注和已有预测，不执行记忆更新、生成回答或启动模型服务。当前 `results/full` 只有一次启动失败的单操作日志，没有 pilot 的 `predictions.jsonl`；不能从这份日志推断模型回答、受影响分句、全部调用成本或耗时。

## 使用

从项目根目录执行：

```bash
python -m eval.evaluate --run-id RUN_ID
python -m eval.evaluate --run-id RUN_ID --dataset dataset/memory_update_pilot/smoke.jsonl
python -m eval.report RUN_ID RUN_ID_2 --csv results/summary.csv --markdown results/summary.md
python -m pytest tests/test_offline_eval.py -q
```

按需在 `eval/config/eval.yaml` 修改本地服务地址及模型服务名；默认 local 指向 OpenAI 兼容 API `http://127.0.0.1:8000/v1`，服务模型名为 `Qwen2.5-32B-Instruct-AWQ`。模型权重和 vLLM 服务须由使用者单独准备并启动。外部裁判需显式选择，且属于 OpenAI Chat Completions 兼容接口：

```bash
export EVAL_JUDGE_BASE_URL='https://your-provider.example/v1'
export EVAL_JUDGE_MODEL='your-judge-model'
export EVAL_JUDGE_API_KEY='your-secret'
python -m eval.evaluate --run-id RUN_ID --judge-mode external
```

外部模式会将待判题目、参考答案和方法回答发给所选服务；密钥仅从环境变量读取，不写入 `metrics.json` 或缓存。缓存写在 `results/RUN_ID/judge_cache.jsonl`，每次新判断（包括失败）立即追加并同步磁盘；相同模型、解析版本、提示、配置和内容命中缓存，失败和不明确的输出会在后续尝试重判。中断造成的残缺行会被跳过。缓存和预测可能包含敏感内容；不支持多个评测进程同时写入同一缓存。更换数据集、模型、提示、输入或配置不会复用不对应的结果。裁判返回严格的 `yes` / `no`（可带句点），否则记为不可用。裁判不响应时，其他无需裁判的指标仍可计算。

`metrics.json` 记录数据/预测文件的路径与 SHA-256、无预测文件状态、每组每项数值及有效数、不可用原因、逐样本状态和预标注计数。运行 ID 下缺少 `predictions.jsonl` 时仍输出全不可用指标，`predictions_file_missing` 为真；不把既有失败日志转成预测。输入文件若存在但 JSONL 格式错误，则直接报错，不生成伪结果。

## 预测 JSONL 契约

一行对应一个 pilot 样本，以试跑集 `id` 作为 `id` 或 `sample_id`。只填真实观测结果；缺字段导致对应指标不可用。以下仅示意字段形状，并非真实实验结果：

```json
{"sample_id":"<pilot-id>","qa_updated":"<更新后对更新问题的回答>","qa_invariant_before":"<更新前对保留问题的回答>","qa_invariant_after":"<更新后对保留问题的回答>","updated_memory":"<更新后记忆原文>","pred_affected_ids":["c1"],"guard_rejected":false,"model_calls":[{"output_tokens":12},{"usage":{"completion_tokens":8}}],"elapsed_seconds":1.25}
```

- 兼容 `id` / `sample_id` / `question_id`；更新问题回答也可用 `updated_answer`、`answer_updated`、LongMemEval 风格的 `hypothesis`，保留回答也接受 `invariant_answer_before/after` 或 `answer_before/after`。回答字段可以是字符串或含 `answer`、`response`、`hypothesis`、`text` 的对象。`updated_memory` 也接受 `memory_after`、`new_memory`、现有 Mem0 更新返回的 `result.memory`。这些兼容只处理已有字段，不填补不存在的 QA 或性能数据。
- `pred_affected_ids` 必须直接使用标注的分句 ID；也可提交 `pred_clauses` 列表，其中每个模型 ID 附 `start_char`、`end_char_exclusive`，且区间必须与某个标注分句**完全一致**。项目内部的整数分句 ID 没有这一映射时不可直接与 `c1` 等比较；未知、重复、不匹配或不完整映射不计分。正确的空集合是 `[]`，不同于缺失字段。
- `model_calls` 必须完整列出每次更新的所有模型调用；每项须有非负整数 `output_tokens`、`completion_tokens` 或 `usage` 内的同名值。显式 `role: judge` 或 `purpose: judge` 的调用剔除；不明缺失值使整个样本的 token 统计不可用。可替代地提供 `total_output_tokens` 或 `update_total_output_tokens`，含义是更新方法所有调用的输出 token 之和、已排除裁判。不估算缺失成本。`elapsed_seconds` 为从更新开始到完成的端到端实测秒数，不含裁判；也接受 `end_to_end_seconds` 或 `latency_seconds`。更新方法需自行记录完整调用及时间；当前方法日志没有这些数据。
- `guard_rejected` 必须是布尔值。缺失和拒绝不是同一个状态。预测 ID 未匹配、重复 ID、没有 ID 都在诊断中报告；重复的 ID 不选取任一条。

## 指标与限制

- QA 准确率是裁判判对比例，Token F1 按大小写折叠后的 Unicode 词/中文单字取词袋 F1，不做语言模型分词。零分母输出 `null`；缺失回答和裁判失败分别计数。这里使用已核对的 LongMemEval 提示在试跑集做改编评测，不是官方基准成绩。
- 误伤遗忘率分母仅包括更新前判对且更新后也成功判定的保留问题；更新前判错单独计为不符合分母条件。前后任一所需裁判失败或回答缺失不算零。
- 每个保留 span 先验证其文本、偏移及所属旧分句，再与更新后记忆逐字符做连续精确匹配，区分空格和标点。跨度保留率按**跨度**汇总；整条零损伤率按**样本**汇总。该检查验证字面存在，不验证重复相同文本的语义归属。
- 范围定位 P/R/F1 先逐样本算集合分数再取宏平均；两边均空记 1，一边空记 0。Guard 比例、调用输出 token 总数和端到端耗时按有效样本取平均。
- HaluMem 官方幻觉率所需的官方问题及关键记忆点在当前自编 QA 中缺失，值和有效数为 `null` / 0，不将任何替代方法冒充官方口径。参见 [裁判来源](official_judges/README.md)。试跑集尚未人工复核；指标中的 gold 字段是预标注。报告 CSV 和 Markdown 都显示每项有效 `n`，`metrics.json` 保留完整不可用原因。
