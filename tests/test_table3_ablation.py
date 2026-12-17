import pytest

from casp_mem.errors import GuardViolation
from casp_mem.pipeline import Pipeline, Rejected
from casp_mem.schemas import PatchOp, ScopeDecision, Span
from casp_mem.patching.patch_generator import generate


class NLI:
    def score(self, premise, hypothesis):
        return {'contradiction': .95 if premise == 'New.' and hypothesis == 'Old.' else 0., 'entailment': 1.}


class LLM:
    def annotate(self, text, spans, preconditions):
        return [{'id': s.id, 'kind': 'ASSERTION', 'scope': 'NONE', 'modifies_id': None, 'preconditions': []} for s in spans]

    def review(self, text, evidence, spans, selected):
        return [{'span_id': s.id, 'label': 'ATTR_CONFLICT' if s.id in selected else 'LOCKED_INVARIANT', 'reason': 'test'} for s in spans]

    def patches(self, evidence, context, decisions, split, repair=None):
        return [PatchOp(d.span_id, 'REPLACE_ATTR', 'New.') for d in decisions if d.label != 'LOCKED_INVARIANT']


def test_scope_ablation_sends_whole_memory_and_skips_localization(monkeypatch):
    import casp_mem.pipeline as module
    def forbidden(*args, **kwargs):
        raise AssertionError('scope component called')
    monkeypatch.setattr(module, 'detect', forbidden)
    monkeypatch.setattr(module, 'solve', forbidden)
    monkeypatch.setattr(module, 'review', forbidden)
    class Whole(LLM):
        def patches(self, evidence, context, decisions, split, repair=None):
            assert context == [{'id': 0, 'text': 'Old. Keep.', 'editable': True}]
            return [PatchOp(0, 'REPLACE_ATTR', 'New. Keep.')]
    result = Pipeline(Whole(), NLI(), {'scope_localization': False, 'patch_check': False}).run('Old. Keep.', 'New.')
    assert result.text == 'New. Keep.'


def test_free_rewrite_keeps_scope_and_can_rephrase_locked_span():
    class Rewrite(LLM):
        def rewrite_memory(self, old, evidence, patched, spans, decisions):
            assert patched == 'New. Keep.'
            assert any(d.label == 'LOCKED_INVARIANT' for d in decisions)
            return 'Retained. New.'
    result = Pipeline(Rewrite(), NLI(), {'preconditions': False, 'counterfactual': False, 'patch_check': False, 'free_rewrite': True}).run('Old. Keep.', 'New.')
    assert result.text == 'Retained. New.'


def test_free_rewrite_cannot_discard_condition_branches(monkeypatch):
    import casp_mem.pipeline as module
    patch = PatchOp(0, 'SPLIT_CONDITION', 'Old. when New.', ('when',), 'Old.', 'New.')
    monkeypatch.setattr(module, 'generate', lambda *args: [patch])
    class Rewrite(LLM):
        def review(self, text, evidence, spans, selected):
            return [{'span_id': s.id, 'label': 'CONDITION_SHIFT', 'reason': 'test'} for s in spans]
        def rewrite_memory(self, *args):
            return 'New.'
    with pytest.raises(Rejected, match='lost a protected condition'):
        Pipeline(Rewrite(), NLI(), {'preconditions': False, 'counterfactual': False, 'patch_check': False, 'free_rewrite': True}).run('Old.', 'New.')


def test_no_local_audit_preserves_character_lock_and_global_contradiction():
    from casp_mem.guard.fidelity_guard import audit
    class AuditNLI:
        def score(self, a, b):
            if a == 'candidate' and b == 'evidence':
                return {'contradiction': 1., 'entailment': 0.}
            if a == 'evidence' and b == 'candidate':
                return {'contradiction': 0., 'entailment': 1.}
            raise AssertionError('local audit should be skipped')
    with pytest.raises(GuardViolation, match='candidate conflicts'):
        audit(AuditNLI(), 'candidate', 'candidate', 'evidence', [Span(0, 0, 9)], {0}, {0: (0, 9)}, local_audit=False)
    with pytest.raises(GuardViolation, match='locked characters'):
        audit(AuditNLI(), 'different', 'candidate', 'evidence', [Span(0, 0, 9)], {0}, {0: (0, 9)}, local_audit=False)


def test_no_local_audit_skips_preservation_review_and_retries():
    class FirstPatch(LLM):
        def __init__(self): self.calls = 0
        def patches(self, *args, **kwargs):
            self.calls += 1
            return [PatchOp(0, 'REPLACE_ATTR', 'Old.')]
        def review_patch_preservation(self, *args):
            raise AssertionError('preservation review should be skipped')
    llm = FirstPatch()
    with pytest.raises(GuardViolation, match='unchanged'):
        generate(llm, NLI(), 'Old.', 'New.', [Span(0, 0, 4)], [ScopeDecision(0, 'ATTR_CONFLICT', 'test')], {'local_audit': False})
    assert llm.calls == 1


def test_no_local_audit_accepts_first_patch_without_preservation_review():
    class FirstPatch(LLM):
        def review_patch_preservation(self, *args):
            raise AssertionError('preservation review should be skipped')
    result = generate(FirstPatch(), NLI(), 'Old.', 'New.', [Span(0, 0, 4)], [ScopeDecision(0, 'ATTR_CONFLICT', 'test')], {'local_audit': False})
    assert result[0].text == 'New.'
