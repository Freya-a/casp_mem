#!/usr/bin/env python3
"""One bounded retry of structurally rejected responses for the same trial candidates."""
import concurrent.futures, json, os
from pathlib import Path
import pipeline, preannotate

HERE=Path(__file__).resolve().parent

def prepare_candidate(candidate,prior):
    return {**candidate,'repair_feedback':{'validation_errors':prior['validation_errors'],'previous_response':prior['parsed']}}

def main():
    if not os.environ.get('DASHSCOPE_API_KEY'): raise RuntimeError('DASHSCOPE_API_KEY required')
    logfile=HERE/'trial_repair_calls.jsonl'; output=HERE/'trial_review.jsonl'
    if logfile.exists() or output.exists(): raise SystemExit('Existing repair attempt; manual reconciliation required')
    candidates={x['id']:x for x in preannotate.read(HERE/'candidates/trial_selection.jsonl')}
    first=preannotate.read(HERE/'trial_calls.jsonl')
    if set(candidates)!={x['sample_id'] for x in first} or len(first)!=12: raise SystemExit('Unexpected initial trial')
    retry=[prepare_candidate(candidates[x['sample_id']],x) for x in first if x.get('status')=='mechanical_reject']
    rows=preannotate.read(HERE/'trial_preannotations.jsonl');logs=[]
    preannotate.SYSTEM += '''\nRepair the supplied prior response using the original source, not by inventing. The exact schema is mandatory: old_clause_texts MUST contain at least TWO independent complete sentences, including at least one independently source-supported unaffected sentence; the unaffected sentence MUST actually appear in old_clause_texts, and qa_invariant MUST ask about that unaffected sentence. List the affected clause numbers only. If no independent old fact can be supported, set accept to false instead. All changes of time, frequency, attitude and preferences are B. new_evidence MUST be an exact CONTIGUOUS substring of ONE given new_source_turns text, preserving capitalization and punctuation. Do not fix a source contradiction by inventing. Explain evidence and relationship clearly.'''
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for future in concurrent.futures.as_completed([pool.submit(preannotate.run,x) for x in retry]):
            log,row=future.result();logs.append(log)
            with logfile.open('a',encoding='utf8') as f: f.write(json.dumps(log,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
            if row: rows.append(row)
            print(log['sample_id'],log['status'],log.get('validation_errors',[]),flush=True)
    rows.sort(key=lambda x:x['id']); errors=pipeline.validate_collection(rows)
    if errors: raise ValueError(errors)
    pipeline.write_rows(output,rows)
    statuses={x['sample_id']:x['status'] for x in first};statuses.update({x['sample_id']:x['status'] for x in logs})
    all_logs=first+logs
    summary={'candidates':len(candidates),'initial_calls':len(first),'retry_calls':len(logs),'final_mechanical_pass':len(rows),'final_statuses':{s:sum(v==s for v in statuses.values()) for s in sorted(set(statuses.values()))},'final_status_by_id':statuses,'usage':{k:sum((x.get('usage') or {}).get(k,0) or 0 for x in all_logs) for k in ('prompt_tokens','completion_tokens','total_tokens')},'cost_actual':None,'cost_estimate':None,'note':'All API-generated annotations pending human review; final usage includes original and repair calls. Actual cost must be checked in billing.'}
    (HERE/'trial_review_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
