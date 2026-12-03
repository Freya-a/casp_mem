#!/usr/bin/env python3
"""Twelve-call bounded qwen-plus preannotation; output is pending review."""
import argparse, concurrent.futures, datetime, json, os, time, urllib.request, urllib.error
from pathlib import Path
import pipeline

HERE=Path(__file__).resolve().parent
BASE='https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
MODEL='qwen-plus'
H_IDS=['halu-01-004-000','halu-03-003-000','halu-04-003-000','halu-06-003-000','halu-07-003-000','halu-20-003-000']
SYSTEM='''You are a rigorous dataset annotator. Decide if the sources support one local memory update with at least one independent unaffected fact. Reject if uncertain, ambiguous, mere addition, unsupported same entity/attribute, or if later evidence is inconsistent. Do not treat a question or assistant suggestion as user evidence. Use only provided source; do not invent facts. For HaluMem original_memories may contain obsolete assertions; only use provided new user turns as new evidence. Preserve temporal qualification. Prefer A direct fact replacement; B any change of frequency, time, attitude or preference; C only when an explicit old fact and its logically necessary old derived relationship BOTH must change, with another independent retained fact. Do not manufacture C. Return JSON object: {"accept":false,"reason":"..."} if unsuitable. If suitable return {"accept":true,"reason":"...", "scenario_type":"A|B|C", "old_clause_texts":["...", "..."], "affected_clause_numbers":[1], "new_evidence":"EXACT contiguous quote from ONE provided new user turn", "qa_updated":{"question":"...","answer":"..."}, "qa_invariant":{"question":"...","answer":"..."}, "source_explanation":"which old and new quotes support each clause and answer, and why invariant remains true"}. Separate each independent statement into a clause, do not include invented facts, QA must be uniquely supported, invariant QA is about the retained old clause. For C include the relevant derived assertion as a separate affected clause. old_clause_texts are exact complete declarative sentences, first/third person consistent with evidence. Temporal/frequency changes ALWAYS B, attitudes ALWAYS B.'''

def estimate_cost(usage,input_rate,output_rate):
    if input_rate is None or output_rate is None or not isinstance(usage,dict): return None
    a=usage.get('prompt_tokens'); b=usage.get('completion_tokens')
    if type(a)!=int or type(b)!=int: return None
    return (a*input_rate+b*output_rate)/1_000_000

def read(p): return [json.loads(x) for x in p.read_text(encoding='utf8').splitlines() if x.strip()]
def select():
    long=[r for r in read(HERE/'candidates/longmemeval.jsonl') if not r['was_pilot']][:6]
    h={r['id']:r for r in read(HERE/'candidates/halumem.jsonl')}
    rows=long+[h[i] for i in H_IDS]
    if len(rows)!=12 or len({r['id'] for r in rows})!=12: raise ValueError('invalid bounded selection')
    return rows

def build_row(candidate,obj):
    texts=obj['old_clause_texts']; nums=obj['affected_clause_numbers']
    if not isinstance(texts,list) or not all(isinstance(t,str) and t for t in texts) or not isinstance(nums,list) or not all(type(n)==int and 1<=n<=len(texts) for n in nums): raise ValueError('invalid clause list')
    old=' '.join(texts);clauses=[];offset=0
    for i,t in enumerate(texts,1):
        start=offset;end=start+len(t);clauses.append({'id':f'c{i}','text':t,'start_char':start,'end_char_exclusive':end});offset=end+1
    affected=[f'c{n}' for n in nums]
    spans=[{'clause_id':c['id'],'text':c['text'],'start_char':c['start_char'],'end_char_exclusive':c['end_char_exclusive']} for c in clauses if c['id'] not in affected]
    return {'id':candidate['id'],'scenario_type':obj['scenario_type'],'source':candidate['source'],'was_pilot':candidate['was_pilot'],'review_status':'pending_manual_review','annotation_method':'qwen-plus preannotation; not human verified','old_memory':old,'new_evidence':obj['new_evidence'],'old_clauses':clauses,'gold_affected_ids':affected,'gold_invariant_spans':spans,'qa_updated':obj['qa_updated'],'qa_invariant':obj['qa_invariant'],'annotation_note':obj.get('source_explanation','')}

def run(candidate):
    started=time.time();body={'model':MODEL,'temperature':0,'max_tokens':2200,'enable_thinking':False,'response_format':{'type':'json_object'},'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':json.dumps(candidate,ensure_ascii=False)}]}
    request=urllib.request.Request(BASE,data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']})
    log={'sample_id':candidate['id'],'requested_model':MODEL,'request_body':body,'endpoint':BASE,'pricing_source':'https://www.alibabacloud.com/help/en/model-studio/qwen-plus','estimated_cost_usd':None,'actual_billed_cost':None}
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=120) as response: result=json.load(response)
        log['response']=result; log['returned_model']=result.get('model'); log['usage']=result.get('usage');choice=result['choices'][0]
        in_rate=os.environ.get('MU_INPUT_CNY_PER_MILLION');out_rate=os.environ.get('MU_OUTPUT_CNY_PER_MILLION')
        log['cost_estimate_cny']=estimate_cost(log['usage'],float(in_rate) if in_rate else None,float(out_rate) if out_rate else None)
        log['cost_rates_cny_per_million']={'input':in_rate,'output':out_rate}
        if choice.get('finish_reason')!='stop': raise ValueError('truncated or incomplete output')
        obj=json.loads(choice['message']['content']); log['parsed']=obj
        if obj.get('accept') is not True: log['status']='model_rejected';return log,None
        row=build_row(candidate,obj);errors=pipeline.validate_material(candidate,row)+pipeline.validate_annotation(row)
        log['validation_errors']=errors;log['status']='mechanical_reject' if errors else 'mechanical_pass'
        return log,row if not errors else None
    except Exception as exc:
        log['status']='error';log['error_type']=type(exc).__name__;log['http_status']=getattr(exc,'code',None);log['error']=str(exc)[:500];return log,None
    finally: log['elapsed_seconds']=round(time.time()-started,3)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--retry-after-account-fix',action='store_true',help='Retry only an earlier run containing errors and no model responses')
    args=parser.parse_args()
    if not os.environ.get('DASHSCOPE_API_KEY'): raise RuntimeError('DASHSCOPE_API_KEY is required')
    logpath=HERE/'trial_calls.jsonl';outpath=HERE/'trial_preannotations.jsonl'
    if logpath.exists() or outpath.exists():
        if not args.retry_after_account_fix: raise SystemExit('Trial exists; after resolving API access, use --retry-after-account-fix')
        old=read(logpath) if logpath.exists() else []
        if not old or any(x.get('status')!='error' or x.get('response') for x in old) or (outpath.exists() and outpath.stat().st_size):
            raise SystemExit('Refusing retry: prior responses or annotations exist; manual reconciliation is required')
        stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        for path in (logpath,outpath,HERE/'trial_summary.json'):
            if path.exists(): path.rename(path.with_name(path.stem+'_failed_'+stamp+path.suffix))
    candidates=select();pipeline.write_rows(HERE/'candidates/trial_selection.jsonl',candidates)
    logs=[];rows=[]
    def record(result):
        log,row=result;logs.append(log)
        with logpath.open('a',encoding='utf8') as fh: fh.write(json.dumps(log,ensure_ascii=False)+'\n');fh.flush();os.fsync(fh.fileno())
        if row: rows.append(row)
        print(log['sample_id'],log['status'],log.get('validation_errors',[]),flush=True)
    # Fail fast on the first request if credentials, account or network are broken.
    record(run(candidates[0]))
    if logs[0]['status']!='error':
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures=[pool.submit(run,c) for c in candidates[1:]]
            for f in concurrent.futures.as_completed(futures): record(f.result())
    rows.sort(key=lambda x:x['id']);pipeline.write_rows(outpath,rows)
    errors=pipeline.validate_collection(rows)
    usage_logs=[x['usage'] for x in logs if isinstance(x.get('usage'),dict)]
    summary={'attempted':len(logs),'mechanical_pass':len(rows),'statuses':{k:sum(x['status']==k for x in logs) for k in ('mechanical_pass','mechanical_reject','model_rejected','error')},'collection_errors':errors,'usage':{k:sum(x.get(k,0) or 0 for x in usage_logs) if usage_logs else None for k in ('prompt_tokens','completion_tokens','total_tokens')},'responses_with_usage':len(usage_logs),'requested_model':MODEL,'returned_models':sorted({x.get('returned_model') for x in logs if x.get('returned_model')}),'estimated_cost_usd':None,'cost_note':'API does not provide billed cost; token usage recorded. Rate depends on account, region, model version, cache, and discounts; check billing.', 'review_status':'pending_manual_review'}
    (HERE/'trial_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n'); print(json.dumps(summary,ensure_ascii=False,indent=2))
    if errors: raise ValueError(errors)
if __name__=='__main__': main()
