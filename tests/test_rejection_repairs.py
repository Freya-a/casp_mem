from types import SimpleNamespace

import pytest

from casp_mem.clients.llm_client import QwenClient
from casp_mem.patching.patch_generator import generate
from casp_mem.schemas import PatchOp, ScopeDecision, Span


def test_patch_model_receives_only_editable_spans():
    client = QwenClient.__new__(QwenClient)
    def request(instruction, payload, thinking=False):
        # A model that treats every supplied span as editable must not see a locked ID.
        return {'patches': [{'span_id': s['id'], 'operation': 'REPLACE_ATTR', 'text': 'two.'}
                            for s in payload['local_context']]}
    client._json = request
    context = [{'id': 0, 'text': 'one.', 'editable': True},
               {'id': 1, 'text': ' roast.', 'editable': False}]
    decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'changed'), ScopeDecision(1, 'LOCKED_INVARIANT', 'same')]
    patches = client.patches('two.', context, decisions, True)
    assert [p.span_id for p in patches] == [0]


def test_patch_retry_identifies_extra_locked_id_and_keeps_original():
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            if repair is None:
                return [PatchOp(0, 'REPLACE_ATTR', 'two.'), PatchOp(1, 'PRUNE_OR_ADAPT', '', op_mode='PRUNE')]
            if '1' in repair and '0' in repair and 'extra' in repair.lower():
                return [PatchOp(0, 'REPLACE_ATTR', 'two.')]
            return []
    spans = [Span(0, 0, 4), Span(1, 4, 11)]
    decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'changed'), ScopeDecision(1, 'LOCKED_INVARIANT', 'same')]
    result = generate(LLM(), None, 'one. roast.', 'two.', spans, decisions, {'patch_check': False})
    assert result == [PatchOp(0, 'REPLACE_ATTR', 'two.')]


def test_uncertain_screen_retries_and_preserves_independent_fact():
    from casp_mem.grounding.scope_reviewer import screen
    class LLM:
        def screen_candidates(self, *args):
            return [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'changed'},
                    {'span_id': 1, 'label': 'UNCERTAIN', 'reason': 'not mentioned'}]
        def repair_candidate_screen(self, *args):
            return [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'changed'},
                    {'span_id': 1, 'label': 'LOCKED_INVARIANT', 'reason': 'independent'}]
    decisions = screen(LLM(), 'old. keep.', 'new.', [Span(0, 0, 4), Span(1, 4, 10)], {0, 1})
    assert [d.label for d in decisions] == ['ATTR_CONFLICT', 'LOCKED_INVARIANT']


def test_candidate_repair_explicitly_corrects_the_rejected_review():
    client = QwenClient.__new__(QwenClient)
    def request(instruction, payload, thinking=False):
        if 'correct' in instruction.lower() and 'previous' in instruction.lower():
            return {'decisions': [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'new ratio'},
                                  {'span_id': 1, 'label': 'LOCKED_INVARIANT', 'reason': 'independent subscription'}]}
        return {'decisions': [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'new ratio'},
                              {'span_id': 1, 'label': 'UNCERTAIN', 'reason': 'not mentioned'}]}
    client._json = request
    previous = [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'new ratio'},
                {'span_id': 1, 'label': 'UNCERTAIN', 'reason': 'not mentioned'}]
    rows = client.repair_candidate_screen('old. subscription.', 'new ratio', [Span(0, 0, 4), Span(1, 4, 18)], {0, 1}, previous, 'uncertain')
    assert rows[1]['label'] == 'LOCKED_INVARIANT'


def test_independent_fact_can_be_locked_after_two_uncertain_reviews():
    from casp_mem.grounding.scope_reviewer import resolve_independent_uncertainty
    old = 'Ratio is six. Subscription is active.'
    spans = [Span(0, 0, 13), Span(1, 13, len(old))]
    decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'ratio changed'), ScopeDecision(1, 'UNCERTAIN', 'not mentioned')]
    llm = SimpleNamespace(classify_independence=lambda *a: {'verdict': 'INDEPENDENT', 'reason': 'subscription unaffected'})
    resolved = resolve_independent_uncertainty(llm, old, 'Ratio is five.', spans, decisions, {0: .9, 1: .1})
    assert [d.label for d in resolved] == ['ATTR_CONFLICT', 'LOCKED_INVARIANT']
    # A declared dependency or material contradiction must remain uncertain.
    dependent = [spans[0], Span(1, 13, len(old), modifies_id=0)]
    assert resolve_independent_uncertainty(llm, old, 'Ratio is five.', dependent, decisions, {0: .9, 1: .1})[1].label == 'UNCERTAIN'
    assert resolve_independent_uncertainty(llm, old, 'Ratio is five.', spans, decisions, {0: .9, 1: .3})[1].label == 'UNCERTAIN'


def test_temporal_attitude_change_is_a_replacement_but_condition_remains_a_split():
    from casp_mem.grounding.scope_reviewer import resolve_temporal_shifts
    old = 'Christopher dislikes horror films.'
    spans = [Span(0, 0, len(old))]
    decisions = [ScopeDecision(0, 'CONDITION_SHIFT', 'attitude changed')]
    class LLM:
        def classify_temporal_change(self, old_span, evidence):
            return {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': 'used to avoid horror',
                    'new_quote': 'now enjoy horror', 'reason': 'past to present'}
    resolved = resolve_temporal_shifts(LLM(), old, 'I used to avoid horror but now enjoy horror.', spans, decisions)
    assert resolved[0].label == 'ATTR_CONFLICT'
    conditional = resolve_temporal_shifts(LLM(), old, 'When alone I dislike horror, but with friends I like it.', spans, decisions)
    assert conditional[0].label == 'CONDITION_SHIFT'


def test_temporal_replacement_cannot_drop_a_condition_outside_the_quote():
    from casp_mem.grounding.scope_reviewer import resolve_temporal_shifts
    old = 'Christopher dislikes horror films.'
    class LLM:
        def classify_temporal_change(self, old_span, evidence):
            return {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': 'used to avoid horror',
                    'new_quote': 'now enjoy horror', 'reason': 'past to present'}
    evidence = 'I used to avoid horror. I now enjoy horror only when friends are present.'
    decisions = resolve_temporal_shifts(LLM(), old, evidence, [Span(0, 0, len(old))],
                                        [ScopeDecision(0, 'CONDITION_SHIFT', 'conditional')])
    assert decisions[0].label == 'CONDITION_SHIFT'


def test_temporal_change_cannot_discard_a_condition_in_the_following_sentence():
    from casp_mem.grounding.scope_reviewer import resolve_temporal_shifts
    old = 'Christopher dislikes horror films.'
    evidence = 'I used to avoid horror. Now I enjoy horror. Only with friends.'
    llm = SimpleNamespace(classify_temporal_change=lambda *a: {'kind': 'TEMPORAL_REPLACEMENT',
        'old_quote': 'used to avoid horror', 'new_quote': 'Now I enjoy horror', 'reason': 'changed'})
    result = resolve_temporal_shifts(llm, old, evidence, [Span(0, 0, len(old))],
                                   [ScopeDecision(0, 'CONDITION_SHIFT', 'conditional')])
    assert result[0].label == 'CONDITION_SHIFT'


def test_temporal_classification_repairs_nonverbatim_quotes_before_replacement():
    from casp_mem.grounding.scope_reviewer import resolve_temporal_shifts
    old = 'Christopher dislikes horror films.'
    evidence = 'I used to avoid horror. I am now more open to exploring horror films.'
    class LLM:
        def classify_temporal_change(self, old_span, raw):
            return {'type': 'TEMPORAL_REPLACEMENT', 'old_quote': 'used to avoid',
                    'new_quote': 'now open to horror', 'reason': 'changed'}
        def repair_temporal_change(self, old_span, raw, previous, error):
            return {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': 'used to avoid horror',
                    'new_quote': 'now more open to exploring horror films', 'reason': 'changed'}
    resolved = resolve_temporal_shifts(LLM(), old, evidence, [Span(0, 0, len(old))],
                                       [ScopeDecision(0, 'CONDITION_SHIFT', 'changed')])
    assert resolved[0].label == 'ATTR_CONFLICT'


def test_attitude_transition_replaces_only_affected_sentence_in_pipeline():
    from casp_mem.pipeline import Pipeline
    old = 'Christopher dislikes horror films. Christopher was born in 1984.'
    evidence = 'I used to avoid horror but now enjoy horror.'
    class LLM:
        def annotate(self, text, spans, enabled):
            return [{'id': s.id, 'kind': 'ASSERTION', 'scope': 'NONE', 'modifies_id': None, 'preconditions': []} for s in spans]
        def review(self, text, evidence, spans, selected):
            return [{'span_id': s.id, 'label': 'CONDITION_SHIFT' if s.id == 0 else 'LOCKED_INVARIANT', 'reason': 'temporal change'} for s in spans]
        def classify_temporal_change(self, old_span, evidence):
            return {'kind': 'TEMPORAL_REPLACEMENT', 'old_quote': 'used to avoid horror', 'new_quote': 'now enjoy horror', 'reason': 'changed attitude'}
        def patches(self, evidence, context, decisions, split, repair=None):
            assert decisions[0].label == 'ATTR_CONFLICT'
            return [PatchOp(0, 'REPLACE_ATTR', 'Christopher enjoys horror films.')]
    class NLI:
        def score(self, premise, hypothesis):
            return {'contradiction': 0.99 if premise == evidence and hypothesis == 'Christopher dislikes horror films.' else 0, 'entailment': 0.9}
    result = Pipeline(LLM(), NLI(), {'preconditions': False, 'counterfactual': False, 'patch_check': False}).run(old, evidence)
    assert result.text == 'Christopher enjoys horror films. Christopher was born in 1984.'
    assert result.patches[0].operation == 'REPLACE_ATTR'


def test_locked_list_fragments_are_audited_as_their_complete_sentence():
    from casp_mem.guard.fidelity_guard import audit
    old = 'At 7. Gym on Mondays, Wednesdays, and Fridays.'
    candidate = 'At 6. Gym on Mondays, Wednesdays, and Fridays.'
    spans = [Span(0, 0, 5), Span(1, 5, 21), Span(2, 21, 33), Span(3, 33, len(old))]
    locations = {s.id: (s.start, s.end) for s in spans}
    class NLI:
        def score(self, premise, hypothesis):
            return {'contradiction': 0, 'entailment': 0.1 if hypothesis.strip() == 'Wednesdays,' else 0.9}
    audit(NLI(), old, candidate, 'new schedule', spans, {1, 2, 3}, locations)
    changed = candidate.replace('Wednesdays', 'Thursdays')
    with pytest.raises(ValueError, match='locked characters changed'):
        audit(NLI(), old, changed, 'new schedule', spans, {1, 2, 3}, locations)


def test_invalid_action_id_is_repaired_before_any_batch_write(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'mem0')
    writes = []
    class LLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            if self.calls == 1: return '{"facts":["new"]}'
            if self.calls == 2: return '{"memory":[{"event":"ADD","text":"new"},{"event":"UPDATE","id":"3","text":"new"}]}'
            assert writes == []
            assert 'valid_ids = ["0"]' in kwargs['messages'][0]['content']
            return '{"memory":[{"event":"UPDATE","id":"0","text":"new"}]}'
    memory = SimpleNamespace(llm=LLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        embedding_model=SimpleNamespace(embed=lambda *a: [0]), search=lambda *a, **k: {'results': [{'id': 'real', 'memory': 'old', 'score': 1}]},
        _create_memory=lambda *a: writes.append('add'))
    adapter = Mem0Adapter(memory, None, multi_anchor=False)
    adapter.update = lambda memory_id, **kw: writes.append(memory_id) or {'id': memory_id, 'event': 'UPDATE', 'memory': 'new'}
    result = adapter.add('new evidence', user_id='u')
    assert writes == ['real']
    assert result['results'][0]['memory'] == 'new'


def test_repeated_invalid_action_id_never_writes(tmp_path):
    from scripts.run_casp_update import import_mem0
    from casp_mem.integration.mem0_adapter import Mem0Adapter
    import_mem0({'paths': {'mem0': 'mem0_v0.1.118_local'}}, tmp_path / 'mem0')
    writes = []
    class LLM:
        def __init__(self): self.calls = 0
        def generate_response(self, **kwargs):
            self.calls += 1
            return '{"facts":["new"]}' if self.calls == 1 else '{"memory":[{"event":"ADD","text":"new"},{"event":"UPDATE","id":"9","text":"new"}]}'
    memory = SimpleNamespace(llm=LLM(), config=SimpleNamespace(custom_fact_extraction_prompt=None, custom_update_memory_prompt=None),
        embedding_model=SimpleNamespace(embed=lambda *a: [0]), search=lambda *a, **k: {'results': [{'id': 'real', 'memory': 'old', 'score': 1}]},
        _create_memory=lambda *a: writes.append('add'))
    adapter = Mem0Adapter(memory, None, multi_anchor=False)
    with pytest.raises(ValueError, match='invalid.*id'):
        adapter.add('new evidence', user_id='u')
    assert writes == []


def test_patch_that_drops_unaffected_detail_is_repaired_before_use():
    old = 'I see Dr. Smith for therapy every two weeks.'
    evidence = 'I see Dr. Smith every week.'
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            if repair is None:
                return [PatchOp(0, 'REPLACE_ATTR', 'I see Dr. Smith every week.')]
            assert 'therapy' in repair
            return [PatchOp(0, 'REPLACE_ATTR', 'I see Dr. Smith for therapy every week.')]
        def review_patch_preservation(self, original, candidate, evidence):
            if 'therapy' not in candidate:
                return {'verdict': 'MISSING', 'missing': ['for therapy'], 'reason': 'therapy was omitted'}
            return {'verdict': 'PRESERVED', 'missing': [], 'reason': 'only frequency changed'}
    nli = SimpleNamespace(score=lambda *a: {'contradiction': 0, 'entailment': 1})
    result = generate(LLM(), nli, old, evidence, [Span(0, 0, len(old))],
                      [ScopeDecision(0, 'ATTR_CONFLICT', 'frequency changed')], {'patch_check': True})
    assert result[0].text == 'I see Dr. Smith for therapy every week.'


def test_optimistic_model_cannot_hide_omitted_unmentioned_detail():
    old = 'I see Dr. Smith for therapy every two weeks.'
    evidence = 'I see Dr. Smith every week.'
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            if repair is None:
                return [PatchOp(0, 'REPLACE_ATTR', 'I see Dr. Smith every week.')]
            assert 'therapy' in repair
            return [PatchOp(0, 'REPLACE_ATTR', 'I see Dr. Smith for therapy every week.')]
        def review_patch_preservation(self, *args):
            # The real model incorrectly called the missing detail implicit.
            return {'verdict': 'PRESERVED', 'missing': [], 'reason': 'implicitly preserved'}
    nli = SimpleNamespace(score=lambda *a: {'contradiction': 0.03, 'entailment': 0.8})
    result = generate(LLM(), nli, old, evidence, [Span(0, 0, len(old))],
                      [ScopeDecision(0, 'ATTR_CONFLICT', 'frequency changed')], {'patch_check': True})
    assert result[0].text == 'I see Dr. Smith for therapy every week.'


def test_prune_cannot_bypass_review_of_still_valid_detail():
    old = 'I see Dr. Smith for therapy every two weeks.'
    evidence = 'I see Dr. Smith every week.'
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            if repair is None:
                return [PatchOp(0, 'PRUNE_OR_ADAPT', '', op_mode='PRUNE')]
            return [PatchOp(0, 'PRUNE_OR_ADAPT', 'I see Dr. Smith for therapy every week.', op_mode='ADAPT')]
        def review_patch_preservation(self, original, candidate, evidence):
            if not candidate:
                return {'verdict': 'MISSING', 'missing': ['for therapy'], 'reason': 'therapy omitted'}
            return {'verdict': 'PRESERVED', 'missing': [], 'reason': 'details preserved'}
    nli = SimpleNamespace(score=lambda *a: {'contradiction': 0.03, 'entailment': 0.8})
    result = generate(LLM(), nli, old, evidence, [Span(0, 0, len(old))],
                      [ScopeDecision(0, 'ATTR_CONFLICT', 'frequency changed')], {'patch_check': True})
    assert result[0].text == 'I see Dr. Smith for therapy every week.'


def test_pipeline_rejects_omitted_review_even_for_unselected_span():
    from casp_mem.pipeline import Pipeline, Rejected
    old = 'I drink one coffee. I own a dog.'
    evidence = 'I drink two coffees and no longer own a dog.'
    class LLM:
        def annotate(self, text, spans, enabled):
            return [{'id': s.id, 'kind': 'ASSERTION', 'scope': 'NONE', 'modifies_id': None, 'preconditions': []} for s in spans]
        def review(self, *args):
            return [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'coffee changed'}]
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'REPLACE_ATTR', 'I drink two coffees.')]
    class NLI:
        def score(self, premise, hypothesis):
            return {'contradiction': .9 if premise == evidence and hypothesis == 'I drink one coffee.' else 0, 'entailment': .9}
    with pytest.raises(Rejected, match='incomplete'):
        Pipeline(LLM(), NLI(), {'preconditions': False, 'counterfactual': False, 'patch_check': False}).run(old, evidence)


def test_incomplete_model_review_is_retried_before_default_lock():
    from casp_mem.grounding.scope_reviewer import review
    old = 'One coffee. I own a dog.'
    spans = [Span(0, 0, 11), Span(1, 11, len(old))]
    class LLM:
        def review(self, *args):
            return [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'coffee changed'}]
        def repair_review(self, *args):
            return [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'coffee changed'},
                    {'span_id': 1, 'label': 'ATTR_CONFLICT', 'reason': 'dog changed'}]
    result = review(LLM(), old, 'Two coffees and no dog.', spans, {0})
    assert [d.label for d in result] == ['ATTR_CONFLICT', 'ATTR_CONFLICT']


def test_conflicting_span_cannot_be_returned_unchanged():
    old = "Five members of Rachel's team are women."
    evidence = 'Rachel has 6 women on the team.'
    class LLM:
        def patches(self, evidence, context, decisions, split, repair=None):
            return [PatchOp(0, 'REPLACE_ATTR', old if repair is None else "Six members of Rachel's team are women.")]
    result = generate(LLM(), None, old, evidence, [Span(0, 0, len(old))],
                      [ScopeDecision(0, 'ATTR_CONFLICT', 'five conflicts with six')], {'patch_check': False})
    assert result[0].text == "Six members of Rachel's team are women."


def test_obsolete_missing_detail_requires_independent_grounded_confirmation():
    old = 'Christopher dislikes horror films.'
    evidence = 'I used to avoid horror but am now more open to it.'
    candidate = 'Christopher used to dislike horror films but is now more open to them.'
    class LLM:
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'REPLACE_ATTR', candidate)]
        def review_patch_preservation(self, *args):
            return {'verdict': 'PRESERVED', 'missing': [old], 'reason': 'old attitude is obsolete'}
        def classify_missing_detail(self, *args):
            return {'verdict': 'OBSOLETE', 'evidence_quote': 'now more open to it', 'reason': 'changed attitude'}
    nli = SimpleNamespace(score=lambda *a: {'contradiction': 0.4, 'entailment': 0.8})
    result = generate(LLM(), nli, old, evidence, [Span(0, 0, len(old))],
                      [ScopeDecision(0, 'ATTR_CONFLICT', 'attitude changed')], {'patch_check': True})
    assert result[0].text == candidate


def test_missing_detail_with_ungrounded_confirmation_is_still_rejected():
    old = 'Christopher dislikes horror films.'
    evidence = 'I am now more open to horror.'
    class LLM:
        def patches(self, *args, **kwargs):
            return [PatchOp(0, 'REPLACE_ATTR', 'Christopher is now more open to horror.')]
        def review_patch_preservation(self, *args):
            return {'verdict': 'PRESERVED', 'missing': [old], 'reason': 'old attitude is obsolete'}
        def classify_missing_detail(self, *args):
            return {'verdict': 'OBSOLETE', 'evidence_quote': 'invented source', 'reason': 'changed attitude'}
    nli = SimpleNamespace(score=lambda *a: {'contradiction': 0.4, 'entailment': 0.8})
    with pytest.raises(ValueError, match='unaffected details'):
        generate(LLM(), nli, old, evidence, [Span(0, 0, len(old))],
                 [ScopeDecision(0, 'ATTR_CONFLICT', 'attitude changed')], {'patch_check': True})
