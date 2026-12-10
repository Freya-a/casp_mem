import json
import sys
from types import SimpleNamespace

import pytest

from scripts.run_benchmark import run_sample
from tests.test_benchmark_runner import row


def test_lightmem_bridge_isolates_attempts_and_preserves_runner_contract(tmp_path, monkeypatch):
    from scripts import lightmem_bridge
    from tests.test_amem_bridge import make_worker

    worker = tmp_path / 'worker.py'
    make_worker(worker)
    monkeypatch.setattr(lightmem_bridge, 'LIGHTMEM_PYTHON', sys.executable)
    monkeypatch.setattr(lightmem_bridge, 'LIGHTMEM_WORKER', worker)
    cfg = {'models': {'llm_service_url': 'http://127.0.0.1:18888/v1',
                      'llm_served_name': 'Qwen3-8B-local', 'embedding_path': 'unused'}}
    backend = lightmem_bridge.LightMemBackend('lightmem', cfg, tmp_path)
    try:
        first = run_sample(row('first'), 'lightmem', backend, 'user-first')
        second = run_sample(row('second'), 'lightmem', backend, 'user-second')
    finally:
        backend.close()
    assert first['status'] == second['status'] == 'success'
    assert first['initial_database_readback'][0]['memory'] == 'Old fact. Keep fact.'
    assert [item['memory'] for item in first['database_readback']] == ['Old fact. Keep fact.', 'New fact.']
    assert first['total_output_tokens'] == 7
    assert first['initial_database_readback'][0]['id'] != second['initial_database_readback'][0]['id']
    assert (tmp_path / 'lightmem_attempts' / 'user-first').is_dir()
    assert (tmp_path / 'lightmem_attempts' / 'user-second').is_dir()


def test_worker_exact_seed_evidence_timestamp_queue_and_full_readback():
    from scripts.lightmem_worker import LightMemWorker
    entries = []
    calls = []

    class Memory:
        embedding_retriever = SimpleNamespace(get_all=lambda **kw: list(entries))
        def offline_update(self, records):
            for entry in records:
                entries.append({'id': entry.id, 'payload': {'memory': entry.memory, 'float_time_stamp': entry.float_time_stamp}})
        def add_memory(self, **kw):
            calls.append(('add', kw))
            entries.append({'id': 'new', 'payload': {'memory': 'new fact', 'float_time_stamp': 2}})
            return {'api_call_nums': 1, 'add_output_prompt': ['{"data": []}']}
        def construct_update_queue_all_entries(self, **kw):
            calls.append(('queue', kw))
            entries[1]['payload']['update_queue'] = [{'id': entries[0]['id'], 'score': 0.82}]
        def offline_update_all_entries(self, **kw):
            calls.append(('update', kw))
            entries[0]['payload']['memory'] = 'old updated'

    class Entry:
        def __init__(self, **kw): self.__dict__.update(kw); self.id = 'seed'

    worker = LightMemWorker(Memory(), None, 'model', Entry)
    worker.execute({'op': 'seed', 'text': 'old exact'})
    result = worker.execute({'op': 'update', 'text': 'new evidence'})
    assert [x['memory'] for x in worker.execute({'op': 'read'})] == ['old updated', 'new fact']
    assert calls[0][1]['messages'][0]['role'] == 'user'
    assert calls[0][1]['force_segment'] is calls[0][1]['force_extract'] is True
    assert calls[0][1]['messages'][0]['time_stamp'] > '2000-01-01T00:00:00'
    assert calls[1][0] == 'queue' and calls[2][1]['score_threshold'] == 0.8
    new_queue = next(item for item in result['queue_scores'] if item['id'] == 'new')
    assert new_queue['candidates'][0]['score'] == 0.82
    assert {'event': 'UPDATE', 'id': 'seed', 'old_memory': 'old exact', 'memory': 'old updated'} in result['result']['results']
    assert {'event': 'ADD', 'id': 'new', 'memory': 'new fact'} in result['result']['results']


def test_threadpool_map_propagates_worker_exception():
    from scripts.lightmem_worker import checked_threadpool_maps
    import concurrent.futures
    with pytest.raises(RuntimeError, match='worker failure'):
        with checked_threadpool_maps():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                executor.map(lambda _: (_ for _ in ()).throw(RuntimeError('worker failure')), [1])


def test_worker_reports_deleted_existing_memory():
    from scripts.lightmem_worker import LightMemWorker
    entries = [{'id': 'old', 'payload': {'memory': 'old fact'}}]
    class Memory:
        embedding_retriever = SimpleNamespace(get_all=lambda **kw: list(entries))
        def add_memory(self, **kw): return {'api_call_nums': 1}
        def construct_update_queue_all_entries(self, **kw): pass
        def offline_update_all_entries(self, **kw): entries.clear()
    result = LightMemWorker(Memory(), None, 'model', object).execute({'op': 'update', 'text': 'new'})
    assert result['result']['results'] == [{'event': 'DELETE', 'id': 'old', 'old_memory': 'old fact'}]


def test_invalid_model_json_is_rejected():
    from scripts.lightmem_worker import validate_model_json
    with pytest.raises(ValueError, match='JSON'):
        validate_model_json('broken', 'extract')
    with pytest.raises(ValueError, match='action'):
        validate_model_json('{"action":"update","new_memory":null}', 'update')


def test_worker_reports_model_parse_error_even_if_upstream_swallows_it():
    from scripts.lightmem_worker import LightMemWorker
    class Completions:
        def create(self, **kwargs):
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='not JSON'))],
                                   usage=SimpleNamespace(completion_tokens=4))
    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    class Memory:
        embedding_retriever = SimpleNamespace(get_all=lambda **kw: [])
        def add_memory(self, **kwargs):
            try: client.chat.completions.create()
            except ValueError: pass  # Upstream catches extraction exceptions.
            return {'api_call_nums': 1}
    worker = LightMemWorker(Memory(), client, 'model', object)
    with pytest.raises(RuntimeError, match='invalid model JSON'):
        worker.execute({'op': 'update', 'text': 'evidence'})
    assert worker.last_usage[0]['output_tokens'] == 4


def test_lightmem_is_registered():
    from scripts.lightmem_bridge import LightMemBackend
    from scripts.run_benchmark import METHODS
    assert METHODS['lightmem'] is LightMemBackend
