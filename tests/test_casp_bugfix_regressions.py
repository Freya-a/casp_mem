import json
from types import SimpleNamespace

import pytest

from casp_mem.integration.mem0_adapter import Mem0Adapter
from casp_mem.pipeline import Pipeline, Rejected
from casp_mem.segmentation.segmenter import segment
from scripts.run_benchmark import RealBackend, run_sample
from scripts.run_casp_update import import_mem0


@pytest.mark.parametrize('text, expected', [
    ('Pre-approved for $350,000. The goal is 100,000 people.',
     ['Pre-approved for $350,000.', ' The goal is 100,000 people.']),
    ('The user goes on Mondays, Wednesdays, and Fridays. Other fact.',
     ['The user goes on Mondays, Wednesdays, and Fridays.', ' Other fact.']),
    ('Alice likes tea, but Bob prefers coffee.',
     ['Alice likes tea,', ' but Bob prefers coffee.']),
])
def test_segment_preserves_numeric_and_list_phrases_without_merging_clauses(text, expected):
    assert [text[s.start:s.end] for s in segment(text)] == expected


@pytest.mark.parametrize('failure', [
    json.JSONDecodeError('bad JSON', '{', 1), KeyError('text'), ValueError('invalid annotation'),
])
def test_internal_preflight_format_errors_add_evidence_and_preserve_old(tmp_path, failure):
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'mem0')
    stored = {'old-id': 'old fact'}
    class LLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            return '{"facts":["new"]}' if self.calls == 1 else '{"memory":[{"event":"UPDATE","id":"0","text":"new"}]}'
    class BrokenAnnotation:
        def annotate(self, *args): raise failure
    def create(text, embeddings, metadata):
        stored['new-id'] = text
        return 'new-id'
    memory = SimpleNamespace(llm=LLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        embedding_model=SimpleNamespace(embed=lambda *args: [0]),
        search=lambda *args, **kw: {'results': [{'id':'old-id', 'memory':stored['old-id']}]},
        vector_store=SimpleNamespace(get=lambda **kw: SimpleNamespace(payload={'data':stored['old-id'], 'user_id':'u'})),
        _create_memory=create)
    adapter = Mem0Adapter(memory, Pipeline(BrokenAnnotation(), None, {}), multi_anchor=False, fallback_add=True)
    result = adapter.add('new evidence', user_id='u')
    assert stored == {'old-id':'old fact', 'new-id':'new evidence'}
    assert result['fallback_add'] is True and result['fallback_on_error'] is True
    assert result['error_type'] == type(failure).__name__ and str(failure) in result['guard_reason']


def test_retain_delete_does_not_roll_back_independent_add(tmp_path):
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'mem0')
    class LLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            return '{"facts":["new"]}' if self.calls == 1 else '{"memory":[{"event":"DELETE","id":"0"},{"event":"ADD","text":"new fact"}]}'
    class Backend:
        def __init__(self):
            self.data = {}
            self.real = RealBackend.__new__(RealBackend)
            self.real.method = 'casp'
            self.real._usage = None
            self.memory = SimpleNamespace(llm=LLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None,custom_update_memory_prompt=None),
                embedding_model=SimpleNamespace(embed=lambda *args:[0]),
                search=lambda *args, **kw: {'results':[{'id':'old-id','memory':self.data['old-id']}]},
                vector_store=SimpleNamespace(get=lambda **kw:SimpleNamespace(payload={'data':self.data['old-id'],'user_id':'u'})),
                _create_memory=self.create)
            judge = SimpleNamespace(classify_delete=lambda *args:{'decision':'UNCERTAIN','reason':'cannot delete'})
            self.real.adapter = Mem0Adapter(self.memory, SimpleNamespace(llm=judge), multi_anchor=False, fallback_add=True)
        def create(self, text, embeddings, metadata): self.data['new-id'] = text; return 'new-id'
        def seed(self, old, user): self.data = {'old-id':old}
        def read(self, user): return [{'id':k,'memory':v} for k,v in self.data.items()]
        def snapshot(self, user): return self.data.copy()
        def restore(self, user, snapshot): self.data = snapshot.copy()
        def search(self, question, user): return self.read(user)
        def answer(self, question, hits): return 'answer'
        def update(self, evidence, user): return self.real.update(evidence, user)
    sample = {'id':'x','old_memory':'old fact','new_evidence':'new evidence',
              'qa_updated':{'question':'new?'}, 'qa_invariant':{'question':'old?'}, 'source':{}}
    record = run_sample(sample, 'casp', Backend(), 'u')
    assert record['status'] == 'success' and not record.get('rollback_applied', False)
    assert {row['memory'] for row in record['database_readback']} == {'old fact','new fact'}
    assert record['result']['retained_deletes'][0]['reason'] == 'cannot delete'


def test_format_error_in_batch_with_delete_never_triggers_fallback(tmp_path):
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'mem0')
    class LLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            return '{"facts":["new"]}' if self.calls == 1 else '{"memory":[{"event":"UPDATE","id":"0","text":"new"},{"event":"DELETE","id":"0"}]}'
    class Broken:
        def annotate(self, *args): raise ValueError('bad annotation')
    writes = []
    memory = SimpleNamespace(llm=LLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        embedding_model=SimpleNamespace(embed=lambda *args:[0]),
        search=lambda *args, **kw:{'results':[{'id':'old-id','memory':'old fact'}]},
        vector_store=SimpleNamespace(get=lambda **kw:SimpleNamespace(payload={'data':'old fact','user_id':'u'})),
        _create_memory=lambda *args:writes.append(args))
    with pytest.raises(Rejected, match='bad annotation'):
        Mem0Adapter(memory, Pipeline(Broken(), None, {}), multi_anchor=False, fallback_add=True).add('new evidence', user_id='u')
    assert writes == []
