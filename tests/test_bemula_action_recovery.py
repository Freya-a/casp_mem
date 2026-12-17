"""CPU contracts for independently recoverable Bemula actions and diagnostics."""
import json
from types import SimpleNamespace

import pytest
from casp_mem.integration.mem0_adapter import Mem0Adapter
from casp_mem.pipeline import Rejected


@pytest.fixture
def make_adapter(tmp_path):
    from scripts.run_casp_update import import_mem0
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path/'internal')
    def make(actions, *, reject=False, independent='INDEPENDENT'):
        class LLM:
            def __init__(self): self.calls=0
            def generate_response(self, **kwargs):
                self.calls+=1
                return json.dumps({'facts':['Likes tea','Lives in Paris']}) if self.calls==1 else json.dumps({'memory':actions})
        class Pipeline:
            llm=SimpleNamespace(classify_independence=lambda *a: {'verdict':independent,'reason':'separate topics'})
            def run(self,*args,**kwargs):
                if reject: raise Rejected('unsafe scope',stage='step2')
                return SimpleNamespace(text='new',cache=None,anchors=[],patches=[])
        class Memory:
            enable_graph=False
            def __init__(self):
                self.llm=LLM();self.config=SimpleNamespace(custom_fact_extraction_prompt=None,custom_update_memory_prompt=None)
                self.embedding_model=SimpleNamespace(embed=lambda *args:[0]);self.vector_store=self;self.writes=[]
            def search(self,*a,**k):return {'results':[{'id':'real','memory':'Likes coffee'}]}
            def get(self,vector_id):return SimpleNamespace(payload={'user_id':'u','data':'Likes coffee'})
            def _create_memory(self,text,embeddings,metadata):self.writes.append(('ADD',text));return 'new-id'
            def _update_memory(self,*args,**kwargs):self.writes.append(('UPDATE',args[1]))
        memory=Memory();return Mem0Adapter(memory,Pipeline(),multi_anchor=False,independent_actions=True),memory
    return make


def test_invalid_id_keeps_independent_add_and_records_both_lists(make_adapter):
    actions=[{'event':'UPDATE','id':'9','text':'Likes tea'}, {'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions)
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[('ADD','Lives in Paris')]
    assert result['action_audit']['original_actions']==actions
    assert result['action_audit']['repaired_actions']==actions
    assert result['action_audit']['actions'][0]['status']=='skipped_invalid_id'


def test_rejected_update_does_not_drop_independent_add(make_adapter):
    actions=[{'event':'UPDATE','id':'0','text':'Likes tea'}, {'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions,reject=True)
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[('ADD','Lives in Paris')]
    rejected=result['action_audit']['actions'][0]
    assert (rejected['status'],rejected['stage'])==('rejected','step2')
    assert 'unsafe scope' in rejected['reason']


def test_dependent_add_cannot_bypass_rejected_update(make_adapter):
    actions=[{'event':'UPDATE','id':'0','text':'Likes tea'}, {'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions,reject=True,independent='DEPENDENT')
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[]
    assert result['action_audit']['actions'][1]['status']=='skipped_dependent'


def test_pipeline_rejection_records_stage(monkeypatch):
    import casp_mem.pipeline as module
    from casp_mem.errors import GuardViolation
    pipeline=module.Pipeline(None,None,{'preconditions':False})
    monkeypatch.setattr(module,'annotate',lambda *a: [])
    monkeypatch.setattr(module,'detect',lambda *a: (_ for _ in ()).throw(GuardViolation('uncertain')))
    with pytest.raises(Rejected) as failure:pipeline.run('old','new')
    assert failure.value.stage=='step2'

@pytest.mark.parametrize('failure_stage', ['patch_check','step4'])
def test_pipeline_rejection_identifies_patch_or_audit(monkeypatch, failure_stage):
    import casp_mem.pipeline as module
    from casp_mem.errors import GuardViolation
    pipeline=module.Pipeline(None,None,{'scope_localization':False})
    if failure_stage=='patch_check':
        monkeypatch.setattr(module,'generate',lambda *a: (_ for _ in ()).throw(GuardViolation('bad patch')))
    else:
        monkeypatch.setattr(module,'generate',lambda *a: [])
        monkeypatch.setattr(module,'assemble',lambda *a: ('candidate',{}))
        monkeypatch.setattr(module,'audit',lambda *a,**k: (_ for _ in ()).throw(GuardViolation('bad audit')))
    with pytest.raises(Rejected) as failure:pipeline.run('old','new')
    assert failure.value.stage==failure_stage


def test_bemula_write_persists_action_audit(tmp_path):
    from scripts.run_bemula import MemoryAdapter
    class Backend:
        def update(self,*args):return {'result':{'results':[],'action_audit':{'original_actions':[{'event':'UPDATE','id':'9'}],
            'repaired_actions':[{'event':'UPDATE','id':'9'}], 'actions':[{'status':'skipped_invalid_id','stage':'validation'}]}}}
    runner=MemoryAdapter(Backend(),'casp',tmp_path);runner.begin_instance(SimpleNamespace(instance_id='instance-1'));runner.reset()
    runner._write([{'role':'user','content':'test'}])
    records=[json.loads(x) for x in (tmp_path/'action_audit.jsonl').read_text().splitlines()]
    assert records[0]['action_audit']['actions'][0]['status']=='skipped_invalid_id'
    assert records[0]['instance_id']=='instance-1' and records[0]['variant']=='control'


def test_delete_guard_rejection_is_logged_and_does_not_drop_independent_add(make_adapter):
    actions=[{'event':'DELETE','id':'0','text':'Likes coffee'}, {'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions)
    adapter.pipeline.llm.classify_delete=lambda *a: {'decision':'UNCERTAIN','reason':'scope unclear'}
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[('ADD','Lives in Paris')]
    entry=result['action_audit']['actions'][0]
    assert (entry['status'],entry['stage'],entry['reason'])==('rejected','delete_guard','scope unclear')


def test_storage_failure_reports_unconfirmed_action_status(make_adapter):
    actions=[{'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions)
    def fail(*args):raise OSError('disk error')
    memory._create_memory=fail
    with pytest.raises(Exception) as failure:adapter.add('raw evidence',user_id='u')
    assert failure.value.action_audit['actions'][0]['status']=='write_status_unknown'


def test_successful_pipeline_exposes_entered_stages(monkeypatch):
    import casp_mem.pipeline as module
    pipeline=module.Pipeline(None,None,{'scope_localization':False,'multi_anchor':False})
    monkeypatch.setattr(module,'generate',lambda *a: [])
    monkeypatch.setattr(module,'assemble',lambda *a: ('candidate',{}))
    monkeypatch.setattr(module,'audit',lambda *a,**k: None)
    result=pipeline.run('old','new')
    assert result.stages==['step1','patch_check','step4']


def test_add_not_backed_by_extracted_facts_is_not_recovered(make_adapter):
    actions=[{'event':'UPDATE','id':'9','text':'Likes tea'}, {'event':'ADD','text':'Imaginary fact'}]
    adapter,memory=make_adapter(actions)
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[]
    assert result['action_audit']['actions'][1]['status']=='skipped_dependent'


def test_runner_does_not_rollback_independent_write_when_another_action_is_rejected():
    from scripts.run_benchmark import run_sample
    class Backend:
        def __init__(self):self.data=[]
        def seed(self,old,user):self.data=[{'id':'seed','memory':old}]
        def read(self,user):return list(self.data)
        def snapshot(self,user):return list(self.data)
        def restore(self,user,snapshot):self.data=list(snapshot)
        def search(self,q,user):return self.read(user)
        def answer(self,q,hits):return 'answer'
        def update(self,evidence,user):
            self.data.append({'id':'new','memory':'independent'})
            return {'result':{'results':[{'event':'ADD','id':'new','memory':'independent'}],
                              'action_audit':{'actions':[{'status':'rejected'},{'status':'written'}]}},
                    'model_calls':[],'guard_rejected':True}
    sample={'id':'s','old_memory':'old','new_evidence':'new',
            'qa_updated':{'question':'q'},'qa_invariant':{'question':'q'},'source':{}}
    record=run_sample(sample,'casp',Backend(),'u')
    assert not record.get('rollback_applied',False)
    assert [x['memory'] for x in record['database_readback']]==['old','independent']
    assert record['status']=='failed' and record['partial_update'] is True


def test_multiple_actions_on_same_target_are_not_applied_in_arbitrary_order(make_adapter):
    actions=[{'event':'UPDATE','id':'0','text':'Likes tea'}, {'event':'DELETE','id':'0','text':'Likes coffee'}]
    adapter,memory=make_adapter(actions)
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[]
    assert [x['status'] for x in result['action_audit']['actions']]==['skipped_ambiguous_target']*2


def test_invalid_repaired_event_preserves_original_and_repair_for_audit(make_adapter):
    actions=[{'event':'INVALID','text':'unusable'}]
    adapter,_=make_adapter(actions)
    with pytest.raises(ValueError) as failure:adapter.add('raw evidence',user_id='u')
    audit=failure.value.action_audit
    assert audit['original_actions']==actions and audit['repaired_actions']==actions
    assert audit['actions'][0]['status']=='invalid_action'


def test_uncertain_independence_is_recorded_as_unverified(make_adapter):
    actions=[{'event':'UPDATE','id':'9','text':'Likes tea'}, {'event':'ADD','text':'Lives in Paris'}]
    adapter,memory=make_adapter(actions,independent='UNCERTAIN')
    result=adapter.add('raw evidence',user_id='u')
    assert memory.writes==[]
    assert result['action_audit']['actions'][1]['status']=='skipped_unverified'


def test_bemula_write_records_fatal_update_audit_before_propagating(tmp_path):
    from scripts.run_bemula import MemoryAdapter
    from scripts.run_benchmark import UpdateFailure
    class Backend:
        def update(self,*args):
            raise UpdateFailure('storage unavailable',[],action_audit={'actions':[{'status':'write_status_unknown'}]})
    runner=MemoryAdapter(Backend(),'casp',tmp_path);runner.reset()
    with pytest.raises(UpdateFailure):runner._write([{'role':'user','content':'test'}])
    record=json.loads((tmp_path/'action_audit.jsonl').read_text())
    assert record['status']=='failed' and record['action_audit']['actions'][0]['status']=='write_status_unknown'


def test_independent_add_is_persisted_after_guard_rejection_with_real_cpu_store(tmp_path, monkeypatch):
    from scripts.run_casp_update import import_mem0
    import_mem0({'paths':{'mem0':'mem0_v0.1.118_local'}},tmp_path/'internal')
    import mem0.memory.main as main
    from mem0.memory.storage import SQLiteManager
    from mem0.vector_stores.qdrant import Qdrant
    from qdrant_client import QdrantClient
    from scripts.run_benchmark import RealBackend
    from scripts.run_bemula import MemoryAdapter
    monkeypatch.setattr(main,'capture_event',lambda *a,**k:None)
    class Embed:
        def embed(self,text,memory_action=None):return [1.0,0.0]
    class LLM:
        def __init__(self):self.n=0
        def generate_response(self,**kwargs):
            self.n+=1
            if self.n==1:return json.dumps({'facts':['Likes tea','Lives in Paris']})
            return json.dumps({'memory':[{'event':'UPDATE','id':'0','text':'Likes tea'},
                                         {'event':'ADD','text':'Lives in Paris'}]})
    class Pipeline:
        llm=SimpleNamespace(classify_independence=lambda *a:{'verdict':'INDEPENDENT','reason':'different fact'})
        def run(self,*args,**kwargs):raise Rejected('ambiguous update',stage='step2',stages=['step1','step2'])
    memory=main.Memory.__new__(main.Memory);memory.vector_store=Qdrant('memory',2,client=QdrantClient(':memory:'))
    memory.embedding_model=Embed();memory.db=SQLiteManager(str(tmp_path/'history.sqlite'))
    memory.enable_graph=False;memory.api_version='v1.1';memory.llm=LLM()
    memory.config=SimpleNamespace(custom_fact_extraction_prompt=None,custom_update_memory_prompt=None)
    memory._create_memory('Likes coffee',{}, {'user_id':'u'})
    adapter=Mem0Adapter(memory,Pipeline(),multi_anchor=False,independent_actions=True)
    backend=RealBackend.__new__(RealBackend);backend.adapter=adapter;backend.memory=memory;backend._usage=None
    runner=MemoryAdapter(backend,'casp',tmp_path);runner.user_id='u';runner._write([{'role':'user','content':'new evidence'}])
    rows=memory.db.connection.execute('select event,new_memory from history order by rowid').fetchall()
    assert rows==[('ADD','Likes coffee'),('ADD','Lives in Paris')]
    audit=json.loads((tmp_path/'action_audit.jsonl').read_text())['action_audit']
    assert [x['status'] for x in audit['actions']]==['rejected','written']
    assert audit['actions'][0]['stages']==['step1','step2']
    memory.vector_store.client.close();memory.db.connection.close()


def test_same_target_unchanged_proposal_does_not_block_real_update(make_adapter):
    actions = [{'event': 'UPDATE', 'id': '0', 'text': 'Likes tea'},
               {'event': 'UPDATE', 'id': '0', 'text': 'Likes coffee'}]
    adapter, memory = make_adapter(actions)
    result = adapter.add('raw evidence', user_id='u')
    assert memory.writes == [('UPDATE', 'new')]
    assert [a['status'] for a in result['action_audit']['actions']] == ['written', 'noop_unchanged']


def test_identical_updates_execute_once(make_adapter):
    actions = [{'event': 'UPDATE', 'id': '0', 'text': 'Likes tea'},
               {'event': 'UPDATE', 'id': '0', 'text': 'Likes tea'}]
    adapter, memory = make_adapter(actions)
    result = adapter.add('raw evidence', user_id='u')
    assert memory.writes == [('UPDATE', 'new')]
    assert result['action_audit']['actions'][1]['status'] == 'duplicate_action'


def test_same_target_contained_update_does_not_block_more_complete_proposal(make_adapter):
    actions = [{'event': 'UPDATE', 'id': '0', 'text': 'Likes tea'},
               {'event': 'UPDATE', 'id': '0', 'text': 'Likes tea and green tea'}]
    adapter, memory = make_adapter(actions)
    result = adapter.add('raw evidence', user_id='u')
    assert memory.writes == [('UPDATE', 'new')]
    assert [x['status'] for x in result['action_audit']['actions']] == ['merged_action', 'written']


def test_contained_but_dependent_proposals_are_not_merged(make_adapter):
    actions = [{'event': 'UPDATE', 'id': '0', 'text': 'Likes tea'},
               {'event': 'UPDATE', 'id': '0', 'text': 'Likes tea but no longer likes tea'}]
    adapter, memory = make_adapter(actions, independent='DEPENDENT')
    result = adapter.add('raw evidence', user_id='u')
    assert memory.writes == []
    assert [x['status'] for x in result['action_audit']['actions']] == ['skipped_ambiguous_target'] * 2
