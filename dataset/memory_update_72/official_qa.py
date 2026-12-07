#!/usr/bin/env python3
"""Export original LongMemEval QA and run the official HaluMem QA rubric.

These evaluate the retained source questions, not the custom qa_updated fields.
A predictor must answer each sample's source.official_qa.question separately.
"""
import argparse,ast,collections,concurrent.futures,hashlib,json,os,re,urllib.request
from pathlib import Path
import preannotate

HERE=Path(__file__).resolve().parent
HALU_TOOLS=HERE.parents[2]/'mem0_halumem_diagnosis/HaluMem/eval/eval_tools.py'
HALU_UPSTREAM='https://github.com/MemTensor/HaluMem/blob/718f16ff0c83413b1c86fa83fc13cc1a639871f9/eval/eval_tools.py'
LONG_UPSTREAM='https://github.com/xiaowu0162/LongMemEval/blob/main/src/evaluation/evaluate_qa.py'
LABELS=('Correct','Hallucination','Omission')

def official_halu_template():
    # Read only the upstream constant; importing the upstream module would
    # initialize its separate network client and unrelated environment settings.
    tree=ast.parse(HALU_TOOLS.read_text(encoding='utf8'))
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='EVALUATION_PROMPT_FOR_QUESTION' for x in node.targets):
            value=ast.literal_eval(node.value)
            if isinstance(value,str):return value
    raise ValueError('official HaluMem QA prompt unavailable')

def halu_input(row,answer):
    if row['source']['dataset']!='HaluMem-Medium' or not isinstance(answer,str):raise ValueError('invalid HaluMem prediction')
    qa=row['source']['official_qa']; evidence=qa['evidence'];points=[e['memory_content'] for e in evidence]
    if qa['key_memory_points']!=points or not all(isinstance(x,str) for x in points):raise ValueError('official evidence/key memory mismatch')
    prompt=official_halu_template().format(question=qa['question'],reference_answer=qa['answer'],key_memory_points='\n'.join(points),response=answer)
    return {'question':qa['question'],'answer':qa['answer'],'evidence':evidence,'key_memory_points':'\n'.join(points),'prediction':answer,'prompt':prompt}

def parse_halu(raw):
    if not isinstance(raw,str):return None
    match=re.search(r'```json\s*(\{.*?\})\s*```',raw,re.DOTALL)
    if not match:return None
    try:data=json.loads(match.group(1))
    except (ValueError,TypeError):return None
    label=data.get('evaluation_result') if isinstance(data,dict) else None
    return label if label in LABELS else None

def halu_metrics(labels):
    total=len(labels);valid=sum(x in LABELS for x in labels);counts=collections.Counter(labels);out={'qa_num':total,'qa_valid_num':valid,'qa_invalid_num':total-valid}
    for label,name in (('Correct','correct'),('Hallucination','hallucination'),('Omission','omission')):
        out[name+'_qa_num']=counts[label];out[name+'_qa_ratio(all)']=counts[label]/total if total else None;out[name+'_qa_ratio(valid)']=counts[label]/valid if valid else None
    return out

def long_official_record(row,answer):
    src=row['source'];qa=src['official_qa']
    if not src['dataset'].startswith('LongMemEval') or not isinstance(answer,str):raise ValueError('invalid LongMemEval prediction')
    kind=src.get('original_question_type') or ('knowledge-update' if 'knowledge-update' in src.get('original_dataset_label',src['dataset']) else None)
    if kind not in ('knowledge-update','single-session-user','single-session-assistant','single-session-preference','multi-session','temporal-reasoning'):raise ValueError('missing official LongMemEval question type')
    return {'question_id':row['id'],'question_type':kind,'question':qa['question'],'answer':qa['answer']},{'question_id':row['id'],'hypothesis':answer}

def load_inputs(dataset,predictions):
    rows=preannotate.read(dataset);preds=preannotate.read(predictions);mapping={}
    for p in preds:
        sid=p.get('sample_id',p.get('id'))
        if not isinstance(sid,str) or sid in mapping:raise ValueError('missing or duplicate prediction ID')
        if not isinstance(p.get('official_qa_pred'),str):raise ValueError('official_qa_pred must be a string answering the original source question')
        mapping[sid]=p['official_qa_pred']
    ids=[r['id'] for r in rows]
    if len(ids)!=len(set(ids)):raise ValueError('duplicate dataset ID')
    unknown=set(mapping)-set(ids)
    if unknown:raise ValueError('unknown prediction IDs: '+str(sorted(unknown)))
    return rows,mapping

def call_halu(prompt,model,key):
    payload={'model':model,'messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':1536,'enable_thinking':False}
    req=urllib.request.Request(preannotate.BASE,data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+key})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=120) as response:result=json.load(response)
    choice=result['choices'][0];raw=choice['message'].get('content','');label=parse_halu(raw) if choice.get('finish_reason')=='stop' else None
    return {'result_type':label,'raw':raw,'usage':result.get('usage'),'model':result.get('model'),'finish_reason':choice.get('finish_reason')}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('operation',choices=('export-long','judge-halu'));parser.add_argument('--dataset',type=Path,default=HERE/'benchmark.jsonl');parser.add_argument('--predictions',type=Path,required=True);parser.add_argument('--out-dir',type=Path,required=True);parser.add_argument('--model',default='qwen-plus');parser.add_argument('--workers',type=int,default=4);args=parser.parse_args()
    if not 1<=args.workers<=8:raise ValueError('workers must be between 1 and 8')
    rows,preds=load_inputs(args.dataset,args.predictions);args.out_dir.mkdir(parents=True,exist_ok=True)
    if any(args.out_dir.iterdir()):raise SystemExit('output directory must be empty; existing results will not be overwritten')
    if args.operation=='export-long':
        selected=[r for r in rows if r['source']['dataset'].startswith('LongMemEval')];refs=[];hyps=[];missing=[]
        for r in selected:
            if r['id'] not in preds:missing.append(r['id']);continue
            a,b=long_official_record(r,preds[r['id']]);refs.append(a);hyps.append(b)
        (args.out_dir/'references.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in refs));(args.out_dir/'hypotheses.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in hyps));summary={'source':'LongMemEval','exported':len(refs),'missing_predictions':missing,'upstream_evaluator':LONG_UPSTREAM,'note':'Run upstream LongMemEval evaluator with its supported judge; this is an adapted subset, not an official benchmark score.'}
    else:
        key=os.environ.get('DASHSCOPE_API_KEY','')
        if not key:raise SystemExit('DASHSCOPE_API_KEY required for judge-halu')
        selected=[r for r in rows if r['source']['dataset']=='HaluMem-Medium'];out=[]
        def task(row):
            sid=row['id']
            if sid not in preds:return {'sample_id':sid,'result_type':None,'status':'missing_prediction'}
            try:
                context=halu_input(row,preds[sid]);result=call_halu(context['prompt'],args.model,key)
                return {'sample_id':sid,'question':context['question'],'reference_answer':context['answer'],'evidence':context['evidence'],'prediction':context['prediction'],'status':'ok' if result['result_type'] else 'invalid_judge_response',**result}
            except Exception as e:return {'sample_id':sid,'result_type':None,'status':'error','error_type':type(e).__name__,'http_status':getattr(e,'code',None)}
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            for f in concurrent.futures.as_completed([pool.submit(task,r) for r in selected]):
                item=f.result();out.append(item)
                with (args.out_dir/'records.jsonl').open('a',encoding='utf8') as fh:fh.write(json.dumps(item,ensure_ascii=False)+'\n');fh.flush();os.fsync(fh.fileno())
        usage={k:sum((x.get('usage') or {}).get(k,0) or 0 for x in out) for k in ('prompt_tokens','completion_tokens','total_tokens')};summary={'source':'HaluMem-Medium','official_rubric':HALU_UPSTREAM,'template_sha256':hashlib.sha256(official_halu_template().encode()).hexdigest(),'judge_requested':args.model,'usage':usage,'metrics':halu_metrics([x.get('result_type') for x in out]),'note':'Official QA rubric and ratio definitions applied to an adapted subset with the specified judge; not a full benchmark score. Missing/invalid outputs count in all denominator only.'}
    (args.out_dir/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
