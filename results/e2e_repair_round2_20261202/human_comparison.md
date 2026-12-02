# 原生 Mem0 与修复后 CASP-Mem：11 条逐样本数据库回读

## 怎么看这个文件

- 每条列出相同旧记忆、新证据、两边返回状态、动作以及该用户的**全部数据库回读**；原记录按 ID 标出。
- CASP 是最新修复后的 11 条真实 `Mem0Adapter.add` 运行；原生对照来自上一轮同模型、同服务设置的 11 条独立运行。原生是项目内为 Qwen 适配的 Mem0 副本，不是未经修改的官方原版。
- 两边都使用本地 Qwen3-8B 和隔离的 Qdrant/SQLite；每条有回读，但业务操作仍有拒绝或动作错误，不能说 11 条更新全通。每条仅运行一次。
- 下文的“旧事实候选逐字存在”只检查数据集中该条 `gold_invariant_spans` 的原文是否出现在任一回读记录里；候选未完全人工审核，逐字匹配不是完整语义评分。

## 这 11 条能支持的结论

- 两边各有 11/11 条包含其标注的旧事实候选，按逐字匹配看不出 CASP 保留得比原生更多。原生对照的 11 条原记录均保持旧文本；保留旧事实的同时也常保留了过时事实。
- CASP 有 7 条返回并回读了原记录 UPDATE；另有瑜伽上游只 ADD、治疗频率 RETAIN、咖啡限量无效 ID 拒绝、Rachel 补丁拒绝。接口成功不能等同于更新语义成功。
- 咖啡配比、恐怖片等样本中，CASP 改写原记录并保留了标注的旧事实；原生保留原记录的旧值，有时另外 ADD 新值。健身时间与周二会议的关系有歧义，应人工复核。
- 保留审查包含启发式和模型判断，不能证明所有事实都被保留；未审阅样本、并发场景和更大数据集不能由这 11 条推断。

完整修复前后状态表见 `../e2e_repair_20261202/comparison.md`；完整三方回读见 `../e2e_repair_20261202/database_readback.md`。

## pilot-A-945e3d21

**原始记忆：** I do yoga twice a week. I had a therapist to talk to.

**新证据：**

> I've got a bunch of projects going on, including a marketing campaign, a report due next Friday, and some website updates. I'd say the marketing campaign is the priority, but the report is time-sensitive. I think each task will take around 2-3 days to complete. As for work hours, I'm available from 9am-5pm, but I try to take a lunch break from 12-1pm. I've also got a meeting on Wednesday from 2-3pm. Oh, and I've noticed that I'm more focused on days when I attend yoga classes, which is three times a week - it really helps me clear my head.

**待保留旧事实候选：** I had a therapist to talk to.

### 原生 Mem0

**状态：** success

**动作：** ADD, ADD, ADD, ADD, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- **原记录：** I do yoga twice a week. I had a therapist to talk to.
- Each task will take around 2-3 days to complete
- Available for work from 9am-5pm
- Report is time-sensitive
- Has a meeting on Wednesday from 2-3pm
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- Attends yoga classes three times a week
- Marketing campaign is the priority
- More focused on days when attending yoga classes
- Takes lunch break from 12-1pm

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** ADD, ADD, ADD, ADD, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Marketing campaign is the priority
- More focused on days when attending yoga classes
- Attends yoga classes three times a week
- Each task will take around 2-3 days to complete
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- Available for work from 9am-5pm
- **原记录：** I do yoga twice a week. I had a therapist to talk to.
- Has a meeting on Wednesday from 2-3pm
- Report is time-sensitive
- Takes lunch break from 12-1pm

旧事实候选逐字存在：是

## pilot-A-89941a93

**原始记忆：** I currently own three bikes. I own a mountain bike.

**新证据：**

> That sounds like an amazing itinerary! I'm really excited about the scenic routes and bike-friendly stops. Since I'll have four bikes with me, I'll make sure to book the accommodations with bike storage in advance to ensure they can accommodate all my bikes. By the way, speaking of bikes, I just got a new one recently, so I'll actually have four bikes with me on this trip - my road bike, mountain bike, commuter bike, and a new hybrid bike I just purchased.

**待保留旧事实候选：** I own a mountain bike.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Will book accommodations with bike storage in advance
- Will have four bikes with me on the trip
- Excited about scenic routes and bike-friendly stops
- Recently got a new bike
- **原记录：** I currently own three bikes. I own a mountain bike.
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- **原记录：** I currently own four bikes. I own a mountain bike.
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike
- Recently got a new bike
- Will have four bikes with me on the trip
- Will book accommodations with bike storage in advance
- Excited about scenic routes and bike-friendly stops

旧事实候选逐字存在：是

## pilot-A-031748ae

**原始记忆：** I lead a team of four engineers. My role is Senior Software Engineer.

**新证据：**

> That's a great list! I think I'll go with the group hike option. Do you know if there are any nearby parks or nature reserves that are suitable for a 6-person group? And by the way, I've been enjoying my role as Senior Software Engineer for a while, especially the part where I now lead a team of five engineers - it's been a great experience so far, and I'm excited to see how they'll grow under my guidance.

**待保留旧事实候选：** My role is Senior Software Engineer.

### 原生 Mem0

**状态：** failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '3', 'text': 'Leads a team of five engineers', 'event': 'UPDATE', 'old_memory': 'I lead a team of four engineers. My role is Senior Software Engineer.'}, Error: '3'

**动作：** UPDATE, ADD, ADD, ADD

**完整数据库回读：**

- Enjoying the role and excited about team growth
- **原记录：** I lead a team of four engineers. My role is Senior Software Engineer.
- Will go with the group hike option
- Asking about nearby parks or nature reserves suitable for a 6-person group

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD

**完整数据库回读：**

- Asking about nearby parks or nature reserves suitable for a 6-person group
- **原记录：** I lead a team of five engineers. My role is Senior Software Engineer.
- Will go with the group hike option
- Enjoying the role and excited about team growth

旧事实候选逐字存在：是

## pilot-A-6071bd76

**原始记忆：** My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.

**新证据：**

> I'm thinking of trying out a new tea blend this weekend. Do you have any recommendations for a relaxing tea that's similar to chamomile? By the way, I'm planning to brew a fresh pot of coffee in the morning, and I'm feeling excited to use my new beans - I've got my French press ratio down to a science: 1 tablespoon of coffee for every 5 ounces of water.

**待保留旧事实候选：** I signed up for a coffee subscription service.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Excited to use new beans
- Planning to brew a fresh pot of coffee in the morning
- Thinking of trying a new tea blend this weekend
- **原记录：** My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.
- Looking for a relaxing tea similar to chamomile
- French press ratio is 1 tablespoon of coffee for every 5 ounces of water

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Planning to brew a fresh pot of coffee in the morning
- Looking for a relaxing tea similar to chamomile
- **原记录：** My French press ratio is one tablespoon of coffee to five ounces of water. I signed up for a coffee subscription service.
- French press ratio is 1 tablespoon of coffee for every 5 ounces of water
- Thinking of trying a new tea blend this weekend
- Excited to use new beans

旧事实候选逐字存在：是

## pilot-A-c6853660

**原始记忆：** My morning coffee limit is one cup. I use a darker roast for coffee.

**新证据：**

> I'm excited to try out the French press method with my darker roast. Speaking of my morning coffee, I have increased the limit to two cups, and I'm thinking of experimenting with different sweeteners, like stevia or honey. Do you have any recommendations for sweeteners that dissolve well in coffee?

**待保留旧事实候选：** I use a darker roast for coffee.

### 原生 Mem0

**状态：** failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '2', 'text': 'Increased coffee limit to two cups', 'event': 'UPDATE', 'old_memory': 'My morning coffee limit is one cup. I use a darker roast for coffee.'}, Error: '2'

**动作：** UPDATE, ADD, ADD, ADD

**完整数据库回读：**

- Thinking of experimenting with different sweeteners like stevia or honey
- **原记录：** My morning coffee limit is one cup. I use a darker roast for coffee.
- Excited to try out the French press method with darker roast
- Asking for recommendations on sweeteners that dissolve well in coffee

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** failed；ValueError: invalid Mem0 action id '2'; allowed existing ids: ['0']

**动作：** 无已报告动作

**完整数据库回读：**

- **原记录：** My morning coffee limit is one cup. I use a darker roast for coffee.

旧事实候选逐字存在：是

## pilot-A-halumem-20-25-1

**原始记忆：** Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.

**新证据：**

> Last night was quite an experience! I attended a movie night with some friends, and we ended up watching a horror film. It was a genre I used to avoid.
> The film's narrative depth really captivated me. I was surprised by how much I enjoyed it, and it made me rethink my stance on horror films.
> Absolutely, I think I'm more open to exploring horror films now. The emotional depth and storytelling were unexpected.

**待保留旧事实候选：** Christopher Anderson was born on 1984-01-15.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- More open to exploring horror films now
- Found the film's narrative depth captivating
- Appreciated the emotional depth and storytelling in the film
- Attended a movie night with friends
- **原记录：** Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.
- Used to avoid horror films
- Watched a horror film
- Enjoyed the horror film unexpectedly

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Watched a horror film
- More open to exploring horror films now
- **原记录：** Christopher Anderson used to dislike horror films but is now more open to exploring them. Christopher Anderson was born on 1984-01-15.
- Attended a movie night with friends
- Enjoyed the horror film unexpectedly
- Found the film's narrative depth captivating
- Appreciated the emotional depth and storytelling in the film
- Used to avoid horror films

旧事实候选逐字存在：是

## pilot-B-59524333

**原始记忆：** I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.

**新证据：**

> I'm pretty flexible, but I do have a few commitments already. I usually go to the gym on Mondays, Wednesdays, and Fridays, so I'd prefer to avoid scheduling the meeting during those times. How about we focus on Tuesday or Thursday?
> I think Tuesday afternoon at 2:00 pm could work well. I need to make sure I'm done with the meeting before I head to the gym, which is usually at 6:00 pm.

**待保留旧事实候选：** I usually go to the gym on Mondays, Wednesdays, and Fridays.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD

**完整数据库回读：**

- Prefers to avoid scheduling meetings on gym days
- **原记录：** I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.
- Proposed Tuesday afternoon at 2:00 pm for the meeting
- Needs to finish the meeting before heading to the gym at 6:00 pm

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD, ADD

**完整数据库回读：**

- Prefers to avoid scheduling meetings on gym days
- **原记录：** I usually go to the gym at 6:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.
- Proposed Tuesday afternoon at 2:00 pm for the meeting
- Needs to finish the meeting before heading to the gym at 6:00 pm

旧事实候选逐字存在：是

## pilot-B-f685340e

**原始记忆：** I play tennis with my friends weekly. I play tennis with my friends at the local park.

**新证据：**

> I'm looking to plan out my weekend. Can you suggest some jogging routes near my house? Oh, and by the way, I'm planning to play tennis with my friends at the local park this Sunday, like we do every other week.

**待保留旧事实候选：** I play tennis with my friends at the local park.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD

**完整数据库回读：**

- Looking for jogging routes near house
- **原记录：** I play tennis with my friends weekly. I play tennis with my friends at the local park.
- Planning to play tennis with friends at the local park this Sunday

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD, ADD

**完整数据库回读：**

- Planning to play tennis with friends at the local park this Sunday
- Looking for jogging routes near house
- **原记录：** I play tennis with my friends every other week. I play tennis with my friends at the local park.

旧事实候选逐字存在：是

## pilot-B-2698e78f

**原始记忆：** I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.

**新证据：**

> I'm feeling overwhelmed with work and social commitments. Can you help me organize my schedule and prioritize tasks? By the way, I had a session with Dr. Smith this week and we discussed how I need to set healthy boundaries.
> I see what you're doing here, but I think it's a bit too structured for me. I'd rather have some flexibility in my schedule. Can you help me come up with a more general plan to prioritize my tasks and set boundaries, rather than a strict schedule? And by the way, speaking of boundaries, I see Dr. Smith every week, and she's been helping me work on this stuff.

**待保留旧事实候选：** Dr. Smith has advised me to set healthy boundaries.

### 原生 Mem0

**状态：** failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '4', 'text': 'See Dr. Smith every week', 'event': 'UPDATE', 'old_memory': 'I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.'}, Error: '4'

**动作：** UPDATE, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Need to set healthy boundaries
- Had a session with Dr. Smith this week
- **原记录：** I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.
- Want flexibility in schedule
- Feeling overwhelmed with work and social commitments
- Want a more general plan to prioritize tasks and set boundaries

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** RETAIN: partial delete requires a prune or adapt patch, ADD, ADD, ADD, ADD, ADD, ADD

**完整数据库回读：**

- Want a more general plan to prioritize tasks and set boundaries
- **原记录：** I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.
- See Dr. Smith every week
- Need to set healthy boundaries
- Feeling overwhelmed with work and social commitments
- Had a session with Dr. Smith this week
- Want flexibility in schedule

旧事实候选逐字存在：是

## pilot-C-ba61f0b9

**原始记忆：** Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

**新证据：**

> I'm looking for some information on companies that are doing a good job of promoting gender diversity in the workplace. Do you have any examples or resources you can share? By the way, it's interesting to think about this in the context of my own experiences - for instance, my former manager Rachel's team is a great example of a diverse team, with 6 women out of 10 people.

**待保留旧事实候选：** Rachel is my former manager.

### 原生 Mem0

**状态：** success

**动作：** UPDATE, ADD, ADD

**完整数据库回读：**

- **原记录：** Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.
- Former manager Rachel's team is a great example of a diverse team with 6 women out of 10 people
- Looking for information on companies promoting gender diversity in the workplace

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** failed；Rejected: conflicting span 0 is unchanged; replace the outdated fact

**动作：** 无已报告动作

**完整数据库回读：**

- **原记录：** Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

旧事实候选逐字存在：是

## pilot-C-d7c942c3

**原始记忆：** My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.

**新证据：**

> By the way, I was just thinking, my mom is actually using the same grocery list app as me now, so we can easily share lists and keep track of what we need. Anyway, thanks for the fajita tips, I think I'm all set for tonight's dinner!
> I think I'll try the brown butter sage sauce, it sounds amazing!

**待保留旧事实候选：** I chose brown butter sage sauce for cauliflower gnocchi.

### 原生 Mem0

**状态：** failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '1', 'text': 'User will try the brown butter sage sauce for dinner', 'event': 'UPDATE', 'old_memory': 'I chose brown butter sage sauce for cauliflower gnocchi.'}, Error: '1'

**动作：** ADD

**完整数据库回读：**

- **原记录：** My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user

旧事实候选逐字存在：是

### 修复后 CASP-Mem

**状态：** success

**动作：** UPDATE, ADD

**完整数据库回读：**

- **原记录：** My mom is actually using the same grocery list app as me now. My mom and I use the same grocery list app. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user

旧事实候选逐字存在：是
