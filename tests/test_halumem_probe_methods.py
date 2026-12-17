import json
import sys
import threading
from types import SimpleNamespace

import pytest

from scripts import run_halumem_probe as probe
from scripts import halumem_probe_backends as adapters


def test_probe_configuration_overrides_all_shared_retrieval_settings():
    original = {'models': {'llm_service_url': 'elsewhere', 'llm_served_name': 'other', 'embedding_path': 'other'},
                'retrieval': {'limit': 100, 'query_prompt': False}}
    cfg = adapters.probe_config(original)
    assert cfg['retrieval'] == {'limit': 20, 'query_prompt': True}
    assert cfg['probe_concurrency'] == 4
    assert cfg['models']['llm_service_url'] == 'http://127.0.0.1:18888/v1'
    assert cfg['models']['embedding_path'] == 'model/Qwen3-Embedding-0.6B'
    assert original['retrieval']['limit'] == 100
    assert adapters.probe_config(original, max_concurrency=2)['probe_concurrency'] == 2


@pytest.mark.parametrize('method', probe.METHODS)
def test_process_user_writes_session_and_searches_qa_and_update(monkeypatch, tmp_path, method):
    calls = []
    class Backend:
        def update(self, evidence, uid):
            calls.append(('write', evidence, uid))
            return {'result': {'results': [{'event': 'ADD', 'id': 'id'}]}}
        def read(self, uid): return [{'id': 'id', 'memory': 'saved'}]
        def search(self, query, uid):
            calls.append(('search', query, uid))
            return [{'id': 'id', 'memory': 'saved', 'timestamp': 'today'}]
        def close(self): calls.append(('close',))
    class Client:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs:
                SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='answer'))])))
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}\n{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    user = {'uuid': 'abc', 'persona_info': 'Name: Alex; Gender: X', 'sessions': [{
        'dialogue': [{'role': 'user', 'content': 'fact'}, {'role': 'assistant', 'content': 'reply'}],
        'memory_points': [{'is_update': 'True', 'memory_content': 'update query', 'original_memories': ['old']}],
        'questions': [{'question': 'qa query'}]}]}
    result = probe.process_user(user, tmp_path, method, {}, lambda *a: Backend())
    session = result['sessions'][0]
    assert session['extracted_memories'] == ['saved']
    assert session['memory_points'][0]['memories_from_system'] == ['today: saved']
    assert session['questions'][0]['system_response'] == 'answer'
    assert {x[1] for x in calls if x[0] == 'search'} == {'update query', 'qa query'}
    evidence = calls[0][1]
    assert isinstance(evidence, list) if method == 'mem0' else isinstance(evidence, str)
    if method == 'lightmem': assert evidence == 'fact'
    assert calls[-1] == ('close',)


def test_process_user_concurrently_searches_and_answers_in_order(monkeypatch, tmp_path):
    searches = threading.Barrier(4)
    answers = threading.Barrier(2)
    class Backend:
        def update(self, evidence, uid):
            return {'result': {'results': []}}
        def read(self, uid):
            return []
        def search(self, query, uid):
            searches.wait(timeout=5)
            return [{'memory': query}]
        def close(self):
            pass
    class Client:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.answer))
        def answer(self, **kwargs):
            answers.wait(timeout=5)
            question = kwargs['messages'][0]['content'].rsplit('\n', 1)[-1]
            return SimpleNamespace(choices=[SimpleNamespace(
                finish_reason='stop', message=SimpleNamespace(content='answer:' + question))])
        def close(self):
            pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}\n{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    user = {'uuid': 'parallel', 'persona_info': 'Name: Alex; Gender: X', 'sessions': [{
        'dialogue': [{'role': 'user', 'content': 'fact'}],
        'memory_points': [
            {'is_update': 'True', 'memory_content': 'update one', 'original_memories': ['old']},
            {'is_update': 'True', 'memory_content': 'update two', 'original_memories': ['old']},
        ],
        'questions': [{'question': 'question one'}, {'question': 'question two'}],
    }]}
    result = probe.process_user(user, tmp_path, 'casp', {'probe_concurrency': 4},
                                lambda *args: Backend())
    session = result['sessions'][0]
    assert [p['memories_from_system'] for p in session['memory_points']] == [
        [': update one'], [': update two']]
    assert [q['system_response'] for q in session['questions']] == [
        'answer:question one', 'answer:question two']


def test_worker_bridges_pass_same_limit_for_both_queries():
    for cls in (adapters.ProbeAMem, adapters.ProbeLightMem):
        backend = cls.__new__(cls)
        backend.user_id = 'u'
        calls = []
        backend._call = lambda op, **kwargs: calls.append((op, kwargs)) or []
        backend.search('question', 'u')
        backend.search_update('update', 'u')
        assert [x[1]['limit'] for x in calls] == [20, 20]


def test_smoke_uses_single_real_turn_and_requires_write_and_search(monkeypatch, tmp_path):
    class Backend:
        def update(self, evidence, uid): return {'result': {'results': [{'id': 'x', 'event': 'ADD'}]}}
        def read(self, uid): return [{'id': 'x', 'memory': 'written'}]
        def search(self, text, uid): return [{'id': 'x', 'memory': 'written'}]
        def close(self): pass
    monkeypatch.setattr(probe, 'create_backend', lambda *args: Backend())
    users = [{'sessions': [{'dialogue': [{'role': 'user', 'content': 'hello'}, {'role': 'user', 'content': 'a fact'}]}]}]
    result = probe.smoke_probe(users, tmp_path/'smoke', 'casp')
    assert result['status'] == 'success' and result['retrieval_count'] == 1
    assert json.loads((tmp_path/'smoke/smoke.json').read_text())['retrieval']['qa_limit'] == 20


def test_probe_amem_applies_query_prompt_only_at_retrieval(monkeypatch):
    from scripts import amem_worker, halumem_probe_worker
    queries = []
    class Retriever:
        embedding_function = SimpleNamespace(_model=SimpleNamespace(prompts={'query': 'query-prefix:'}))
        def search(self, query, k=5):
            queries.append((query, k))
            return []
    worker = SimpleNamespace(memory=SimpleNamespace(retriever=Retriever()))
    monkeypatch.setattr(amem_worker, 'create_worker', lambda args: worker)
    result = halumem_probe_worker.create(SimpleNamespace(method='amem'))
    result.memory.retriever.search('test', k=20)
    assert queries == [('query-prefix:test', 20)]


def test_probe_lightmem_uses_named_query_prompt_and_requested_limit(monkeypatch):
    from scripts import lightmem_worker, halumem_probe_worker
    calls = []
    class Model:
        prompts = {'query': 'query-prefix:'}
        def encode(self, text, **kwargs):
            calls.append(('encode', text, kwargs))
            return SimpleNamespace(tolist=lambda: [1.0])
    class Retriever:
        def search(self, **kwargs):
            calls.append(('search', kwargs))
            return [{'id': 'id', 'score': .8, 'payload': {'memory': 'fact'}}]
    worker = SimpleNamespace(memory=SimpleNamespace(text_embedder=SimpleNamespace(model=Model()),
                                                    embedding_retriever=Retriever()),
                             execute=lambda req: 'original')
    monkeypatch.setattr(lightmem_worker, 'create_worker', lambda args: worker)
    result = halumem_probe_worker.create(SimpleNamespace(method='lightmem'))
    assert result.execute({'op': 'search', 'question': 'q', 'limit': 20})[0]['memory'] == 'fact'
    assert calls[0][2]['prompt_name'] == 'query' and calls[1][1]['limit'] == 20
    assert result.execute({'op': 'update'}) == 'original'


def test_memorybank_query_prompt_does_not_change_document_embeddings(monkeypatch):
    backend = adapters.ProbeMemoryBank.__new__(adapters.ProbeMemoryBank)
    calls = []
    class Encoder:
        def encode(self, texts, **kwargs):
            calls.append(kwargs)
            return [[1.0] for _ in texts]
    backend.encoder = Encoder()
    backend._query_mode = False
    backend._embed(['document'])
    backend._query_mode = True
    backend._embed(['query'])
    assert 'prompt_name' not in calls[0]
    assert calls[1]['prompt_name'] == 'query'


def test_json_retry_repairs_then_returns_valid_object(monkeypatch, tmp_path):
    from scripts.halumem_probe_retry import call
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        text = '{bad}' if len(calls) == 1 else '{"facts":["value"]}'
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content=text))])
    monkeypatch.setenv('HALU_JSON_RETRY_LOG', str(tmp_path/'retries.jsonl'))
    response = call(create, (), {'messages':[{'role':'user','content':'prompt'}]})
    assert json.loads(response.choices[0].message.content)['facts'] == ['value']
    assert len(calls) == 2 and 'Repair attempt' in calls[1]['messages'][0]['content']
    events = [json.loads(line) for line in (tmp_path/'retries.jsonl').read_text().splitlines()]
    assert [event['status'] for event in events] == ['retry', 'success']


def test_json_retry_exhaustion_is_explicit(monkeypatch):
    from casp_mem.errors import JSONRetriesExhausted
    from scripts.halumem_probe_retry import call
    monkeypatch.delenv('HALU_JSON_RETRY_LOG', raising=False)
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='invalid'))])
    with pytest.raises(JSONRetriesExhausted, match='HALU_JSON_RETRIES_EXHAUSTED'):
        call(lambda **kw: response, (), {'messages':[{'role':'user','content':'prompt'}]})


def test_failed_json_session_is_recorded_and_following_session_runs(monkeypatch, tmp_path):
    from casp_mem.errors import JSONRetriesExhausted
    calls = []
    class Backend:
        def update(self, evidence, uid):
            calls.append(evidence)
            if len(calls) == 1: raise JSONRetriesExhausted('HALU_JSON_RETRIES_EXHAUSTED')
            return {'result': {'results': [{'event': 'ADD', 'id': 'id'}]}}
        def read(self, uid): return [{'id': 'id', 'memory': 'stored'}]
        def search(self, query, uid): return []
        def close(self): pass
    class Client:
        def __init__(self, **kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    session = {'dialogue': [{'role':'user','content':'fact'}], 'memory_points': []}
    user = {'uuid':'abc', 'persona_info':'Name: Alex; Gender: X', 'sessions':[session, session]}
    result = probe.process_user(user, tmp_path, 'casp', {}, lambda *args: Backend())
    assert result['sessions'][0]['skipped_json_exhausted']
    assert result['sessions'][1]['extracted_memories'] == ['stored']
    assert len(json.loads((tmp_path/'partial_result.json').read_text())['sessions']) == 2


def test_invalid_mem0_action_id_preserves_completed_actions_and_continues(monkeypatch, tmp_path):
    from scripts.run_benchmark import UpdateFailure
    class Backend:
        def update(self, evidence, uid):
            raise UpdateFailure("Error processing memory action: {'id': '26', 'event': 'UPDATE'}, Error: '26'", [],
                                completed_actions=[{'event':'ADD', 'id':'id', 'memory':'saved'}])
        def read(self, uid): return [{'id':'id', 'memory':'saved'}]
        def search(self, query, uid): return []
        def close(self): pass
    class Client:
        def __init__(self, **kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    user = {'uuid':'abc', 'persona_info':'Name: Alex; Gender: X', 'sessions':[{'dialogue':[{'role':'user','content':'fact'}], 'memory_points':[]}]}
    result = probe.process_user(user, tmp_path, 'mem0', {}, lambda *args: Backend())
    session = result['sessions'][0]
    assert session['skipped_inference_error'] and session['extracted_memories'] == ['saved']
    assert '26' in session['write_error']


def test_vllm_context_error_retries_with_remaining_token_budget():
    from scripts.halumem_probe_retry import context_safe_call
    class BadRequest(Exception):
        status_code = 400
    seen = []
    def create(**kwargs):
        seen.append(kwargs)
        if len(seen) == 1:
            raise BadRequest("'max_tokens' or 'max_completion_tokens' is too large: 4096. This model's maximum context length is 8192 tokens and your request has 4429 input tokens")
        return 'ok'
    assert context_safe_call(create, (), {'max_tokens': 4096}) == 'ok'
    assert seen[1]['max_tokens'] == 3763


def test_vllm_context_exhaustion_does_not_retry_with_zero_tokens():
    from scripts.halumem_probe_retry import context_safe_call, ContextWindowExceeded
    class BadRequest(Exception): status_code = 400
    def create(**kwargs):
        raise BadRequest("'max_tokens' or 'max_completion_tokens' is too large. This model's maximum context length is 8192 tokens and your request has 8192 input tokens")
    with pytest.raises(ContextWindowExceeded):
        context_safe_call(create, (), {'max_tokens': 4096})


def test_resumed_process_preserves_completed_sessions(monkeypatch, tmp_path):
    class Backend:
        def update(self, evidence, uid): return {'result': {'results': [{'event':'ADD','id':'id'}]}}
        def read(self, uid): return [{'id':'id','memory':'new'}]
        def search(self, query, uid): return []
        def close(self): pass
    class Client:
        def __init__(self, **kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    source = {'dialogue':[{'role':'user','content':'fact'}], 'memory_points':[]}
    user = {'uuid':'abc', 'persona_info':'Name: Alex; Gender: X', 'sessions':[source, source]}
    prior = {'uuid':'abc', 'user_name':'Alex', 'sessions':[{'dialogue': source['dialogue'], 'extracted_memories':['old']}]}
    result = probe.process_user(user, tmp_path, 'mem0', {}, lambda *args: Backend(), initial_result=prior)
    assert len(result['sessions']) == 2 and result['sessions'][0]['extracted_memories'] == ['old']
    assert result['sessions'][1]['extracted_memories'] == ['new']


def test_vllm_overlong_input_is_marked_for_single_session_skip():
    from scripts.halumem_probe_retry import context_safe_call, ContextWindowExceeded
    class BadRequest(Exception): status_code = 400
    def create(**kwargs):
        raise BadRequest("This model's maximum context length is 8192 tokens. However, your request has 9324 input tokens. Please reduce the length of the input messages. (parameter=input_tokens, value=9324)")
    with pytest.raises(ContextWindowExceeded, match='HALU_CONTEXT_WINDOW_EXCEEDED'):
        context_safe_call(create, (), {})


def test_amem_skipped_evolution_records_note_already_persisted(monkeypatch, tmp_path):
    from scripts.run_benchmark import UpdateFailure
    class Backend:
        def __init__(self): self.records = []
        def update(self, evidence, uid):
            self.records.append({'id': 'new', 'memory': 'already saved'})
            raise UpdateFailure('HALU_CONTEXT_WINDOW_EXCEEDED: input exceeds model context', [])
        def read(self, uid): return self.records
        def search(self, query, uid): return []
        def close(self): pass
    class Client:
        def __init__(self, **kwargs): pass
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    user = {'uuid':'abc', 'persona_info':'Name: Alex; Gender: X', 'sessions':[{'dialogue':[{'role':'user','content':'fact'}], 'memory_points':[]}]}
    result = probe.process_user(user, tmp_path, 'amem', {}, lambda *args: Backend())
    session = result['sessions'][0]
    assert session['skipped_inference_error'] and session['extracted_memories'] == ['already saved']
    assert session['method_add_result']['results'][0]['recovered_partial'] is True


def test_amem_checkpoint_preserves_in_memory_evolution_and_vectors(monkeypatch):
    from scripts.halumem_probe_worker import snapshot_amem, restore_amem
    class Note: pass
    monkeypatch.setitem(sys.modules, 'agentic_memory', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'agentic_memory.memory_system', SimpleNamespace(MemoryNote=Note))
    class Collection:
        def __init__(self): self.data={'ids': [], 'embeddings': [], 'documents': [], 'metadatas': []}
        def get(self, **kwargs): return dict(self.data)
        def add(self, **kwargs): self.data=kwargs
    note=Note();note.id='n';note.content='fact';note.context='evolved context';note.tags=['new']
    original=Collection();original.data={'ids':['n'],'embeddings':[[.1,.2]],'documents':['fact with metadata'], 'metadatas':[{'context':'old stored context'}]}
    worker=SimpleNamespace(memory=SimpleNamespace(memories={'n':note},retriever=SimpleNamespace(collection=original),evo_cnt=4))
    state=snapshot_amem(worker)
    restored=SimpleNamespace(memory=SimpleNamespace(memories={},retriever=SimpleNamespace(collection=Collection()),evo_cnt=0))
    restore_amem(restored,state)
    assert restored.memory.memories['n'].context == 'evolved context'
    assert restored.memory.retriever.collection.data['metadatas'][0]['context'] == 'old stored context'
    assert restored.memory.retriever.collection.data['embeddings']==[[.1,.2]] and restored.memory.evo_cnt==4


def test_qa_context_overflow_marks_only_that_question(monkeypatch, tmp_path):
    from scripts.halumem_probe_retry import ContextWindowExceeded
    class Backend:
        def update(self, evidence, uid): return {'result': {'results': []}}
        def read(self, uid): return []
        def search(self, query, uid): return [{'memory':'long context'}]
        def close(self): pass
    class Client:
        def __init__(self, **kwargs):
            def request(**kwargs):raise ContextWindowExceeded('HALU_CONTEXT_WINDOW_EXCEEDED')
            self.chat=SimpleNamespace(completions=SimpleNamespace(create=request))
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    u={'uuid':'abc','persona_info':'Name: Alex; Gender: X','sessions':[{'dialogue':[{'role':'user','content':'x'}], 'memory_points':[], 'questions':[{'question':'q'}]}]}
    result=probe.process_user(u,tmp_path,'mem0',{},lambda *args:Backend())
    q=result['sessions'][0]['questions'][0]
    assert q['system_response']=='' and 'HALU_CONTEXT_WINDOW_EXCEEDED' in q['skipped_inference_error']
