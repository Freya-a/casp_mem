from types import SimpleNamespace

from scripts.run_smoke import run_case


def test_local_mode_runs_pipeline_with_direct_pair():
    class Pipeline:
        def run(self, old, evidence):
            assert (old, evidence) == ('old', 'new')
            return SimpleNamespace(text='updated', patches=[], decisions=[], anchors=[], cache=None)

    result = run_case('local', SimpleNamespace(pipeline=Pipeline()), None, 'old', 'new', 'u')
    assert result['text'] == 'updated'


def test_end_to_end_mode_seeds_memory_then_calls_adapter_add():
    calls = []
    class Memory:
        def add(self, text, **kwargs):
            calls.append(('seed', text, kwargs))
    class Adapter:
        def add(self, text, **kwargs):
            calls.append(('add', text, kwargs))
            return {'results': []}

    assert run_case('end-to-end', Adapter(), Memory(), 'old', 'new', 'u') == {'results': []}
    assert calls == [('seed', 'old', {'user_id': 'u', 'infer': False}), ('add', 'new', {'user_id': 'u'})]
