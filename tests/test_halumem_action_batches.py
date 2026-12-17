import json
import threading
import time
from types import SimpleNamespace

import pytest

from casp_mem.errors import IncompleteModelResponse, JSONRetriesExhausted
from casp_mem.integration.action_batches import plan_action_batches
from casp_mem.trace_context import trace_context
from scripts.halumem_probe_retry import call


def test_output_budget_increase_only_affects_casp_action():
    from scripts.halumem_probe_backends import memory_output_limit
    assert memory_output_limit(1024, 'mem0_action', True) == 8192
    assert memory_output_limit(1024, 'mem0_fact', True) == 4096
    assert memory_output_limit(1024, 'mem0_action', False) == 4096


def test_length_splits_batch_immediately_and_collapses_identical_actions(monkeypatch, tmp_path):
    path = tmp_path / 'requests.jsonl'
    monkeypatch.setenv('HALU_JSON_RETRY_LOG', str(path))
    calls = []
    facts = ['a', 'b', 'c', 'd']
    by_fact = {x: ['old'] for x in facts}
    def request(batch, old, allowed):
        calls.append(list(batch))
        assert allowed == {'0'} and old == [{'id':'0', 'text':'previous'}]
        def create(**kwargs):
            if len(batch) > 2:
                raise IncompleteModelResponse(finish_reason='length', max_tokens=8192, input_tokens=100, output_tokens=8192)
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{"memory":[]}'))])
        call(create, (), {'messages':[{'role':'user','content':'x'}], 'max_tokens':8192})
        return [{'event':'UPDATE', 'id':'0', 'text':'same'}]
    with trace_context(session_idx=25):
        result, info = plan_action_batches(facts, by_fact, {'old':'previous'}, {'0':'old'}, request)
    assert calls == [['a','b','c','d'], ['a','b'], ['c','d']]
    assert len(result) == 1 and info['duplicate_actions_removed'] == 1
    assert [x['status'] for x in info['batches']] == ['split_length', 'completed', 'completed']
    events = [json.loads(x) for x in path.read_text().splitlines()]
    assert events[0]['stage'] == 'mem0_action' and events[0]['status'] == 'split'
    assert events[0]['session_idx'] == 25 and events[0]['finish_reason'] == 'length'
    assert events[0]['attempt'] == 1 and events[0]['max_tokens'] == 8192


def test_distinct_targets_and_conflicts_are_not_silently_discarded():
    facts = ['a', 'b', 'c', 'd', 'e']
    by_fact = {x: ['old'] for x in facts}
    def request(batch, old, allowed):
        return [{'event':'UPDATE', 'id':'0', 'text':'first' if batch[0] == 'a' else 'second'}]
    actions, info = plan_action_batches(facts, by_fact, {'old':'old'}, {'0':'old'}, request)
    assert [a['text'] for a in actions] == ['first', 'second']
    assert [b['facts'] for b in info['batches']] == [4, 1]


def test_action_batches_run_concurrently_but_merge_in_input_order():
    barrier = threading.Barrier(2)
    calls = []
    lock = threading.Lock()

    def request(batch, old, allowed):
        barrier.wait(timeout=5)
        if batch[0] == 'a':
            time.sleep(0.03)
        with lock:
            calls.append(batch[0])
        return [{'event': 'ADD', 'text': batch[0]}]

    facts = list('abcdefgh')
    actions, info = plan_action_batches(
        facts, {fact: [] for fact in facts}, {}, {}, request,
        batch_size=4, max_workers=2)

    assert calls == ['e', 'a']
    assert [action['text'] for action in actions] == ['a', 'e']
    assert [batch['status'] for batch in info['batches']] == ['completed', 'completed']


def test_single_fact_length_fails_without_unbounded_retries():
    calls=[]
    def request(batch, old, allowed):
        calls.append(batch)
        raise IncompleteModelResponse(finish_reason='length')
    with pytest.raises(JSONRetriesExhausted, match='one-fact'):
        plan_action_batches(['a'], {'a':[]}, {}, {}, request)
    assert len(calls) == 1


def test_non_length_incomplete_response_does_not_split():
    calls=[]
    def request(batch, old, allowed):
        calls.append(batch)
        raise IncompleteModelResponse(finish_reason='content_filter')
    with pytest.raises(IncompleteModelResponse):
        plan_action_batches(['a','b'], {}, {}, {}, request)
    assert len(calls) == 1


def test_casp_adapter_plans_all_batches_before_execution(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    from casp_mem.trace_context import current_context
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'internal')
    observations = []
    class LLM:
        def generate_response(self, **kwargs):
            observations.append(current_context())
            if len(observations) == 1:
                return json.dumps({'facts':['fact1','fact2','fact3','fact4','fact5']})
            return json.dumps({'memory':[{'event':'ADD','text':'fact1'}]})
    memory = SimpleNamespace(config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
                             llm=LLM(), embedding_model=SimpleNamespace(embed=lambda *args:[0.1]))
    adapter = Mem0Adapter(memory, None, multi_anchor=False, independent_actions=True)
    adapter.action_batch_size = 4
    adapter.search = lambda *args, **kwargs: []
    def execute(actions, *args):
        assert len(observations) == 3
        assert actions == [{'event':'ADD', 'text':'fact1'}]
        return {'results': [], 'action_audit': {'actions': []}}
    adapter._execute_independent_actions = execute
    result = adapter.add('evidence', user_id='user')
    assert [observations[1]['batch_size'], observations[2]['batch_size']] == [4,1]
    assert result['action_batch_summary']['duplicate_actions_removed'] == 1


def test_cross_batch_valid_id_is_not_applied_when_absent_from_its_batch(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'internal')
    class LLM:
        def __init__(self): self.n = 0
        def generate_response(self, **kwargs):
            self.n += 1
            if self.n == 1: return json.dumps({'facts':['a','b','c','d','e']})
            if self.n in (2, 3):
                return json.dumps({'memory':[{'event':'UPDATE','id':'1','text':'wrong target'},
                                              {'event':'ADD','text':'a'}]})
            return json.dumps({'memory':[{'event':'ADD','text':'e'}]})
    writes=[]
    memory = SimpleNamespace(config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        llm=LLM(), embedding_model=SimpleNamespace(embed=lambda *args:[0.1]),
        _create_memory=lambda text, embeddings, metadata: writes.append(text) or text)
    pipeline=SimpleNamespace(llm=SimpleNamespace(classify_independence=lambda *args:{'verdict':'INDEPENDENT','reason':'separate'}))
    adapter=Mem0Adapter(memory,pipeline,multi_anchor=False,independent_actions=True)
    adapter.action_batch_size=4
    adapter.search=lambda fact, **kwargs:[{'id':'second' if fact=='e' else 'first', 'memory':'old'}]
    result=adapter.add('evidence',user_id='user')
    entries=result['action_audit']['actions']
    assert entries[0]['status']=='skipped_invalid_id'
    assert entries[0]['reason']=='id outside batch candidate map'
    assert writes == ['a','e']


def test_conflicting_actions_for_one_target_are_repaired_within_batch(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'internal')
    responses = [
        json.dumps({'facts': ['new fact one', 'new fact two']}),
        json.dumps({'memory': [
            {'event': 'UPDATE', 'id': '0', 'text': 'first proposal'},
            {'event': 'DELETE', 'id': '0'},
        ]}),
        json.dumps({'memory': [{'event': 'UPDATE', 'id': '0', 'text': 'repaired proposal'}]}),
    ]
    prompts = []

    class LLM:
        def generate_response(self, **kwargs):
            prompts.append(kwargs['messages'][-1]['content'])
            return responses.pop(0)

    memory = SimpleNamespace(
        config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        llm=LLM(), embedding_model=SimpleNamespace(embed=lambda *args: [0.1]))
    adapter = Mem0Adapter(memory, None, multi_anchor=False, independent_actions=True)
    adapter.action_batch_size = 4
    adapter.search = lambda *args, **kwargs: [{'id': 'old', 'memory': 'old fact'}]
    executed = []
    adapter._execute_independent_actions = lambda actions, *args: (
        executed.extend(actions) or {'results': [], 'action_audit': {'actions': []}})

    adapter.add('evidence', user_id='user')

    assert len(prompts) == 3
    assert 'at most one UPDATE or DELETE per existing id' in prompts[1]
    assert len(executed) == 1
    assert executed[0]['event'] == 'UPDATE' and executed[0]['text'] == 'repaired proposal'


def test_fact_retrieval_and_independent_action_preflight_are_parallel_ordered(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'internal')
    retrieval_barrier = threading.Barrier(4)
    retrieval_calls = []
    retrieval_lock = threading.Lock()

    class LLM:
        def generate_response(self, **kwargs):
            if kwargs['messages'][0].get('role') == 'system':
                return json.dumps({'facts': list('abcde')})
            return json.dumps({'memory': [{'event': 'ADD', 'text': 'new'}]})

    memory = SimpleNamespace(
        config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        llm=LLM(), embedding_model=SimpleNamespace(embed=lambda fact, *_: [fact]))
    adapter = Mem0Adapter(memory, None, multi_anchor=False, independent_actions=False)
    adapter.action_batch_size = 4
    adapter.action_concurrency = 4

    def search(fact, **kwargs):
        with retrieval_lock:
            ticket = len(retrieval_calls)
            retrieval_calls.append(fact)
        if ticket < 4:
            retrieval_barrier.wait(timeout=5)
        return []

    adapter.search = search
    writes = []
    memory._create_memory = lambda text, embeddings, metadata: writes.append(text) or str(len(writes))

    adapter.add('evidence', user_id='user')

    assert set(retrieval_calls) == set('abcde')
    assert writes == ['new']


def test_independent_update_and_delete_preflight_parallelize_but_commit_in_order():
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    preflight_barrier = threading.Barrier(2)
    commits = []

    class Memory:
        def __init__(self):
            self.vector_store = self
            self.payloads = {'update-id': 'old update', 'delete-id': 'old delete'}
        def get(self, vector_id):
            text = self.payloads.get(vector_id)
            return SimpleNamespace(payload={'data': text, 'user_id': 'user'}) if text else None

    class LLM:
        def classify_delete(self, old, evidence):
            preflight_barrier.wait(timeout=5)
            return {'decision': 'FULL', 'whole_confirmed': True, 'reason': 'confirmed'}

    adapter = Mem0Adapter(Memory(), SimpleNamespace(llm=LLM()), multi_anchor=False,
                          independent_actions=True)
    adapter.action_concurrency = 2

    def prepare(memory_id, **kwargs):
        preflight_barrier.wait(timeout=5)
        return ({'data': adapter.memory.payloads[memory_id], 'user_id': 'user'},
                SimpleNamespace(text='updated', cache=None, anchors=[], patches=[], stages=['step1', 'step4']))

    adapter._prepare_update = prepare
    adapter.update = lambda memory_id, **kwargs: (
        commits.append(('UPDATE', memory_id)) or
        {'id': memory_id, 'event': 'UPDATE', 'memory': 'updated', 'stages': ['step1', 'step4']})
    adapter.delete = lambda memory_id, **kwargs: (
        commits.append(('DELETE', memory_id)) or {'id': memory_id, 'event': 'DELETE'})
    result = adapter._execute_independent_actions(
        [{'event': 'UPDATE', 'id': '0', 'text': 'new update'},
         {'event': 'DELETE', 'id': '1'}],
        [], None, {'0': 'update-id', '1': 'delete-id'},
        {'update-id': 'old update', 'delete-id': 'old delete'}, {}, [], 'evidence', 'user', None)

    assert commits == [('UPDATE', 'update-id'), ('DELETE', 'delete-id')]
    assert [row['event'] for row in result['results']] == ['UPDATE', 'DELETE']


def test_optional_truncated_sample_is_saved_only_for_requested_action(monkeypatch, tmp_path):
    from scripts.run_benchmark import RealBackend
    path = tmp_path / 'sample.json'
    monkeypatch.setenv('HALU_TRUNCATED_SAMPLE', str(path))
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason='length', message=SimpleNamespace(content='partial output'))],
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=4096))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response)))
    backend = RealBackend.__new__(RealBackend); backend._usage = []
    backend.instrument(client)
    with trace_context(session_idx=25, stage='mem0_action'):
        with pytest.raises(IncompleteModelResponse):
            client.chat.completions.create(max_tokens=4096)
    sample = json.loads(path.read_text())
    assert sample['content'] == 'partial output' and sample['context']['session_idx'] == 25
    assert path.stat().st_mode & 0o777 == 0o600
