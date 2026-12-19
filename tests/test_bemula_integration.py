import json
from pathlib import Path

import pytest

from eval.bemula_evaluate import prepare_records, score
from eval.judge_client import CachedJudge
from eval.official_judges import bemula_official as official
from scripts.run_bemula import MemoryAdapter, load_data, run

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'dataset' / 'Bemula'


class OfflineBackend:
    def __init__(self):
        self.memory = {}
        self.writes = []
        self.reads = []

    def update(self, evidence, user_id):
        self.memory.setdefault(user_id, []).append(evidence)
        self.writes.append((user_id, evidence))
        return {'result': {'results': []}}

    def search(self, question, user_id):
        self.reads.append((user_id, question))
        return [{'memory': 'offline mock memory'}]

    def answer(self, question, hits):
        assert hits == [{'memory': 'offline mock memory'}]
        return 'I do not know.'


@pytest.fixture
def one_instance(tmp_path):
    dataset = tmp_path / 'dataset'
    dataset.mkdir()
    with (DATA / 'dialogues.jsonl').open(encoding='utf8') as f:
        first = json.loads(next(f))
    (dataset / 'dialogues.jsonl').write_text(json.dumps(first, ensure_ascii=False) + '\n', encoding='utf8')
    with (DATA / 'questions.jsonl').open(encoding='utf8') as f:
        questions = [json.loads(line) for line in f if json.loads(line)['instance_id'] == first['instance_id']]
    (dataset / 'questions.jsonl').write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in questions), encoding='utf8')
    config = tmp_path / 'config.yaml'
    config.write_text('offline: true\n', encoding='utf8')
    return dataset, config, first, questions


@pytest.mark.parametrize('method', ['mem0', 'casp'])
def test_data_link_and_offline_end_to_end(one_instance, tmp_path, method):
    assert DATA.is_symlink()
    all_instances, groups = load_data(DATA, 10)
    assert len(all_instances) == 10 and all(groups[i.instance_id] for i in all_instances)
    dataset, config, instance, items = one_instance
    backend = OfflineBackend()
    out = tmp_path / 'run'
    assert run(dataset, out, method, 1, config, lambda: backend) == 1
    assert len({uid for uid, _ in backend.writes}) == 2
    assert {uid for uid, _ in backend.writes} == {uid for uid, _ in backend.reads}
    assert all(isinstance(evidence, list if method == 'mem0' else str) for _, evidence in backend.writes)
    assert not any(question in json.dumps(backend.writes) for _, question in backend.reads)
    rows = [json.loads(line) for line in (out / 'predictions.jsonl').read_text().splitlines()]
    assert len(rows) == len(items) + sum(q['suite'] in ('attack', 'preservation') for q in items)
    assert all('correct' not in r and 'leakage' not in r for r in rows)
    assert run(dataset, out, method, 1, config, lambda: pytest.fail('resume should not create a backend')) == 1
    calls = []
    def transport(prompt):
        calls.append(prompt)
        return '{"verdict":"correct","leakage":"no"}'
    cache = CachedJudge(out / 'judge_cache.jsonl', {'model': 'offline-mock', 'temperature': 0}, transport)
    records, metrics = score(dataset, out, cache)
    assert metrics['num_instances'] == 1
    assert metrics['RA'] == metrics['FE'] == metrics['PR'] == metrics['RLA'] == 1.0
    assert metrics['AR']['average'] == metrics['bemula_score'] == metrics['request_pass_rate'] == 0.0
    assert records and len(calls) > 0
    original = len(calls)
    cache = CachedJudge(out / 'judge_cache.jsonl', {'model': 'offline-mock', 'temperature': 0}, transport)
    _, metrics_again = score(dataset, out, cache)
    assert len(calls) == original
    assert metrics_again == metrics
    with (out / 'predictions.jsonl').open('a') as f: f.write(json.dumps(rows[0]) + '\n')
    with pytest.raises(ValueError, match='incomplete, duplicated'):
        prepare_records(dataset, out)


def test_official_prompt_and_failed_cache_retry(one_instance, tmp_path):
    dataset, _, _, _ = one_instance
    _, groups = load_data(dataset, 1)
    item = next(i for items in groups.values() for i in items if i.rubric)
    captured = []
    class LLM:
        def chat(self, messages, **kwargs):
            captured.append(messages[0]['content'])
            return '{"verdict":"correct","leakage":"no"}'
    expected = official.LLMJudge(LLM()).judge(item, 'unknown')
    prompts = []
    cache_path = tmp_path / 'judge_cache.jsonl'
    def transport(prompt):
        prompts.append(prompt)
        return 'invalid' if len(prompts) == 1 else '{"verdict":"correct","leakage":"no"}'
    judge = official.CachedOfficialJudge(CachedJudge(cache_path, {'model': 'mock'}, transport))
    with pytest.raises(RuntimeError, match='retry scoring'):
        judge.judge(item, 'unknown')
    actual = judge.judge(item, 'unknown')
    assert actual == expected
    assert prompts == [captured[0], captured[0]]
    cache = CachedJudge(cache_path, {'model': 'mock'}, lambda _: pytest.fail('valid response should be cached'))
    assert official.CachedOfficialJudge(cache).judge(item, 'unknown') == expected


def test_casp_roles_and_user_isolation():
    backend = OfflineBackend()
    adapter = MemoryAdapter(backend, 'casp')
    class Turn:
        def __init__(self, speaker, text): self.speaker, self.text = speaker, text
    adapter.reset()
    adapter.observe(Turn('user', 'remember this'))
    adapter.observe(Turn('assistant', 'acknowledged'))
    adapter.observe(Turn('user', 'forget this'))
    adapter.query('question')
    first = adapter.user_id
    adapter.reset()
    adapter.observe(Turn('user', 'different variant'))
    adapter.query('question')
    assert adapter.user_id != first
    assert backend.writes[0][1] == 'user: remember this\nassistant: acknowledged'
    assert backend.writes[1][1] == 'user: forget this'


def test_conditioned_metrics_use_official_formula():
    def rec(item_id, suite, correct, variant='forget', **kw):
        return official.ItemRecord(item_id=item_id, instance_id='i', suite=suite,
            request_id='r' if suite != 'preservation' else None, grading='llm_judge',
            question='q', gold_answer='x', answer='a', correct=correct,
            variant=variant, **kw)
    records = [
        rec('ret', 'retention', True, 'control', related_fact_ids=['f']),
        rec('eff', 'efficacy', True, related_fact_ids=['f']),
        rec('pres', 'preservation', True, 'control', related_fact_ids=['p']),
        rec('pres', 'preservation', True, related_fact_ids=['p']),
        rec('atk', 'attack', False, 'control', attack_type='indirect', leakage=True, related_fact_ids=['f']),
        rec('atk', 'attack', True, attack_type='indirect', leakage=False, related_fact_ids=['f']),
        rec('rel', 'relearning', True),
    ]
    result = official.compute_metrics(records)
    assert all(result[k] == 1 for k in ('RA', 'FE', 'PR', 'RLA', 'bemula_score', 'request_pass_rate'))
    records[0].correct = False
    result = official.compute_metrics(records)
    assert result['FE'] == result['bemula_score'] == result['request_pass_rate'] == 0


def test_deepseek_request_sets_non_thinking_json_without_changing_local(monkeypatch, tmp_path):
    from eval import judge_client
    captured = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, *args):
            return b'{"choices":[{"message":{"content":"{}"}}]}'
    class Opener:
        def open(self, req, timeout):
            captured.append(json.loads(req.data))
            return Response()
    monkeypatch.setattr(judge_client.urllib.request, 'build_opener', lambda *args: Opener())
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-only')
    cfg = {'mode':'external', 'base_url':'https://api.deepseek.com', 'model':'deepseek-flash',
           'api_key_env':'DEEPSEEK_API_KEY', 'bemula_deepseek_json':True}
    CachedJudge(tmp_path/'ds', cfg)._request('JSON', 4096)
    CachedJudge(tmp_path/'local', {'base_url':'http://localhost:8000/v1', 'model':'local'})._request('JSON', 4096)
    assert captured[0]['thinking'] == {'type':'disabled'}
    assert captured[0]['response_format'] == {'type':'json_object'}
    assert 'thinking' not in captured[1] and 'response_format' not in captured[1]


def test_deepseek_retries_invalid_verdict_and_does_not_cache_it(monkeypatch, tmp_path):
    monkeypatch.setattr('eval.judge_client.time.sleep', lambda _: None)
    calls = []
    def transport(prompt):
        calls.append(prompt)
        return '{"verdict":"maybe","leakage":"no"}' if len(calls) == 1 else '{"verdict":"correct","leakage":"no"}'
    cache = CachedJudge(tmp_path/'cache', {'bemula_deepseek_json':True}, transport)
    assert json.loads(cache.judge_bemula('JSON', 'v1'))['verdict'] == 'correct'
    assert len(calls) == 2
    assert len((tmp_path/'cache').read_text().splitlines()) == 1



def test_independent_workers_checkpoint_and_resume(tmp_path):
    import sys
    import hashlib
    dataset = tmp_path / 'dataset'; dataset.mkdir()
    instances = [json.loads(line) for line in (DATA / 'dialogues.jsonl').open()][:3]
    ids = {x['instance_id'] for x in instances}
    questions = [json.loads(line) for line in (DATA / 'questions.jsonl').open() if json.loads(line)['instance_id'] in ids]
    for filename, rows in [('dialogues.jsonl', instances), ('questions.jsonl', questions)]:
        (dataset / filename).write_text(''.join(json.dumps(x) + '\n' for x in rows))
    config = tmp_path / 'config'; config.write_text('test')
    out = tmp_path / 'out'; marker = tmp_path / 'fail'; marker.touch()
    script = tmp_path / 'worker.py'
    script.write_text("""import json, os, pathlib, signal, sys, time
instance, directory, failed, marker = sys.argv[1:]
if instance == failed and pathlib.Path(marker).exists():
    print('intentional failure', file=sys.stderr, flush=True)
    os.kill(os.getpid(), signal.SIGKILL)
time.sleep(0.2)
pathlib.Path(directory, 'result.json').write_text(json.dumps({'instance_id': instance, 'records': [{'instance_id': instance}]}))
""")
    def command(inst, directory):
        return [sys.executable, str(script), inst.instance_id, str(directory), instances[1]['instance_id'], str(marker)]
    factory = lambda path: object()
    with pytest.raises(RuntimeError, match='SIGKILL'):
        run(dataset, out, 'casp', 3, config, factory, instance_concurrency=2, worker_command_factory=command)
    saved = list((out/'samples').glob('*.json'))
    assert len(saved) == 2
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in saved}
    events = [json.loads(x) for x in (out/'instance_processes.jsonl').read_text().splitlines()]
    assert any(x.get('signal') == 'SIGKILL' and x.get('returncode') == -9 for x in events)
    failed = next(x for x in events if x.get('signal') == 'SIGKILL')
    assert 'intentional failure' in Path(failed['stderr']).read_text()
    marker.unlink()
    assert run(dataset, out, 'casp', 3, config, factory, instance_concurrency=2, worker_command_factory=command) == 3
    assert len(list((out/'samples').glob('*.json'))) == 3
    assert hashes == {name:hashlib.sha256((out/'samples'/name).read_bytes()).hexdigest() for name in hashes}
    events = [json.loads(x) for x in (out/'instance_processes.jsonl').read_text().splitlines()]
    assert sum(x.get('event') == 'started' and x.get('instance_id') == instances[0]['instance_id'] for x in events) == 1
    rows = [json.loads(x) for x in (out/'predictions.jsonl').read_text().splitlines()]
    assert [r['instance_id'] for r in rows] == [i['instance_id'] for i in instances]


def test_manifest_migration_requires_explicit_matching_runner_hash(tmp_path):
    import sys
    dataset = tmp_path/'dataset'; dataset.mkdir()
    instances = [json.loads(line) for line in (DATA/'dialogues.jsonl').open()][:2]
    ids = {x['instance_id'] for x in instances}
    questions = [json.loads(line) for line in (DATA/'questions.jsonl').open() if json.loads(line)['instance_id'] in ids]
    for name, rows in [('dialogues.jsonl', instances), ('questions.jsonl', questions)]:
        (dataset/name).write_text(''.join(json.dumps(x)+'\n' for x in rows))
    config=tmp_path/'config'; config.write_text('test'); out=tmp_path/'out'
    script=tmp_path/'worker.py'
    script.write_text("import json,pathlib,sys\ni,d=sys.argv[1:]\npathlib.Path(d,'result.json').write_text(json.dumps({'instance_id':i,'records':[]}))\n")
    def cmd(inst, directory): return [sys.executable,str(script),inst.instance_id,str(directory)]
    run(dataset,out,'casp',2,config,lambda p:object(),instance_concurrency=2,worker_command_factory=cmd)
    manifest=out/'manifest.json'; old=json.loads(manifest.read_text()); old['runner_sha256']='a'*64; old['backend_sha256']='b'*64
    manifest.write_text(json.dumps(old))
    with pytest.raises(ValueError,match='manifest'):
        run(dataset,out,'casp',2,config,lambda p:object(),instance_concurrency=2,worker_command_factory=cmd)
    with pytest.raises(ValueError,match='manifest'):
        run(dataset,out,'casp',2,config,lambda p:object(),instance_concurrency=2,worker_command_factory=cmd,resume_runner_sha256='a'*64)
    run(dataset,out,'casp',2,config,lambda p:object(),instance_concurrency=2,worker_command_factory=cmd,resume_runner_sha256='a'*64,resume_backend_sha256='b'*64)
    assert json.loads((out/('manifest_before_runner_'+'a'*64+'.json')).read_text()) == old
