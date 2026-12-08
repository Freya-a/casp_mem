import json
from eval.evaluate import evaluate
from eval.judge_client import CachedJudge


def sample(sid):
    return {'id':sid,'scenario_type':'A','source':{'dataset':'HaluMem-Medium',
        'original_memory_point':{'is_update':'True','memory_content':'Target '+sid,
                                 'original_memories':['Original '+sid]}},
        'old_memory':'old','new_evidence':'new'}


def prediction(sid,hits):
    return {'id':sid,'halumem_update_retrieval':{'query':'Target '+sid,'hits':hits}}


def test_official_update_prompt_four_labels_and_eligible_denominators(tmp_path):
    samples=[sample(x) for x in ('a','b','c','d','empty')]
    predictions=[prediction(x,[{'memory':'retrieved '+x,'timestamp':'2026-01-01'}]) for x in ('a','b','c','d')]+[prediction('empty',[])]
    labels={'a':'Correct','b':'Hallucination','c':'Omission','d':'Other'}
    def transport(prompt):
        assert 'Original Memory Content' in prompt and 'Target Memory for Update' in prompt
        name=next(x for x in labels if 'Target '+x+'\n' in prompt)
        assert '2026-01-01: retrieved '+name in prompt and 'Original '+name in prompt
        return '```json\n'+json.dumps({'reason':'checked','evaluation_result':labels[name]})+'\n```'
    result=evaluate(samples,predictions,CachedJudge(tmp_path/'cache',{'mode':'mock'},transport))
    metrics=result['groups']['source:HaluMem-Medium']['metrics']
    for suffix in ('correct','hallucination','omission','other'):
        x=metrics['halumem_update_'+suffix+'_rate']
        assert x['numerator']==1 and x['n']==4 and x['n_all']==4
        assert x['n_population']==5 and x['n_empty_retrieval']==1
        assert x['value_valid']==x['value_all']==0.25
    assert [x['halumem_update_result'] for x in result['per_sample']]==['Correct','Hallucination','Omission','Other',None]


def test_update_rejects_missing_or_mismatched_retrieval_without_judging(tmp_path):
    samples=[sample('a'),sample('b')]
    bad=prediction('b',[{'memory':'result','timestamp':'t'}]);bad['halumem_update_retrieval']['query']='wrong'
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p: (_ for _ in ()).throw(AssertionError('unexpected judge call')))
    metrics=evaluate(samples,[{'id':'a'},bad],judge)['groups']['Overall']['metrics']
    x=metrics['halumem_update_correct_rate']
    assert x['n']==0 and x['n_all']==0 and x['n_population']==2
    assert x['unavailable_reasons']=={'missing_or_invalid_update_retrieval':2}


def test_update_judge_failure_stays_in_official_all_denominator(tmp_path):
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'bad json')
    result=evaluate([sample('a')],[prediction('a',[{'memory':'retrieved','timestamp':'t'}])],judge)
    m=result['groups']['Overall']['metrics']['halumem_update_correct_rate']
    assert m['n']==0 and m['n_all']==1 and m['n_unavailable']==1
    assert m['value_valid'] is None and m['value_all']==0 and m['unavailable_reasons']=={'judge_failure':1}


def test_update_judge_cache_retains_other_and_retries_invalid_format(tmp_path):
    calls=[]
    def transport(prompt):
        calls.append(prompt)
        return 'not-json' if len(calls)==1 else '```json\n{"evaluation_result":"Other"}\n```'
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},transport)
    assert judge.judge_halu_update(['timestamp: memory'],'target',['old']) is None
    assert judge.judge_halu_update(['timestamp: memory'],'target',['old'])=='Other'
    replay=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p: (_ for _ in ()).throw(AssertionError('cache missed')))
    assert replay.judge_halu_update(['timestamp: memory'],'target',['old'])=='Other'
    assert len(calls)==2


def test_recovery_uses_official_target_query_top10_and_snapshot_timestamps():
    from scripts.recover_halumem_update_retrieval import attach_retrieval
    row=sample('a');p={'sample_id':'a','user_id':'u','database_readback':[{'id':'m','memory':'saved','created_at':'timestamp'}]}
    class Backend:
        def read(self,uid):assert uid=='u';return [{'id':'m','memory':'saved','created_at':'timestamp'}]
        def search_update(self,query,uid):
            assert (query,uid)==('Target a','u')
            return [{'id':'m','memory':'saved','score':.9}]
    out=attach_retrieval(row,p,Backend())
    assert out['halumem_update_retrieval']=={'query':'Target a','hits':[{'id':'m','memory':'saved','timestamp':'timestamp'}]}
    assert 'halumem_update_retrieval' not in p


def test_recovery_refuses_snapshot_drift_or_foreign_search_results():
    from scripts.recover_halumem_update_retrieval import attach_retrieval
    import pytest
    row=sample('a');p={'sample_id':'a','user_id':'u','database_readback':[{'id':'m','memory':'saved','created_at':'timestamp'}]}
    class Drift:
        def read(self,uid):return [{'id':'m','memory':'changed','created_at':'timestamp'}]
    with pytest.raises(ValueError,match='snapshot'):attach_retrieval(row,p,Drift())
    class Foreign:
        def read(self,uid):return p['database_readback']
        def search_update(self,query,uid):return [{'id':'other','memory':'foreign'}]
    with pytest.raises(ValueError,match='outside'):attach_retrieval(row,p,Foreign())


def test_update_retrieval_limits_both_methods_to_ten():
    from scripts.run_benchmark import RealBackend
    from types import SimpleNamespace
    seen=[];backend=RealBackend.__new__(RealBackend)
    backend.adapter=SimpleNamespace(search=lambda q,**kw:seen.append((q,kw)) or [])
    assert backend.search_update('target','u')==[]
    backend.adapter=None
    backend.memory=SimpleNamespace(search=lambda q,**kw:seen.append((q,kw)) or {'results':[]})
    assert backend.search_update('target','u')==[]
    assert seen==[('target',{'user_id':'u','limit':10}),('target',{'user_id':'u','limit':10})]


def test_report_exports_update_population_and_empty_retrieval_denominators(tmp_path):
    import csv
    from eval.report import generate_reports
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'```json\n{"evaluation_result":"Correct"}\n```')
    samples=[sample('a'),sample('empty')]
    predictions=[prediction('a',[{'memory':'retrieved','timestamp':'t'}]),prediction('empty',[])]
    result=evaluate(samples,predictions,judge);result['run_id']='test'
    path=tmp_path/'metrics.json';path.write_text(json.dumps(result))
    generate_reports([path],tmp_path/'report.csv',tmp_path/'report.md')
    rows=list(csv.DictReader((tmp_path/'report.csv').open()))
    row=next(x for x in rows if x['group']=='Overall' and x['metric']=='halumem_update_correct_rate')
    assert row['n']=='1' and row['n_all']=='1' and row['n_population']=='2' and row['n_empty_retrieval']=='1'
