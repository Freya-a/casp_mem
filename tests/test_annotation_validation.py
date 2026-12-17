import pytest

from casp_mem.segmentation.segmenter import segment
from casp_mem.segmentation.preconditions import annotate
from casp_mem.grounding.scope_reviewer import review


class Responses:
    def __init__(self, annotations=None, decisions=None):
        self.annotations = annotations
        self.decisions = decisions

    def annotate(self, text, spans, enabled):
        return self.annotations

    def review(self, text, evidence, spans, selected):
        return self.decisions


TEXT = 'Alice likes tea. Bob likes coffee.'
SPANS = segment(TEXT)


def annotation_rows():
    return [
        {'id': span.id, 'kind': 'ASSERTION', 'scope': 'LOCAL', 'modifies_id': None,
         'preconditions': [f'premise {span.id}']}
        for span in SPANS
    ]


def decision_rows():
    return [
        {'span_id': span.id, 'label': 'ATTR_CONFLICT' if i == 0 else 'LOCKED_INVARIANT',
         'reason': 'reviewed'}
        for i, span in enumerate(SPANS)
    ]


def test_complete_annotations_are_accepted_without_altering_preconditions():
    rows = annotation_rows()
    result = annotate(Responses(annotations=rows), TEXT, SPANS, True)
    assert [list(s.preconditions) for s in result] == [r['preconditions'] for r in rows]


@pytest.mark.parametrize('bad', [None, [], [''], ['a', 'b', 'c'], 'not a list'])
def test_missing_or_invalid_preconditions_fall_back_to_empty(bad, caplog):
    rows = annotation_rows()
    rows[0]['preconditions'] = bad
    result = annotate(Responses(annotations=rows), TEXT, SPANS, True)
    assert result[0].preconditions == ()
    assert result[1].preconditions == ('premise 1',)
    assert 'precondition' in caplog.text


def test_missing_annotation_is_rejected():
    with pytest.raises(ValueError, match='cover'):
        annotate(Responses(annotations=annotation_rows()[:-1]), TEXT, SPANS, True)


def test_absent_preconditions_field_is_empty_and_cacheable(caplog):
    from casp_mem.segmentation.segmenter import cache_record, cached_segment
    rows = annotation_rows()
    del rows[0]['preconditions']
    spans = annotate(Responses(annotations=rows), TEXT, SPANS, True)
    assert spans[0].preconditions == ()
    assert 'precondition' in caplog.text
    config = {'preconditions': True}
    cache = cache_record(TEXT, spans, config)
    assert cached_segment(TEXT, cache, lambda _: pytest.fail('cache missed'), config) == spans


def test_complete_review_is_accepted():
    decisions = review(Responses(decisions=decision_rows()), TEXT, 'new evidence', SPANS, {SPANS[0].id})
    assert [d.span_id for d in decisions] == [s.id for s in SPANS]


def test_unselected_missing_review_is_locked_and_logged(caplog):
    decisions = review(Responses(decisions=decision_rows()[:-1]), TEXT, 'new evidence', SPANS, {SPANS[0].id})
    assert [d.label for d in decisions] == ['ATTR_CONFLICT', 'LOCKED_INVARIANT']
    assert '1' in caplog.text


def test_missing_selected_review_still_rejected():
    with pytest.raises(ValueError, match='selected'):
        review(Responses(decisions=decision_rows()[1:]), TEXT, 'new evidence', SPANS, {SPANS[0].id})


def test_missing_dependency_of_selected_span_is_not_assumed_safe():
    from dataclasses import replace
    spans = [SPANS[0], replace(SPANS[1], modifies_id=SPANS[0].id)]
    decision = {'span_id': SPANS[1].id, 'label': 'ATTR_CONFLICT', 'reason': 'conflict'}
    with pytest.raises(ValueError, match='candidate'):
        review(Responses(decisions=[decision]), TEXT, 'new evidence', spans, {SPANS[1].id})


def test_missing_lexically_related_conflict_is_not_assumed_safe():
    text = ("Five members of Rachel's ten-person team are women. "
            "Rachel's team has equal numbers of women and other team members. "
            "Rachel is my former manager.")
    spans = segment(text)
    decision = {'span_id': 1, 'label': 'ATTR_CONFLICT', 'reason': 'conflict'}
    with pytest.raises(ValueError, match='candidate'):
        review(Responses(decisions=[decision]), text, 'six women of ten', spans, {1})


def test_unrelated_span_with_shared_name_can_be_locked(caplog):
    text = "Rachel's team has equal numbers of women and men. Rachel is my former manager."
    spans = segment(text)
    decision = {'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'conflict'}
    result = review(Responses(decisions=[decision]), text, 'six women of ten', spans, {0})
    assert [d.label for d in result] == ['ATTR_CONFLICT', 'LOCKED_INVARIANT']


def test_duplicate_review_id_is_rejected():
    rows = decision_rows()
    rows[-1]['span_id'] = rows[0]['span_id']
    with pytest.raises(ValueError):
        review(Responses(decisions=rows), TEXT, 'new evidence', SPANS, {SPANS[0].id})


class RepairResponses(Responses):
    def __init__(self, annotations=None, decisions=None, repaired=None):
        super().__init__(annotations, decisions)
        self.repaired = repaired
        self.repair_calls = []

    def repair_annotation(self, text, spans, enabled, previous, error):
        self.repair_calls.append((previous, error))
        return self.repaired

    def repair_review(self, text, evidence, spans, selected, previous, error):
        self.repair_calls.append((previous, error))
        return self.repaired


def test_invalid_annotation_can_be_corrected_once_and_revalidated():
    bad = annotation_rows()
    bad[0]['kind'] = 'BAD'
    llm = RepairResponses(annotations=bad, repaired=annotation_rows())
    result = annotate(llm, TEXT, SPANS, True)
    assert len(result) == len(SPANS)
    assert len(llm.repair_calls) == 1
    assert 'type or scope' in llm.repair_calls[0][1]


def test_retry_cannot_bypass_annotation_validation():
    bad = annotation_rows()
    bad[0]['kind'] = 'BAD'
    llm = RepairResponses(annotations=bad, repaired=bad)
    with pytest.raises(ValueError, match='type or scope'):
        annotate(llm, TEXT, SPANS, True)
    assert len(llm.repair_calls) == 1


def test_incomplete_review_can_be_corrected_once_and_revalidated():
    llm = RepairResponses(decisions=decision_rows()[1:], repaired=decision_rows())
    result = review(llm, TEXT, 'new evidence', SPANS, {SPANS[0].id})
    assert [d.span_id for d in result] == [s.id for s in SPANS]
    assert len(llm.repair_calls) == 1
    assert 'selected' in llm.repair_calls[0][1]


def test_retry_cannot_bypass_review_coverage_or_lock_constraints():
    invalid = decision_rows()
    invalid[0]['label'] = 'LOCKED_INVARIANT'
    llm = RepairResponses(decisions=decision_rows()[1:], repaired=invalid)
    with pytest.raises(ValueError, match='cannot lock'):
        review(llm, TEXT, 'new evidence', SPANS, {SPANS[0].id})
    assert len(llm.repair_calls) == 1


def test_client_repair_requests_original_spans_without_fabricating_preconditions():
    from casp_mem.clients.llm_client import QwenClient
    client = QwenClient.__new__(QwenClient)
    calls = []
    def fake_json(instruction, payload, thinking=False):
        calls.append((instruction, payload))
        return {'spans': annotation_rows()}
    client._json = fake_json
    result = client.repair_annotation(TEXT, SPANS, True, [], 'missing')
    assert result == annotation_rows()
    assert [s['text'] for s in calls[0][1]['spans']] == [TEXT[s.start:s.end] for s in SPANS]
    assert calls[0][1]['validation_error'] == 'missing'
    assert 'invent' in calls[0][0].lower()


def test_client_review_repair_passes_all_spans_and_missing_error():
    from casp_mem.clients.llm_client import QwenClient
    client = QwenClient.__new__(QwenClient)
    calls = []
    def fake_json(instruction, payload, thinking=False, schema=None):
        calls.append((instruction, payload, thinking))
        return {'decisions': decision_rows()}
    client._json = fake_json
    client.repair_review(TEXT, 'new evidence', SPANS, {SPANS[0].id}, [], 'missing')
    assert [s['id'] for s in calls[0][1]['spans']] == [s.id for s in SPANS]
    assert calls[0][1]['validation_error'] == 'missing'
    assert calls[0][2] is False


def test_title_abbreviation_is_not_split_from_doctor_name():
    text = 'I see Dr. Smith for therapy every two weeks. Dr. Smith has advised me to set healthy boundaries.'
    spans = segment(text)
    assert [text[s.start:s.end] for s in spans] == [
        'I see Dr. Smith for therapy every two weeks.',
        ' Dr. Smith has advised me to set healthy boundaries.',
    ]


def test_ordinary_sentence_periods_remain_boundaries():
    text = 'I like music. We see Dr. Smith.'
    spans = segment(text)
    assert [text[s.start:s.end] for s in spans] == ['I like music.', ' We see Dr. Smith.']
