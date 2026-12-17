from types import SimpleNamespace

import pytest
from scripts.run_benchmark import RealBackend


@pytest.mark.parametrize('method', ['mem0','casp'])
def test_both_methods_forward_same_explicit_retrieval_limit(method):
    calls=[]
    class Store:
        def search(self,query,**kwargs):
            calls.append(kwargs);return {'results':[{'memory':'x'}]}
    class Adapter:
        def search(self,query,**kwargs):
            calls.append(kwargs);return [{'memory':'x'}]
    backend=RealBackend.__new__(RealBackend);backend.memory=Store();backend.adapter=Adapter() if method=='casp' else None
    backend.retrieval_limit=20
    assert backend.search('q','user')==[{'memory':'x'}]
    assert calls==[{'user_id':'user','limit':20}]


def test_query_prompt_applies_only_to_search():
    from scripts.run_benchmark import configure_query_prompt
    calls=[]
    class Model:
        def encode(self,text,**kwargs):
            calls.append((text,kwargs));return SimpleNamespace(tolist=lambda:[1.0])
    class Embed:
        model=Model()
        def embed(self,text,memory_action=None):
            calls.append((text,{'original':memory_action}));return [0.0]
    embed=Embed();configure_query_prompt(embed,True)
    assert embed.embed('question','search')==[1.0]
    assert embed.embed('fact','add')==[0.0]
    assert calls==[('question',{'convert_to_numpy':True,'prompt_name':'query'}),('fact',{'original':'add'})]


def test_bemula_records_actual_retrieval_hits(tmp_path):
    import json
    from scripts.run_bemula import MemoryAdapter
    class Backend:
        def search(self,question,user_id):return [{'id':'m','memory':'fact','score':0.9}]
        def answer(self,question,hits):return 'answer'
    runner=MemoryAdapter(Backend(),'casp',tmp_path);runner.begin_instance(SimpleNamespace(instance_id='i'));runner.reset()
    assert runner.query('question')=='answer'
    data=json.loads((tmp_path/'retrieval_audit.jsonl').read_text())
    assert data['instance_id']=='i' and data['variant']=='control'
    assert data['question']=='question' and data['hits'][0]['memory']=='fact'


def test_bemula_resume_rejects_changed_retrieval_policy(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from scripts import run_bemula
    root=Path(__file__).resolve().parents[1]
    monkeypatch.setattr(run_bemula.official,'run_instance',lambda *args: [])
    config=tmp_path/'config.yaml';config.write_text('test config')
    data=root/'dataset/Bemula_probe3';out=tmp_path/'run'
    run_bemula.run(data,out,'mem0',1,config,lambda:object(),retrieval={'limit':10,'query_prompt':False})
    assert json.loads((out/'manifest.json').read_text())['retrieval']=={'limit':10,'query_prompt':False}
    with pytest.raises(ValueError,match='manifest'):
        run_bemula.run(data,out,'mem0',1,config,lambda:object(),retrieval={'limit':20,'query_prompt':False})
