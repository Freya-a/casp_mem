#!/usr/bin/env python3
"""Render all round-two attempts, including quarantined cases, for review."""
import json,shutil
from pathlib import Path
import preannotate,round2_seeded
from round2 import OUT
HERE=Path(__file__).resolve().parent
FLAGS={
'lme-d7c942c3':'候选 C；妈妈从纸质清单转为同一应用，旧的“方法不同”关系随之失效。原记录曾用于 pilot，需重新审阅。',
'lme-89941a93':'拦截：独立来源裁判对“仅有三辆”是否必然成立、购买时点是否足以证明替换存疑。该裁判可能过于保守，需回源复核；不自动判定为合格 C。',
'lme-c7dc5443':'拦截：先前的派生关系问题包含新比分，存在答案泄露；去泄露后的问题在独立复核中被拒。裁判把可推导关系要求为直接原话，可能过于严格，需人工复核，不自动纳入。旧记忆的 recently 也需核查时间指代。',
'lme-ba61f0b9':'候选 C；十人中女性从五变六，旧的男女/其他成员人数相等关系失效。问题及答案曾由构建者编辑以移除答案泄露并写明比较方向，之后重新做独立来源审核；该记录曾用于 pilot。',
'lme-59524333':'拦截：生成问答把周二下午 2 点的会议误作健身时间；新原话中的健身时间是 6 点。独立审核还对保留星期的推断提出疑问。',
'lme-6071bd76':'候选 A；咖啡与水的比例发生变化，咖啡订阅的历史事实保留。该记录曾用于 pilot。',
'halu-01-058-000':'人工隔离：喜欢花草茶与现在更被其他饮料吸引可以并存；新证据不必然否定旧偏好。独立模型裁判曾错误放行，不能当作合格更新。',
'halu-03-053-000':'候选 B；从不喜欢乡村音乐到欣赏其叙事性，属于态度演化。',
'halu-04-003-000':'候选 A；经理晋升为高级经理，生日作为独立保留事实。',
'halu-11-003-001':'候选 A；职位和公司均发生变化，旧记忆只含职位；需关注更新 QA 同时询问职位和雇主是否符合实验范围。',
'halu-18-033-000':'人工隔离：更偏好互动猫并不必然否定喜欢独立猫或原先的理由。独立模型裁判曾错误放行，不视为合格更新。',
'halu-20-003-000':'候选 A；物理治疗师晋升为高级物理治疗师。'
}

def main():
 candidates=preannotate.read(OUT/'candidates.jsonl'); checked={r['id']:r for r in preannotate.read(OUT/'review_checked.jsonl')};allrows={r['id']:r for r in preannotate.read(OUT/'review_for_user.jsonl')};results={r['id']:r for r in preannotate.read(OUT/'seeded_results.jsonl')};summary=json.loads((OUT/'checked_summary.json').read_text());calls=preannotate.read(OUT/'calls.jsonl'); latestqa={}
 for c in calls:
  if c['purpose']=='seeded_qa' and isinstance(c.get('parsed'),dict) and c['parsed'].get('accept') is True:latestqa[c['sample_id']]=c['parsed']
 lines=['# 第二轮试标：12 条抽检稿','',f"共选 12 条（LongMemEval 6、HaluMem 6），其中 4 条为疑似 C。自动结构和语义检查最初放行 10 条、拦截 2 条；人工检查又隔离 3 条。当前 **7 条进入抽检（A 4 / B 1 / C 2），5 条拦截或隔离**。这些均是待审核候选，不是金标准。两条保留的 C 均曾用于 pilot；本轮没有未用过 pilot 且已通过所有检查的 C。",'', '候选阶段从源记录定位用户角色的完整发言，并锁定为 `new_evidence`。分句/分类先做机械检查，再对保留 QA 进行独立语义检查（裁判只见保留片段和 QA），最后用另一次模型调用核对原始来源与更新。结果仍会出错，不能代替人工审查。', '', '旧分句是构建者根据来源提出的草稿，由 qwen-plus 生成 QA 并独立审核；C 关系有依据但属于派生陈述，不是声称原文逐字出现。部分 QA 经构建者修正且重新审查，详情见对应条目。所有 HaluMem 官方问题、答案、完整 evidence 和 key_memory_points 均保存在 JSONL 来源字段。', '', '不足：两条偏好样本暴露“新偏好与旧喜好并存”时模型裁判仍可能误判；两条 C 问题曾泄露新值，已修正或隔离；多个 HaluMem 例子用生日作为保留事实，后续正式集需提高保留事实的多样性。不能据此认定四类问题已彻底消失。','', f"本轮累计 {summary['api_calls']} 次 qwen-plus 成功调用（含失败方案重试和独立裁判），输入 {summary['usage']['prompt_tokens']:,}、输出 {summary['usage']['completion_tokens']:,} tokens；按北京非思考模式公开单价、未计缓存和优惠估算 ¥{summary['estimated_cost_cny_undiscounted']:.4f}，实际以账单为准。[价格依据]({summary['cost_source']})。",'', '## 全部候选逐条审阅','']
 for i,c in enumerate(candidates,1):
  sid=c['id'];src=c['source'];seed=round2_seeded.SEEDS[sid];row=checked.get(sid) or allrows.get(sid);ischecked=sid in checked
  lines += [f'### {i}. {sid} — {"保留待抽检" if ischecked else "拦截／隔离"}','',f"- 来源：{src['dataset']}；疑似类别 {c['round2_screen']['candidate_type_hint']}；曾用于 pilot：{'是（'+str(c.get('pilot_id'))+'）' if c['was_pilot'] else '否'}。",f'- 审阅重点：{FLAGS[sid]}',f"- 固定的新证据来源：`{c['round2_screen']['new_user_evidence_json_pointer']}`；原始角色已核验为 user。",f"- 新证据：{c['round2_screen']['new_user_evidence']}",f"- 旧分句草稿（{seed['scenario_type']}）："]
  for n,txt in enumerate(seed['old_clause_texts'],1):lines += [f"  - c{n}（{'受影响' if n in seed['affected_clause_numbers'] else '保留'}）：{txt}"]
  qa=row if row else latestqa.get(sid,{})
  if qa.get('qa_updated'):lines += [f"- 更新 QA{'（拦截项仅供诊断，不可使用）' if not ischecked else ''}：{qa['qa_updated']['question']} → {qa['qa_updated']['answer']}"]
  if qa.get('qa_invariant'):lines += [f"- 保留 QA：{qa['qa_invariant']['question']} → {qa['qa_invariant']['answer']}"]
  if row and ischecked:
   inv=row['semantic_checks']['invariant_qa'];lines += [f"- 保留 QA 独立裁判：{inv.get('verdict')}；支持片段：`{inv.get('support_quote')}`。"]
  if src['dataset']=='HaluMem-Medium':
   qa0=src['official_qa'];lines += [f"- 官方原题／答案：{qa0['question']} → {qa0['answer']}",f"- 来源：JSONL 第 {src['dataset_line_one_based']} 行，更新点 `{src['memory_point_json_pointer']}`，官方问题 `{src['official_question_json_pointer']}`。"]
  else:lines += [f"- 来源记录：`{src['record_json_pointer']}`；旧、新发言指针及原文见 `round2/candidates.jsonl`。"]
  if not ischecked and results[sid].get('source_audit'):
   a=results[sid]['source_audit'];lines += [f"- 模型来源裁判：{a.get('verdict')}；{a.get('reason','')[:550]}"]
  lines += ['']
 original=HERE/'TRIAL_REVIEW.md';backup=OUT/'TRIAL_REVIEW_round1.md'
 if original.exists() and not backup.exists():shutil.copy2(original,backup)
 original.write_text('\n'.join(lines)+'\n',encoding='utf8')
if __name__=='__main__':main()
