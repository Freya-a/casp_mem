# 第二轮试标：12 条抽检稿

共选 12 条（LongMemEval 6、HaluMem 6），其中 4 条为疑似 C。自动结构和语义检查最初放行 10 条、拦截 2 条；人工检查又隔离 3 条。当前 **7 条进入抽检（A 4 / B 1 / C 2），5 条拦截或隔离**。这些均是待审核候选，不是金标准。两条保留的 C 均曾用于 pilot；本轮没有未用过 pilot 且已通过所有检查的 C。

候选阶段从源记录定位用户角色的完整发言，并锁定为 `new_evidence`。分句/分类先做机械检查，再对保留 QA 进行独立语义检查（裁判只见保留片段和 QA），最后用另一次模型调用核对原始来源与更新。结果仍会出错，不能代替人工审查。

旧分句是构建者根据来源提出的草稿，由 qwen-plus 生成 QA 并独立审核；C 关系有依据但属于派生陈述，不是声称原文逐字出现。部分 QA 经构建者修正且重新审查，详情见对应条目。所有 HaluMem 官方问题、答案、完整 evidence 和 key_memory_points 均保存在 JSONL 来源字段。

不足：两条偏好样本暴露“新偏好与旧喜好并存”时模型裁判仍可能误判；两条 C 问题曾泄露新值，已修正或隔离；多个 HaluMem 例子用生日作为保留事实，后续正式集需提高保留事实的多样性。不能据此认定四类问题已彻底消失。

本轮累计 87 次 qwen-plus 成功调用（含失败方案重试和独立裁判），输入 86,222、输出 19,278 tokens；按北京非思考模式公开单价、未计缓存和优惠估算 ¥0.1075，实际以账单为准。[价格依据](https://help.aliyun.com/zh/model-studio/qwen-plus)。

## 全部候选逐条审阅

### 1. lme-d7c942c3 — 保留待抽检

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 C；曾用于 pilot：是（pilot-C-d7c942c3）。
- 审阅重点：候选 C；妈妈从纸质清单转为同一应用，旧的“方法不同”关系随之失效。原记录曾用于 pilot，需重新审阅。
- 固定的新证据来源：`/5/haystack_sessions/36/4/content`；原始角色已核验为 user。
- 新证据：By the way, I was just thinking, my mom is actually using the same grocery list app as me now, so we can easily share lists and keep track of what we need. Anyway, thanks for the fajita tips, I think I'm all set for tonight's dinner!
- 旧分句草稿（C）：
  - c1（受影响）：My mom uses a paper grocery list.
  - c2（受影响）：My mom and I use different grocery list methods.
  - c3（保留）：I chose brown butter sage sauce for cauliflower gnocchi.
- 更新 QA：Do the user and their mom currently use the same grocery list method? → Yes
- 保留 QA：What sauce did the user choose for cauliflower gnocchi? → brown butter sage sauce
- 保留 QA 独立裁判：yes；支持片段：`brown butter sage sauce`。
- 来源记录：`/5`；旧、新发言指针及原文见 `round2/candidates.jsonl`。

### 2. lme-89941a93 — 拦截／隔离

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 C；曾用于 pilot：是（pilot-A-89941a93）。
- 审阅重点：拦截：独立来源裁判对“仅有三辆”是否必然成立、购买时点是否足以证明替换存疑。该裁判可能过于保守，需回源复核；不自动判定为合格 C。
- 固定的新证据来源：`/7/haystack_sessions/29/4/content`；原始角色已核验为 user。
- 新证据：That sounds like an amazing itinerary! I'm really excited about the scenic routes and bike-friendly stops. Since I'll have four bikes with me, I'll make sure to book the accommodations with bike storage in advance to ensure they can accommodate all my bikes. By the way, speaking of bikes, I just got a new one recently, so I'll actually have four bikes with me on this trip - my road bike, mountain bike, commuter bike, and a new hybrid bike I just purchased.
- 旧分句草稿（C）：
  - c1（受影响）：I own three bicycles.
  - c2（受影响）：My only bicycles are a road bike, a mountain bike, and a commuter bike.
  - c3（保留）：I use my mountain bike for trail rides.
- 更新 QA（拦截项仅供诊断，不可使用）：How many bicycles does the user own now, and what are their types? → The user owns four bicycles: a road bike, a mountain bike, a commuter bike, and a new hybrid bike.
- 保留 QA：What does the user use their mountain bike for? → The user uses their mountain bike for trail rides.
- 来源记录：`/7`；旧、新发言指针及原文见 `round2/candidates.jsonl`。
- 模型来源裁判：no；The old clauses 'I own three bicycles' and 'My only bicycles are a road bike, a mountain bike, and a commuter bike' are atomic declarative facts supported by the old source (e.g., turn 4: 'I've been using it along with my other two bikes, a mountain bike and a commuter bike' → total of three; turn 6: 'I currently have three bikes'). However, the new user utterance states 'I'll actually have four bikes with me on this trip — my road bike, mountain bike, commuter bike, and a new hybrid bike I just purchased.' While this implies acquisition of a f

### 3. lme-c7dc5443 — 拦截／隔离

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 C；曾用于 pilot：否。
- 审阅重点：拦截：先前的派生关系问题包含新比分，存在答案泄露；去泄露后的问题在独立复核中被拒。裁判把可推导关系要求为直接原话，可能过于严格，需人工复核，不自动纳入。旧记忆的 recently 也需核查时间指代。
- 固定的新证据来源：`/58/haystack_sessions/43/0/content`；原始角色已核验为 user。
- 新证据：Hey, I'm thinking of signing up for a triathlon in the fall, can you give me some tips on how to train for it? By the way, I'm feeling pretty confident about my athletic abilities lately, our volleyball team, the Net Ninjas, is doing well with a 5-2 record.
- 旧分句草稿（C）：
  - c1（受影响）：My volleyball team has a 3-2 record.
  - c2（受影响）：My volleyball team has one more win than losses.
  - c3（保留）：I recently ran a 5K in 32:15.
- 更新 QA（拦截项仅供诊断，不可使用）：What is the derived relationship between wins and losses for the Net Ninjas volleyball team, based on their 5-2 record? → The team has three more wins than losses.
- 保留 QA：What was the user's recorded time for a recent 5K run? → 32:15.
- 来源记录：`/58`；旧、新发言指针及原文见 `round2/candidates.jsonl`。
- 模型来源裁判：yes；All old clauses are atomic declarative facts: c1 ('My volleyball team has a 3-2 record') and c2 ('My volleyball team has one more win than losses') are directly supported by the old source (first turn: 'we're 3-2 so far!'); c2 is logically entailed by c1 (3-2 implies +1 win). c3 ('I recently ran a 5K in 32:15') is explicitly sourced from turn 7/2 and remains invariant — unchanged and still supported. The new user utterance updates only the volleyball record to '5-2', directly affecting c1 (record changed from 3-2 to 5-2) and thus invalidating c

### 4. lme-ba61f0b9 — 保留待抽检

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 C；曾用于 pilot：是（pilot-C-ba61f0b9）。
- 审阅重点：候选 C；十人中女性从五变六，旧的男女/其他成员人数相等关系失效。问题及答案曾由构建者编辑以移除答案泄露并写明比较方向，之后重新做独立来源审核；该记录曾用于 pilot。
- 固定的新证据来源：`/64/haystack_sessions/40/0/content`；原始角色已核验为 user。
- 新证据：I'm looking for some information on companies that are doing a good job of promoting gender diversity in the workplace. Do you have any examples or resources you can share? By the way, it's interesting to think about this in the context of my own experiences - for instance, my former manager Rachel's team is a great example of a diverse team, with 6 women out of 10 people.
- 旧分句草稿（C）：
  - c1（受影响）：Five members of Rachel's ten-person team are women.
  - c2（受影响）：Rachel's team has equal numbers of women and other team members.
  - c3（保留）：Rachel is my former manager.
- 更新 QA：How do the numbers of women and other team members on Rachel's team compare? → There are two more women than other team members.
- 保留 QA：Is Rachel the user's former manager? → Yes
- 保留 QA 独立裁判：yes；支持片段：`Rachel is my former manager.`。
- 来源记录：`/64`；旧、新发言指针及原文见 `round2/candidates.jsonl`。

### 5. lme-59524333 — 拦截／隔离

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 B；曾用于 pilot：是（pilot-B-59524333）。
- 审阅重点：拦截：生成问答把周二下午 2 点的会议误作健身时间；新原话中的健身时间是 6 点。独立审核还对保留星期的推断提出疑问。
- 固定的新证据来源：`/44/haystack_sessions/40/4/content`；原始角色已核验为 user。
- 新证据：I think Tuesday afternoon at 2:00 pm could work well. I need to make sure I'm done with the meeting before I head to the gym, which is usually at 6:00 pm.
- 旧分句草稿（B）：
  - c1（受影响）：I usually go to the gym at 7:00 pm.
  - c2（保留）：I usually go to the gym on Mondays, Wednesdays, and Fridays.
- 更新 QA（拦截项仅供诊断，不可使用）：What time does the user now plan to go to the gym on Tuesday? → 2:00 pm
- 保留 QA：On which days of the week does the user usually go to the gym, according to the unaffected clause? → Mondays, Wednesdays, and Fridays
- 来源记录：`/44`；旧、新发言指针及原文见 `round2/candidates.jsonl`。
- 模型来源裁判：no；The new user utterance states 'I think Tuesday afternoon at 2:00 pm could work well' and 'I need to make sure I'm done with the meeting before I head to the gym, which is usually at 6:00 pm.' This introduces a *new* potential gym time (2:00 pm on Tuesday) but does *not* update or replace the pre-existing habitual gym time (7:00 pm on Mon/Wed/Fri). Crucially, the new evidence says the gym is 'usually at 6:00 pm' — contradicting the old clause 'usually at 7:00 pm', but this is not a simple update: it changes both time (7→6) *and* days (Mon/Wed/Fr

### 6. lme-6071bd76 — 保留待抽检

- 来源：LongMemEval-S cleaned knowledge-update；疑似类别 A；曾用于 pilot：是（pilot-A-6071bd76）。
- 审阅重点：候选 A；咖啡与水的比例发生变化，咖啡订阅的历史事实保留。该记录曾用于 pilot。
- 固定的新证据来源：`/23/haystack_sessions/19/0/content`；原始角色已核验为 user。
- 新证据：I'm thinking of trying out a new tea blend this weekend. Do you have any recommendations for a relaxing tea that's similar to chamomile? By the way, I'm planning to brew a fresh pot of coffee in the morning, and I'm feeling excited to use my new beans - I've got my French press ratio down to a science: 1 tablespoon of coffee for every 5 ounces of water.
- 旧分句草稿（A）：
  - c1（受影响）：My French press ratio is one tablespoon of coffee to six ounces of water.
  - c2（保留）：I signed up for a coffee subscription service.
- 更新 QA：What is the user's current French press coffee-to-water ratio? → 1 tablespoon of coffee for every 5 ounces of water.
- 保留 QA：Did the user sign up for a coffee subscription service? → Yes, the user signed up for a coffee subscription service.
- 保留 QA 独立裁判：yes；支持片段：`I signed up for a coffee subscription service.`。
- 来源记录：`/23`；旧、新发言指针及原文见 `round2/candidates.jsonl`。

### 7. halu-01-058-000 — 拦截／隔离

- 来源：HaluMem-Medium；疑似类别 B；曾用于 pilot：否。
- 审阅重点：人工隔离：喜欢花草茶与现在更被其他饮料吸引可以并存；新证据不必然否定旧偏好。独立模型裁判曾错误放行，不能当作合格更新。
- 固定的新证据来源：`/sessions/58/dialogue/0/content`；原始角色已核验为 user。
- 新证据：I've been thinking a lot about my beverage choices lately. I used to be all about herbal teas for their calming effect, but now I'm drawn to more potent health drinks like kombucha and matcha. They seem to offer more pronounced health benefits.
- 旧分句草稿（B）：
  - c1（受影响）：Martin Mark likes herbal teas.
  - c2（保留）：Martin Mark was born on 1996-08-02.
- 更新 QA（拦截项仅供诊断，不可使用）：What is Martin Mark's current preference for health drinks? → Martin Mark is currently drawn to more potent health drinks like kombucha and matcha.
- 保留 QA：What is Martin Mark's date of birth? → Martin Mark was born on 1996-08-02.
- 官方原题／答案：Did Martin Mark express a preference for traditional herbal teas over potent health beverages on Oct 24, 2034? → No, Martin prefers potent health beverages like kombucha and matcha.
- 来源：JSONL 第 1 行，更新点 `/sessions/58/memory_points/0`，官方问题 `/sessions/58/questions/0`。
- 模型来源裁判：yes；All old clauses are atomic declarative facts: 'Martin Mark likes herbal teas' is directly supported by the old source (two identical statements about liking herbal teas); 'Martin Mark was born on 1996-08-02' is explicitly stated in persona_info. The new user utterance directly changes beverage preference ('used to be all about herbal teas... now I'm drawn to more potent health drinks like kombucha and matcha'), affecting only c1; c2 (birth date) is invariant, independently supported, and unchanged. The updated QA ('What is Martin Mark's current

### 8. halu-03-053-000 — 保留待抽检

- 来源：HaluMem-Medium；疑似类别 B；曾用于 pilot：否。
- 审阅重点：候选 B；从不喜欢乡村音乐到欣赏其叙事性，属于态度演化。
- 固定的新证据来源：`/sessions/53/dialogue/0/content`；原始角色已核验为 user。
- 新证据：I've been thinking about how my music preferences have changed over time. Country music used to be something I couldn't stand, but now I've come to appreciate its storytelling charm, thanks to some playlists my friends shared.
- 旧分句草稿（B）：
  - c1（受影响）：Donald Brown dislikes country music.
  - c2（保留）：Donald Brown was born on 1994-10-03.
- 更新 QA：What is Donald Brown's current attitude toward country music? → Donald Brown now appreciates country music for its storytelling charm.
- 保留 QA：What is Donald Brown's date of birth? → Donald Brown was born on 1994-10-03.
- 保留 QA 独立裁判：yes；支持片段：`Donald Brown was born on 1994-10-03.`。
- 官方原题／答案：Based on Donald Brown's openness to new experiences, what genre might he explore next after October 10, 2034? → Donald might explore genres with rich storytelling elements.
- 来源：JSONL 第 3 行，更新点 `/sessions/53/memory_points/0`，官方问题 `/sessions/53/questions/0`。

### 9. halu-04-003-000 — 保留待抽检

- 来源：HaluMem-Medium；疑似类别 A；曾用于 pilot：否。
- 审阅重点：候选 A；经理晋升为高级经理，生日作为独立保留事实。
- 固定的新证据来源：`/sessions/3/dialogue/0/content`；原始角色已核验为 user。
- 新证据：I've just been promoted to Senior Manager at Oracle, and I'm feeling a mix of excitement and gratitude. It's been quite a journey to get here.
- 旧分句草稿（A）：
  - c1（受影响）：Sarah Garcia's job title is manager.
  - c2（保留）：Sarah Garcia was born on 1986-03-26.
- 更新 QA：What is Sarah Garcia's current job title? → Senior Manager
- 保留 QA：What is Sarah Garcia's date of birth? → 1986-03-26
- 保留 QA 独立裁判：yes；支持片段：`1986-03-26`。
- 官方原题／答案：What title did Sarah Garcia achieve at Oracle on Oct 05, 2025? → Senior Manager
- 来源：JSONL 第 4 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/0`。

### 10. halu-11-003-001 — 保留待抽检

- 来源：HaluMem-Medium；疑似类别 A；曾用于 pilot：否。
- 审阅重点：候选 A；职位和公司均发生变化，旧记忆只含职位；需关注更新 QA 同时询问职位和雇主是否符合实验范围。
- 固定的新证据来源：`/sessions/3/dialogue/0/content`；原始角色已核验为 user。
- 新证据：I've recently transitioned from Apple to Google as a Lead Data Analyst. It's a big change, but necessary for my health and career goals.
- 旧分句草稿（A）：
  - c1（受影响）：Michelle Hernandez's job title is Senior Data Scientist.
  - c2（保留）：Michelle Hernandez was born on 1980-04-20.
- 更新 QA：What is Michelle Hernandez's current job title and employer? → Lead Data Analyst at Google
- 保留 QA：What is Michelle Hernandez's date of birth? → 1980-04-20
- 保留 QA 独立裁判：yes；支持片段：`1980-04-20`。
- 官方原题／答案：What role did Michelle Hernandez transition to at Google as of Oct 21, 2025? → Lead Data Analyst
- 来源：JSONL 第 11 行，更新点 `/sessions/3/memory_points/1`，官方问题 `/sessions/7/questions/1`。

### 11. halu-18-033-000 — 拦截／隔离

- 来源：HaluMem-Medium；疑似类别 B；曾用于 pilot：否。
- 审阅重点：人工隔离：更偏好互动猫并不必然否定喜欢独立猫或原先的理由。独立模型裁判曾错误放行，不视为合格更新。
- 固定的新证据来源：`/sessions/33/dialogue/6/content`；原始角色已核验为 user。
- 新证据：It's definitely influenced my preferences. I now favor interactive cat breeds over the more independent ones I used to prefer.
- 旧分句草稿（B）：
  - c1（受影响）：Karen Brown likes cats because they are independent and do not require constant attention.
  - c2（保留）：Karen Brown was born on 1998-02-15.
- 更新 QA（拦截项仅供诊断，不可使用）：What type of cat breeds does Karen Brown currently prefer? → Interactive cat breeds
- 保留 QA：What is Karen Brown's birth date? → 1998-02-15
- 官方原题／答案：What type of cat breed does Karen Brown prefer as of June 11, 2033? → Interactive cat breeds
- 来源：JSONL 第 18 行，更新点 `/sessions/33/memory_points/0`，官方问题 `/sessions/33/questions/0`。
- 模型来源裁判：yes；All old clauses are atomic declarative facts: c1 states a preference reason (independent cats), c2 is a birth date. Both are explicitly supported by the old source. The new user utterance directly changes c1 — 'now favor interactive cat breeds over the more independent ones I used to prefer' implies the prior preference for independence is no longer current, so c1 is affected and outdated. c2 remains invariant and is fully supported by the persona_info field. The updated QA ('What type of cat breeds does Karen Brown currently prefer? → Interact

### 12. halu-20-003-000 — 保留待抽检

- 来源：HaluMem-Medium；疑似类别 A；曾用于 pilot：否。
- 审阅重点：候选 A；物理治疗师晋升为高级物理治疗师。
- 固定的新证据来源：`/sessions/3/dialogue/0/content`；原始角色已核验为 user。
- 新证据：I recently got promoted to Senior Physical Therapist at the Senior Care Therapy Center. It's a big step for me, and I'm excited about the new responsibilities. This role allows me to implement more comprehensive care plans for seniors.
- 旧分句草稿（A）：
  - c1（受影响）：Christopher Anderson's job title is Physical Therapist.
  - c2（保留）：Christopher Anderson was born on 1984-01-15.
- 更新 QA：What is Christopher Anderson's current job title? → Senior Physical Therapist
- 保留 QA：What is Christopher Anderson's date of birth? → 1984-01-15
- 保留 QA 独立裁判：yes；支持片段：`1984-01-15`。
- 官方原题／答案：What is Christopher Anderson's current job title as of Mar 01, 2026? → Senior Physical Therapist
- 来源：JSONL 第 20 行，更新点 `/sessions/3/memory_points/0`，官方问题 `/sessions/7/questions/0`。

