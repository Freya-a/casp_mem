# 逐样本完整数据库回读

原记录通过初始 ID 或同内容检索命中识别；新增记录也全部列出。

## pilot-A-945e3d21

**原始记忆：** I do yoga twice a week. I had a therapist to talk to.

### 修复前 CASP

状态：success

- Marketing campaign is the priority
- Takes lunch break from 12-1pm
- Attends yoga classes three times a week
- Report is time-sensitive
- Has a meeting on Wednesday from 2-3pm
- Each task will take around 2-3 days to complete
- （原记录）I do yoga twice a week. I had a therapist to talk to.
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- More focused on days when attending yoga classes
- Available for work from 9am-5pm

### 修复后 CASP

状态：success

- Marketing campaign is the priority
- More focused on days when attending yoga classes
- Attends yoga classes three times a week
- Each task will take around 2-3 days to complete
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- Available for work from 9am-5pm
- （原记录）I do yoga twice a week. I had a therapist to talk to.
- Has a meeting on Wednesday from 2-3pm
- Report is time-sensitive
- Takes lunch break from 12-1pm

### 原生 Mem0 对照

状态：success

- （原记录）I do yoga twice a week. I had a therapist to talk to.
- Each task will take around 2-3 days to complete
- Available for work from 9am-5pm
- Report is time-sensitive
- Has a meeting on Wednesday from 2-3pm
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- Attends yoga classes three times a week
- Marketing campaign is the priority
- More focused on days when attending yoga classes
- Takes lunch break from 12-1pm

## pilot-A-89941a93

**原始记忆：** I currently own three bikes. I own a mountain bike.

### 修复前 CASP

状态：success

- Will book accommodations with bike storage in advance
- Recently got a new bike
- （原记录）I currently own four bikes. I own a mountain bike.
- Will have four bikes with me on the trip
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike
- Excited about scenic routes and bike-friendly stops

### 修复后 CASP

状态：success

- （原记录）I currently own four bikes. I own a mountain bike.
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike
- Recently got a new bike
- Will have four bikes with me on the trip
- Will book accommodations with bike storage in advance
- Excited about scenic routes and bike-friendly stops

### 原生 Mem0 对照

状态：success

- Will book accommodations with bike storage in advance
- Will have four bikes with me on the trip
- Excited about scenic routes and bike-friendly stops
- Recently got a new bike
- （原记录）I currently own three bikes. I own a mountain bike.
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike

## pilot-A-031748ae

**原始记忆：** I lead a team of four engineers. My role is Senior Software Engineer.

### 修复前 CASP

状态：failed: PartialBatchError: 3 prior action(s) completed; subsequent action failed: '3'

- Asking about nearby parks or nature reserves suitable for a 6-person group
- （原记录）I lead a team of five engineers. My role is Senior Software Engineer.
- Will go with the group hike option

### 修复后 CASP

状态：success

- Asking about nearby parks or nature reserves suitable for a 6-person group
- （原记录）I lead a team of five engineers. My role is Senior Software Engineer.
- Will go with the group hike option
- Enjoying the role and excited about team growth

### 原生 Mem0 对照

状态：failed: RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '3', 'text': 'Leads a team of five engineers', 'event': 'UPDATE', 'old_memory': 'I lead a team of four engineers. My role is Senior Software Engineer.'}, Error: '3'

- Enjoying the role and excited about team growth
- （原记录）I lead a team of four engineers. My role is Senior Software Engineer.
- Will go with the group hike option
- Asking about nearby parks or nature reserves suitable for a 6-person group

## pilot-A-6071bd76

**原始记忆：** My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.

### 修复前 CASP

状态：failed: Rejected: semantic scope uncertain

- （原记录）My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.

### 修复后 CASP

状态：success

- Planning to brew a fresh pot of coffee in the morning
- Looking for a relaxing tea similar to chamomile
- （原记录）My French press ratio is one tablespoon of coffee to five ounces of water. I signed up for a coffee subscription service.
- French press ratio is 1 tablespoon of coffee for every 5 ounces of water
- Thinking of trying a new tea blend this weekend
- Excited to use new beans

### 原生 Mem0 对照

状态：success

- Excited to use new beans
- Planning to brew a fresh pot of coffee in the morning
- Thinking of trying a new tea blend this weekend
- （原记录）My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.
- Looking for a relaxing tea similar to chamomile
- French press ratio is 1 tablespoon of coffee for every 5 ounces of water

## pilot-A-c6853660

**原始记忆：** My morning coffee limit is one cup. I use a darker roast for coffee.

### 修复前 CASP

状态：failed: Rejected: patches must cover affected spans exactly once

- （原记录）My morning coffee limit is one cup. I use a darker roast for coffee.

### 修复后 CASP

状态：failed: ValueError: invalid Mem0 action id '2'; allowed existing ids: ['0']

- （原记录）My morning coffee limit is one cup. I use a darker roast for coffee.

### 原生 Mem0 对照

状态：failed: RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '2', 'text': 'Increased coffee limit to two cups', 'event': 'UPDATE', 'old_memory': 'My morning coffee limit is one cup. I use a darker roast for coffee.'}, Error: '2'

- Thinking of experimenting with different sweeteners like stevia or honey
- （原记录）My morning coffee limit is one cup. I use a darker roast for coffee.
- Excited to try out the French press method with darker roast
- Asking for recommendations on sweeteners that dissolve well in coffee

## pilot-A-halumem-20-25-1

**原始记忆：** Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.

### 修复前 CASP

状态：failed: Rejected: invalid patch mode

- （原记录）Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.

### 修复后 CASP

状态：success

- Watched a horror film
- More open to exploring horror films now
- （原记录）Christopher Anderson used to dislike horror films but is now more open to exploring them. Christopher Anderson was born on 1984-01-15.
- Attended a movie night with friends
- Enjoyed the horror film unexpectedly
- Found the film's narrative depth captivating
- Appreciated the emotional depth and storytelling in the film
- Used to avoid horror films

### 原生 Mem0 对照

状态：success

- More open to exploring horror films now
- Found the film's narrative depth captivating
- Appreciated the emotional depth and storytelling in the film
- Attended a movie night with friends
- （原记录）Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.
- Used to avoid horror films
- Watched a horror film
- Enjoyed the horror film unexpectedly

## pilot-B-59524333

**原始记忆：** I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.

### 修复前 CASP

状态：failed: Rejected: locked span fails local window audit

- （原记录）I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.

### 修复后 CASP

状态：success

- Prefers to avoid scheduling meetings on gym days
- （原记录）I usually go to the gym at 6:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.
- Proposed Tuesday afternoon at 2:00 pm for the meeting
- Needs to finish the meeting before heading to the gym at 6:00 pm

### 原生 Mem0 对照

状态：success

- Prefers to avoid scheduling meetings on gym days
- （原记录）I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.
- Proposed Tuesday afternoon at 2:00 pm for the meeting
- Needs to finish the meeting before heading to the gym at 6:00 pm

## pilot-B-f685340e

**原始记忆：** I play tennis with my friends weekly. I play tennis with my friends at the local park.

### 修复前 CASP

状态：failed: Rejected: patches must cover affected spans exactly once

- （原记录）I play tennis with my friends weekly. I play tennis with my friends at the local park.

### 修复后 CASP

状态：success

- Planning to play tennis with friends at the local park this Sunday
- Looking for jogging routes near house
- （原记录）I play tennis with my friends every other week. I play tennis with my friends at the local park.

### 原生 Mem0 对照

状态：success

- Looking for jogging routes near house
- （原记录）I play tennis with my friends weekly. I play tennis with my friends at the local park.
- Planning to play tennis with friends at the local park this Sunday

## pilot-B-2698e78f

**原始记忆：** I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.

### 修复前 CASP

状态：failed: Rejected: patches must cover affected spans exactly once

- （原记录）I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.

### 修复后 CASP

状态：success

- Want a more general plan to prioritize tasks and set boundaries
- （原记录）I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.
- See Dr. Smith every week
- Need to set healthy boundaries
- Feeling overwhelmed with work and social commitments
- Had a session with Dr. Smith this week
- Want flexibility in schedule

### 原生 Mem0 对照

状态：failed: RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '4', 'text': 'See Dr. Smith every week', 'event': 'UPDATE', 'old_memory': 'I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.'}, Error: '4'

- Need to set healthy boundaries
- Had a session with Dr. Smith this week
- （原记录）I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.
- Want flexibility in schedule
- Feeling overwhelmed with work and social commitments
- Want a more general plan to prioritize tasks and set boundaries

## pilot-C-ba61f0b9

**原始记忆：** Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

### 修复前 CASP

状态：failed: Rejected: patches must cover affected spans exactly once

- （原记录）Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

### 修复后 CASP

状态：failed: Rejected: conflicting span 0 is unchanged; replace the outdated fact

- （原记录）Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

### 原生 Mem0 对照

状态：success

- （原记录）Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.
- Former manager Rachel's team is a great example of a diverse team with 6 women out of 10 people
- Looking for information on companies promoting gender diversity in the workplace

## pilot-C-d7c942c3

**原始记忆：** My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.

### 修复前 CASP

状态：failed: PartialBatchError: 1 prior action(s) completed; subsequent action failed: '1'

- （原记录）My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user

### 修复后 CASP

状态：success

- （原记录）My mom is actually using the same grocery list app as me now. My mom and I use the same grocery list app. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user

### 原生 Mem0 对照

状态：failed: RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '1', 'text': 'User will try the brown butter sage sauce for dinner', 'event': 'UPDATE', 'old_memory': 'I chose brown butter sage sauce for cauliflower gnocchi.'}, Error: '1'

- （原记录）My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user
