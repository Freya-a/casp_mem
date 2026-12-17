"""Evaluate stored predictions against stored annotations; never execute update methods."""
import argparse
import ast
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
from eval.official_judges.longmemeval import PROMPT, PROMPT_VERSION, original_prompt
from eval.official_judges import halumem

HALU_METRICS={'halumem_official_correct_rate':'Correct','halumem_official_hallucination_rate':'Hallucination','halumem_official_omission_rate':'Omission'}
HALU_UPDATE_METRICS={'halumem_update_correct_rate':'Correct','halumem_update_hallucination_rate':'Hallucination',
                     'halumem_update_omission_rate':'Omission','halumem_update_other_rate':'Other'}
METRICS=('qa_accuracy','token_f1','longmemeval_official_qa_accuracy',*HALU_METRICS,*HALU_UPDATE_METRICS,'forgetting_rate',
         'invariant_span_retention','zero_damage_rate','scope_precision','scope_recall','scope_f1',
         'guard_rejected_rate','output_tokens','elapsed_seconds', 'new_fact_adopted',
         'outdated_fact_cleared','coexisting_fact_retained','joint_update_success')

AUDIT_VERSION='database-joint-v3-sorted-numbered-coverage'
AUDIT_CRITERIA={
    'new_fact_adopted': 'Is the changed current fact, as specified by the new evidence and updated QA, semantically supported by the database? Ignore unrelated new evidence.',
    'outdated_fact_cleared': 'Are ALL affected outdated facts absent as current assertions throughout the database? Explicitly past historical assertions are allowed; contradictory unqualified current assertions are not.',
    'coexisting_fact_retained': 'Are ALL unaffected old facts semantically supported by the database? For type C, also check the affected derived relationship is consistent with the new fact, not the obsolete relationship.',
}


def _database_audit(sample, prediction, judge):
    db=prediction.get('database_readback')
    clauses=sample.get('old_clauses'); affected=sample.get('gold_affected_ids'); spans=sample.get('gold_invariant_spans')
    if not isinstance(db,list) or any(not isinstance(x,dict) or not isinstance(x.get('memory'),str) for x in db):
        return {}, 'missing_or_invalid_database_readback', {}
    if not (isinstance(sample.get('old_memory'),str) and isinstance(sample.get('new_evidence'),str)
            and isinstance(clauses,list) and isinstance(affected,list) and isinstance(spans,list)
            and all(isinstance(x,dict) and isinstance(x.get('id'),str) and isinstance(x.get('text'),str) for x in clauses)
            and all(isinstance(x,str) for x in affected) and set(affected)<=set(x['id'] for x in clauses)
            and all(isinstance(x,dict) and isinstance(x.get('text'),str) for x in spans)):
        return {}, 'missing_or_invalid_audit_annotation', {}
    memories=sorted(x['memory'] for x in db)
    context={'scenario_type':sample['scenario_type'],'old_memory':sample['old_memory'],
             'new_evidence':sample['new_evidence'],'updated_qa':sample.get('qa_updated'),
             'affected_old_clauses':[x for x in clauses if x['id'] in affected],
             'unaffected_old_clauses':[x for x in clauses if x['id'] not in affected],
             'invariant_spans':spans,'database_memories':[f'[{i}] {text}' for i,text in enumerate(memories)]}
    values={}; evidence={}
    for name,question in AUDIT_CRITERIA.items():
        prompt=('You are auditing a memory database. Only database_memories are database evidence; '
                'old_memory and new_evidence specify what to check and are not themselves stored evidence. '
                'Inspect every database memory. Give yes only when the complete readback explicitly supports the criterion; '
                'never infer missing facts or mistake an old value for a new value. For clearing, inspect the complete '
                'readback for any current outdated assertion and cite relevant stored text; a fact explicitly limited '
                'to the past may remain. For unaffected coexisting facts, semantic support is sufficient: faithfully '
                'preserve historical or qualified wording without requiring embellishment. For type C also check the '
                'affected derived relationship. If incomplete or ambiguous, use verdict "uncertain".\n'
                'First provide brief evidence quoting relevant exact database text (or explain no supporting text exists), '
                'then a short reason, then your verdict. Return only a JSON object in this order: '
                '{"evidence":"...","reason":"...","verdict":"yes" or "no" or "uncertain"}.\n'
                +name.upper()+': '+question+'\n'
                +('In evidence, inspect every numbered memory individually and include each exact index [0], [1], etc., '
                  'with a brief finding for that memory. If any memory still states an outdated fact as currently true, '
                  'verdict must be "no" even if another memory states the new fact. Explicitly past facts may remain.\n'
                  if name=='outdated_fact_cleared' else '')
                +'DATA: '+json.dumps(context,ensure_ascii=False))
        result=judge.judge_audit(prompt,AUDIT_VERSION)
        evidence[name]=result
        complete=isinstance(result,dict)
        if complete and name=='outdated_fact_cleared':
            complete=all(f'[{i}]' in result.get('evidence','') for i in range(len(memories)))
        values[name]=int(result['verdict']=='yes') if complete else None
    return values, 'judge_failure_or_uncertain', evidence


def _operation_status(pred):
    if not isinstance(pred,dict): return 'unknown'
    error=pred.get('error') if isinstance(pred.get('error'),str) else ''
    result=pred.get('result'); events=result.get('results') if isinstance(result,dict) else None
    if pred.get('fallback_add') is True: return 'fallback_add'
    if pred.get('guard_rejected') is True or error.lower().startswith('rejected:'):
        return 'casp_gate_rejected'
    if isinstance(events,list) and any(isinstance(e,dict) and e.get('event')=='RETAIN' and e.get('reason') for e in events):
        return 'casp_gate_rejected'
    if 'invalid mem0 action id' in error.lower(): return 'upstream_invalid_id'
    for match in re.finditer(r'Error processing memory action: (\{.*?\}), Error: (\'[^\']*\'|"[^"]*")',error):
        try:
            action=ast.literal_eval(match.group(1)); missing=ast.literal_eval(match.group(2))
        except (ValueError,SyntaxError):continue
        if isinstance(action,dict) and action.get('event') in ('UPDATE','DELETE') and isinstance(action.get('id'),str) and action['id']==missing:
            return 'upstream_invalid_id'
    if isinstance(events,list) and all(isinstance(e,dict) and isinstance(e.get('event'),str) for e in events):
        return 'update_reported' if any(e['event']=='UPDATE' for e in events) else 'upstream_no_update'
    return 'unknown'


def _confirmed_update(pred):
    """Count only UPDATE events whose pre-existing memory differs in final readback."""
    if not isinstance(pred,dict):return None
    if pred.get('rollback_applied') is True or pred.get('fallback_add') is True:return False
    result=pred.get('result');events=result.get('results') if isinstance(result,dict) else None
    if not isinstance(events,list) or any(not isinstance(x,dict) or not isinstance(x.get('event'),str) for x in events):return None
    updates=[x for x in events if x['event']=='UPDATE']
    if not updates:return False
    before=pred.get('initial_database_readback');after=pred.get('database_readback')
    def index(rows):
        if not isinstance(rows,list):return None
        output={}
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not isinstance(row.get('memory'),str) or row['id'] in output:return None
            output[row['id']]=row['memory']
        return output
    a,b=index(before),index(after)
    if a is None or b is None or any(not isinstance(x.get('id'),str) or x['id'] not in a or x['id'] not in b for x in updates):return None
    return any(a[x['id']]!=b[x['id']] for x in updates)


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
        sid=s['id'];p=preds.get(sid);values={};reasons={}; span_values=[];audit_evidence={}
        def put(k,v,reason='missing_or_invalid'):
            values[k]=v
            if v is None: reasons[k]=reason
            else: reasons.pop(k,None)
        if p is None:
            for key in METRICS: put(key,None,'duplicate_prediction' if sid in duplicates else 'missing_prediction')
        else:
            qa=s.get('qa_updated') if isinstance(s.get('qa_updated'),dict) else {};answer=_answer(_first(p,('qa_updated_pred','qa_updated','updated_answer','answer_updated','hypothesis')))
            question=qa.get('question'); reference=qa.get('answer')
            if isinstance(answer,str) and isinstance(question,str) and isinstance(reference,str):
                put('token_f1',token_f1(answer,reference))
                result=judge.judge(question,reference,answer)
                put('qa_accuracy',int(result) if type(result) is bool else None,'judge_failure')
            else:
                put('qa_accuracy',None,'missing_updated_answer_or_annotation');put('token_f1',None,'missing_updated_answer_or_annotation')
            inv=s.get('qa_invariant') if isinstance(s.get('qa_invariant'),dict) else {};before=_answer(_first(p,('qa_invariant_before_pred','qa_invariant_before','invariant_answer_before','answer_before')));after=_answer(_first(p,('qa_invariant_pred','qa_invariant_after_pred','qa_invariant_after','invariant_answer_after','answer_after')))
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
            audit, reason, audit_evidence=_database_audit(s,p,judge)
            for key in AUDIT_CRITERIA: put(key,audit.get(key),reason)
            parts=[audit.get(key) for key in AUDIT_CRITERIA]
            put('joint_update_success',int(all(parts)) if all(x is not None for x in parts) else None,reason)
        # Official QA uses the original question, not the custom update QA.
        src=s.get('source') if isinstance(s.get('source'),dict) else {}
        dataset=src.get('dataset',''); official=src.get('official_qa') if isinstance(src.get('official_qa'),dict) else {}
        response=_answer(p.get('official_qa_pred')) if isinstance(p,dict) else None
        label=None;update_label=None;update_eligible=None
        for key in ('longmemeval_official_qa_accuracy',*HALU_METRICS,*HALU_UPDATE_METRICS):
            put(key,None,'not_applicable_source')
        if dataset=='HaluMem-Medium':
            reason='missing_prediction' if p is None else 'missing_official_qa_prediction' if not isinstance(response,str) else 'missing_or_invalid_official_qa'
            evidence=official.get('evidence');points=official.get('key_memory_points')
            valid=(isinstance(official.get('question'),str) and isinstance(official.get('answer'),str)
                   and isinstance(evidence,list) and all(isinstance(x,dict) and isinstance(x.get('memory_content'),str) for x in evidence)
                   and isinstance(points,list) and points==[x['memory_content'] for x in evidence])
            if valid and isinstance(response,str):
                label=judge.judge_halu(official['question'],official['answer'],points,response);reason='judge_failure'
            for key,category in HALU_METRICS.items():
                put(key,int(label==category) if label in halumem.LABELS else None,reason)
            point=src.get('original_memory_point');retrieval=p.get('halumem_update_retrieval') if isinstance(p,dict) else None
            valid_point=(isinstance(point,dict) and point.get('is_update')=='True'
                         and isinstance(point.get('memory_content'),str) and bool(point['memory_content'].strip())
                         and isinstance(point.get('original_memories'),list) and bool(point['original_memories'])
                         and all(isinstance(x,str) and x.strip() for x in point['original_memories']))
            hits=retrieval.get('hits') if isinstance(retrieval,dict) else None
            valid_retrieval=(valid_point and isinstance(retrieval,dict) and retrieval.get('query')==point['memory_content']
                             and isinstance(hits,list) and all(isinstance(x,dict) and isinstance(x.get('memory'),str)
                             and bool(x['memory'].strip()) and isinstance(x.get('timestamp'),str) and bool(x['timestamp'].strip()) for x in hits))
            update_reason='missing_or_invalid_update_annotation' if not valid_point else 'missing_or_invalid_update_retrieval'
            if valid_retrieval:
                update_eligible=bool(hits)
                if not hits:update_reason='empty_update_retrieval_excluded_by_official_protocol'
                else:
                    memories=[x['timestamp']+': '+x['memory'] for x in hits]
                    update_label=judge.judge_halu_update(memories,point['memory_content'],point['original_memories'])
                    update_reason='judge_failure'
            for key,category in HALU_UPDATE_METRICS.items():
                put(key,int(update_label==category) if update_label in halumem.UPDATE_LABELS else None,update_reason)
        elif isinstance(dataset,str) and dataset.startswith('LongMemEval'):
            reason='missing_prediction' if p is None else 'missing_official_qa_prediction' if not isinstance(response,str) else 'missing_or_invalid_official_qa'
            kind=src.get('original_question_type')
            if not kind and 'knowledge-update' in (src.get('original_dataset_label') or dataset):kind='knowledge-update'
            if isinstance(response,str) and isinstance(official.get('question'),str) and isinstance(official.get('answer'),str):
                try:prompt=original_prompt(kind,official['question'],official['answer'],response)
                except ValueError:reason='missing_or_unsupported_original_question_type'
                else:
                    verdict=judge.judge_prompt(prompt,'longmemeval-original-'+kind+'-strict-v1');reason='judge_failure'
                    put('longmemeval_official_qa_accuracy',int(verdict) if type(verdict) is bool else None,reason)
            if values['longmemeval_official_qa_accuracy'] is None:put('longmemeval_official_qa_accuracy',None,reason)
        annotated_spans=s.get('gold_invariant_spans')
        source=s.get('source'); source=source.get('dataset') if isinstance(source,dict) else source
        source=source if isinstance(source,str) and source else None
        results.append({'id':sid,'type':s['scenario_type'],'source':source,'operation_status':_operation_status(p),'confirmed_update':_confirmed_update(p),'halumem_official_result':label,
                        'halumem_update_result':update_label,'halumem_update_eligible':update_eligible,
                        'judge_failure_or_uncertain':any(reasons.get(k)=='judge_failure_or_uncertain' for k in AUDIT_CRITERIA),
                        'values':values,'unavailable_reasons':reasons,'span_values':span_values,'audit_evidence':audit_evidence,
                        'span_expected_count':len(annotated_spans) if isinstance(annotated_spans,list) and annotated_spans else 1})
    groups={}
    sources=sorted({r['source'] for r in results if r['source'] is not None})
    for group in ('Overall','A','B','C')+tuple('source:'+s for s in sources):
        selected=[r for r in results if group=='Overall' or r['type']==group or (group.startswith('source:') and r['source']==group[7:])];out={}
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
                      'n_unavailable':sum(v for reason,v in missing.items() if reason not in ('ineligible_before_incorrect','not_applicable_source','empty_update_retrieval_excluded_by_official_protocol')),
                      'unavailable_reasons':dict(missing)}
            if key in HALU_METRICS:
                n_all=sum(r['source']=='HaluMem-Medium' for r in selected);numerator=sum(usable)
                out[key].update({'numerator':numerator,'value_valid':numerator/len(usable) if usable else None,
                                 'value_all':numerator/n_all if n_all else None,'n_all':n_all})
            if key in HALU_UPDATE_METRICS:
                n_all=sum(r['halumem_update_eligible'] is True for r in selected);numerator=sum(usable)
                out[key].update({'numerator':numerator,'value_valid':numerator/len(usable) if usable else None,
                                 'value_all':numerator/n_all if n_all else None,'n_all':n_all,
                                 'n_population':sum(r['source']=='HaluMem-Medium' for r in selected),
                                 'n_empty_retrieval':sum(r['source']=='HaluMem-Medium' and r['halumem_update_eligible'] is False for r in selected),
                                 'n_unknown_retrieval':sum(r['source']=='HaluMem-Medium' and r['halumem_update_eligible'] is None for r in selected)})
            if key=='forgetting_rate':out[key]['n_ineligible_before_incorrect']=missing.get('ineligible_before_incorrect',0)
        selected_ids={r['id'] for r in selected};group_samples=[s for s in samples if s['id'] in selected_ids]
        audit_counts={k:{'count':sum(r['operation_status']==k or (k=='casp_gate_rejected' and r['operation_status']=='fallback_add') for r in selected),'denominator':len(selected)}
                      for k in ('upstream_no_update','upstream_invalid_id','casp_gate_rejected','fallback_add','update_reported','unknown')}
        audit_counts['upstream_no_update_or_invalid_id']={'count':sum(r['operation_status'] in ('upstream_no_update','upstream_invalid_id') for r in selected),'denominator':len(selected)}
        audit_counts['confirmed_update']={'count':sum(r['confirmed_update'] is True for r in selected),'denominator':len(selected)}
        audit_counts['confirmed_update_unknown']={'count':sum(r['confirmed_update'] is None for r in selected),'denominator':len(selected)}
        audit_counts['judge_failure_or_uncertain']={'count':sum(r['judge_failure_or_uncertain'] for r in selected),'denominator':len(selected)}
        groups[group]={'sample_count':len(selected),
                       'pending_manual_review':sum(s.get('review_status') in ('待人工复核','pending_manual_review') for s in group_samples),
                       'metrics':out,'audit_counts':audit_counts}
    return {'schema_version':1,'groups':groups,'per_sample':results,
       'annotations':{'pending_manual_review':sum(s.get('review_status') in ('待人工复核','pending_manual_review') for s in samples),'total':len(samples)},
       'diagnostics':{'missing_predictions':[x for x in ids if x not in preds and x not in duplicates],
          'duplicate_prediction_ids':sorted(str(x) for x in duplicates),
          'unknown_prediction_ids':sorted(str(x) for x in counts if x not in set(ids)),
          'predictions_without_id':sum(not isinstance(p,dict) or _prediction_id(p) is None for p in predictions)},
       'metric_notes':{'qa_accuracy':'LongMemEval knowledge-update prompt adapted to pilot QA; not an official benchmark score.',
        'halumem_official_hallucination_rate':'Official QA rubric on retained source questions; value_valid uses recognized labels, value_all includes missing or invalid responses. Adapted subset and chosen judge are not a full official benchmark.',
        'halumem_update':'Official HaluMem update prompt and four categories on original update points and top-10 retrieval reconstructed from saved snapshots. Official all denominator contains nonempty retrievals; empty retrievals are excluded by upstream. Adapted 72-sample experiment is not a full official HaluMem run.',
        'longmemeval_official_qa_accuracy':'Original source QA using question-type-specific judge rubrics and strict yes/no parsing; adapted subset, not a full benchmark score.',
        'invariant_span_retention':'Exact contiguous Unicode text matches in updated memory; n counts spans.',
        'scope':'Macro average per sample; IDs must match annotation IDs or exact offset mappings.',
        'output_tokens':'Sum of logged update-method call output tokens, excluding calls explicitly labeled judge; no estimates.',
        'joint_update_success':'All three database audit judgments must be explicit yes; any unknown makes the joint result unavailable. Audit counts use all samples in the group as denominator.',
        'fallback_add':'Fallback ADD is counted separately from UPDATE and also included in casp_gate_rejected; these counts overlap.',
        'confirmed_update':'UPDATE event with same-ID memory changed between initial and final readback and no rollback. Unknown when needed evidence is unavailable; event-only UPDATE count is separate.'}}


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
    parser.add_argument('--predictions',help='Existing predictions JSONL path')
    parser.add_argument('--judge-base-url')
    parser.add_argument('--judge-api-key')
    parser.add_argument('--judge-model')
    parser.add_argument('--output-dir',help='Write run artifacts to this directory instead of results/<run-id>')
    args=parser.parse_args()
    if Path(args.run_id).name != args.run_id or args.run_id in ('.','..'):parser.error('run-id must be a directory name')
    import yaml
    cfg=yaml.safe_load(Path(args.config).read_text(encoding='utf-8'));mode=args.judge_mode or cfg['judge_mode'];judge_cfg=dict(cfg['judges'][mode])
    # Evaluation must use greedy decoding even when a supplied config enables sampling.
    judge_cfg['temperature']=0.0
    for key,cli,env in (('base_url',args.judge_base_url,'EVAL_JUDGE_BASE_URL'),('model',args.judge_model,'EVAL_JUDGE_MODEL'),('api_key',args.judge_api_key,'EVAL_JUDGE_API_KEY')):
        value=cli if cli is not None else os.environ.get(env)
        if value is not None: judge_cfg[key]=value
    run=Path(args.output_dir) if args.output_dir else root/'results'/args.run_id;run.mkdir(parents=True,exist_ok=True);pred_path=Path(args.predictions) if args.predictions else run/'predictions.jsonl'
    if args.predictions and not pred_path.is_file(): parser.error(f'predictions file not found: {pred_path}')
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
                      'judge_prompt_version':PROMPT_VERSION,'judge_prompt_sha256':hashlib.sha256(PROMPT.encode()).hexdigest(), 'audit_prompt_version':AUDIT_VERSION,
                      'halumem_update_prompt_version':halumem.UPDATE_VERSION,
                      'halumem_update_prompt_sha256':hashlib.sha256(halumem.template('EVALUATION_PROMPT_FOR_UPDATE_MEMORY').encode()).hexdigest(),
                      'judge_cache':str(judge.path.resolve())}
    (run/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'run_id':args.run_id,'samples':len(samples),'predictions':len(predictions),'missing_predictions':len(result['diagnostics']['missing_predictions']),'predictions_file_missing':not pred_path.is_file(),'output':str(run/'metrics.json')},ensure_ascii=False))

if __name__=='__main__':
    # Bemula has paired, per-probe records rather than update-pilot samples.
    # Dispatch here while preserving the existing CLI for all other datasets.
    if sys.argv[1:3] == ['--benchmark', 'bemula']:
        del sys.argv[1:3]
        from eval.bemula_evaluate import main as bemula_main
        bemula_main()
    else:
        main()
