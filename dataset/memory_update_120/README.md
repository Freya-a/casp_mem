# 记忆更新数据集：候选筛查与试标（未完成）

本目录为构建中的产物，不是已审核的正式 120 条 benchmark。原始数据与 `memory_update_pilot` 只读，未调用或操作 Qwen3-4B 服务。所有生成标注都必须人工复核；`gold_*` 仅是评测接口名称，不代表人工确认的真值。正式全量必须在用户抽检试标并明确确认后才启动。

## 当前进展

- LongMemEval 的 knowledge-update 子集共 78 条，按其 answer session 提取可追溯的旧、新会话，召回 78 条。该规则没有逐条证明新旧事实冲突。
- HaluMem 有 20 个用户，共 3,122 个带 `original_memories` 的更新点；其中 1,043 个包含显式转变关键词；587 个同时有用户对话和一个 evidence 的 `memory_content` 与更新点精确匹配的官方 QA。每人 18–50 条。筛查不保证是真正的局部替换，不保证数据源本身一致，更不保证官方 QA 描述更新后时点。
- 以上是机器候选召回数，不是高质量数，不能推算最终是否足够 60+60。未进行全量语义审核，A/B/C 合格数及 C 类缺口均**尚不清楚**。不强行生成 C。
- 候选中匹配到 10 条旧 pilot 的源记录，带 `was_pilot` 和 `pilot_id`；未并入任何 pilot 标注。将来若并入，须按频率/时间/态度一律 B 重审，且保留 `was_pilot`。当前 12 条选择不含 pilot。
- 选中 12 条（每种来源 6 条、HaluMem 6 名用户）试标；本地代理拒绝连接，绕过代理后 API 统一 HTTP 400；一条诊断请求确认服务返回 `Arrearage`（账户状态/欠费）。无模型输出，暂无可抽检的预标注。12 条本地代理连接失败，12 条直接调用遭拒，另 1 条诊断请求遭拒。无 token usage 返回，实际费用未知，应以账单为准。

## 文件

- `pipeline.py`：CPU 筛查和基本机械校验，运行 `python dataset/memory_update_120/pipeline.py`。每次重写本目录的候选文件及统计；不改来源。
- `candidates/longmemeval.jsonl`、`candidates/halumem.jsonl`：机器召回结果，带指针和原文；仅用于进一步审核。
- `candidates/screen_stats.json`：各阶段数量、来源 SHA-256、每用户候选数、去重和指针检查结果。
- `candidates/trial_selection.jsonl`：本次固定试标样本；`trial_calls*.jsonl`、`trial_summary*.json`：请求、响应/错误和用量记录；`api_diagnostic.json` 保存诊断结论。所有失败日志均保留。
- `preannotate.py`：有上限的 12 条 qwen-plus 调用脚本；仅允许先试跑，不含批量 120 条入口。每次请求保存模型、请求、响应、usage 和调用时间；正常时将机械合格条目写入 `trial_preannotations.jsonl`，状态始终为 `pending_manual_review`。
- `test_pipeline.py`：CPU 单元测试。`PLAN.md`：本阶段计划。

## 账户恢复后的试标

确保当前进程已有可用 `DASHSCOPE_API_KEY`，运行：

```bash
python dataset/memory_update_120/preannotate.py --retry-after-account-fix
```

仅当上一次所有调用都是错误、没有任何模型响应及已生成标注时允许此选项；原日志会改名归档。首条 API 请求失败时立即停止，避免重复请求。若出现部分响应后中断，脚本会拒绝自动重试以防重复调用，需先人工核对响应、用量和未完成 ID。脚本对 API 使用直连，避免当前失效代理；如部署环境必须使用代理，应先修改连接方式并重新测试。

API 不返回实际账单价格；默认费用为 null，不把未提供 usage 当作 0。若确认了账户、模型版本、地域、缓存和定价，可设置 `MU_INPUT_CNY_PER_MILLION` 和 `MU_OUTPUT_CNY_PER_MILLION`（每百万 token 的人民币单价），脚本按返回的输入/输出 token 生成粗略 `cost_estimate_cny`；其未计缓存、促销及套餐等，不是实际账单。定价以[百炼模型文档](https://www.alibabacloud.com/help/en/model-studio/qwen-plus)和实际账单为准。

## 语义与机械校验范围

筛查验证候选 ID 及来源去重、记录/问题/转变点/各 turn 指针与原文一致。试标检查 ID、分句和保留片段的 Unicode 字符左闭右开偏移、受影响集合和保留集合不相交、基本 QA 字段、以及新证据是来源用户原话的连续子串。A 类另有频率/态度关键词提示；关键词无法穷尽时间、频率和态度，不能取代复核。对不同样本之间的语义重复、旧事实支持、时间顺序、QA 唯一性、C 类逻辑推导、同一属性及中间更新，需要人工审阅；机械通过不代表高质量。

HaluMem 直接保存原始问题对象、`question`、`answer`、完整 `evidence`，`key_memory_points` 按现有官方评测方式逐项取 evidence 的 `memory_content`。LongMemEval 的这两项设为 null（不适用），并保留官方问题和答案。HaluMem 有些来源事实单位互相矛盾，另有官方 QA 询问历史而非更新后状态；应回到来源判断并拒绝不明确的例子，不能根据关键字擅自修复。

现有 `eval/evaluate.py` 支持 `source.dataset` 分组、LongMemEval 风格 QA、以及符合条件的 invariant QA 遗忘率；其 HaluMem 官方幻觉率目前无条件返回 unavailable。保留官方字段只为未来接入官方 judge 提供材料；在本目录外的评测代码未获修改授权前，不能声称该指标已可由现有 `evaluate.py` 运行。HaluMem 原题和新编 `qa_updated` / `qa_invariant` 用于不同评测，不应相互覆盖。
