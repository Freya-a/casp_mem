import json
import sys

from scripts.run_benchmark import run_sample
from tests.test_benchmark_runner import row


def make_worker(path):
    path.write_text('''import json, sys, uuid\nnotes = []\nfor line in sys.stdin:\n    req = json.loads(line)\n    op = req["op"]\n    if op == "seed":\n        notes.append({"id": str(uuid.uuid4()), "memory": req["text"]})\n        result = None\n    elif op == "read": result = notes\n    elif op == "search": result = notes\n    elif op == "answer": result = "answer:" + req["question"]\n    elif op == "update":\n        notes.append({"id": str(uuid.uuid4()), "memory": req["text"]})\n        result = {"result": {"results": [{"event": "ADD", "id": notes[-1]["id"]}]}, "model_calls": [{"output_tokens": 7}]}\n    else: raise ValueError(op)\n    print(json.dumps({"ok": True, "result": result}), flush=True)\n''')


def test_amem_bridge_per_attempt_and_evaluator_fields(tmp_path, monkeypatch):
    from scripts import amem_bridge
    worker = tmp_path / 'worker.py'
    make_worker(worker)
    monkeypatch.setattr(amem_bridge, 'AMEM_PYTHON', sys.executable)
    monkeypatch.setattr(amem_bridge, 'AMEM_WORKER', worker)
    cfg = {'models': {'llm_service_url': 'http://127.0.0.1:18888/v1', 'llm_served_name': 'Qwen3-8B-local', 'embedding_path': 'unused'}}
    backend = amem_bridge.AMemBackend('amem', cfg, tmp_path)
    try:
        first = run_sample(row('first'), 'amem', backend, 'user-first')
        second = run_sample(row('second'), 'amem', backend, 'user-second')
    finally:
        backend.close()
    for result in (first, second):
        assert result['status'] == 'success', result
        assert len(result['database_readback']) == 2
        assert result['database_readback'][1]['memory'] == 'New fact.'
        assert result['total_output_tokens'] == 7 and result['latency_ms'] >= 0
        assert all(result[k] for k in ('qa_invariant_before_pred', 'qa_updated_pred', 'qa_invariant_after_pred', 'official_qa_pred'))
    assert first['initial_database_readback'][0]['id'] != second['initial_database_readback'][0]['id']


def test_amem_bridge_rejects_invalid_worker_response(tmp_path, monkeypatch):
    from scripts import amem_bridge
    worker = tmp_path / 'broken.py'
    worker.write_text('import sys\nfor line in sys.stdin: print("not-json", flush=True)\n')
    monkeypatch.setattr(amem_bridge, 'AMEM_PYTHON', sys.executable)
    monkeypatch.setattr(amem_bridge, 'AMEM_WORKER', worker)
    cfg = {'models': {'llm_service_url': 'http://127.0.0.1:18888/v1', 'llm_served_name': 'Qwen3-8B-local', 'embedding_path': 'unused'}}
    backend = amem_bridge.AMemBackend('amem', cfg, tmp_path)
    try:
        result = run_sample(row(), 'amem', backend, 'unique')
    finally:
        backend.close()
    assert result['status'] == 'failed' and result['failed_phase'] == 'seed'


def test_worker_reads_all_notes_and_reports_real_update_usage():
    from scripts.amem_worker import AMemWorker
    from types import SimpleNamespace
    class Memory:
        def __init__(self): self.memories = {}; self.retriever = SimpleNamespace(collection=SimpleNamespace(get=lambda **kwargs: {'ids': list(self.memories)}))
        def add_note(self, text):
            ident = str(len(self.memories) + 1)
            self.memories[ident] = SimpleNamespace(content=text)
            return ident
        def search(self, question, k=5): return [{'id': key, 'content': note.content} for key, note in self.memories.items()]
    memory = Memory()
    w = AMemWorker(memory, None, 'model')
    w.execute({'op': 'seed', 'text': 'old'})
    result = w.execute({'op': 'update', 'text': 'new'})
    assert result['result']['results'][0]['event'] == 'ADD'
    assert result['model_calls'] == []
    assert [x['memory'] for x in w.execute({'op': 'read'})] == ['old', 'new']
    assert w.execute({'op': 'search', 'question': 'q'})[0]['memory'] == 'old'


def test_worker_refuses_inconsistent_memory_and_chroma_ids():
    from scripts.amem_worker import AMemWorker
    from types import SimpleNamespace
    import pytest
    memory = SimpleNamespace(memories={'a': SimpleNamespace(content='old')}, retriever=SimpleNamespace(collection=SimpleNamespace(get=lambda **kwargs: {'ids': []})))
    with pytest.raises(ValueError, match='disagree'):
        AMemWorker(memory, None, 'model').execute({'op': 'read'})


def test_amem_is_registered_as_a_distinct_benchmark_method():
    from scripts.run_benchmark import METHODS
    from scripts.amem_bridge import AMemBackend
    assert METHODS['amem'] is AMemBackend


def test_halu_update_retrieval_is_captured_for_official_evaluation():
    from tests.test_benchmark_runner import Backend
    sample = row()
    sample['source']['original_memory_point'] = {'memory_content': 'official update query', 'is_update': 'True', 'original_memories': ['old']}
    backend = Backend()
    backend.search_update = lambda query, user_id: [{'id': 'seed', 'memory': 'New fact.', 'timestamp': '202612081200'}]
    result = run_sample(sample, 'amem', backend, 'unique')
    assert result['status'] == 'success'
    assert result['halumem_update_retrieval']['query'] == 'official update query'
    assert result['halumem_update_retrieval']['hits'] == [{'id': 'seed', 'memory': 'New fact.', 'timestamp': '202612081200'}]


def test_runner_binds_bridge_failures_to_its_own_update_failure_class():
    import runpy
    from pathlib import Path
    from scripts.amem_bridge import AMemBackend
    previous = AMemBackend.update_failure_type
    try:
        module = runpy.run_path(str(Path(__file__).parents[1] / 'scripts' / 'run_benchmark.py'), run_name='isolated_benchmark_runner')
        assert module['AMemBackend'].update_failure_type is module['UpdateFailure']
    finally:
        AMemBackend.update_failure_type = previous
