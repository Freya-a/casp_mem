import json
import math
from types import SimpleNamespace

import pytest

from scripts.run_benchmark import run_sample
from tests.test_benchmark_eval_integration import sample


class FakeEncoder:
    def encode(self, texts, **kwargs):
        if isinstance(texts, str):
            texts = [texts]
        return [[float('new' in x.lower()), float('old' in x.lower()), 1.] for x in texts]


class FakeClient:
    def __init__(self):
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        prompt = kwargs['messages'][-1]['content']
        content = 'answer' if 'Question:' in prompt else 'summary %d' % len(self.calls)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content=content))],
                               usage=SimpleNamespace(completion_tokens=3))


@pytest.fixture
def backend(tmp_path, monkeypatch):
    from scripts import memorybank_backend as mb
    client = FakeClient()
    monkeypatch.setattr(mb, 'make_client', lambda models: client)
    monkeypatch.setattr(mb, 'make_encoder', lambda models: FakeEncoder())
    cfg = {'seed': 42, 'models': {'llm_service_url': 'http://127.0.0.1:18888/v1',
           'llm_served_name': 'Qwen3-8B-local', 'embedding_path': 'model/Qwen3-Embedding-0.6B'}}
    return mb.MemoryBankBackend('memorybank', cfg, tmp_path), client


def test_original_forgetting_formula_and_same_day():
    from scripts.memorybank_backend import forgetting_curve
    assert forgetting_curve(0, 3) == 1.0
    assert forgetting_curve(5, 2) == pytest.approx(math.exp(-2))


def test_attempt_isolation_and_complete_readback(backend, tmp_path):
    b, _ = backend
    b.seed('Old fact.', 'first')
    assert [x['memory'] for x in b.read('first')] == ['Old fact.']
    outcome = b.update('New fact.', 'first')
    rows = b.read('first')
    assert [x['memory'] for x in rows[:2]] == ['Old fact.', 'New fact.']
    assert {x['kind'] for x in rows} == {'history', 'summary', 'personality', 'overall_history', 'overall_personality'}
    assert len(rows) == 6 and len({x['id'] for x in rows}) == 6
    assert len(outcome['model_calls']) == 4 and sum(x['output_tokens'] for x in outcome['model_calls']) == 12
    assert outcome['result']['results'][0]['event'] == 'ADD'
    saved = json.loads((tmp_path / 'memorybank_attempts' / 'first' / 'memory.json').read_text())
    assert len(saved['records']) == 6
    b.seed('Other fact.', 'second')
    assert [x['memory'] for x in b.read('second')] == ['Other fact.']
    with pytest.raises(ValueError, match='isolation'):
        b.read('first')
    assert (tmp_path / 'memorybank_attempts' / 'first' / 'memory.json').exists()


def test_search_reinforces_only_hits_and_does_not_forget_same_day(backend):
    b, _ = backend
    b.seed('Old fact.', 'first')
    original = b.read('first')[0]
    hits = b.search('Old', 'first')
    assert hits[0]['id'] == original['id'] and hits[0]['timestamp']
    changed = b.read('first')[0]
    assert changed['memory_strength'] == 2
    assert changed['last_recall_date'] == changed['timestamp']
    assert changed['memory'] == 'Old fact.'


def test_index_build_applies_original_retention_at_fixed_same_day(backend, monkeypatch):
    from scripts import memorybank_backend as mb
    b, _ = backend
    calls = []
    original = mb.forgetting_curve
    monkeypatch.setattr(mb, 'forgetting_curve', lambda t, s: calls.append((t, s)) or original(t, s))
    b.seed('Old fact.', 'first')
    b.search('Old', 'first')
    b.update('New fact.', 'first')
    assert (0, 1) in calls and (0, 2) in calls
    assert [x['memory'] for x in b.read('first') if x['kind'] == 'history'] == ['Old fact.', 'New fact.']


def test_update_failure_preserves_partial_readback_and_usage(backend):
    b, client = backend
    original = client.create
    def create(**kwargs):
        if 'Question:' not in kwargs['messages'][-1]['content']:
            raise RuntimeError('mock failure')
        return original(**kwargs)
    client.create = create
    client.chat.completions.create = client.create
    result = run_sample(sample('h', 'HaluMem-Medium'), 'memorybank', b, 'unique')
    assert result['status'] == 'failed' and result['failed_phase'] == 'update'
    assert [r['memory'] for r in result['database_readback']] == ['Old fact. Keep fact.', 'New fact.']
    assert result['model_calls'] == [{'output_tokens': None, 'status': 'error'}]
    assert result['total_output_tokens'] is None


def test_runner_and_evaluator_halu_fields_and_complete_audit(backend, tmp_path):
    from eval.evaluate import evaluate
    from eval.judge_client import CachedJudge
    b, client = backend
    s = sample('h', 'HaluMem-Medium')
    s['source']['original_memory_point'] = {'memory_content': 'New fact.', 'is_update': 'True', 'original_memories': ['Old fact.']}
    result = run_sample(s, 'memorybank', b, 'unique')
    assert result['status'] == 'success', result
    assert len(result['initial_database_readback']) == 1
    assert len(result['database_readback']) == 6
    assert result['total_output_tokens'] == 12
    assert result['pred_affected_ids'] is None and result['guard_rejected'] is None
    assert result['halumem_update_retrieval']['query'] == 'New fact.'
    assert all(x['memory'] and x['timestamp'] for x in result['halumem_update_retrieval']['hits'])
    audit_prompts = []
    def judge(prompt):
        if 'database_memories' in prompt:
            audit_prompts.append(prompt)
            return json.dumps({'evidence': ' '.join('[%d]' % i for i in range(6)), 'reason': 'test', 'verdict': 'yes'})
        if '# Information for Evaluation' in prompt or 'evaluate the update accuracy' in prompt:
            return '```json\n{"evaluation_result":"Correct"}\n```'
        return 'yes'
    metrics = evaluate([s], [result], CachedJudge(tmp_path/'judge', {'mode': 'mock'}, judge))['groups']['Overall']['metrics']
    assert metrics['joint_update_success']['n'] == 1
    assert metrics['halumem_update_correct_rate']['n'] == 1
    assert metrics['output_tokens']['value'] == 12
    assert audit_prompts and all('Old fact.' in p and 'New fact.' in p and 'summary' in p for p in audit_prompts)
    assert all(c['model'] == 'Qwen3-8B-local' for c in client.calls)


def test_duplicate_attempt_directory_and_user_mismatch_are_rejected(backend):
    b, _ = backend
    b.seed('Old', 'id')
    with pytest.raises(FileExistsError):
        b.seed('replace', 'id')
    with pytest.raises(ValueError):
        b.seed('escape', '../escape')


def test_existing_amem_manifest_runner_hash_is_preserved_only_for_known_memorybank_changes():
    from pathlib import Path
    from scripts.memorybank_backend import legacy_amem_runner_hash
    source = (Path(__file__).parents[1] / 'scripts/run_benchmark.py').read_text()
    # Hash of the A-MEM runner already used by the ongoing run before this integration.
    assert legacy_amem_runner_hash(source) == 'cb4c34662787c1b5c8c9ec1bd2489ab4a87e086bddda404d08dc0abd514cadbb'
    assert legacy_amem_runner_hash(source + '\n# unrelated change\n') != legacy_amem_runner_hash(source)


def test_model_factories_select_local_qwen_cpu_and_disable_proxy(monkeypatch):
    import sys
    from scripts import memorybank_backend as mb
    calls = {}
    monkeypatch.setitem(sys.modules, 'sentence_transformers', SimpleNamespace(
        SentenceTransformer=lambda path, **kw: calls.update(encoder=(path, kw))))
    monkeypatch.setitem(sys.modules, 'httpx', SimpleNamespace(
        Client=lambda **kw: calls.update(http=kw) or 'http-client'))
    monkeypatch.setitem(sys.modules, 'openai', SimpleNamespace(
        OpenAI=lambda **kw: calls.update(openai=kw)))
    models = {'llm_service_url': 'http://127.0.0.1:18888/v1', 'llm_served_name': 'Qwen3-8B-local',
              'embedding_path': 'model/Qwen3-Embedding-0.6B'}
    mb.make_client(models)
    mb.make_encoder(models)
    assert calls['openai']['base_url'] == models['llm_service_url']
    assert calls['http']['trust_env'] is False
    assert calls['encoder'][0].endswith('/model/Qwen3-Embedding-0.6B')
    assert calls['encoder'][1] == {'device': 'cpu', 'local_files_only': True}
