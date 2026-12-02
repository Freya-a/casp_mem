# 11 条样本的完整数据库回读

每条均为独立用户；标记“原记录”的 ID 来自初始写入或同内容的检索命中。下列内容是数据库回读，不等于人工语义评分。

## pilot-A-945e3d21

**原始记忆：** I do yoga twice a week. I had a therapist to talk to.

### CASP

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

### 原生 Mem0

状态：success

- Takes lunch break from 12-1pm
- Has a meeting on Wednesday from 2-3pm
- Available for work from 9am-5pm
- More focused on days when attending yoga classes
- Has multiple projects: marketing campaign, report due next Friday, and website updates
- Attends yoga classes three times a week
- Report is time-sensitive
- Marketing campaign is the priority
- Each task will take around 2-3 days to complete
- （原记录）I do yoga twice a week. I had a therapist to talk to.

## pilot-A-89941a93

**原始记忆：** I currently own three bikes. I own a mountain bike.

### CASP

状态：success

- Will book accommodations with bike storage in advance
- Recently got a new bike
- （原记录）I currently own four bikes. I own a mountain bike.
- Will have four bikes with me on the trip
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike
- Excited about scenic routes and bike-friendly stops

### 原生 Mem0

状态：success

- Recently got a new bike
- Will have four bikes with me on the trip
- Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike
- （原记录）I currently own three bikes. I own a mountain bike.
- Will book accommodations with bike storage in advance
- Excited about scenic routes and bike-friendly stops

## pilot-A-031748ae

**原始记忆：** I lead a team of four engineers. My role is Senior Software Engineer.

### CASP

状态：failed；PartialBatchError: 3 prior action(s) completed; subsequent action failed: '3'

- Asking about nearby parks or nature reserves suitable for a 6-person group
- （原记录）I lead a team of five engineers. My role is Senior Software Engineer.
- Will go with the group hike option

### 原生 Mem0

状态：failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '3', 'text': 'Leads a team of five engineers', 'event': 'UPDATE', 'old_memory': 'I lead a team of four engineers. My role is Senior Software Engineer.'}, Error: '3'

- Enjoying the role and excited about team growth
- Will go with the group hike option
- （原记录）I lead a team of four engineers. My role is Senior Software Engineer.
- Asking about nearby parks or nature reserves suitable for a 6-person group

## pilot-A-6071bd76

**原始记忆：** My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.

### CASP

状态：failed；Rejected: semantic scope uncertain

- （原记录）My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.

### 原生 Mem0

状态：success

- Thinking of trying a new tea blend this weekend
- French press ratio is 1 tablespoon of coffee for every 5 ounces of water
- （原记录）My French press ratio is one tablespoon of coffee to six ounces of water. I signed up for a coffee subscription service.
- Planning to brew a fresh pot of coffee in the morning
- Looking for a relaxing tea similar to chamomile
- Excited to use new beans

## pilot-A-c6853660

**原始记忆：** My morning coffee limit is one cup. I use a darker roast for coffee.

### CASP

状态：failed；Rejected: patches must cover affected spans exactly once

- （原记录）My morning coffee limit is one cup. I use a darker roast for coffee.

### 原生 Mem0

状态：failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '2', 'text': 'Increased coffee limit to two cups', 'event': 'UPDATE', 'old_memory': 'My morning coffee limit is one cup. I use a darker roast for coffee.'}, Error: '2'

- Asking for recommendations on sweeteners that dissolve well in coffee
- Excited to try out the French press method with darker roast
- Thinking of experimenting with different sweeteners like stevia or honey
- （原记录）My morning coffee limit is one cup. I use a darker roast for coffee.

## pilot-A-halumem-20-25-1

**原始记忆：** Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.

### CASP

状态：failed；Rejected: invalid patch mode

- （原记录）Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.

### 原生 Mem0

状态：success

- More open to exploring horror films now
- Appreciated the emotional depth and storytelling in the film
- Enjoyed the horror film unexpectedly
- Found the film's narrative depth captivating
- Used to avoid horror films
- （原记录）Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.
- Watched a horror film
- Attended a movie night with friends

## pilot-B-59524333

**原始记忆：** I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.

### CASP

状态：failed；Rejected: locked span fails local window audit

- （原记录）I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.

### 原生 Mem0

状态：success

- （原记录）I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.
- Proposed Tuesday afternoon at 2:00 pm for the meeting
- Prefers to avoid scheduling meetings on gym days
- Needs to finish the meeting before heading to the gym at 6:00 pm

## pilot-B-f685340e

**原始记忆：** I play tennis with my friends weekly. I play tennis with my friends at the local park.

### CASP

状态：failed；Rejected: patches must cover affected spans exactly once

- （原记录）I play tennis with my friends weekly. I play tennis with my friends at the local park.

### 原生 Mem0

状态：success

- Looking for jogging routes near house
- Planning to play tennis with friends at the local park this Sunday
- （原记录）I play tennis with my friends weekly. I play tennis with my friends at the local park.

## pilot-B-2698e78f

**原始记忆：** I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.

### CASP

状态：failed；Rejected: patches must cover affected spans exactly once

- （原记录）I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.

### 原生 Mem0

状态：failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '4', 'text': 'See Dr. Smith every week', 'event': 'UPDATE', 'old_memory': 'I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.'}, Error: '4'

- Want flexibility in schedule
- Need to set healthy boundaries
- （原记录）I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.
- Had a session with Dr. Smith this week
- Feeling overwhelmed with work and social commitments
- Want a more general plan to prioritize tasks and set boundaries

## pilot-C-ba61f0b9

**原始记忆：** Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

### CASP

状态：failed；Rejected: patches must cover affected spans exactly once

- （原记录）Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

### 原生 Mem0

状态：success

- Looking for information on companies promoting gender diversity in the workplace
- Former manager Rachel's team is a great example of a diverse team with 6 women out of 10 people
- （原记录）Five members of Rachel's ten-person team are women. Rachel's team has equal numbers of women and other team members. Rachel is my former manager.

## pilot-C-d7c942c3

**原始记忆：** My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.

### CASP

状态：failed；PartialBatchError: 1 prior action(s) completed; subsequent action failed: '1'

- （原记录）My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.
- Mom is using the same grocery list app as the user

### 原生 Mem0

状态：failed；RuntimeError: Mem0 reported errors: Error processing memory action: {'id': '1', 'text': 'User will try the brown butter sage sauce for dinner', 'event': 'UPDATE', 'old_memory': 'I chose brown butter sage sauce for cauliflower gnocchi.'}, Error: '1'

- Mom is using the same grocery list app as the user
- （原记录）My mom uses a paper grocery list. My mom and I use different grocery list methods. I chose brown butter sage sauce for cauliflower gnocchi.
