# CASP-Mem 11 条 Qwen3-8B 真机诊断

新运行：`results/smoke_verified_20261201/end-to-end-20261201T144040-91951d1e`。原始对照：`results/smoke_casp/predictions.jsonl`。

样本状态：{'failed': 6, 'success': 5}；返回动作总数：{'RETAIN': 3, 'ADD': 16}。一次调用可以返回多个 ADD，RETAIN 是保护旧记忆，不代表已更新。

原始对照只记录了模型调用的时间和 token 数，没有保存完整事实提取、检索得分和动作文本；以下四条详细信息来自新运行，不冒充原始调用。模型生成可能随运行发生变化。

| 样本 | 原运行 | 本次 |
|---|---|---|
| pilot-A-945e3d21 | 拒绝：Rejected: assertion requires one or two preconditions | 拒绝：Rejected: no reliable conflict seed |
| pilot-A-89941a93 | 拒绝：Rejected: assertion requires one or two preconditions | 拒绝：Rejected: no reliable conflict seed |
| pilot-A-031748ae | 拒绝：Rejected: assertion requires one or two preconditions | RETAIN×1, ADD×4 |
| pilot-A-6071bd76 | 拒绝：Rejected: assertion requires one or two preconditions | 拒绝：Rejected: no reliable conflict seed |
| pilot-A-c6853660 | 拒绝：Rejected: assertion requires one or two preconditions | 拒绝：Rejected: invalid patch mode |
| pilot-A-halumem-20-25-1 | RETAIN×1, ADD×4 | RETAIN×1, ADD×4 |
| pilot-B-59524333 | ADD×4 | ADD×4 |
| pilot-B-f685340e | RETAIN×1, ADD×3 | ADD×2 |
| pilot-B-2698e78f | RETAIN×1, ADD×4 | 拒绝：Rejected: Extra data: line 1 column 386 (char 385) |
| pilot-C-ba61f0b9 | 拒绝：Rejected: review must cover every span | RETAIN×1, ADD×2 |
| pilot-C-d7c942c3 | 拒绝：Rejected: review must cover every span | 拒绝：Rejected: anchors require a condition split |

## 原四条样本的本次上游明细

分数是每次检索对旧记忆的返回得分，并非 NLI 冲突得分。完整 prompt 和回复见该运行的 `trace.jsonl`。

### pilot-A-halumem-20-25-1

事实提取：

```json
{"facts": ["Attended a movie night with friends", "Watched a horror film which was a genre previously avoided", "Enjoyed the film's narrative depth and emotional storytelling", "More open to exploring horror films now"]}
```

检索返回：

- Attended a movie night with friends → [{"memory": "Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.", "score": 0.20305786952940608}]
- Watched a horror film which was a genre previously avoided → [{"memory": "Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.", "score": 0.24128275929965542}]
- Enjoyed the film's narrative depth and emotional storytelling → [{"memory": "Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.", "score": 0.10485085369681046}]
- More open to exploring horror films now → [{"memory": "Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.", "score": 0.2537397061738511}]

动作决策原文：

```json
{
    "memory": [
        {
            "id": "0",
            "text": "Christopher Anderson dislikes horror films. Christopher Anderson was born on 1984-01-15.",
            "event": "DELETE"
        },
        {
            "id": "1",
            "text": "Attended a movie night with friends",
            "event": "ADD"
        },
        {
            "id": "2",
            "text": "Watched a horror film which was a genre previously avoided",
            "event": "ADD"
        },
        {
            "id": "3",
            "text": "Enjoyed the film's narrative depth and emotional storytelling",
            "event": "ADD"
        },
        {
            "id": "4",
            "text": "More open to exploring horror films now",
            "event": "ADD"
        }
    ]
}
```

后续结果：RETAIN×1, ADD×4

### pilot-B-59524333

事实提取：

```json
{"facts": ["Gym days are Mondays, Wednesdays, and Fridays", "Prefers to avoid scheduling meetings on Mondays, Wednesdays, and Fridays", "Proposed meeting time is Tuesday afternoon at 2:00 pm", "Needs to finish the meeting before 6:00 pm to go to the gym"]}
```

检索返回：

- Gym days are Mondays, Wednesdays, and Fridays → [{"memory": "I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.", "score": 0.7815325753280876}]
- Prefers to avoid scheduling meetings on Mondays, Wednesdays, and Fridays → [{"memory": "I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.", "score": 0.5556788866795508}]
- Proposed meeting time is Tuesday afternoon at 2:00 pm → [{"memory": "I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.", "score": 0.3870653888710388}]
- Needs to finish the meeting before 6:00 pm to go to the gym → [{"memory": "I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.", "score": 0.5468682646915467}]

动作决策原文：

```json
{
    "memory": [
        {
            "id": "0",
            "text": "I usually go to the gym at 7:00 pm. I usually go to the gym on Mondays, Wednesdays, and Fridays.",
            "event": "NONE"
        },
        {
            "id": "1",
            "text": "Gym days are Mondays, Wednesdays, and Fridays",
            "event": "ADD"
        },
        {
            "id": "2",
            "text": "Prefers to avoid scheduling meetings on Mondays, Wednesdays, and Fridays",
            "event": "ADD"
        },
        {
            "id": "3",
            "text": "Proposed meeting time is Tuesday afternoon at 2:00 pm",
            "event": "ADD"
        },
        {
            "id": "4",
            "text": "Needs to finish the meeting before 6:00 pm to go to the gym",
            "event": "ADD"
        }
    ]
}
```

后续结果：ADD×4

### pilot-B-f685340e

事实提取：

```json
{"facts": ["Planning to jog near house this weekend", "Planning to play tennis with friends at local park this Sunday (every other week)"]}
```

检索返回：

- Planning to jog near house this weekend → [{"memory": "I play tennis with my friends weekly. I play tennis with my friends at the local park.", "score": 0.5358454848505281}]
- Planning to play tennis with friends at local park this Sunday (every other week) → [{"memory": "I play tennis with my friends weekly. I play tennis with my friends at the local park.", "score": 0.7954671899467678}]

动作决策原文：

```json
{
    "memory": [
        {
            "id": "1",
            "text": "Planning to jog near house this weekend",
            "event": "ADD"
        },
        {
            "id": "2",
            "text": "Planning to play tennis with friends at local park this Sunday (every other week)",
            "event": "ADD"
        }
    ]
}
```

后续结果：ADD×2

### pilot-B-2698e78f

事实提取：

```json
{"facts": ["Feeling overwhelmed with work and social commitments", "Seeking help to organize schedule and prioritize tasks", "Had a session with Dr. Smith this week discussing healthy boundaries", "Preference for flexibility in schedule over structured plans", "Weekly sessions with Dr. Smith for working on boundaries"]}
```

检索返回：

- Feeling overwhelmed with work and social commitments → [{"memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.", "score": 0.4436679244838958}]
- Seeking help to organize schedule and prioritize tasks → [{"memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.", "score": 0.4792976621977975}]
- Had a session with Dr. Smith this week discussing healthy boundaries → [{"memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.", "score": 0.8478976576567432}]
- Preference for flexibility in schedule over structured plans → [{"memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.", "score": 0.4718979120516594}]
- Weekly sessions with Dr. Smith for working on boundaries → [{"memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.", "score": 0.8240439241224693}]

动作决策原文：

```json
{
    "memory": [
        {
            "id": "0",
            "text": "Weekly sessions with Dr. Smith for working on boundaries",
            "event": "UPDATE",
            "old_memory": "I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries"
        },
        {
            "id": "1",
            "text": "Feeling overwhelmed with work and social commitments",
            "event": "ADD"
        },
        {
            "id": "2",
            "text": "Seeking help to organize schedule and prioritize tasks",
            "event": "ADD"
        },
        {
            "id": "3",
            "text": "Preference for flexibility in schedule over structured plans",
            "event": "ADD"
        }
    ]
}
```

后续结果：拒绝：Rejected: Extra data: line 1 column 386 (char 385)

## 验证边界

本次结果只表明流程返回或拒绝，不代表更新语义正确。省略跨度的自动锁定依赖冲突检测、模型标注依赖以及词面关联启发式，仍可能遗漏表达不同但语义相关的冲突；请结合轨迹和数据库回读审查。

## 最终版本的直接局部验证

Rachel 样本的 NLI 只选中跨度 1；首次审查也只返回跨度 1。新增关联检查触发补充审查，模型随后将跨度 0 和 1 均标为 ATTR_CONFLICT，将跨度 2 标为 UNCERTAIN，管线因此拒绝并保留输入。详情见 `results/smoke_verified_20261201/local-20261201T154302-f8c84a8f/trace.jsonl`。
