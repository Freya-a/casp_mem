#!/usr/bin/env python3
"""Regenerate unresolved trial candidates with a minimal two-clause schema."""
import concurrent.futures, json, os, sys
from pathlib import Path
import pipeline, preannotate
HERE=Path(__file__).resolve().parent
preannotate.SYSTEM='''Create one evidence-grounded memory-update annotation from the provided original source. Your output is evaluated for exact structural validity. You must return only JSON. You may return {"accept":false,"reason":"why"} if facts are not clear. If you accept, output exactly this structure, replacing example values with source-supported ones: {"accept":true,"reason":"why", "scenario_type":"A", "old_clause_texts":["First full sentence: old fact that changes.","Second full sentence: a different independent old fact that remains true."], "affected_clause_numbers":[1], "new_evidence":"an exact continuous quote copied from one new_source_turns text", "qa_updated":{"question":"question about updated fact?","answer":"supported answer"}, "qa_invariant":{"question":"question about second sentence?","answer":"supported answer"}, "source_explanation":"identify exact old source quotes supporting EACH of the two old sentences and explain why the second remains valid"}. The old_clause_texts array MUST have exactly TWO separate sentences. The first and only first is affected. The second sentence must be an independently supported old fact, no inference without evidence. If unable to do this, reject. Use user old/new source text, not an assistant suggestion, to establish old/new; HaluMem original_memories support old and user turns support new. You may use persona_info for stable independent facts if supported and not contradicted. Do not invent or modify source facts. Classify changing frequencies, times, durations, and attitudes/preferences as B; direct factual substitutions as A; use C only if both an old fact and an explicit affected derived relationship are provided, so avoid C in this two-clause format. Historical past events may remain valid if qualified. The new_evidence string MUST be copied exactly from a single new_source_turns item without paraphrase.''' 

def main():
    if not os.environ.get('DASHSCOPE_API_KEY'): raise RuntimeError('DASHSCOPE_API_KEY required')
    selection={x['id']:x for x in preannotate.read(HERE/'candidates/trial_selection.jsonl')}
    summary=json.loads((HERE/'trial_review_summary.json').read_text());todo=[k for k,v in summary['final_status_by_id'].items() if v!='mechanical_pass']
    logpath=HERE/'trial_regeneration_calls.jsonl'
    if logpath.exists(): raise SystemExit('Trial regeneration already started; do not duplicate calls')
    def record(candidate):
        log,row=preannotate.run(candidate)
        with logpath.open('a',encoding='utf8') as f:f.write(json.dumps(log,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        print(log['sample_id'],log['status'],log.get('validation_errors',[]),flush=True)
        return log,row
    # Test two independent source types before spending on the remaining candidates.
    pilots=['lme-830ce83f','halu-04-003-000'];results=[record(selection[i]) for i in pilots]
    if all(log['status']=='mechanical_pass' for log,row in results):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for future in concurrent.futures.as_completed([pool.submit(preannotate.run,selection[i]) for i in todo if i not in pilots]):
                log,row=future.result()
                with logpath.open('a',encoding='utf8') as f:f.write(json.dumps(log,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
                print(log['sample_id'],log['status'],log.get('validation_errors',[]),flush=True);results.append((log,row))
    rows=preannotate.read(HERE/'trial_review.jsonl')+[row for log,row in results if row]
    rows.sort(key=lambda x:x['id']);errors=pipeline.validate_collection(rows)
    if errors: raise ValueError(errors)
    pipeline.write_rows(HERE/'trial_review_regenerated.jsonl',rows)
    old=preannotate.read(HERE/'trial_calls.jsonl')+preannotate.read(HERE/'trial_repair_calls.jsonl');logs=old+[x for x,_ in results]
    statuses=summary['final_status_by_id']; statuses.update({x['sample_id']:x['status'] for x,_ in results})
    out={'candidates':len(selection),'initial_calls':12,'repair_calls':summary['retry_calls'],'regeneration_calls':len(results),'mechanical_pass':len(rows),'status_by_id':statuses,'usage':{k:sum((x.get('usage') or {}).get(k,0) or 0 for x in logs) for k in ('prompt_tokens','completion_tokens','total_tokens')},'cost_actual':None,'review_status':'pending_manual_review'}
    (HERE/'trial_final_summary.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
