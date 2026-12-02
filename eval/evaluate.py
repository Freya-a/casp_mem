"""Evaluate stored predictions against stored annotations; never execute update methods."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

if __package__ in (None, ''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from eval.judge_client import CachedJudge
from eval.official_judges.longmemeval import PROMPT, PROMPT_VERSION

METRICS=('qa_accuracy','token_f1','halumem_official_hallucination_rate','forgetting_rate',
         'invariant_span_retention','zero_damage_rate','scope_precision','scope_recall','scope_f1',
         'guard_rejected_rate','output_tokens','elapsed_seconds')


def scope_scores(pred, gold, valid_ids):
    if not isinstance(pred,list) or not isinstance(gold,list) or not isinstance(valid_ids,list): return None
    if any(not isinstance(x,str) for x in pred+gold+valid_ids): return None
    if len(set(pred))!=len(pred) or len(set(gold))!=len(gold) or len(set(valid_ids))!=len(valid_ids): return None
    if not set(pred)<=set(valid_ids) or not set(gold)<=set(valid_ids): return None
    p,g=set(pred),set(gold)
    if not p and not g: return (1,1,1)
    if not p or not g: return (0,0,0)
    n=len(p&g); precision=n/len(p); recall=n/len(g)
    return precision,recall,2*precision*recall/(precision+recall) if precision+recall else 0


def token_f1(pred, gold):
    # Unicode word tokens plus individual CJK ideographs; no language model/tokenizer needed.
    def tokens(s):
        return re.findall(r'[\u4e00-\u9fff]|[^\W_]+',s.casefold(),flags=re.UNICODE)
    a,b=tokens(pred),tokens(gold)
    if not a and not b: return 1.0
    if not a or not b: return 0.0
    common=sum((collections.Counter(a)&collections.Counter(b)).values())
    return 2*common/(len(a)+len(b))


def _answer(value):
    if isinstance(value,str): return value
    if isinstance(value,dict):
        for key in ('answer','response','hypothesis','text'):
            if isinstance(value.get(key),str): return value[key]
    return None


def _first(mapping, keys):
    for key in keys:
        if key in mapping and mapping[key] is not None: return mapping[key]
    return None


def _prediction_id(row):
    return _first(row,('sample_id','id','question_id'))


def _predicted_scope(p, clauses):
    ids=p.get('pred_affected_ids')
    if not isinstance(ids,list): return None
    if all(isinstance(i,str) and i in {c.get('id') for c in clauses} for i in ids): return ids
    # Model-internal numeric IDs must have a lossless exact span mapping to gold clauses.
    spans=p.get('pred_clauses')
    if not isinstance(spans,list): return None
    mapped=[]
    for i in ids:
        candidates=[s for s in spans if s.get('id')==i] if all(isinstance(s,dict) for s in spans) else []
        if len(candidates)!=1: return None
        span=candidates[0]
        found=[c['id'] for c in clauses if c.get('start_char')==span.get('start_char') and c.get('end_char_exclusive')==span.get('end_char_exclusive')]
        if len(found)!=1: return None
        mapped.append(found[0])
    return mapped


def _number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def _cost(p):
    calls=p.get('model_calls')
    if isinstance(calls,list):
        total=0
        for call in calls:
            if not isinstance(call,dict): return None
            if call.get('role')=='judge' or call.get('purpose')=='judge': continue
            value=_first(call,('output_tokens','completion_tokens'))
            if value is None and isinstance(call.get('usage'),dict): value=_first(call['usage'],('output_tokens','completion_tokens'))
            if not _number(value) or int(value)!=value: return None
            total+=value
        return total
    # Explicitly named aggregate refers to all update method calls.
    value=_first(p,('total_output_tokens','update_total_output_tokens'))
    return value if _number(value) and int(value)==value else None


def _span_valid(sample, span, clauses):
    if not isinstance(span,dict): return False
    text=span.get('text'); start=span.get('start_char'); end=span.get('end_char_exclusive')
    clause=clauses.get(span.get('clause_id'),{})
    old=sample.get('old_memory')
    affected=sample.get('gold_affected_ids')
    return (isinstance(text,str) and bool(text) and type(start) is int and type(end) is int
            and isinstance(old,str) and isinstance(affected,list) and 0<=start<end<=len(old)
            and old[start:end]==text
            and type(clause.get('start_char')) is int and type(clause.get('end_char_exclusive')) is int
            and clause['start_char']<=start<end<=clause['end_char_exclusive']
            and span['clause_id'] not in affected)


def evaluate(samples,predictions,judge):
    ids=[]
    for s in samples:
        if not isinstance(s,dict) or not isinstance(s.get('id'),str) or s.get('scenario_type') not in ('A','B','C'): raise ValueError('invalid annotation id or type')
        ids.append(s['id'])
    if len(ids)!=len(set(ids)): raise ValueError('duplicate annotation IDs')
    counts=collections.Counter(_prediction_id(p) for p in predictions if isinstance(p,dict) and _prediction_id(p) is not None)
    duplicates={k for k,v in counts.items() if v>1}
    preds={_prediction_id(p):p for p in predictions if isinstance(p,dict) and _prediction_id(p) not in duplicates}
    results=[]
    for s in samples:
        sid=s['id'];p=preds.get(sid);values={};reasons={}; span_values=[]
        def put(k,v,reason='missing_or_invalid'):
            values[k]=v
            if v is None: reasons[k]=reason
        if p is None:
            for key in METRICS: put(key,None,'duplicate_prediction' if sid in duplicates else 'missing_prediction')
        else:
            qa=s.get('qa_updated') if isinstance(s.get('qa_updated'),dict) else {};answer=_answer(_first(p,('qa_updated','updated_answer','answer_updated','hypothesis')))
            question=qa.get('question'); reference=qa.get('answer')
            if isinstance(answer,str) and isinstance(question,str) and isinstance(reference,str):
                put('token_f1',token_f1(answer,reference))
                result=judge.judge(question,reference,answer)
                put('qa_accuracy',int(result) if type(result) is bool else None,'judge_failure')
            else:
                put('qa_accuracy',None,'missing_updated_answer_or_annotation');put('token_f1',None,'missing_updated_answer_or_annotation')
            put('halumem_official_hallucination_rate',None,'official_qa_key_memory_points_and_original_question_unavailable')
            inv=s.get('qa_invariant') if isinstance(s.get('qa_invariant'),dict) else {};before=_answer(_first(p,('qa_invariant_before','invariant_answer_before','answer_before')));after=_answer(_first(p,('qa_invariant_after','invariant_answer_after','answer_after')))
            if all(isinstance(x,str) for x in (before,inv.get('question'),inv.get('answer'))):
                b=judge.judge(inv['question'],inv['answer'],before)
                if type(b) is not bool: put('forgetting_rate',None,'judge_failure')
                elif not b: put('forgetting_rate',None,'ineligible_before_incorrect')
                elif not isinstance(after,str): put('forgetting_rate',None,'missing_before_or_after_answer')
                else:
                    a=judge.judge(inv['question'],inv['answer'],after)
                    put('forgetting_rate',int(not a) if type(a) is bool else None,'judge_failure')
            else: put('forgetting_rate',None,'missing_before_or_after_answer')
            clauses=s.get('old_clauses') if isinstance(s.get('old_clauses'),list) else []; oldids=[c.get('id') for c in clauses if isinstance(c,dict)]
            if len(oldids)!=len(clauses) or len(set(oldids))!=len(oldids): oldids=[]
            predids=_predicted_scope(p,clauses) if oldids else None
            scores=scope_scores(predids,s.get('gold_affected_ids'),oldids) if predids is not None else None
            for j,k in enumerate(('scope_precision','scope_recall','scope_f1')):put(k,scores[j] if scores is not None else None,'missing_or_misaligned_clause_ids')
            spans=s.get('gold_invariant_spans'); mem=_first(p,('updated_memory','memory_after','new_memory'))
            if mem is None and isinstance(p.get('result'),dict): mem=p['result'].get('memory')
            clause_map={c['id']:c for c in clauses if isinstance(c,dict) and 'id' in c}
            if isinstance(spans,list) and spans and isinstance(mem,str) and all(_span_valid(s,x,clause_map) for x in spans):
                remaining=collections.Counter(); expected=collections.Counter(x['text'] for x in spans)
                for text in expected: remaining[text]=mem.count(text)
                for x in spans:
                    text=x['text']; present=remaining[text]>0; remaining[text]-=int(present);span_values.append(int(present))
                put('invariant_span_retention',sum(span_values)/len(span_values));put('zero_damage_rate',int(all(span_values)))
            else:
                put('invariant_span_retention',None,'missing_memory_or_invalid_spans');put('zero_damage_rate',None,'missing_memory_or_invalid_spans')
            guard=p.get('guard_rejected');put('guard_rejected_rate',int(guard) if type(guard) is bool else None,'missing_guard_status')
            put('output_tokens',_cost(p),'missing_or_incomplete_update_call_tokens')
            elapsed=_first(p,('elapsed_seconds','end_to_end_seconds','latency_seconds'))
            put('elapsed_seconds',elapsed if _number(elapsed) else None,'missing_elapsed_seconds')
        annotated_spans=s.get('gold_invariant_spans')
        results.append({'id':sid,'type':s['scenario_type'],'values':values,'unavailable_reasons':reasons,'span_values':span_values,
                        'span_expected_count':len(annotated_spans) if isinstance(annotated_spans,list) and annotated_spans else 1})
    groups={}
    for group in ('Overall','A','B','C'):
        selected=[r for r in results if group=='Overall' or r['type']==group];out={}
        for key in METRICS:
            usable=[r['values'][key] for r in selected if r['values'][key] is not None]
            if key=='invariant_span_retention': usable=[x for r in selected for x in r['span_values']]
            missing=collections.Counter(r['unavailable_reasons'][key] for r in selected if key in r['unavailable_reasons'])
            if key=='invariant_span_retention':
                missing=collections.Counter()
                for r in selected:
                    if key in r['unavailable_reasons']:
                        missing[r['unavailable_reasons'][key]]+=r['span_expected_count']
            out[key]={'value':sum(usable)/len(usable) if usable else None,'n':len(usable),
                      'n_unavailable':sum(v for reason,v in missing.items() if reason!='ineligible_before_incorrect'),
                      'unavailable_reasons':dict(missing)}
            if key=='forgetting_rate':out[key]['n_ineligible_before_incorrect']=missing.get('ineligible_before_incorrect',0)
        group_samples=[s for s in samples if group=='Overall' or s['scenario_type']==group]
        groups[group]={'sample_count':len(selected),
                       'pending_manual_review':sum(s.get('review_status') in ('待人工复核','pending_manual_review') for s in group_samples),
                       'metrics':out}
    return {'schema_version':1,'groups':groups,'per_sample':results,
       'annotations':{'pending_manual_review':sum(s.get('review_status') in ('待人工复核','pending_manual_review') for s in samples),'total':len(samples)},
       'diagnostics':{'missing_predictions':[x for x in ids if x not in preds and x not in duplicates],
          'duplicate_prediction_ids':sorted(str(x) for x in duplicates),
          'unknown_prediction_ids':sorted(str(x) for x in counts if x not in set(ids)),
          'predictions_without_id':sum(not isinstance(p,dict) or _prediction_id(p) is None for p in predictions)},
       'metric_notes':{'qa_accuracy':'LongMemEval knowledge-update prompt adapted to pilot QA; not an official benchmark score.',
        'halumem_official_hallucination_rate':'Unavailable: pilot QA is not an official HaluMem QA and lacks official key memory points.',
        'invariant_span_retention':'Exact contiguous Unicode text matches in updated memory; n counts spans.',
        'scope':'Macro average per sample; IDs must match annotation IDs or exact offset mappings.',
        'output_tokens':'Sum of logged update-method call output tokens, excluding calls explicitly labeled judge; no estimates.'}}


def _read_jsonl(path):
    with Path(path).open(encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def main():
    root=Path(__file__).resolve().parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id',required=True,help='Directory name under results/')
    parser.add_argument('--dataset',default=str(root/'dataset/memory_update_pilot/pilot.jsonl'))
    parser.add_argument('--config',default=str(root/'eval/config/eval.yaml'))
    parser.add_argument('--judge-mode',choices=['local','external'])
    args=parser.parse_args()
    if Path(args.run_id).name != args.run_id or args.run_id in ('.','..'):parser.error('run-id must be a directory name')
    import yaml
    cfg=yaml.safe_load(Path(args.config).read_text(encoding='utf-8'));mode=args.judge_mode or cfg['judge_mode'];judge_cfg=cfg['judges'][mode]
    run=root/'results'/args.run_id;run.mkdir(parents=True,exist_ok=True);pred_path=run/'predictions.jsonl'
    samples=_read_jsonl(args.dataset);predictions=_read_jsonl(pred_path) if pred_path.is_file() else []
    judge=CachedJudge(run/'judge_cache.jsonl',judge_cfg)
    result=evaluate(samples,predictions,judge);result['run_id']=args.run_id
    resolved_model=judge_cfg.get('model') or os.environ.get(judge_cfg.get('model_env',''), '')
    result['inputs']={'dataset':str(Path(args.dataset).resolve()),
                      'dataset_sha256':hashlib.sha256(Path(args.dataset).read_bytes()).hexdigest(),
                      'predictions':str(pred_path.resolve()),'predictions_file_missing':not pred_path.is_file(),
                      'predictions_sha256':hashlib.sha256(pred_path.read_bytes()).hexdigest() if pred_path.is_file() else None,
                      'judge_mode':mode,'judge_config':{k:v for k,v in judge_cfg.items() if k!='api_key'},
                      'judge_resolved_model':resolved_model or None,
                      'judge_prompt_version':PROMPT_VERSION,'judge_prompt_sha256':hashlib.sha256(PROMPT.encode()).hexdigest(),
                      'judge_cache':str(judge.path.resolve())}
    (run/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'run_id':args.run_id,'samples':len(samples),'predictions':len(predictions),'missing_predictions':len(result['diagnostics']['missing_predictions']),'predictions_file_missing':not pred_path.is_file(),'output':str(run/'metrics.json')},ensure_ascii=False))

if __name__=='__main__':main()
