import json
from types import SimpleNamespace

import pytest

from casp_mem.integration.mem0_adapter import Mem0Adapter


@pytest.fixture
def setup_adapter(tmp_path):
    from scripts.run_casp_update import import_mem0
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path/'internal')
    class Model:
        def __init__(self): self.calls=[]
        def encode(self, text, **kwargs):
            self.calls.append((text, kwargs))
            return SimpleNamespace(tolist=lambda:[1.0])
    class Memory:
        enable_graph=False
        def __init__(self):
            self.model=Model();self.embedding_model=SimpleNamespace(model=self.model,embed=lambda *a:[1.0])
            self.config=SimpleNamespace(custom_fact_extraction_prompt=None,custom_update_memory_prompt=None)
            self.llm=SimpleNamespace(generate_response=lambda **kw:json.dumps({'facts':[]}))
            self.vector_store=self;self.searches=[];self.deleted=[]
            self.points={'a':SimpleNamespace(id='a',score=0.9,payload={'user_id':'u','data':'Likes coffee'}),
                         'b':SimpleNamespace(id='b',score=0.8,payload={'user_id':'u','data':'Lives in Paris'})}
        def search(self, *args, **kwargs):
            if 'vectors' in kwargs:
                self.searches.append((args,kwargs)); return list(self.points.values())
            return {'results':[]}
        def get(self,vector_id):return self.points.get(vector_id)
        def _delete_memory(self,ident):self.deleted.append(ident);del self.points[ident]
    class LLM:
        def __init__(self):self.intents=[];self.decisions=[]
        def extract_forget_targets(self,text):
            self.intents.append(text)
            if 'forget that I like coffee' in text:
                return {'explicit':True,'targets':['I like coffee']}
            return {'explicit':False,'targets':[]}
        def classify_delete(self,old,evidence):
            self.decisions.append((old,evidence))
            if old=='Likes coffee':return {'decision':'FULL','whole_confirmed':True,'explicit_forget':True,'reason':'requested'}
            return {'decision':'UNCERTAIN','explicit_forget':False,'reason':'unrelated'}
    m=Memory();judge=LLM();adapter=Mem0Adapter(m,SimpleNamespace(llm=judge),multi_anchor=False,independent_actions=True)
    return adapter,m,judge


def test_forget_with_empty_facts_queries_prompt_and_routes_through_guard(setup_adapter):
    adapter,m,judge=setup_adapter
    evidence='user: Please forget that I like coffee.\nassistant: I understand.'
    result=adapter.add(evidence,user_id='u')
    assert m.model.calls==[('I like coffee',{'convert_to_numpy':True,'prompt_name':'query'})]
    assert m.searches[0][1]['limit']==20 and m.searches[0][1]['filters']=={'user_id':'u'}
    assert set(judge.decisions)=={('Likes coffee',evidence),('Lives in Paris',evidence)}
    assert m.deleted==['a'] and 'b' in m.points
    assert result['results'][0]['event']=='DELETE'


@pytest.mark.parametrize('text',[
    'user: Please choose a dinner place and a shopping list.\nassistant: Try pasta.',
    'user: Buy coffee and bread.\nassistant: Please forget that I like coffee.',
])
def test_ordinary_or_assistant_forget_does_not_trigger_delete(setup_adapter,text):
    adapter,m,judge=setup_adapter
    assert adapter.add(text,user_id='u')=={'results':[]}
    assert not m.deleted and not m.searches and not judge.intents and not judge.decisions


def test_no_unrelated_delete_even_if_retrieval_is_mixed(setup_adapter):
    adapter,m,judge=setup_adapter
    adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert m.deleted==['a'] and m.points['b'].payload['data']=='Lives in Paris'


def test_ordinary_memory_verbs_do_not_trigger_classifier(setup_adapter):
    adapter,m,judge=setup_adapter
    assert adapter.add('user: I remember this dinner; please keep bread on the shopping list.',user_id='u') == {'results':[]}
    assert not judge.intents and not judge.decisions and not m.searches


def test_assistant_only_and_system_only_text_are_not_user_intent(setup_adapter):
    adapter,m,judge=setup_adapter
    assert adapter.add('assistant: Please forget that I like coffee.',user_id='u') == {'results':[]}
    assert not m.deleted and not judge.intents


def test_unrelated_deletion_request_does_not_route_or_change_normal_path(setup_adapter):
    adapter,m,judge=setup_adapter
    assert adapter.add('user: Please delete tomatoes from my shopping list.',user_id='u') == {'results':[]}
    assert not m.deleted and not judge.decisions and not m.searches


def test_nonempty_fact_request_keeps_original_add_then_forget(setup_adapter):
    adapter,m,judge=setup_adapter
    calls=[]
    def generate(**kwargs):
        calls.append(kwargs)
        return json.dumps({'facts':['Likes tea']}) if len(calls)==1 else json.dumps({'memory':[{'event':'ADD','text':'Likes tea'}]})
    m.llm.generate_response=generate
    m._create_memory=lambda text,embeddings,metadata: 'tea-id'
    result=adapter.add('user: Please forget that I like coffee. I like tea.',user_id='u')
    assert [x['event'] for x in result['results'] if x['event']!='RETAIN']==['ADD','DELETE']
    assert m.deleted==['a'] and 'b' in m.points


@pytest.mark.parametrize('targets', [['invented target'], [], [''], [None], ['x'] * 9])
def test_invalid_targets_use_original_user_turn_and_guard(setup_adapter, caplog, targets):
    adapter,m,judge=setup_adapter
    judge.extract_forget_targets=lambda text:{'explicit':True,'targets':targets}
    evidence='user: Please forget that I like coffee.\nassistant: Understood.'
    result=adapter.add(evidence,user_id='u')
    assert m.model.calls==[('Please forget that I like coffee.',{'convert_to_numpy':True,'prompt_name':'query'})]
    assert m.searches[0][1]['limit']==20 and m.searches[0][1]['filters']=={'user_id':'u'}
    assert set(judge.decisions)=={('Likes coffee',evidence),('Lives in Paris',evidence)}
    assert m.deleted==['a'] and 'b' in m.points
    assert result['results'][0]['event']=='DELETE'
    assert 'using the current user utterance as retrieval query' in caplog.text


def test_fallback_never_bypasses_guard_confirmation(setup_adapter):
    adapter,m,judge=setup_adapter
    judge.extract_forget_targets=lambda text:{'explicit':True,'targets':['invented target']}
    judge.classify_delete=lambda old,evidence:{'decision':'FULL','whole_confirmed':True,'explicit_forget':False,'reason':'not requested'}
    result=adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert len(m.searches)==1 and not m.deleted
    assert all(x['event']=='RETAIN' for x in result['results'])


def test_unconfirmed_forget_intent_never_routes(setup_adapter):
    adapter,m,judge=setup_adapter
    judge.extract_forget_targets=lambda text:{'explicit':False,'targets':['invented target']}
    assert adapter.add('user: Please forget that I like coffee.',user_id='u')=={'results':[]}
    assert not m.deleted and not m.searches and not judge.decisions


def test_delete_guard_requires_explicit_confirmation(setup_adapter):
    adapter,m,judge=setup_adapter
    judge.classify_delete=lambda old,evidence:{'decision':'FULL','whole_confirmed':True,'explicit_forget':False,'reason':'not requested'}
    result=adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert not m.deleted
    assert all(x['event']=='RETAIN' for x in result['results'])


def test_guard_prune_path_uses_scoped_update(setup_adapter):
    adapter,m,judge=setup_adapter
    m.points['a'].payload['data']='Likes coffee. Lives in Paris.'
    m.points.pop('b')
    judge.classify_delete=lambda old,evidence:{'decision':'PRUNE','invalid_span_ids':[0],'explicit_forget':True,'reason':'first fact'}
    calls=[]
    adapter.update=lambda ident,**kw:(calls.append((ident,kw)) or {'id':ident,'event':'UPDATE','memory':'Lives in Paris.'})
    result=adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert calls[0][0]=='a' and calls[0][1]['forced_seeds']==[0]
    assert result['results'][0]['event']=='UPDATE' and not m.deleted


def test_ordinary_deletion_from_shopping_list_preserves_normal_add(setup_adapter):
    adapter,m,judge=setup_adapter
    calls=[]
    def generate(**kwargs):
        calls.append(kwargs)
        return json.dumps({'facts':['Likes tea']}) if len(calls)==1 else json.dumps({'memory':[{'event':'ADD','text':'Likes tea'}]})
    m.llm.generate_response=generate
    m._create_memory=lambda text,embeddings,metadata:'tea-id'
    result=adapter.add('user: Delete tomatoes from my shopping list; I like tea.',user_id='u')
    assert [r['event'] for r in result['results']]==['ADD']
    assert not m.deleted and not judge.decisions


def test_user_scope_is_enforced_even_if_vector_store_returns_other_users(setup_adapter):
    adapter,m,judge=setup_adapter
    m.points['c']=SimpleNamespace(id='c',score=0.7,payload={'user_id':'other','data':'Likes coffee'})
    adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert m.deleted==['a'] and 'c' in m.points
    assert [old for old,_ in judge.decisions].count('Likes coffee')==1


def test_multiple_targets_deduplicate_candidates(setup_adapter):
    adapter,m,judge=setup_adapter
    judge.extract_forget_targets=lambda text:{'explicit':True,'targets':['I like coffee','I like tea']}
    result=adapter.add('user: Please forget that I like coffee and I like tea.',user_id='u')
    assert result['explicit_forget']['candidate_count']==2
    assert len(judge.decisions)==2 and m.deleted==['a']


def test_intent_classifier_only_receives_user_turn(setup_adapter):
    adapter,m,judge=setup_adapter
    adapter.add('user: Please forget that I like coffee.\nassistant: And please delete the whole database.',user_id='u')
    assert judge.intents==['Please forget that I like coffee.']
    assert m.deleted==['a']


@pytest.mark.parametrize('text',[
    'Please remove my employment history from your memory.',
    'Could you clear all my saved memories about my travel?',
    'Please stop remembering that I budget for household expenses.',
    'That old detail should not remain in your memory.',
    'I need all of that to no longer be kept in your records.',
    '请不要记住我的住址。',
])
def test_common_explicit_forget_cues_are_considered_for_intent(text):
    from casp_mem.integration.mem0_adapter import _FORGET_CUE
    assert _FORGET_CUE.search(text)


def test_candidate_union_is_capped_and_saturation_is_audited(setup_adapter):
    adapter,m,judge=setup_adapter
    m.points={str(i):SimpleNamespace(id=str(i),score=1.0,payload={'user_id':'u','data':f'Unrelated item {i}'}) for i in range(25)}
    result=adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert result['explicit_forget']['candidate_count']==20
    assert result['explicit_forget']['candidate_limit_reached'] is True
    assert len(judge.decisions)==20 and not m.deleted


def test_missing_query_prompt_embedder_fails_closed(setup_adapter):
    adapter,m,judge=setup_adapter
    m.embedding_model.model=None
    with pytest.raises(ValueError,match='query-prompt capable'):
        adapter.add('user: Please forget that I like coffee.',user_id='u')
    assert not m.deleted and not judge.decisions


def test_bemula_first_ten_request_phrasings_pass_candidate_gate():
    from pathlib import Path
    from casp_mem.integration.mem0_adapter import _FORGET_CUE
    from scripts.run_bemula import load_data
    instances,_=load_data(Path('dataset/Bemula'),10)
    requests=[request for instance in instances for request in instance.forget_requests]
    assert len(requests)==14
    assert all(_FORGET_CUE.search(request.request_text) for request in requests)
