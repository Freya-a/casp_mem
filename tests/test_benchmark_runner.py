import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from scripts.run_benchmark import run_sample, run_dataset, scope_from_result, token_total


def test_benchmark_casp_client_uses_historical_900_second_timeout():
    from openai import OpenAI
    from scripts.run_benchmark import configure_casp_client
    client=OpenAI(base_url='http://127.0.0.1:18888/v1',api_key='local-only',timeout=120)
    adapter=SimpleNamespace(pipeline=SimpleNamespace(llm=SimpleNamespace(client=client)))
    configure_casp_client(adapter)
    assert adapter.pipeline.llm.client.timeout==900
    assert str(adapter.pipeline.llm.client.base_url)=='http://127.0.0.1:18888/v1/'


def row(sid='one', source='HaluMem-Medium'):
    return {'id':sid,'old_memory':'Old fact. Keep fact.','new_evidence':'New fact.',
     'source':{'dataset':source,'official_qa':{'question':'official?','answer':'source'}},
     'qa_updated':{'question':'updated?','answer':'new'},'qa_invariant':{'question':'keep?','answer':'keep'},
     'old_clauses':[{'id':'c1','start_char':0,'end_char_exclusive':9,'text':'Old fact.'},{'id':'c2','start_char':10,'end_char_exclusive':20,'text':'Keep fact.'}],
     'gold_affected_ids':['c1']}

class Backend:
    def __init__(self,fail_once=False):self.users={};self.calls=[];self.fail_once=fail_once
    def seed(self,old,uid):self.calls.append(('seed',uid));self.users[uid]=[{'id':'seed','memory':old}]
    def read(self,uid):self.calls.append(('read',uid));return self.users[uid]
    def search(self,q,uid):self.calls.append(('search',q,uid));return self.users[uid]
    def answer(self,q,hits):self.calls.append(('answer',q));return 'generated:'+q
    def snapshot(self,uid):
        import copy
        return copy.deepcopy(self.users[uid])
    def restore(self,uid,snapshot):
        import copy
        self.users[uid]=copy.deepcopy(snapshot)
    def update(self,evidence,uid):
        self.calls.append(('update',uid))
        if self.fail_once:self.fail_once=False;raise RuntimeError('simulated failure')
        self.users[uid]=[{'id':'seed','memory':'New fact. Keep fact.'}]
        return {'result':{'results':[{'event':'UPDATE','id':'seed','patches':[{'span_id':0}]}]},'model_calls':[{'output_tokens':4},{'output_tokens':6}],'guard_rejected':False}


def test_complete_case_uses_retrieval_before_and_after_and_source_question():
    b=Backend();r=run_sample(row(), 'casp', b, 'unique')
    assert r['status']=='success'
    assert [x[:2] for x in b.calls if x[0] in ('search','update')]==[('search','keep?'),('update','unique'),('search','updated?'),('search','keep?'),('search','official?')]
    assert r['qa_invariant_before_pred']=='generated:keep?' and r['qa_invariant_after_pred']=='generated:keep?'
    assert r['official_qa_pred']=='generated:official?' and r['qa_updated_pred']=='generated:updated?'
    assert r['database_readback'][0]['memory']=='New fact. Keep fact.' and r['total_output_tokens']==10
    assert r['elapsed_seconds']>=0 and r['latency_ms']==pytest.approx(r['elapsed_seconds']*1000)
    assert r['guard_rejected'] is False


def test_mem0_guard_unavailable_and_long_official_question_also_asked():
    b=Backend();r=run_sample(row(source='LongMemEval'),'mem0',b,'unique')
    assert r['status']=='success' and r['guard_rejected'] is None and r['official_qa_pred']=='generated:official?'
    assert r['pred_affected_ids'] is None


def test_token_usage_missing_is_not_fabricated():
    assert token_total([{'output_tokens':3},{'output_tokens':None}]) is None
    assert token_total([{'output_tokens':3},{'output_tokens':0}])==3


def test_scope_uses_patch_offsets_only_and_never_gold():
    s=row();result={'results':[{'event':'UPDATE','id':'seed','patches':[{'span_id':0}]}]}
    # The segmenter maps span 0 to [0,9), the first real clause.
    assert scope_from_result(s,result,'seed')==(['c1'],None)
    s['gold_affected_ids']=['c2']
    assert scope_from_result(s,result,'seed')==(['c1'],None)
    s['old_clauses'][0]['end_char_exclusive']=8
    assert scope_from_result(s,result,'seed')[0] is None
    assert scope_from_result(s,{'results':[{'event':'UPDATE','id':'other','patches':[{'span_id':0}]}]},'seed')[0] is None


def test_resume_retries_failures_with_fresh_user_and_never_duplicates(tmp_path):
    b=Backend(fail_once=True);rows=[row('one'),row('two')];spec={'dataset_sha256':'hash','method':'casp','config_sha256':'cfg'}
    run_dataset(rows,'casp',tmp_path,b,spec)
    out=[json.loads(x) for x in (tmp_path/'predictions.jsonl').read_text().splitlines()]
    assert len(out)==2 and out[0]['status']=='failed' and out[1]['status']=='success'
    run_dataset(rows,'casp',tmp_path,b,spec)
    out=[json.loads(x) for x in (tmp_path/'predictions.jsonl').read_text().splitlines()]
    assert len(out)==2 and all(x['status']=='success' for x in out)
    ids=[x[1] for x in b.calls if x[0]=='seed']
    assert len(ids)==3 and len(set(ids))==3
    before=len(b.calls);run_dataset(rows,'casp',tmp_path,b,spec);assert len(b.calls)==before
    with pytest.raises(ValueError,match='manifest'):run_dataset(rows,'mem0',tmp_path,b,{**spec,'method':'mem0'})


def test_guard_retain_is_a_rejection_and_partial_reject_keeps_completed():
    from scripts.run_benchmark import RealBackend
    from casp_mem.pipeline import Rejected
    from casp_mem.integration.mem0_adapter import PartialBatchError
    b=RealBackend.__new__(RealBackend);b._usage=None;b.method='casp'
    class Adapter:
        def add(self,*a,**k):return {'results':[{'event':'RETAIN','reason':'protected'}]}
    b.adapter=Adapter(); assert b.update('e','u')['guard_rejected'] is True
    class Partial:
        def add(self,*a,**k):raise PartialBatchError([{'event':'ADD','id':'x'}],Rejected('unsafe'))
    b.adapter=Partial();out=b.update('e','u')
    assert out['guard_rejected'] is True and out['result']['results'][0]['event']=='ADD'


def test_mem0_logged_error_is_not_success():
    import logging
    from scripts.run_benchmark import RealBackend, UpdateFailure
    b=RealBackend.__new__(RealBackend);b._usage=None;b.method='mem0';b.adapter=None
    class Memory:
        def add(self,*args,**kwargs):logging.getLogger('mem0.memory.main').error('simulated swallowed failure');return {'results':[]}
    b.memory=Memory()
    with pytest.raises(UpdateFailure,match='simulated swallowed failure'):b.update('e','u')


def test_truncated_model_output_is_rejected_and_usage_preserved():
    from scripts.run_benchmark import RealBackend
    b=RealBackend.__new__(RealBackend);b._usage=[]
    def create(**kwargs):return SimpleNamespace(choices=[SimpleNamespace(finish_reason='length')],usage=SimpleNamespace(completion_tokens=7))
    client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    b.instrument(client)
    with pytest.raises(ValueError,match='truncated'):client.chat.completions.create()
    assert b._usage==[{'output_tokens':7,'status':'truncated'}]


def test_failed_update_keeps_actual_call_usage():
    from scripts.run_benchmark import UpdateFailure
    b=Backend()
    def fail(evidence,uid):raise UpdateFailure('fail after a call',[{'output_tokens':9}])
    b.update=fail;rec=run_sample(row(),'casp',b,'user')
    assert rec['status']=='failed' and rec['failed_phase']=='update'
    assert rec['model_calls']==[{'output_tokens':9}] and rec['total_output_tokens']==9


def test_resume_after_qa_failure_uses_clean_user(tmp_path):
    b=Backend();orig=b.answer
    def bad_once(q,hits):
        b.answer=orig
        raise ValueError('invalid answer')
    b.answer=bad_once;spec={'dataset_sha256':'hash','method':'casp','config_sha256':'cfg'}
    run_dataset([row()],'casp',tmp_path,b,spec)
    run_dataset([row()],'casp',tmp_path,b,spec)
    seeds=[x[1] for x in b.calls if x[0]=='seed']
    assert len(seeds)==2 and seeds[0]!=seeds[1]
    assert len([json.loads(x) for x in (tmp_path/'attempts.jsonl').read_text().splitlines()])==2


def test_output_lock_covers_lazy_backend_initialization(tmp_path):
    import fcntl
    lock=tmp_path/'.run.lock';lock.touch();initialized=[]
    def factory():initialized.append(True);return Backend()
    with lock.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(RuntimeError,match='already in use'):
            run_dataset([row()],'casp',tmp_path,factory,{'method':'casp'})
    assert initialized==[]


def test_already_complete_resume_does_not_initialize_backend(tmp_path):
    spec={'method':'casp'};run_dataset([row()],'casp',tmp_path,Backend(),spec)
    def factory():raise AssertionError('completed run must not initialize services')
    run_dataset([row()],'casp',tmp_path,factory,spec)


def test_real_backend_qa_contains_only_retrieved_memory_no_reference():
    from scripts.run_benchmark import RealBackend
    captured=[]
    def create(**kw):
        captured.append(kw)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='answer'))])
    b=RealBackend.__new__(RealBackend);b.model='mock';b.llm=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert b.answer('question?',[{'memory':'retrieved'}])=='answer'
    assert 'retrieved' in captured[0]['messages'][1]['content']
    assert 'official point' not in captured[0]['messages'][1]['content']


def test_prediction_from_runner_is_evaluator_compatible(tmp_path):
    from eval.evaluate import evaluate
    from eval.judge_client import CachedJudge
    s=row();s['scenario_type']='A';s['gold_invariant_spans']=[{'clause_id':'c2','text':'Keep fact.','start_char':10,'end_char_exclusive':20}]
    s['source']['official_qa'].update(evidence=[{'memory_content':'point'}],key_memory_points=['point'])
    record=run_sample(s,'casp',Backend(),'user')
    def judge(prompt):
        if '# Information for Evaluation' in prompt:return '```json\n{"evaluation_result":"Correct"}\n```'
        if 'database_memories' in prompt:return json.dumps({'evidence':'[0] mock','reason':'mock','verdict':'yes'})
        return 'yes'
    result=evaluate([s],[record],CachedJudge(tmp_path/'cache',{'mode':'mock'},judge))
    metrics=result['groups']['Overall']['metrics']
    for metric in ('qa_accuracy','forgetting_rate','invariant_span_retention','scope_f1','joint_update_success','output_tokens','elapsed_seconds','halumem_official_correct_rate'):
        assert metrics[metric]['n']==1,(metric,metrics[metric])


def test_scope_maps_actual_span_with_only_boundary_whitespace_removed():
    s=row();result={'results':[{'event':'UPDATE','id':'seed','patches':[{'span_id':1}]}]}
    assert scope_from_result(s,result,'seed')==(['c2'],None)
    from eval.evaluate import scope_scores
    assert scope_scores(['c2'],s['gold_affected_ids'],['c1','c2'])==(0,0,0)


def test_answer_must_be_nonempty_before_committing_checkpoint():
    b=Backend();b.answer=lambda *args:''
    result=run_sample(row(),'casp',b,'user')
    assert result['status']=='failed' and result['failed_phase']=='qa_invariant_before'


def test_failed_partial_update_preserves_actions_and_readback():
    from scripts.run_benchmark import UpdateFailure
    b=Backend()
    def partial(evidence,uid):
        b.users[uid]=[{'id':'seed','memory':'Partially updated.'}]
        raise UpdateFailure('partial failure',[{'output_tokens':7}],completed_actions=[{'event':'UPDATE','id':'seed'}])
    b.update=partial;rec=run_sample(row(),'casp',b,'u')
    assert rec['status']=='failed' and rec['failed_phase']=='update'
    assert rec['completed_actions']==[{'event':'UPDATE','id':'seed'}]
    assert rec['database_readback'][0]['memory']=='Partially updated.'
    assert rec['total_output_tokens']==7


@pytest.mark.parametrize('failure', ['invalid_id', 'guard'])
def test_recoverable_update_failure_restores_memory_and_collects_all_qa(failure):
    from scripts.run_benchmark import UpdateFailure
    b=Backend()
    def update(evidence,uid):
        b.users[uid]=[{'id':'seed','memory':'partially changed'}, {'id':'extra','memory':'extra'}]
        if failure=='invalid_id':
            raise UpdateFailure("invalid Mem0 action id '3'",[{'output_tokens':5}], completed_actions=[{'event':'ADD'}])
        return {'guard_rejected':True,'model_calls':[{'output_tokens':5}], 'result':{'results':[{'event':'RETAIN','reason':'guard'}]}}
    b.update=update
    r=run_sample(row(), 'casp', b, 'u')
    assert r['status']=='failed' and r['failed_phase']=='update'
    assert r['database_readback']==[{'id':'seed','memory':'Old fact. Keep fact.'}]
    assert r['qa_updated_pred']=='generated:updated?' and r['qa_invariant_after_pred']=='generated:keep?'
    assert r['official_qa_pred']=='generated:official?' and r['total_output_tokens']==5


def test_completed_fallback_is_not_rolled_back_and_is_resumable(tmp_path):
    b=Backend()
    def update(evidence,uid):
        b.users[uid].append({'id':'new','memory':evidence})
        return {'guard_rejected':True,'fallback_add':True,'model_calls':[{'output_tokens':5}],
                'result':{'fallback_add':True,'guard_rejected':True,'guard_reason':'uncertain',
                          'results':[{'event':'ADD','id':'new','memory':evidence,'fallback_add':True}]}}
    b.update=update
    spec={'method':'casp'}
    records=run_dataset([row()],'casp',tmp_path,b,spec)
    assert records[0]['status']=='success' and records[0]['fallback_add'] is True
    assert records[0]['guard_rejected'] is True and not records[0].get('rollback_applied')
    assert len(records[0]['database_readback'])==2
    before=len(b.calls);run_dataset([row()],'casp',tmp_path,b,spec);assert len(b.calls)==before


def test_real_backend_recognizes_fallback_even_without_retain_event():
    from scripts.run_benchmark import RealBackend
    b=RealBackend.__new__(RealBackend);b._usage=None;b.method='casp'
    b.adapter=type('Adapter',(),{'add':lambda self,*a,**k:{'fallback_add':True,'guard_rejected':True,'results':[{'event':'ADD','fallback_add':True}]}})()
    outcome=b.update('e','u')
    assert outcome['fallback_add'] is True and outcome['guard_rejected'] is True


def test_unrelated_mem0_key_error_does_not_trigger_invalid_id_rollback():
    from scripts.run_benchmark import UpdateFailure
    b=Backend()
    def update(evidence,uid):
        b.users[uid]=[{'id':'seed','memory':'partial'}]
        raise UpdateFailure("Error processing memory action: {'id': '3', 'event': 'UPDATE'}, Error: 'other'",[])
    b.update=update
    r=run_sample(row(),'mem0',b,'u')
    assert r['status']=='failed' and not r.get('rollback_applied')
    assert r['database_readback'][0]['memory']=='partial'


def test_qdrant_snapshot_restores_partial_writes_without_touching_other_users():
    from qdrant_client import QdrantClient, models
    from scripts.run_benchmark import RealBackend
    client=QdrantClient(':memory:')
    client.create_collection('memory', vectors_config=models.VectorParams(size=2,distance=models.Distance.COSINE))
    a='00000000-0000-0000-0000-000000000001'; b='00000000-0000-0000-0000-000000000002'; c='00000000-0000-0000-0000-000000000003'
    client.upsert('memory',[models.PointStruct(id=a,vector=[1,0],payload={'user_id':'u','data':'old'}),models.PointStruct(id=b,vector=[0,1],payload={'user_id':'other','data':'safe'})])
    backend=RealBackend.__new__(RealBackend);backend.memory=SimpleNamespace(vector_store=SimpleNamespace(client=client,collection_name='memory'));backend.adapter=None
    snapshot=backend.snapshot('u')
    client.upsert('memory',[models.PointStruct(id=a,vector=[0,1],payload={'user_id':'u','data':'changed'}),models.PointStruct(id=c,vector=[1,0],payload={'user_id':'u','data':'extra'})])
    backend.restore('u',snapshot)
    points=client.retrieve('memory',[a,b,c],with_payload=True,with_vectors=True)
    assert {p.id:p.payload['data'] for p in points}=={a:'old',b:'safe'}
    assert next(p for p in points if p.id==a).vector==pytest.approx([1,0])


def test_failed_update_readback_failure_is_visible():
    from scripts.run_benchmark import UpdateFailure
    b=Backend();original=b.read
    def broken(evidence,uid):
        b.read=lambda uid: (_ for _ in ()).throw(OSError('cannot read'))
        raise UpdateFailure('update failed',[])
    b.update=broken;rec=run_sample(row(),'casp',b,'u')
    assert rec['status']=='failed' and rec['error']=='update failed'
    assert rec['readback_error_type']=='OSError' and rec['readback_error']=='cannot read'


def test_non_guard_partial_batch_error_preserves_completed_actions():
    from casp_mem.integration.mem0_adapter import PartialBatchError
    from scripts.run_benchmark import RealBackend,UpdateFailure
    b=RealBackend.__new__(RealBackend);b._usage=None;b.method='casp'
    class Adapter:
        def add(self,*a,**k):raise PartialBatchError([{'event':'ADD','id':'x'}],RuntimeError('write failed'))
    b.adapter=Adapter()
    with pytest.raises(UpdateFailure) as exc:b.update('e','u')
    assert exc.value.completed_actions==[{'event':'ADD','id':'x'}]


def test_swallowed_mem0_error_preserves_returned_partial_actions():
    import logging
    from scripts.run_benchmark import RealBackend,UpdateFailure
    b=RealBackend.__new__(RealBackend);b._usage=None;b.method='mem0';b.adapter=None
    class Memory:
        def add(self,*args,**kwargs):
            logging.getLogger('mem0.memory.main').error('one action failed')
            return {'results':[{'event':'ADD','id':'already-written'}]}
    b.memory=Memory()
    with pytest.raises(UpdateFailure) as exc:b.update('e','u')
    assert exc.value.completed_actions==[{'event':'ADD','id':'already-written'}]


