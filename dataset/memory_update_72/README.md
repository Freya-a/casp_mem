# 记忆更新数据集：锁定的 72 条测试集

> 用户已锁定 `benchmark.jsonl` 的现有 72 条（两个来源各 36 条）为正式测试集，不再并入新样本；标注仍待人工复核。正式全量运行须等待用户确认。最终统计见 `summary.json`；隔离清单见 `quarantine.jsonl`，离线拦截分析见 `quarantine_analysis.json`、`quarantine_review_queue.jsonl`。历史试标和早期进度记录保留在下文。

> **2026-12-04 第二轮更新：** 已对 12 个候选完成来源锁定试标，含 4 个疑似 C。自动检查通过 10 条、拦截 2 条；人工初核又隔离 3 条，保留 7 条待抽检（含 2 条 C，均曾用于 pilot）。详见 [第二轮抽检稿](TRIAL_REVIEW.md)、`round2/review_checked.jsonl`、`round2/manual_findings.json` 与完整 `round2/calls.jsonl`。第一轮抽检稿保存在 `round2/TRIAL_REVIEW_round1.md`。语义裁判仍有误判，且正式 120 条全量尚未启动。

> **2026-12-04 更新：** 已用项目环境中的可用密钥试标 12 个候选，完成初次调用及针对性重试。11 条通过基础机械检查，1 条因新证据不是用户原话被拒；人工检查发现若干通过项仍有明显错误。请先读 [TRIAL_REVIEW.md](TRIAL_REVIEW.md)。本轮没有可评估的 C 类，未进行 120 条全量生成。下方“当前进展”中 API 欠费和零结果叙述是 12 月 3 日的历史记录。

本目录保存已锁定的 72 条测试集及其构建记录，不是已审核的 120 条 benchmark。原始数据与 `memory_update_pilot` 只读；不调用或操作 Qwen3-4B 服务。生成标注仍待人工复核；`gold_*` 仅是评测接口名称，不代表人工确认的真值。正式全量运行必须等待用户明确确认。

## 历史进展（初始候选筛查和第一轮试标）

- LongMemEval 的 knowledge-update 子集共 78 条，按其 answer session 提取可追溯的旧、新会话，召回 78 条。该规则没有逐条证明新旧事实冲突。
- HaluMem 有 20 个用户，共 3,122 个带 `original_memories` 的更新点；其中 1,043 个包含显式转变关键词；587 个同时有用户对话和一个 evidence 的 `memory_content` 与更新点精确匹配的官方 QA。每人 18–50 条。筛查不保证是真正的局部替换，不保证数据源本身一致，更不保证官方 QA 描述更新后时点。
- 以上是机器候选召回数，不是高质量数，不能推算最终是否足够 60+60。未进行全量语义审核，A/B/C 合格数及 C 类缺口均**尚不清楚**。不强行生成 C。
- 候选中匹配到 10 条旧 pilot 的源记录，带 `was_pilot` 和 `pilot_id`；未并入任何 pilot 标注。将来若并入，须按频率/时间/态度一律 B 重审，且保留 `was_pilot`。当前 12 条选择不含 pilot。
- 选中 12 条（每种来源 6 条、HaluMem 6 名用户）试标；本地代理拒绝连接，绕过代理后 API 统一 HTTP 400；一条诊断请求确认服务返回 `Arrearage`（账户状态/欠费）。无模型输出，暂无可抽检的预标注。12 条本地代理连接失败，12 条直接调用遭拒，另 1 条诊断请求遭拒。无 token usage 返回，实际费用未知，应以账单为准。

## 文件

- `pipeline.py`：CPU 筛查和基本机械校验，运行 `python dataset/memory_update_72/pipeline.py`。每次重写本目录的候选文件及统计；不改来源。
- `candidates/longmemeval.jsonl`、`candidates/halumem.jsonl`：机器召回结果，带指针和原文；仅用于进一步审核。
- `candidates/screen_stats.json`：各阶段数量、来源 SHA-256、每用户候选数、去重和指针检查结果。
- `candidates/trial_selection.jsonl`：本次固定试标样本；`trial_calls*.jsonl`、`trial_summary*.json`：请求、响应/错误和用量记录；`api_diagnostic.json` 保存诊断结论。所有失败日志均保留。
- `preannotate.py`：有上限的 12 条 qwen-plus 调用脚本；仅允许先试跑，不含批量 120 条入口。每次请求保存模型、请求、响应、usage 和调用时间；正常时将机械合格条目写入 `trial_preannotations.jsonl`，状态始终为 `pending_manual_review`。
- `test_pipeline.py`：CPU 单元测试。`PLAN.md`：本阶段计划。

## 试标脚本与历史记录

第一轮 `preannotate.py`、`reannotate_trial.py` 和 `repair_trial.py` 是历史试验，保留供审计，不再作为生成入口：它们不包含第二轮全部约束。第二轮使用 `round2.py` 在原始来源核验 user 角色并锁定发言，`round2_seeded.py` 让模型在来源支撑的草稿上生成 QA，再使用独立调用检查保留 QA 和来源；`round2_cqa*.py` 记录 C 类问题重试与修订，`round2_prepare_review.py` 记录人工隔离。脚本对 API 使用直连。所有第二轮 API 输入输出在 `round2/calls.jsonl`；该日志已存在时初始脚本拒绝重复运行，避免误发付费调用。后续正式生成仍需先完善流程并获得用户确认。

API 不返回实际账单价格；默认费用为 null，不把未提供 usage 当作 0。若确认了账户、模型版本、地域、缓存和定价，可设置 `MU_INPUT_CNY_PER_MILLION` 和 `MU_OUTPUT_CNY_PER_MILLION`（每百万 token 的人民币单价），脚本按返回的输入/输出 token 生成粗略 `cost_estimate_cny`；其未计缓存、促销及套餐等，不是实际账单。定价以[百炼模型文档](https://www.alibabacloud.com/help/en/model-studio/qwen-plus)和实际账单为准。

## 语义与机械校验范围

筛查验证候选 ID 及来源去重、记录/问题/转变点/各 turn 指针与原文一致。试标检查 ID、分句和保留片段的 Unicode 字符左闭右开偏移、受影响集合和保留集合不相交、基本 QA 字段、以及新证据是来源用户原话的连续子串。A 类另有频率/态度关键词提示；关键词无法穷尽时间、频率和态度，不能取代复核。对不同样本之间的语义重复、旧事实支持、时间顺序、QA 唯一性、C 类逻辑推导、同一属性及中间更新，需要人工审阅；机械通过不代表高质量。

HaluMem 直接保存原始问题对象、`question`、`answer`、完整 `evidence`，`key_memory_points` 按现有官方评测方式逐项取 evidence 的 `memory_content`。LongMemEval 的这两项设为 null（不适用），并保留官方问题和答案。HaluMem 有些来源事实单位互相矛盾，另有官方 QA 询问历史而非更新后状态；应回到来源判断并拒绝不明确的例子，不能根据关键字擅自修复。

`eval/evaluate.py` 支持按来源报告原始 QA 和局部更新指标。HaluMem 使用官方 QA 裁判提示，分别输出 Correct、Hallucination、Omission 的 `valid` 和 `all` 分母；原题的预测必须填写 `official_qa_pred`，新编问题分别使用 `qa_updated_pred`、`qa_invariant_before_pred` 和 `qa_invariant_pred`。更多字段与适配边界见 `../../eval/official_judges/README.md`。本地静态模拟结果位于 `eval_smoke/`，不是实际模型成绩。
