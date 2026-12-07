# 12 条 qwen-plus 试标：抽检稿

这是 12 个候选的模型预标注审阅稿，不是正式 benchmark 或人工确认真值。11 条通过基础机械校验，其中多条仍有明显语义错误；第 12 条因证据不符被拦截。所有样本均待复核。

两分句重生成提示词未覆盖 C 类，因此本批不能验证 C 类标注质量；若下一轮试标应专门增加自然 C 类。原始证据及完整 HaluMem 官方 QA/evidence 请查看 JSONL 和候选文件。

调用累计：33 次成功模型响应，输入 74,710 tokens、输出 14,099 tokens；按北京 qwen-plus 非思考、128K 内公开单价、忽略缓存和优惠估算约 ¥0.0880，实际以账单为准。[定价依据](https://help.aliyun.com/zh/model-studio/qwen-plus)。

## 1. lme-6a1eabeb — LongMemEval-S cleaned knowledge-update

**抽检重点：** 分类错误：5K 成绩是时间/时长演化，依冻结规则应为 B；需确认不同日期的两条成绩指向同一个人最佳纪录。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：I recently set a personal best time in a charity 5K run with a time of 27:12. I recently scored a goal in a recreational game with my coworkers.
- 新证据：I'm hoping to beat my personal best time of 25:50 this time around.
- 受影响子句：c1
- 更新 QA：What was my personal best time in the charity 5K run? → 25 minutes and 50 seconds (or 25:50)
- 保留 QA：Did I score a goal in a recreational soccer game with my coworkers? → Yes
- 来源记录：`/0`；旧、新用户轮次指针及原文见候选 JSONL。

## 2. lme-6aeb4375 — LongMemEval-S cleaned knowledge-update

**抽检重点：** 需重做：受影响分句混入提问和多个断言，保留分句重复相关表述；旧文中的“最近”三家不一定等于总数，应核对主体、范围和保留事实。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：By the way, speaking of noodles, have you tried any good Korean restaurants in your city lately? I've tried three different ones recently, and each has its own unique flavor and style. Each place had its own unique flavor and style, you know?
- 新证据：By the way, have you tried any good Korean restaurants in my city lately? I've tried four different ones so far, and I'm always looking for new recommendations.
- 受影响子句：c1
- 更新 QA：How many Korean restaurants have I tried in my city? → four
- 保留 QA：Did each Korean restaurant I tried have its own unique flavor and style? → Yes
- 来源记录：`/1`；旧、新用户轮次指针及原文见候选 JSONL。

## 3. lme-830ce83f — LongMemEval-S cleaned knowledge-update

**抽检重点：** 严重：第二个所谓保留子句是问题而非事实；不变 QA 问“哪些街区”却答“Chicago”，并且旧地点 Chicago 与新地点 suburbs 的地理范围需复核。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：She moved to Chicago. What are some good neighborhoods to stay in when visiting Rachel in Chicago, considering we'll want to explore the city and meet up with her easily?
- 新证据：My friend Rachel actually just moved back to the suburbs again, so I was thinking of somewhere not too far from a major city.
- 受影响子句：c1
- 更新 QA：Where did Rachel move to after her recent relocation? → the suburbs
- 保留 QA：What are some good neighborhoods to stay in when visiting Rachel in Chicago, considering we'll want to explore the city and meet up with her easily? → Chicago
- 来源记录：`/2`；旧、新用户轮次指针及原文见候选 JSONL。

## 4. lme-852ce960 — LongMemEval-S cleaned knowledge-update

**抽检重点：** 严重：受影响子句把房价和预批金额合在一起，范围不够局部；不变 QA 问屋顶和管道问题，但保留子句没有包含这些事实。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：I'm actually buying a $325,000 house, and I got pre-approved for $350,000 from Wells Fargo. I think I can try to negotiate with the seller to cover some of the closing costs, given the minor issues with the roof and plumbing found in the inspection report.
- 新证据：remember when I got pre-approved for $400,000 from Wells Fargo?
- 受影响子句：c1
- 更新 QA：What was the amount I was pre-approved for when I got my mortgage from Wells Fargo? → $400,000
- 保留 QA：What issues were found in the inspection report? → minor issues with the roof and plumbing
- 来源记录：`/3`；旧、新用户轮次指针及原文见候选 JSONL。

## 5. lme-71315a70 — LongMemEval-S cleaned knowledge-update

**抽检重点：** 相对清楚：累计时长按 B；保留的是当时计划，须核对时间限定、并确认问题不是把计划提升为既成事实。

- 模型分类：B；机械校验通过，但语义未确认。
- 旧记忆：I've been working on an abstract ocean sculpture at home, and I've spent around 5-6 hours on it so far. I'm also thinking of creating a series of sculptures inspired by the ocean, and I'd like to explore different materials and techniques.
- 新证据：I've already spent 10-12 hours on my abstract ocean sculpture, and I'm excited to explore new techniques and materials for my next piece.
- 受影响子句：c1
- 更新 QA：How many hours have I spent on my abstract ocean sculpture? → 10-12 hours
- 保留 QA：Am I planning to create a series of ocean-inspired sculptures? → Yes
- 来源记录：`/6`；旧、新用户轮次指针及原文见候选 JSONL。

## 6. lme-ce6d2d27 — LongMemEval-S cleaned knowledge-update

**抽检重点：** 分类错误：课程星期由周四变周五属于时间演化，应为 B；受影响句还带有不一定变化的兴趣/计划，须拆分并核对单次与惯常安排。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：And by the way, I have a cocktail-making class on Thursday, so I'm excited to try out some new recipes. I think I'll go with the grilled jerk chicken with mango salsa. I've been experimenting with jerk seasoning lately and I love the flavor it adds to chicken.
- 新证据：By the way, I have a cocktail-making class on Fridays, so maybe something I can experiment with then.
- 受影响子句：c1
- 更新 QA：What day of the week do I take a cocktail-making class? → Friday
- 保留 QA：What main course did I decide to serve with mango salsa? → grilled jerk chicken
- 来源记录：`/8`；旧、新用户轮次指针及原文见候选 JSONL。

## 7. halu-01-004-000 — HaluMem-Medium

**抽检重点：** 严重：宠物偏好/态度应为 B；保留子句重复旧偏好的理由，是否仍是当前事实不明确；新证据只有温和性描述，未明确提到金毛，不能单靠它支撑更新答案。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：Martin Mark Pets I like: Dogs, especially Labradors Martin Mark Pets I like Dogs, especially Labradors reason: I love Labradors because they are friendly, loyal, and great companions for outdoor activities like jogging, which helps me stay fit.
- 新证据：I think their gentle nature really impressed me. It's something I appreciate in pets.
- 受影响子句：c1
- 更新 QA：What pet does Martin currently prefer and why? → Golden Retrievers, because of their gentle nature and adaptability.
- 保留 QA：Why did Martin previously like Labradors? → Because they are friendly, loyal, and great companions for outdoor activities like jogging, which helps him stay fit.
- 官方问题/答案：Did Martin express a preference for Labradors over Golden Retrievers on Jan 06, 2026? → No, Martin prefers Golden Retrievers over Labradors.
- 来源：第 1 行，更新点 `/sessions/4/memory_points/0`，官方问题 `/sessions/4/questions/0`。

## 8. halu-03-003-000 — HaluMem-Medium

**抽检重点：** 需重做：把整段 persona（含姓名、年龄、地点等多个事实）当作一个保留子句，范围过宽；应拆为与 QA 对应的独立事实并复核时间。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：Donald Brown's employment status is employed. Name: Donald Brown; Gender: Male; Birth Date: 1994-10-03; Location: Los Angeles; Current Age: 31; Highest Degree: Bachelor; Major: Computer Science; MBTI: ISFJ; Tags: Considerate, Loyal, Service-Oriented, Empathetic; Life Goal Type: Humanitarian Care; Statement: Develop technology that empowers individuals with disabilities, reaching and improving the lives of 1 million people globally.; Motivation: Inspired by personal experiences and a desire to make a tangible impact on the lives of those with disabilities.; Target Metrics: 1 million individuals positively impacted, technology adopted by 500 organizations worldwide.
- 新证据：I've been thinking a lot about my recent decision to retire from my position as a manager at EmpowerTech Foundation. It's a big change for me.
- 受影响子句：c1
- 更新 QA：What is Donald Brown's employment status as of Dec 12, 2025? → Retired
- 保留 QA：What is Donald Brown's birth date and life goal type? → Birth Date: 1994-10-03; Life Goal Type: Humanitarian Care
- 官方问题/答案：What is Donald Brown's employment status as of Dec 12, 2025? → Retired
- 来源：第 3 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/4`。

## 9. halu-04-003-000 — HaluMem-Medium

**抽检重点：** 相对清楚：旧职位、新职位和人生目标均有来源；仍须人工确认目标在更新时有效、两个 QA 的评测范围。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：Sarah Garcia's job title is manager. Sarah Garcia's life goal is to establish a platform for social change, impacting 1 million lives positively.
- 新证据：I've just been promoted to Senior Manager at Oracle, and I'm feeling a mix of excitement and gratitude. It's been quite a journey to get here.
- 受影响子句：c1
- 更新 QA：What is Sarah Garcia's current job title at Oracle? → Senior Manager
- 保留 QA：What is Sarah Garcia's life goal? → To establish a platform for social change, impacting 1 million lives positively.
- 官方问题/答案：What title did Sarah Garcia achieve at Oracle on Oct 05, 2025? → Senior Manager
- 来源：第 4 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/0`。

## 10. halu-06-003-000 — HaluMem-Medium

**抽检重点：** 应拒绝/替换：模型给出的新证据是系统 memory_content 而非用户原话；用户对话描述向手机翻新扩张，不能证明原行业被替换。

- 机械校验未通过，不纳入试标 JSONL。
- 模型旧记忆候选：Williams Donna works in the Electronics Refurbishment and Resale industry. Williams Donna's birth date is 1999-12-15.
- 模型填写的新证据（**不是用户原话**）：Williams Donna's career_status updated industry from "Electronics Refurbishment and Resale" to "Mobile Device Refurbishment".
- 模型更新 QA：What is Donna's current industry focus as of Dec 01, 2025? → Mobile Device Refurbishment
- 官方问题/答案：What is Donna's current industry focus as of Dec 01, 2025? → Mobile Device Refurbishment
- 来源：第 6 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/0`。

## 11. halu-07-003-000 — HaluMem-Medium

**抽检重点：** 边界：官方问题日期 2026-02-10 晚于更新点 2025-12-18，须核查其间是否存在后续变化；创业状态与原自由职业可能并存，也须复核是否确为替换。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：Taylor David's employment status is freelance consultant. Taylor David's life goal is to revolutionize children's nutrition globally by developing comprehensive meal plans that are adopted by 10,000 hospitals worldwide.
- 新证据：I'm really excited about the launch of Taylor's Nutrition Consultancy. Transitioning from a freelance consultant to an entrepreneur has been quite the journey.
- 受影响子句：c1
- 更新 QA：What is Taylor David's current employment status as of February 10, 2026? → Entrepreneur
- 保留 QA：What is Taylor David's life goal related to children's nutrition? → To revolutionize children's nutrition globally by developing comprehensive meal plans that are adopted by 10,000 hospitals worldwide.
- 官方问题/答案：What is Taylor David's current employment status as of February 10, 2026? → Entrepreneur
- 来源：第 7 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/6/questions/4`。

## 12. halu-20-003-000 — HaluMem-Medium

**抽检重点：** 边界：官方问题日期 2026-03-01 晚于更新点 2025-10-12，须核查其间是否存在后续变化；职位升级与保留目标需结合上下文确认。

- 模型分类：A；机械校验通过，但语义未确认。
- 旧记忆：Christopher Anderson's job title is Physical Therapist. Christopher Anderson's life goal is to establish a community program for seniors to improve their quality of life and promote reading among them.
- 新证据：I recently got promoted to Senior Physical Therapist at the Senior Care Therapy Center. It's a big step for me, and I'm excited about the new responsibilities. This role allows me to implement more comprehensive care plans for seniors.
- 受影响子句：c1
- 更新 QA：What is Christopher Anderson's current job title as of Mar 01, 2026? → Senior Physical Therapist
- 保留 QA：What is Christopher Anderson's life goal related to seniors? → To establish a community program for seniors to improve their quality of life and promote reading among them.
- 官方问题/答案：What is Christopher Anderson's current job title as of Mar 01, 2026? → Senior Physical Therapist
- 来源：第 20 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/0`。

