import json
from types import SimpleNamespace

from scripts.run_benchmark import RealBackend, UpdateFailure
from scripts.run_bemula import MemoryAdapter


def test_vllm_request_mapping_preserves_legacy_limits_and_thinking(monkeypatch):
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{}'))],
                               usage=SimpleNamespace(completion_tokens=1))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    backend = RealBackend.__new__(RealBackend)
    backend._usage = None
    backend.instrument(client)
    monkeypatch.setenv('CASP_BEMULA_VLLM', '1')
    client.chat.completions.create(model='model', max_tokens=1024, temperature=0)
    client.chat.completions.create(model='model', extra_body={'casp_max_new_tokens': 4096,
                                   'chat_template_kwargs': {'enable_thinking': True}})
    client.chat.completions.create(model='model')
    assert [call['max_tokens'] for call in calls] == [1024, 4096, 10000]
    assert all((call['temperature'], call['top_p'], call['seed']) == (0.6, 0.95, 42) for call in calls)
    assert all(call['extra_body']['top_k'] == 20 and call['extra_body']['min_p'] == 0 for call in calls)
    assert calls[0]['extra_body']['chat_template_kwargs']['enable_thinking'] is False
    assert calls[1]['extra_body']['chat_template_kwargs']['enable_thinking'] is True
    assert 'casp_max_new_tokens' not in calls[1]['extra_body']


def test_invalid_id_is_logged_and_other_update_errors_propagate(tmp_path):
    class Backend:
        error = "invalid Mem0 action id '22'; allowed existing ids: ['0']"
        def update(self, evidence, user_id):
            raise UpdateFailure(self.error, [])
    backend = Backend()
    adapter = MemoryAdapter(backend, 'casp', tmp_path)
    adapter.reset()
    adapter._write([{'role': 'user', 'content': 'test'}])
    assert 'invalid Mem0 action id' in json.loads((tmp_path/'invalid_ids.jsonl').read_text())['error']
    backend.error = 'model response truncated or incomplete'
    import pytest
    with pytest.raises(UpdateFailure, match='truncated'):
        adapter._write([{'role': 'user', 'content': 'test'}])
