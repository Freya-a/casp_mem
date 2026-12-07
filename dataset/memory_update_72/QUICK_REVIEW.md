# 候选逐条确认清单

5 条最终检查线索 + 18 条未覆盖用户线索，共 23 个位置、21 个不同 ID；`halu-08-025-004` 和 `halu-08-059-003` 在两组各出现一次。建议仅供批复，待保留不代表已合格或已并入。

## 最终检查线索（5 条）

### halu-06-033-000

- old_memory：Williams Donna's monthly income was 10500 yuan. Williams Donna's name is Williams Donna.
- new_evidence：I recently managed to negotiate a salary increase, which feels like a significant milestone for me. It bumped my monthly income from 10,500 yuan to 12,500 yuan.
- 拦截原因：金额变化被标为 B
- 建议：待保留：类别改为 A；保留问题改成不含姓名答案的自然问句，完成复核后再并入。

### halu-08-025-004

- old_memory：Ananya Sharma's monthly income is 15000 yuan. Ananya Sharma's name is Ananya Sharma.
- new_evidence：The financial stability has been a relief. My monthly income increased to $18,000, which allows me to invest more in cultural projects and personal wellbeing.
- 拦截原因：金额变化被标为 B
- 建议：暂丢弃：旧收入是人民币、新收入是美元，单位和变动关系不明确；不得自行换算。

### halu-14-017-001

- old_memory：Williams Daniel's monthly income is 90000 yuan. Williams Daniel's name is Williams Daniel.
- new_evidence：Time management will definitely be crucial. With my new monthly income of $120,000 and savings increasing to $320,000, I want to invest in resources that support my projects. What should I consider?
- 拦截原因：金额变化被标为 B
- 建议：暂丢弃：旧收入是人民币、新收入是美元，无法确认同币种的替换。

### halu-04-036-002

- old_memory：Sarah Garcia's job title is head of social initiatives. Sarah Garcia's life goal is to establish a platform for social change, impacting 1 million lives positively.
- new_evidence：I'm really excited about my new role as the Executive Director at Community Change Initiative. It's a big shift from my previous position, but I'm determined to make a real impact in the nonprofit sector.
- 拦截原因：保留问题提及内部 persona 元数据
- 建议：待保留：删除保留问题中的 persona 元数据措辞，重新核对其答案和源文。

### halu-08-059-003

- old_memory：Ananya Sharma's job title is Film Festival Consultant. Ananya Sharma's life goal is to promote Indian cinema globally and influence the film industry through insightful critiques.
- new_evidence：I recently got promoted to the Head of Film Studies Department at the University of Film Studies. It's an exciting opportunity for me to shape the curriculum and mentor future film critics and enthusiasts.
- 拦截原因：保留问题提及内部 persona 元数据
- 建议：待保留：删除保留问题中的 persona 元数据措辞，重新核对其答案和源文。

## 未覆盖用户优先线索（18 条）

### halu-02-005-000

- old_memory：Johnson Joseph found snakes unsettling because their movements were unpredictable and they reminded him of danger. Johnson Joseph's name is Johnson Joseph.
- new_evidence：I recently attended a local wildlife seminar on April 9th, and it was quite enlightening. They shared fascinating facts about snakes that transformed my previous fear into curiosity.
- 拦截原因：更新问题中立性未通过
- 建议：待保留 B：新话明确由恐惧转为好奇；改写更新问题为中立问法，保留问题避免直接给出姓名。

### halu-08-004-001

- old_memory：Ananya Sharma's monthly income is 15000 yuan. Ananya Sharma's name is Ananya Sharma.
- new_evidence：The prospect of traveling more is thrilling. It aligns perfectly with my goal of cultural exploration and promoting Indian stories worldwide. Plus, the salary increase to $20,000 a month provides more stability for my family.
- 拦截原因：更新问题中立性未通过
- 建议：暂丢弃：人民币与美元不一致，另需修正类别、日期和答案泄露。

### halu-08-025-004

- old_memory：Ananya Sharma's monthly income is 15000 yuan. Ananya Sharma's name is Ananya Sharma.
- new_evidence：The financial stability has been a relief. My monthly income increased to $18,000, which allows me to invest more in cultural projects and personal wellbeing.
- 拦截原因：金额变化被标为 B
- 建议：暂丢弃：旧收入是人民币、新收入是美元，单位和变动关系不明确；不得自行换算。

### halu-17-055-000

- old_memory：Donald Smith disliked alcoholic drinks because he needed to stay clear-headed and responsible while supporting his relative. Donald Smith's life goal is to support the political career of a close relative, ensuring their legacy and impact on society.
- new_evidence：Last night's formal dinner was quite enlightening. I realized that moderate alcohol consumption, like a glass of red wine, can enhance social interactions without compromising my responsibilities.
- 拦截原因：更新问题中立性未通过
- 建议：暂丢弃：认可适量红酒的社交作用，不足以证明此前对酒精的反感已消失，可能并存。

### halu-02-018-000

- old_memory：Johnson Joseph's employment status was unemployed. Johnson Joseph's life goal is to become a leading figure in the hospitality industry by transforming the bed and breakfast into a world-renowned destination, hosting over 10,000 guests annually.
- new_evidence：I've recently transitioned to part-time management at Albi B&B, which has been quite a change for me. It's been a relief to find a balance between work and personal growth.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核对保留事实源文和官方 QA，补完未执行的后续复核。

### halu-02-072-000

- old_memory：Johnson Joseph's job title is Hospitality Consultant. Johnson Joseph's life goal is to become a leading figure in the hospitality industry by transforming the bed and breakfast into a world-renowned destination, hosting over 10,000 guests annually.
- new_evidence：I recently transitioned to a Senior Hospitality Consultant role. It's been quite a journey, and I'm excited about the new challenges and opportunities it brings.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核对保留事实源文和职位变化，补完未执行的后续复核。

### halu-08-025-001

- old_memory：Ananya Sharma works in the media industry. Ananya Sharma's life goal is to promote Indian cinema globally and influence the film industry through insightful critiques.
- new_evidence：I've been reflecting on my transition to a Film Festival Consultant at Global Film Festivals. It's such a significant change from running my film critique blog.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：丢弃：在媒体行业工作与担任电影节顾问可同时成立，旧事实没有被替换。

### halu-08-025-002

- old_memory：Ananya Sharma works at Ananya's Film Critique Blog. Ananya Sharma's life goal is to promote Indian cinema globally and influence the film industry through insightful critiques.
- new_evidence：I've been reflecting on my transition to a Film Festival Consultant at Global Film Festivals. It's such a significant change from running my film critique blog.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核实是否已停止博客工作、保留事实及官方 QA；不能只凭转型推断排他。

### halu-08-037-003

- old_memory：Ananya Sharma's job title is Film Festival Consultant. Ananya Sharma's life goal is to promote Indian cinema globally and influence the film industry through insightful critiques.
- new_evidence：I've been reflecting on my recent transition back to freelance film critiquing. It feels like a return to my roots, where I have the freedom to explore projects that truly resonate with my passion for Indian cinema.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核实自由影评与电影节顾问是否排他，核对保留事实和官方 QA。

### halu-08-059-003

- old_memory：Ananya Sharma's job title is Film Festival Consultant. Ananya Sharma's life goal is to promote Indian cinema globally and influence the film industry through insightful critiques.
- new_evidence：I recently got promoted to the Head of Film Studies Department at the University of Film Studies. It's an exciting opportunity for me to shape the curriculum and mentor future film critics and enthusiasts.
- 拦截原因：保留问题提及内部 persona 元数据
- 建议：待保留：删除保留问题中的 persona 元数据措辞，重新核对其答案和源文。

### halu-13-023-000

- old_memory：Sharon Brown's employment status is retired. Sharon Brown's life goal type is Sports Legacy.
- new_evidence：I've just been promoted to Senior Advisor at Partnership Enterprise, which is exciting yet daunting. This new role allows me to influence strategic decisions, but I'm concerned about balancing my professional responsibilities with my personal goals, especially my commitment to mentoring young athletes.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核实退休后担任顾问是否足以说明当前不再退休，并核对保留事实及官方 QA。

### halu-13-023-003

- old_memory：Sharon Brown's job title is Mentor. Sharon Brown's life goal is to inspire and mentor young athletes across Canada, establishing a renowned sports academy.
- new_evidence：I've just been promoted to Senior Advisor at Partnership Enterprise, which is exciting yet daunting. This new role allows me to influence strategic decisions, but I'm concerned about balancing my professional responsibilities with my personal goals, especially my commitment to mentoring young athletes.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：暂丢弃：指导年轻运动员与担任高级顾问可能并存，不能确认旧职责被替换。

### halu-13-034-000

- old_memory：Sharon Brown's employment status is employed. Sharon Brown's life goal is to inspire and mentor young athletes across Canada, establishing a renowned sports academy.
- new_evidence：I'm really excited about starting my freelance consulting career. It's a big change from my previous role at Partnership Enterprise.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：丢弃：开始自由咨询并不必然否定“有工作”这一旧事实。

### halu-13-034-003

- old_memory：Sharon Brown's job title is Senior Advisor. Sharon Brown's life goal is to inspire and mentor young athletes across Canada, establishing a renowned sports academy.
- new_evidence：I'm really excited about starting my freelance consulting career. It's a big change from my previous role at Partnership Enterprise.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待保留 A：核实旧高级顾问职位是否结束、保留事实及官方 QA。

### halu-13-034-006

- old_memory：Sharon Brown's career_description was Promoted to Senior Advisor at Partnership Enterprise, I now focus on driving strategic initiatives and mentoring young professionals within the company. Sharon Brown's life goal is to inspire and mentor young athletes across Canada, establishing a renowned sports academy.
- new_evidence：I'm really excited about starting my freelance consulting career. It's a big change from my previous role at Partnership Enterprise.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：暂丢弃：旧分句合并晋升、工作职责和指导等多项事实，需重新拆分且核实哪些失效。

### halu-16-015-000

- old_memory：Oleksandr Shevchenko's physical health status was compromised. Oleksandr Shevchenko's life goal is to establish a legal foundation to combat corruption and promote human rights in Ukraine.
- new_evidence：I've been feeling much better lately, both physically and mentally. My chronic condition is under control, and I've adopted a more active lifestyle. It's amazing how much energy I have now.
- 拦截原因：更新问题中立性未通过
- 建议：待复核：确认健康好转是否排斥旧状态并确定分类；改写泄露改善事实的更新问题，补做其余审核。

### halu-16-023-000

- old_memory：Oleksandr Shevchenko's job title is Senior Defense Lawyer. Oleksandr Shevchenko's life goal is to establish a legal foundation to combat corruption and promote human rights in Ukraine.
- new_evidence：I recently got promoted to Head of Human Rights Advocacy at Kyiv Regional Law Firm. It's a significant milestone for me, and I'm feeling a profound sense of accomplishment and gratitude.
- 拦截原因：更新问题中立性未通过
- 建议：待保留 A：核实或移除问题中未由用户原话支持的日期，补做其余审核。

### halu-17-031-000

- old_memory：Donald Smith's employment status is employed. Donald Smith's life goal type is Political Advocacy.
- new_evidence：I can't believe I've been laid off from Donald Consulting. It was such an unexpected turn of events, especially given how much I was contributing to the campaigns there.
- 拦截原因：保留事实的审核引用无法逐字核验
- 建议：待复核 A：被某公司裁员未必证明完全失业；核实其他工作、日期和保留事实。
