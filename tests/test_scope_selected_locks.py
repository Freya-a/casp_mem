import pytest
from types import SimpleNamespace

from casp_mem.grounding.scope_reviewer import review
from casp_mem.integration.mem0_adapter import Mem0Adapter
from casp_mem.pipeline import Pipeline, Rejected
from casp_mem.schemas import PatchOp, Span
from scripts.run_casp_update import import_mem0


OLD = 'The limit was one. The house is blue.'
EVIDENCE = 'The limit is now two.'


class NLI:
    def score(self, premise, hypothesis):
        conflict = premise == EVIDENCE and 'limit was one' in hypothesis
        return {'contradiction': 0.99 if conflict else 0.0, 'entailment': 0.99}


class ReviewLLM:
    def __init__(self, all_locked=False):
        self.all_locked = all_locked
        self.patch_ids = None

    def annotate(self, text, spans, enabled):
        return [{'id':s.id, 'kind':'ASSERTION', 'scope':'GLOBAL', 'modifies_id':None,
                 'preconditions':[]} for s in spans]

    def review(self, text, evidence, spans, selected):
        assert selected == {0, 1}
        return [{'span_id':s.id, 'label':'LOCKED_INVARIANT' if self.all_locked or s.id == 1 else 'ATTR_CONFLICT',
                 'reason':'unchanged' if self.all_locked or s.id == 1 else 'changed'} for s in spans]

    def patches(self, evidence, context, decisions, split, repair=None):
        self.patch_ids = [d.span_id for d in decisions if d.label != 'LOCKED_INVARIANT']
        return [PatchOp(0, 'REPLACE_ATTR', 'The limit is two.')]


def test_partially_locked_selected_spans_are_preserved_through_pipeline(monkeypatch):
    monkeypatch.setattr('casp_mem.pipeline.solve', lambda *args: {0, 1})
    llm = ReviewLLM()
    result = Pipeline(llm, NLI(), {'preconditions':False, 'counterfactual':False,
                                  'patch_check':False}).run(OLD, EVIDENCE)
    assert llm.patch_ids == [0]
    assert result.text == 'The limit is two. The house is blue.'
    assert [(d.span_id, d.label) for d in result.decisions] == [(0,'ATTR_CONFLICT'),(1,'LOCKED_INVARIANT')]


def test_all_selected_locked_rejects_even_if_unselected_span_is_conflicting():
    text = 'Old. Other.'
    spans = [Span(0, 0, 4), Span(1, 4, len(text))]
    llm = SimpleNamespace(review=lambda *args: [
        {'span_id':0, 'label':'LOCKED_INVARIANT', 'reason':'unchanged'},
        {'span_id':1, 'label':'ATTR_CONFLICT', 'reason':'changed'}])
    with pytest.raises(ValueError, match='lock selected spans'):
        review(llm, text, 'new', spans, {0})


def test_partial_lock_with_uncertain_remaining_span_still_rejects(monkeypatch):
    monkeypatch.setattr('casp_mem.pipeline.solve', lambda *args: {0, 1})
    llm = ReviewLLM()
    llm.review = lambda text,evidence,spans,selected: [
        {'span_id':0, 'label':'UNCERTAIN', 'reason':'not resolved'},
        {'span_id':1, 'label':'LOCKED_INVARIANT', 'reason':'unchanged'}]
    with pytest.raises(Rejected, match='semantic scope uncertain'):
        Pipeline(llm, NLI(), {'preconditions':False,'counterfactual':False,'patch_check':False}).run(OLD, EVIDENCE)
    assert llm.patch_ids is None


def test_all_selected_locked_safely_falls_back_without_overwriting_old(tmp_path, monkeypatch):
    import_mem0({'paths':{'mem0':'mem0_v0.1.118_local'}}, tmp_path/'mem0')
    monkeypatch.setattr('casp_mem.pipeline.solve', lambda *args: {0, 1})
    class MemLLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            return '{"facts":["new"]}' if self.calls == 1 else '{"memory":[{"event":"UPDATE","id":"0","text":"new"}]}'
    stored = {'old-id':OLD}
    def create(text, embeddings, metadata): stored['new-id'] = text; return 'new-id'
    memory = SimpleNamespace(llm=MemLLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        embedding_model=SimpleNamespace(embed=lambda *args:[0]),
        search=lambda *args, **kwargs:{'results':[{'id':'old-id','memory':OLD}]},
        vector_store=SimpleNamespace(get=lambda **kwargs:SimpleNamespace(payload={'data':stored['old-id'],'user_id':'u'})),
        _create_memory=create)
    llm = ReviewLLM(all_locked=True)
    adapter = Mem0Adapter(memory, Pipeline(llm, NLI(), {'preconditions':False,'counterfactual':False,'patch_check':False}),
                          multi_anchor=False, fallback_add=True)
    result = adapter.add(EVIDENCE, user_id='u')
    assert result['fallback_add'] is True and 'lock selected spans' in result['guard_reason']
    assert stored == {'old-id':OLD, 'new-id':EVIDENCE}
    assert llm.patch_ids is None
