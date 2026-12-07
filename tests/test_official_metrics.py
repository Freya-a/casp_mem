import json
from pathlib import Path
from eval.evaluate import evaluate
from eval.judge_client import CachedJudge


def sample(sid,source,typ='A',qtype='knowledge-update'):
    old='Old fact. Keep fact.'
    return {'id':sid,'scenario_type':typ,'old_memory':old,'new_evidence':'New fact.',
      'source':{'dataset':source,'original_question_type':qtype,'official_qa':{'question':'Official '+sid+'?','answer':'official answer','evidence':[{'memory_content':'official point','memory_type':'x'}] if source=='HaluMem-Medium' else None,'key_memory_points':['official point'] if source=='HaluMem-Medium' else None}},
      'old_clauses':[{'id':'c1','text':'Old fact.','start_char':0,'end_char_exclusive':9},{'id':'c2','text':'Keep fact.','start_char':10,'end_char_exclusive':20}],
      'gold_affected_ids':['c1'],'gold_invariant_spans':[{'clause_id':'c2','text':'Keep fact.','start_char':10,'end_char_exclusive':20}],
      'qa_updated':{'question':'Custom updated?','answer':'new'},'qa_invariant':{'question':'Custom invariant?','answer':'keep'}}


def test_halu_official_labels_valid_and_all_denominators(tmp_path):
    samples=[sample('h1','HaluMem-Medium'),sample('h2','HaluMem-Medium'),sample('h3','HaluMem-Medium'),sample('h4','HaluMem-Medium'),sample('l1','LongMemEval')]
    predictions=[{'id':'h1','official_qa_pred':'hallucinate'}, {'id':'h2','official_qa_pred':'correct'}, {'id':'h3','official_qa_pred':'bad-output'}, {'id':'l1','official_qa_pred':'official answer'}]
    def transport(prompt):
        if 'Key Memory Points' in prompt:
            assert 'official point' in prompt and 'Official h' in prompt
            if 'hallucinate' in prompt:return '```json\n{"evaluation_result":"Hallucination"}\n```'
            if 'bad-output' in prompt:return 'not json'
            return '```json\n{"evaluation_result":"Correct"}\n```'
        return 'yes'
    result=evaluate(samples,predictions,CachedJudge(tmp_path/'cache',{'mode':'mock'},transport))
    m=result['groups']['source:HaluMem-Medium']['metrics']['halumem_official_hallucination_rate']
    assert m['value']==0.5 and m['value_valid']==0.5 and m['value_all']==0.25
    assert m['n']==2 and m['n_all']==4 and m['n_unavailable']==2
    assert result['groups']['Overall']['metrics']['halumem_official_hallucination_rate']['n_all']==4
    assert result['per_sample'][0]['halumem_official_result']=='Hallucination'


def test_official_qa_never_reuses_custom_qa_prediction(tmp_path):
    row=sample('h1','HaluMem-Medium')
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'yes')
    result=evaluate([row],[{'id':'h1','qa_updated_pred':'official answer'}],judge)
    metric=result['groups']['Overall']['metrics']['halumem_official_hallucination_rate']
    assert metric['value'] is None and metric['n_all']==1
    assert metric['unavailable_reasons']['missing_official_qa_prediction']==1


def test_long_official_uses_original_question_and_question_type(tmp_path):
    s=sample('l1','LongMemEval',qtype='temporal-reasoning');seen=[]
    def transport(prompt):seen.append(prompt);return 'yes'
    result=evaluate([s],[{'id':'l1','official_qa_pred':'official answer'}],CachedJudge(tmp_path/'cache',{'mode':'mock'},transport))
    m=result['groups']['source:LongMemEval']['metrics']['longmemeval_official_qa_accuracy']
    assert m['value']==1 and m['n']==1
    assert any('Official l1?' in p and 'off-by-one' in p for p in seen)
    assert all('Custom updated?' not in p for p in seen)


def test_halu_cache_persists_label_and_invalid_response_retries(tmp_path):
    calls=[]
    def transport(prompt):
        calls.append(prompt)
        return 'not json' if len(calls)==1 else '```json\n{"evaluation_result":"Omission"}\n```'
    path=tmp_path/'cache';judge=CachedJudge(path,{'mode':'mock'},transport)
    assert judge.judge_halu('Q','A',['point'],'R') is None
    assert judge.judge_halu('Q','A',['point'],'R')=='Omission'
    other=CachedJudge(path,{'mode':'mock'},lambda p: (_ for _ in ()).throw(AssertionError('cache missed')))
    assert other.judge_halu('Q','A',['point'],'R')=='Omission'
    assert len(calls)==2


def test_halu_rejects_evidence_point_mismatch_without_calling_judge(tmp_path):
    row=sample('h1','HaluMem-Medium')
    row['source']['official_qa']['key_memory_points']=['altered']
    def no_calls(prompt):raise AssertionError('invalid evidence must not be judged')
    result=evaluate([row],[{'id':'h1','official_qa_pred':'answer'}],CachedJudge(tmp_path/'cache',{'mode':'mock'},no_calls))
    m=result['groups']['Overall']['metrics']['halumem_official_correct_rate']
    assert m['value_valid'] is None and m['value_all']==0 and m['n_all']==1
    assert m['unavailable_reasons']=={'missing_or_invalid_official_qa':1}


def test_halu_all_three_labels_and_other_source_exclusion(tmp_path):
    rows=[sample('h1','HaluMem-Medium'),sample('h2','HaluMem-Medium'),sample('h3','HaluMem-Medium'),sample('l','LongMemEval')]
    predictions=[{'id':k,'official_qa_pred':v} for k,v in [('h1','Correct'),('h2','Hallucination'),('h3','Omission')]]
    def transport(prompt):
        response=prompt.split('* **Memory System Response:**',1)[1].split('# Output Requirements',1)[0]
        label=next(x for x in ('Correct','Hallucination','Omission') if x in response)
        return '```json\n'+json.dumps({'evaluation_result':label})+'\n```'
    result=evaluate(rows,predictions,CachedJudge(tmp_path/'cache',{'mode':'mock'},transport))
    for name in ('correct','hallucination','omission'):
        metric=result['groups']['Overall']['metrics']['halumem_official_'+name+'_rate']
        assert metric['n']==3 and metric['n_all']==3 and metric['numerator']==1
        assert metric['value_valid']==metric['value_all']==1/3


def test_official_halu_accepts_empty_evidence_when_points_match(tmp_path):
    row=sample('h1','HaluMem-Medium')
    row['source']['official_qa'].update(evidence=[],key_memory_points=[])
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'```json\n{"evaluation_result":"Omission"}\n```')
    result=evaluate([row],[{'id':'h1','official_qa_pred':'unknown'}],judge)
    metric=result['groups']['Overall']['metrics']['halumem_official_omission_rate']
    assert metric['value_valid']==1 and metric['n_all']==1
