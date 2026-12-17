from types import SimpleNamespace
import pytest
from casp_mem.clients.llm_client import QwenClient
from casp_mem.guard.fidelity_guard import audit
from casp_mem.pipeline import Pipeline, Rejected
from casp_mem.patching.patch_generator import generate
from casp_mem.schemas import Span, ScopeDecision, PatchOp
from casp_mem.errors import GuardViolation
import json
import logging


class NLI:
    def score(self, *args):
        return {'contradiction': 0.0, 'entailment': 0.9}


class Supplement:
    def annotate(self, text, spans, preconditions):
        return [{'id': s.id, 'kind': 'ASSERTION', 'scope': 'NONE', 'modifies_id': None, 'preconditions': []} for s in spans]
    def screen_candidates(self, text, evidence, spans, selected, **kwargs):
        return [{'span_id': s.id, 'label': 'ADDITIVE', 'reason': 'same preference with added detail'} for s in spans]
    def patches(self, *args, **kwargs):
        return [PatchOp(0, 'REPLACE_ATTR', 'Likes tea, especially green tea.')]
    def audit_update(self, *args):
        return dict(evidence_support=True, retained_consistency=True, seam_coherence=True)


def test_supplement_reaches_patch_and_preserves_old_fact():
    result = Pipeline(Supplement(), NLI(), {'preconditions': False, 'counterfactual': False}).run('Likes tea.', 'Likes green tea too.')
    assert result.text == 'Likes tea, especially green tea.'
    assert result.decisions[0].label == 'ADDITIVE'


@pytest.mark.parametrize(('old', 'evidence', 'updated'), [
    ('Interested in yoga and meditation for stress reduction', 'Yoga and meditation are part of the routine for stress management', 'Interested in yoga and meditation for stress reduction and practices them routinely for stress management'),
    ('Active lifestyle and focus on well-being', 'Maintains an active lifestyle through dietary choices', 'Active lifestyle and focus on well-being, maintained through dietary choices'),
])
def test_additive_bad_operation_retries_with_precise_feedback_and_debug_audit(old, evidence, updated, caplog):
    client = QwenClient.__new__(QwenClient)
    client.model = 'test'
    calls = []
    def create(**kwargs):
        payload = json.loads(kwargs['messages'][1]['content'])
        calls.append(payload)
        assert 'For ADDITIVE use REPLACE_ATTR' in kwargs['messages'][0]['content']
        row = {'span_id': 0, 'operation': 'ADDITIVE' if len(calls) == 1 else 'REPLACE_ATTR', 'text': updated}
        content = json.dumps({'patches': [row]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, model_extra={}))])
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    with caplog.at_level(logging.DEBUG):
        patches = generate(client, NLI(), old, evidence, [Span(0, 0, len(old))],
                           [ScopeDecision(0, 'ADDITIVE', 'same topic')], {'patch_check': False})
    assert patches[0].text == updated
    assert 'unsupported operation' in calls[1]['repair_instruction']
    assert 'patch_scope_decisions=' in caplog.text
    assert caplog.text.count('patch_model_response=') == 2


def test_additive_empty_prune_is_rejected_with_actionable_feedback():
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            assert repair is None or 'empty text' in repair
            return [PatchOp(0, 'PRUNE_OR_ADAPT', '', op_mode='PRUNE')]
    with pytest.raises(GuardViolation, match='empty text'):
        generate(LLM(), NLI(), 'Likes tea.', 'Likes green tea too.', [Span(0, 0, 10)],
                 [ScopeDecision(0, 'ADDITIVE', 'same topic')], {'patch_check': False})


def test_unrelated_update_rejected():
    class Unrelated(Supplement):
        def screen_candidates(self, text, evidence, spans, selected, **kwargs):
            return [{'span_id': s.id, 'label': 'LOCKED_INVARIANT', 'reason': 'unrelated'} for s in spans]
    with pytest.raises(Rejected, match='no reliable conflict seed'):
        Pipeline(Unrelated(), NLI(), {'preconditions': False}).run('Likes tea.', 'Works as a teacher.')


def test_reference_repair_allows_only_one_source_backed_pronoun_change():
    old = 'Alice moved. She likes tea.'
    spans = [Span(0, 0, 12), Span(1, 12, len(old))]
    decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'changed'), ScopeDecision(1, 'REPAIR_REFERENCE', 'resolve pronoun')]
    class LLM:
        def __init__(self, replacement): self.replacement = replacement
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'REPLACE_ATTR', 'Bob moved.'), PatchOp(1, 'REPAIR_REFERENCE', self.replacement, old_branch='She', new_branch='Alice')]
    options = {'local_audit': False, 'patch_check': False}
    assert generate(LLM(' Alice likes tea.'), NLI(), old, 'Bob moved.', spans, decisions, options)[1].text == ' Alice likes tea.'
    with pytest.raises(GuardViolation, match='exactly one pronoun'):
        generate(LLM(' Alice likes coffee.'), NLI(), old, 'Bob moved.', spans, decisions, options)


@pytest.mark.parametrize('failed', ['evidence_support', 'retained_consistency', 'seam_coherence'])
def test_each_semantic_audit_can_reject(failed):
    class LLM:
        def audit_update(self, *args):
            return {key: key != failed for key in ('evidence_support', 'retained_consistency', 'seam_coherence')}
    with pytest.raises(GuardViolation, match=failed):
        audit(NLI(), 'Old.', 'New.', 'New.', [Span(0, 0, 4)], set(), {0: (0, 4)}, llm=LLM())


def test_fenced_json_is_extracted_after_braces_in_prose():
    obj = QwenClient.__new__(QwenClient)
    obj.model = 'test'
    obj.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='Example {x}\n```json\n{"ok": true}\n``` done', model_extra={}))]))))
    assert obj._json('test', {}) == {'ok': True}


def test_topic_overlap_selects_relevant_later_span():
    from casp_mem.grounding.seed_detector import related_candidates
    old = 'Works in Paris. Loves hiking. Likes tea.'
    from casp_mem.segmentation.segmenter import segment
    spans = segment(old)
    assert related_candidates({s.id: 0.01 for s in spans}, old, 'Prefers green tea.', spans, 1) == {2}


def test_hard_lock_is_checked_independently():
    with pytest.raises(GuardViolation, match='locked characters changed'):
        audit(NLI(), 'Old.', 'Bad.', 'New.', [Span(0, 0, 4)], {0}, {0: (0, 4)})


def test_obsolete_unmentioned_old_value_can_be_replaced_when_independently_grounded():
    from casp_mem.patching.patch_generator import check_preservation
    class Reviewer:
        def review_patch_preservation(self, old, candidate, evidence):
            return {'verdict': 'MISSING', 'missing': ['Labradors'], 'reason': 'old value removed'}
        def classify_missing_detail(self, old, candidate, evidence, detail):
            return {'verdict': 'OBSOLETE', 'evidence_quote': 'Now prefers Golden Retrievers', 'reason': 'explicit replacement'}
    check_preservation(Reviewer(), NLI(), 'Likes Labradors', 'Likes Golden Retrievers',
                       'Now prefers Golden Retrievers.', 0)


def test_promoted_job_title_must_not_keep_old_qualifier():
    old = 'Works at Huaxin Consulting as a Senior Director'
    evidence = 'I have been promoted to Executive Director at Huaxin Consulting.'
    bad = 'Works at Huaxin Consulting as a Senior Executive Director'
    with pytest.raises(GuardViolation, match='obsolete'):
        audit(NLI(), old, bad, evidence, [Span(0, 0, len(old))], set(), {0: (0, len(bad))})
    good = 'Works at Huaxin Consulting as an Executive Director'
    audit(NLI(), old, good, evidence, [Span(0, 0, len(old))], set(), {0: (0, len(good))})


def test_employment_transition_does_not_allow_old_job_as_current():
    old = 'Works at Huaxin Consulting as a Senior Executive Director'
    evidence = 'Moving from being employed to self-employed is a big step. My previous role prepared me.'
    bad = old + ' and is the founder of the Global Health Initiative'
    with pytest.raises(GuardViolation, match='obsolete'):
        audit(NLI(), old, bad, evidence, [Span(0, 0, len(old))], set(), {0: (0, len(bad))})


def test_no_seed_candidate_gets_second_semantic_review_before_rejection():
    class RetryScreen(Supplement):
        def screen_candidates(self, text, evidence, spans, selected, **kwargs):
            return [{'span_id': s.id, 'label': 'LOCKED_INVARIANT', 'reason': 'first pass missed change'} for s in spans]
        def repair_candidate_screen(self, text, evidence, spans, selected, previous, error, **kwargs):
            return [{'span_id': s.id, 'label': 'ATTR_CONFLICT', 'reason': 'explicit value transition'} for s in spans]
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'REPLACE_ATTR', 'Mental health is normal.')]
    result = Pipeline(RetryScreen(), NLI(), {'preconditions': False, 'counterfactual': False,
                                            'scope_review_thinking': 'never'}).run(
        'Mental health is abnormal.', 'Mental health changed from abnormal to normal.')
    assert result.text == 'Mental health is normal.'


def test_conflict_prune_without_explicit_mode_is_normalized_to_prune():
    old = 'Likes documentaries. Likes movies. Dislikes horror.'
    spans = [Span(0, 0, 20), Span(1, 20, 34), Span(2, 34, len(old))]
    decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'explicitly replaced'),
                 ScopeDecision(1, 'ATTR_CONFLICT', 'new movie preference'),
                 ScopeDecision(2, 'LOCKED_INVARIANT', 'independent preference')]
    class LLM:
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'PRUNE_OR_ADAPT', ''), PatchOp(1, 'REPLACE_ATTR', 'Likes fiction.')]
    patches = generate(LLM(), NLI(), old, 'Shifted from documentaries. Likes fiction.', spans, decisions,
                       {'patch_check': False, 'local_audit': False})
    assert patches[0].op_mode == 'PRUNE'


def test_employment_transition_allows_explicit_historical_job():
    old = 'Works at Huaxin Consulting as a Senior Executive Director'
    evidence = 'Moving from being employed to self-employed is a big step.'
    candidate = 'Previously works at Huaxin Consulting as a Senior Executive Director; now a founder.'
    audit(NLI(), old, candidate, evidence, [Span(0, 0, len(old))], set(), {0: (0, len(candidate))})
