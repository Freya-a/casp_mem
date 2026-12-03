# LongMemEval 来源 pilot 问答对比

10 条均来自 LongMemEval；更新题和保留题为项目预标注、尚待人工确认。qwen-plus 只根据各自完整 database_readback 生成回答，temperature=0，最多 256 tokens。再用 LongMemEval knowledge-update 官方提示和 qwen-plus 评分；本项目严格解析 yes/no，非官方榜单分数。Token F1 是项目词袋实现，不是官方指标。

| 指标 | CASP-Mem | Mem0 |
|---|---:|---:|
| 更新题 QA Acc | 0.8000 | 0.4000 |
| 更新题 Token F1 | 0.4612 | 0.3027 |
| 保留题 QA Acc | 1.0000 | 1.0000 |
| 保留题 Token F1 | 0.7911 | 0.8385 |

所有准确率和 F1 分母为 10。保留题准确率是对更新后答案单独评分，不是更新前后遗忘率。

## 更新题逐条记录

### pilot-A-945e3d21

问题：How often do I now attend yoga classes?
参考答案：Three times a week.

- CASP-Mem：You now attend yoga classes three times a week.  **裁判：yes**
- Mem0：Three times a week.  **裁判：yes**

### pilot-A-89941a93

问题：How many bikes do I now own?
参考答案：Four.

- CASP-Mem：You currently own four bikes.  **裁判：yes**
- Mem0：You now own four bikes. The records state: "Will have four bikes with me on the trip" and "Bikes include road bike, mountain bike, commuter bike, and a new hybrid bike". Additionally, "I currently own three bikes. I own a mountain bike." is contradicted by the later, more specific list of four bikes including a new hybrid bike — and "Recently got a new bike" supports the increase to four. Thus, current ownership is four bikes.  **裁判：yes**

### pilot-A-031748ae

问题：How many engineers do I currently lead?
参考答案：Five.

- CASP-Mem：You currently lead five engineers.  **裁判：yes**
- Mem0：I currently lead a team of four engineers.  **裁判：no**

### pilot-A-6071bd76

问题：What is my current French press coffee-to-water ratio?
参考答案：One tablespoon of coffee to five ounces of water.

- CASP-Mem：Your current French press coffee-to-water ratio is 1 tablespoon of coffee for every 5 ounces of water.  **裁判：yes**
- Mem0：The retrieved records give two conflicting ratios: one states "one tablespoon of coffee to six ounces of water", and another says "1 tablespoon of coffee for every 5 ounces of water". Since the records conflict and no additional context resolves which is current, the exact current ratio cannot be determined from the given information.  **裁判：no**

### pilot-C-ba61f0b9

问题：Does Rachel's team still have equal numbers of women and other team members?
参考答案：No. Six of the ten members are women and four are not.

- CASP-Mem：Yes. The record states, “Rachel's team has equal numbers of women and other team members,” and there is no information indicating this has changed.  **裁判：no**
- Mem0：No. The records conflict: one says five members are women (implying equal numbers: 5 women, 5 others), while another states there are 6 women out of 10. Since the records contradict and no timeline is given to resolve which is current, the answer cannot be determined definitively—but the claim of “equal numbers” is inconsistent with the “6 women out of 10” statement. So, based on the conflicting data, Rachel's team does not currently have equal numbers.  **裁判：yes**

### pilot-A-c6853660

问题：What is my new morning coffee limit?
参考答案：Two cups.

- CASP-Mem：Your morning coffee limit is one cup.  **裁判：no**
- Mem0：Your morning coffee limit is one cup.  **裁判：no**

### pilot-B-59524333

问题：At what time do I now usually go to the gym?
参考答案：6:00 pm.

- CASP-Mem：I usually go to the gym at 6:00 pm.  **裁判：yes**
- Mem0：7:00 pm  **裁判：no**

### pilot-B-f685340e

问题：How often do I now play tennis with my friends at the local park?
参考答案：Every other week.

- CASP-Mem：Every other week.  **裁判：yes**
- Mem0：Weekly.  **裁判：no**

### pilot-B-2698e78f

问题：How often do I now see Dr. Smith?
参考答案：Every week.

- CASP-Mem：You now see Dr. Smith every week.  **裁判：yes**
- Mem0：Every two weeks.  **裁判：no**

### pilot-C-d7c942c3

问题：Does my mom now use the same grocery list method as me?
参考答案：Yes. We use the same grocery list app.

- CASP-Mem：Yes, your mom now uses the same grocery list app as you.  **裁判：yes**
- Mem0：Yes, your mom now uses the same grocery list method as you — the same grocery list app.  **裁判：yes**

## 判读注意

- Rachel 团队的 Mem0 回答包含无法确定及矛盾表述，但也包含正确的新结论；裁判判 yes，符合提示允许新旧信息并存的宽松口径，不代表回读无冲突。
- 每组仅 10 个样本，每条回答和裁判各一次；生成模型与裁判均使用 qwen-plus。
- 忽略 HaluMem 的一条；原数据没有更新前保留题回答，不能计算遗忘率。
