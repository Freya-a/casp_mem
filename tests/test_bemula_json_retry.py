import json
from types import SimpleNamespace
import pytest


def response(text,finish='stop'):
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish,message=SimpleNamespace(content=text))])


def test_json_retry_uses_two_retries_and_keeps_sampling():
    from scripts.bemula_json_retry import retry_json_response
    calls=[];events=[]
    def create(**kwargs):
        calls.append(kwargs)
        return response('bad' if len(calls)<3 else '{"facts":[]}')
    result=retry_json_response(create,{'messages':[{'role':'user','content':'original'}],
        'temperature':0.6,'top_p':0.95,'seed':42,'extra_body':{'top_k':20,'min_p':0}},events.append)
    assert json.loads(result.choices[0].message.content)=={'facts':[]}
    assert len(calls)==3 and len(events)==2
    assert all((x['temperature'],x['top_p'],x['seed'],x['extra_body']['top_k'])==(0.6,0.95,42,20) for x in calls)


def test_json_retry_exhaustion_after_three_calls():
    from scripts.bemula_json_retry import retry_json_response
    from casp_mem.errors import JSONRetriesExhausted
    calls=[];events=[]
    def create(**kwargs):calls.append(kwargs);return response('bad')
    with pytest.raises(JSONRetriesExhausted):
        retry_json_response(create,{'messages':[{'role':'user','content':'x'}]},events.append)
    assert len(calls)==3 and len(events)==3


@pytest.mark.parametrize('method',['mem0','casp'])
def test_exhaustion_skips_and_records_current_round(tmp_path,method):
    from scripts.run_bemula import MemoryAdapter
    from scripts.run_benchmark import UpdateFailure
    class Backend:
        def update(self,*args):raise UpdateFailure('BEMULA_JSON_RETRIES_EXHAUSTED: bad',[])
    adapter=MemoryAdapter(Backend(),method,tmp_path);adapter.begin_instance(SimpleNamespace(instance_id='i'));adapter.reset()
    adapter._write([{'role':'user','content':'hello'}])
    row=json.loads((tmp_path/'json_skips.jsonl').read_text())
    assert row['instance_id']=='i' and row['variant']=='control' and row['write_index']==1


@pytest.mark.parametrize('client_kind',['memory','casp_json'])
def test_real_backend_instruments_both_memory_and_casp_json_clients(tmp_path,monkeypatch,client_kind):
    from scripts.run_benchmark import RealBackend
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        result=response('bad' if len(calls)<3 else '{"facts":[]}')
        result.usage=SimpleNamespace(completion_tokens=1)
        return result
    client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    other=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k:None)))
    backend=RealBackend.__new__(RealBackend);backend.method='casp';backend._usage=[]
    backend.memory=SimpleNamespace(llm=SimpleNamespace(client=client if client_kind=='memory' else other))
    backend.adapter=SimpleNamespace(pipeline=SimpleNamespace(llm=SimpleNamespace(client=client if client_kind=='casp_json' else other)))
    monkeypatch.setenv('CASP_BEMULA_VLLM','1');monkeypatch.setenv('CASP_BEMULA_JSON_RETRY','1');monkeypatch.setenv('BEMULA_JSON_RETRY_LOG',str(tmp_path/'retry.jsonl'))
    backend.instrument(client)
    kwargs={'model':'model','messages':[{'role':'user','content':'x'}]}
    if client_kind=='casp_json':kwargs['response_format']={'type':'json_object'}
    assert json.loads(client.chat.completions.create(**kwargs).choices[0].message.content)=={'facts':[]}
    assert len(calls)==3
    assert all(x['temperature']==0.6 and x['seed']==42 for x in calls)


def test_unrelated_client_errors_do_not_get_skipped_or_retried():
    from scripts.bemula_json_retry import retry_json_response
    calls=[]
    def create(**kwargs):calls.append(kwargs);raise TypeError('client misconfigured')
    with pytest.raises(TypeError,match='misconfigured'):
        retry_json_response(create,{'messages':[{'role':'user','content':'x'}]},lambda event:None)
    assert len(calls)==1


def test_exhaustion_is_not_swallowed_by_casp_pipeline(monkeypatch):
    import casp_mem.pipeline as module
    from casp_mem.errors import JSONRetriesExhausted
    pipeline=module.Pipeline(None,None,{'preconditions':False})
    monkeypatch.setattr(module,'annotate',lambda *a: [])
    def fail(*args):raise JSONRetriesExhausted('BEMULA_JSON_RETRIES_EXHAUSTED')
    monkeypatch.setattr(module,'detect',fail)
    with pytest.raises(JSONRetriesExhausted):pipeline.run('old','new')


def test_bemula_action_split_and_single_fact_exhaustion_are_recorded(tmp_path):
    from casp_mem.errors import IncompleteModelResponse, JSONRetriesExhausted
    from casp_mem.integration.action_batches import plan_action_batches
    from scripts.bemula_json_retry import retry_json_response
    from scripts.run_bemula import MemoryAdapter
    from scripts.run_benchmark import UpdateFailure
    calls = []
    def request(batch, old, allowed):
        calls.append(batch)
        def create(**kwargs):
            if len(batch) > 1:
                raise IncompleteModelResponse(finish_reason='length')
            return response('{"memory": []}')
        retry_json_response(create, {'messages':[{'role':'user','content':'x'}]}, lambda x: None, split_on_length=True)
        return []
    _, summary = plan_action_batches(list('abcd'), {}, {}, {}, request)
    assert calls == [list('abcd'), list('ab'), ['a'], ['b'], list('cd'), ['c'], ['d']]
    assert summary['batches'][0]['status'] == 'split_length'
    def truncated(*args): raise IncompleteModelResponse(finish_reason='length')
    with pytest.raises(JSONRetriesExhausted) as error:
        plan_action_batches(['a'], {}, {}, {}, truncated)
    class Backend:
        def update(self, *args): raise UpdateFailure(str(error.value), [])
    adapter = MemoryAdapter(Backend(), 'casp', tmp_path)
    adapter.begin_instance(SimpleNamespace(instance_id='i')); adapter.reset()
    adapter._write([{'role':'user','content':'hello'}])
    assert 'one-fact action batch' in json.loads((tmp_path/'json_skips.jsonl').read_text())['error']


def test_bemula_casp_budget_and_context_adjustment():
    from scripts.run_bemula import configure_casp_probe
    from casp_mem.trace_context import trace_context
    calls = []
    class ContextError(Exception):
        status_code = 400
    def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise ContextError('maximum context length is 10000 tokens; request has 3000 input tokens; max_tokens too large')
        return response('{}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    other = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: response('{}'))))
    adapter = SimpleNamespace(pipeline=SimpleNamespace(llm=SimpleNamespace(client=other)))
    backend = SimpleNamespace(adapter=adapter, memory=SimpleNamespace(llm=SimpleNamespace(client=client)))
    configure_casp_probe(backend, 4)
    with trace_context(stage='mem0_action'):
        client.chat.completions.create(max_tokens=1024)
    assert [x['max_tokens'] for x in calls] == [8192, 7000]
    assert (adapter.action_batch_size, adapter.action_concurrency) == (4, 4)


def test_instrumented_bemula_casp_length_reaches_batch_planner(tmp_path, monkeypatch):
    from casp_mem.integration.action_batches import plan_action_batches
    from scripts.run_benchmark import RealBackend
    from scripts.run_bemula import configure_casp_probe
    calls = []
    def create(**kwargs):
        calls.append(kwargs['max_tokens'])
        result = response('{"memory":[]}', 'length' if len(calls) == 1 else 'stop')
        result.usage = SimpleNamespace(completion_tokens=1, prompt_tokens=5)
        return result
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    other = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: None)))
    backend = RealBackend.__new__(RealBackend); backend.method = 'casp'; backend._usage = []
    backend.memory = SimpleNamespace(llm=SimpleNamespace(client=client))
    backend.adapter = SimpleNamespace(pipeline=SimpleNamespace(llm=SimpleNamespace(client=other)))
    monkeypatch.setenv('CASP_BEMULA_VLLM','1'); monkeypatch.setenv('CASP_BEMULA_JSON_RETRY','1')
    monkeypatch.setenv('BEMULA_JSON_RETRY_LOG', str(tmp_path/'retries.jsonl'))
    backend.instrument(client)
    configure_casp_probe(backend, 4)
    def request(batch, old, allowed):
        client.chat.completions.create(messages=[{'role':'user','content':'x'}], response_format={'type':'json_object'})
        return []
    _, info = plan_action_batches(['a','b'], {}, {}, {}, request)
    assert calls == [8192, 8192, 8192]
    assert [row['status'] for row in info['batches']] == ['split_length', 'completed', 'completed']


def test_duplicate_target_before_writes_is_logged_and_skipped(tmp_path):
    from scripts.run_bemula import MemoryAdapter
    from scripts.run_benchmark import UpdateFailure
    class Backend:
        def update(self, *args):
            raise UpdateFailure("multiple actions target the same memory id '23'", [])
    adapter = MemoryAdapter(Backend(), 'casp', tmp_path)
    adapter.begin_instance(SimpleNamespace(instance_id='i')); adapter.reset()
    adapter._write([{'role':'user', 'content':'hello'}])
    row = json.loads((tmp_path / 'duplicate_target_skips.jsonl').read_text())
    assert (row['instance_id'], row['variant'], row['write_index']) == ('i', 'control', 1)
    assert json.loads((tmp_path / 'action_audit.jsonl').read_text())['status'] == 'failed'
