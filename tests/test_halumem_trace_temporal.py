import json
from types import SimpleNamespace

import pytest

from casp_mem.errors import IncompleteModelResponse, JSONRetriesExhausted
from casp_mem.integration.delete_guard import DeleteGuard
from casp_mem.trace_context import trace_context, current_context
from scripts.halumem_probe_retry import call
from scripts.run_benchmark import RealBackend


def test_instrument_preserves_real_finish_reason_and_retries_log_context(monkeypatch, tmp_path):
    path = tmp_path / 'json_retries.jsonl'
    monkeypatch.setenv('HALU_JSON_RETRY_LOG', str(path))
    usage = SimpleNamespace(prompt_tokens=123, completion_tokens=4096)
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason='length', message=SimpleNamespace(content='{}'))], usage=usage)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response)))
    backend = RealBackend.__new__(RealBackend)
    backend._usage = []
    backend.instrument(client)
    request = {'messages': [{'role': 'user', 'content': 'private'}], 'max_tokens': 4096,
               'extra_body': {'chat_template_kwargs': {'enable_thinking': True}}}
    with trace_context(session_idx=25, stage='mem0_action'):
        with pytest.raises(JSONRetriesExhausted):
            call(client.chat.completions.create, (), request)
    events = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(events) == 3
    for i, event in enumerate(events, 1):
        assert (event['session_idx'], event['stage'], event['attempt']) == (25, 'mem0_action', i)
        assert (event['finish_reason'], event['choices_empty'], event['error_type']) == ('length', False, 'IncompleteModelResponse')
        assert (event['max_tokens'], event['thinking'], event['input_tokens'], event['output_tokens']) == (4096, True, 123, 4096)
        assert 'private' not in json.dumps(event)
    assert current_context() == {}


def test_empty_choices_are_recorded(monkeypatch, tmp_path):
    path = tmp_path / 'events'
    monkeypatch.setenv('HALU_JSON_RETRY_LOG', str(path))
    error = IncompleteModelResponse(choices_empty=True, max_tokens=64)
    def fail(**kwargs): raise error
    with trace_context(session_idx=39, stage='mem0_fact'):
        with pytest.raises(JSONRetriesExhausted):
            call(fail, (), {'messages': [{'role': 'user', 'content': 'x'}], 'max_tokens': 64})
    event = json.loads(path.read_text().splitlines()[0])
    assert event['choices_empty'] is True and event['finish_reason'] is None


def test_qa_attempts_log_original_session_and_response_metadata(monkeypatch, tmp_path):
    import sys
    from scripts import run_halumem_probe as probe
    path = tmp_path / 'events.jsonl'
    monkeypatch.setenv('HALU_JSON_RETRY_LOG', str(path))
    class Backend:
        def update(self, *args): return {'result': {'results': []}}
        def read(self, *args): return []
        def search(self, *args): return []
        def close(self): pass
    class Client:
        def __init__(self, **kwargs):
            self.count = 0
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        def create(self, **kwargs):
            self.count += 1
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason='length' if self.count == 1 else 'stop',
                message=SimpleNamespace(content='answer'))], usage=SimpleNamespace(prompt_tokens=20, completion_tokens=8))
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'prompts', SimpleNamespace(PROMPT_MEMZERO='{context}{question}'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(OpenAI=Client))
    user = {'uuid': 'abc', 'persona_info': 'Name: Alex; Gender: X', 'sessions': [{
        'dialogue': [{'role': 'user', 'content': 'fact'}], 'memory_points': [],
        'questions': [{'question': 'question'}]}]}
    result = probe.process_user(user, tmp_path, 'casp', {}, lambda *a: Backend(), session_indices=[25], total_sessions=65)
    events = [json.loads(line) for line in path.read_text().splitlines()]
    assert result['sessions'][0]['questions'][0]['system_response'] == 'answer'
    assert [(e['session_idx'], e['stage'], e['attempt'], e['finish_reason'], e['status']) for e in events] == [
        (25, 'qa', 1, 'length', 'retry'), (25, 'qa', 2, 'stop', 'success')]
    assert all(e['max_tokens'] == 4096 and e['thinking'] is False and e['input_tokens'] == 20 for e in events)


def test_replay_output_rejects_source_and_existing_directories(tmp_path):
    from scripts.replay_halumem_sessions import validate_output
    source = tmp_path / 'old'; source.mkdir()
    with pytest.raises(ValueError): validate_output(source / 'replay', source)
    with pytest.raises(ValueError): validate_output(tmp_path, source)
    assert validate_output(tmp_path / 'new', source) == tmp_path / 'new'


def test_replay_uses_six_independent_final_state_copies(monkeypatch, tmp_path):
    import io
    import os
    import sys
    from scripts import replay_halumem_sessions as replay, run_halumem_probe as probe
    source = tmp_path / 'original'; source.mkdir()
    (source / 'run.json').write_text(json.dumps({'dataset_path': 'unused', 'method': 'casp', 'config': {}}))
    work = source / 'work' / 'user-id'
    (work / 'memory_qdrant').mkdir(parents=True)
    (work / 'anchor_qdrant').mkdir()
    (work / 'memory_qdrant' / 'state').write_text('original')
    user = {'uuid': 'user-id', 'sessions': [{'number': n} for n in range(1, 66)]}
    monkeypatch.setattr(probe, 'load_user', lambda path: (None, None, [user]))
    calls = []
    def run(isolated, target, method, cfg, **kwargs):
        from scripts.halumem_full_local import OFFICIAL
        assert str(OFFICIAL) in sys.path
        state = target / 'memory_qdrant' / 'state'
        assert state.read_text() == 'original'
        assert os.environ['CUDA_VISIBLE_DEVICES'] == ''
        state.write_text('changed in copy')
        calls.append((isolated['sessions'][0]['number'], kwargs['session_indices'][0]))
        return {'sessions': [{}]}
    monkeypatch.setattr(probe, 'process_user', run)
    class Opener:
        def open(self, *args, **kwargs): return io.BytesIO(b'{"data":[{"id":"Qwen3-8B-local"}]}')
    monkeypatch.setattr(replay.urllib.request, 'build_opener', lambda *args: Opener())
    for name in ('CUDA_VISIBLE_DEVICES', 'NO_PROXY', 'no_proxy', 'HALU_JSON_RETRY_LOG'):
        monkeypatch.delenv(name, raising=False)
    output = tmp_path / 'isolated'
    monkeypatch.setattr(sys, 'argv', ['replay', '--source-run', str(source), '--output-dir', str(output)])
    replay.main()
    assert calls == [(i, i) for i in (25, 39, 48, 53, 60, 62)]
    assert (work / 'memory_qdrant' / 'state').read_text() == 'original'


def temporal_adapter(verdict, confirmation):
    calls = []
    llm = SimpleNamespace(classify_delete=lambda old, evidence: verdict,
                          classify_temporal_change=lambda old, evidence: confirmation)
    adapter = SimpleNamespace(_get=lambda *a: SimpleNamespace(payload={'data': 'Current role harms well-being'}),
                              pipeline=SimpleNamespace(llm=llm),
                              update=lambda mid, **kw: calls.append((mid, kw)) or {'event': 'UPDATE', 'stages': ['step1', 'step4']},
                              delete=lambda *a, **kw: calls.append(('delete', kw)) or {'event': 'DELETE'})
    return adapter, calls


def test_temporal_delete_routes_to_normal_audited_update():
    evidence = 'Previously the job was stressful. Now the new job is healthier.'
    verdict = {'decision': 'TEMPORAL_UPDATE', 'reason': 'new role', 'explicit_forget': False,
               'past_quote': 'Previously the job was stressful', 'current_quote': 'Now the new job is healthier'}
    confirmation = {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': verdict['past_quote'], 'new_quote': verdict['current_quote']}
    adapter, calls = temporal_adapter(verdict, confirmation)
    result = DeleteGuard(adapter).handle('id', evidence, 'user')
    assert result['event'] == 'UPDATE' and result['delete_resolution'] == 'TEMPORAL_UPDATE'
    assert result['stages'] == ['delete_guard', 'step1', 'step4']
    assert calls == [('id', {'raw_evidence': evidence, 'user_id': 'user'})]


def test_temporal_update_runs_real_adapter_pipeline_and_writes():
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    evidence = 'Previously my job was stressful. Now my new job is healthier.'
    past, current = 'Previously my job was stressful', 'Now my new job is healthier'
    verdict = {'decision': 'TEMPORAL_UPDATE', 'reason': 'new job', 'explicit_forget': False,
               'past_quote': past, 'current_quote': current}
    confirmation = {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': past, 'new_quote': current}
    class Memory:
        def __init__(self):
            self.payload = {'data': 'Current job is stressful', 'user_id': 'user'}
            self.vector_store = self
        def get(self, vector_id): return SimpleNamespace(payload=self.payload.copy())
        def _update_memory(self, memory_id, text, embeddings, metadata):
            self.payload = {**metadata, 'data': text}
    class Pipeline:
        llm = SimpleNamespace(classify_delete=lambda *a: verdict,
                              classify_temporal_change=lambda *a: confirmation)
        def run(self, old, raw_evidence, cache):
            assert old == 'Current job is stressful' and raw_evidence == evidence
            return SimpleNamespace(text='Previous job was stressful', cache=None, anchors=[], patches=[],
                                   stages=['step1', 'step2', 'patch_check', 'step4'])
    memory = Memory()
    adapter = Mem0Adapter(memory, Pipeline(), multi_anchor=False)
    result = DeleteGuard(adapter).handle('id', evidence, 'user')
    assert result['event'] == 'UPDATE' and result['delete_resolution'] == 'TEMPORAL_UPDATE'
    assert result['stages'][-1] == 'step4'
    assert memory.payload['data'] == 'Previous job was stressful'


@pytest.mark.parametrize('mutation', ['missing_quote', 'forget', 'unconfirmed', 'invented_quote'])
def test_temporal_delete_fails_closed(mutation):
    evidence = 'Previously the job was stressful. Now the new job is healthier.'
    verdict = {'decision': 'TEMPORAL_UPDATE', 'reason': 'new role', 'explicit_forget': False,
               'past_quote': 'Previously the job was stressful', 'current_quote': 'Now the new job is healthier'}
    confirmation = {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': verdict['past_quote'], 'new_quote': verdict['current_quote']}
    if mutation == 'missing_quote': verdict.pop('past_quote')
    if mutation == 'forget': evidence += ' Please forget this memory.'
    if mutation == 'unconfirmed': confirmation['kind'] = 'UNCERTAIN'
    if mutation == 'invented_quote': confirmation['new_quote'] = 'invented'
    adapter, calls = temporal_adapter(verdict, confirmation)
    assert DeleteGuard(adapter).handle('id', evidence, 'user')['event'] == 'RETAIN'
    assert not calls
