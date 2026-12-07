# Memory update 120 implementation plan

目标：保留可追溯原始材料，先完成 CPU 召回、12 条 qwen-plus 试标和机械校验；全量须等待用户确认。输出仅位于本目录。

1. CPU 提取 LongMemEval 答案会话和 HaluMem 有旧记忆、显式转变线索、官方 QA evidence 精确对应的候选，记录完整来源指针及可复现统计；自动召回不等于语义合格。
2. 校验来源指针、原始 QA 和 evidence、字符偏移、非重叠、ID 和重复；不通过不发布。
3. 使用 qwen-plus 仅试标 12 条；保留原始请求响应、usage、估价假设，拒绝证据不足；仅将通过机械检查的结果交予人工审阅。
4. 审阅结果与不足透明报告；不得启动全量生成或构造缺失 C 类。
