from casp_mem.errors import GuardViolation
from casp_mem.schemas import ScopeDecision
import logging
import inspect
import re

logger = logging.getLogger(__name__)

LABELS = {'ATTR_CONFLICT', 'CONDITION_SHIFT', 'CASCADED_INVALID', 'LOCKED_INVARIANT', 'UNCERTAIN', 'ADDITIVE', 'REPAIR_REFERENCE'}
UNREVIEWED_REASON = 'Unselected span omitted from review; preserved by default'


def _require_complete(result):
    if any(d.reason == UNREVIEWED_REASON for d in result):
        raise GuardViolation('semantic review incomplete')
    return result

def _call_with_thinking(method, *args, thinking):
    parameters = inspect.signature(method).parameters.values()
    supports_mode = any(p.name == 'thinking' or p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters)
    return method(*args, thinking=thinking) if supports_mode else method(*args)


def review(llm, text, evidence, spans, selected, *, thinking=False, escalate_uncertain=True):
    rows = _call_with_thinking(llm.review, text, evidence, spans, selected, thinking=thinking)
    try:
        result = _validate(rows, spans, selected, text)
    except ValueError as exc:
        repair = getattr(llm, 'repair_review', None)
        if not callable(repair):
            raise
        rows = _call_with_thinking(repair, text, evidence, spans, selected, rows, str(exc), thinking=thinking)
        result = _require_complete(_validate(rows, spans, selected, text))
    if any(d.reason == UNREVIEWED_REASON for d in result) and callable(getattr(llm, 'repair_review', None)):
        rows = _call_with_thinking(llm.repair_review, text, evidence, spans, selected, rows,
                                   'Review is incomplete; decide every span explicitly.', thinking=thinking)
        result = _require_complete(_validate(rows, spans, selected, text))
    if any(d.label == 'UNCERTAIN' for d in result) and escalate_uncertain and not thinking:
        repair = getattr(llm, 'repair_review', None)
        if callable(repair):
            rows = _call_with_thinking(repair, text, evidence, spans, selected, rows,
                                       'Distinguish independent preserved facts from genuinely uncertain relationships; keep genuine uncertainty.', thinking=True)
        else:
            rows = _call_with_thinking(llm.review, text, evidence, spans, selected, thinking=True)
        return _require_complete(_validate(rows, spans, selected, text))
    return result


_COMMON_WORDS = set('the and for are was were has have had with from that this those these their they them but not its his her she him into than then also more less other some same'.split())


def _terms(text):
    terms = set()
    for word in re.findall(r'[^\W_]+', text.casefold()):
        if re.search(r'[\u4e00-\u9fff]', word):
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
        elif len(word) >= 3 and word not in _COMMON_WORDS:
            terms.add(word)
    return terms


def _validate(rows, spans, selected, text=None, allow_selected_locked=False):
    if not isinstance(rows, list):
        raise GuardViolation('invalid semantic review')
    result = {}
    ids = {s.id for s in spans}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'span_id', 'label', 'reason'} or type(row['span_id']) is not int or row['span_id'] not in ids or row['span_id'] in result or row['label'] not in LABELS or not isinstance(row['reason'], str) or not row['reason'].strip():
            raise GuardViolation('invalid semantic review')
        result[row['span_id']] = ScopeDecision(**row)
    if not set(selected) <= set(result):
        raise GuardViolation('review must cover selected spans')
    # A selected span and its dependency neighbors can be affected together,
    # even when the optimizer did not select every neighbor.
    candidates = set(selected)
    terms = {s.id: _terms(text[s.start:s.end]) for s in spans} if text is not None else {}
    while True:
        expanded = candidates | {s.id for s in spans if s.modifies_id in candidates}
        expanded |= {s.modifies_id for s in spans if s.id in candidates and s.modifies_id is not None}
        expanded |= {s.id for s in spans if any(len(terms.get(s.id, set()) & terms.get(i, set())) >= 2 for i in candidates)}
        if expanded == candidates:
            break
        candidates = expanded
    if not candidates <= set(result):
        raise GuardViolation('review must cover dependent candidate spans')
    # Review may identify optimizer-selected spans as independent invariants.
    # They remain locked during assembly; reject only if none is left to edit.
    if not allow_selected_locked and selected and all(result[i].label == 'LOCKED_INVARIANT' for i in selected):
        raise GuardViolation('review cannot lock selected spans')
    for span_id in sorted(ids - set(result)):
        logger.warning('Review omitted unselected span %s; filling LOCKED_INVARIANT', span_id)
        result[span_id] = ScopeDecision(span_id, 'LOCKED_INVARIANT', UNREVIEWED_REASON)
    return [result[s.id] for s in spans]


def screen(llm, text, evidence, spans, candidates, *, thinking=False, escalate_uncertain=True):
    rows = _call_with_thinking(llm.screen_candidates, text, evidence, spans, candidates, thinking=thinking)
    try:
        result = _validate(rows, spans, candidates, text, allow_selected_locked=True)
    except ValueError as exc:
        repair = getattr(llm, 'repair_candidate_screen', None)
        if not callable(repair):
            raise
        rows = _call_with_thinking(repair, text, evidence, spans, candidates, rows, str(exc), thinking=thinking)
        result = _require_complete(_validate(rows, spans, candidates, text, allow_selected_locked=True))
    if any(d.reason == UNREVIEWED_REASON for d in result) and callable(getattr(llm, 'repair_candidate_screen', None)):
        rows = _call_with_thinking(llm.repair_candidate_screen, text, evidence, spans, candidates, rows,
                                   'Review is incomplete; decide every span explicitly.', thinking=thinking)
        result = _require_complete(_validate(rows, spans, candidates, text, allow_selected_locked=True))
    if any(d.label == 'UNCERTAIN' for d in result) and escalate_uncertain and not thinking:
        repair = getattr(llm, 'repair_candidate_screen', None)
        if callable(repair):
            rows = _call_with_thinking(repair, text, evidence, spans, candidates, rows,
                                       'Distinguish independent preserved facts from genuinely uncertain relationships; keep genuine uncertainty.', thinking=True)
        else:
            rows = _call_with_thinking(llm.screen_candidates, text, evidence, spans, candidates, thinking=True)
        return _require_complete(_validate(rows, spans, candidates, text, allow_selected_locked=True))
    return result


def resolve_temporal_shifts(llm, text, evidence, spans, decisions, *, thinking=False):
    classify = getattr(llm, 'classify_temporal_change', None)
    if not callable(classify):
        return decisions
    past = re.compile(r'\b(?:used to|previously|formerly|in the past)\b|以前|过去|曾经', re.I)
    present = re.compile(r'\b(?:now|currently|nowadays)\b|现在|如今|目前', re.I)
    conditional = re.compile(r'\b(?:if|unless|when|whenever)\b|\bonly\s+(?:with|in|at|around|during|while)\b|如果|除非|假如|当.*时|只有|仅在', re.I)
    result = []
    by_id = {s.id: s for s in spans}
    for decision in decisions:
        if decision.label != 'CONDITION_SHIFT':
            result.append(decision)
            continue
        span = by_id[decision.span_id]
        verdict = _call_with_thinking(classify, text[span.start:span.end], evidence, thinking=thinking)
        if (isinstance(verdict, dict) and verdict.get('kind', verdict.get('type')) == 'TEMPORAL_REPLACEMENT'
                and (not isinstance(verdict.get('old_quote'), str) or verdict['old_quote'] not in evidence
                     or not isinstance(verdict.get('new_quote'), str) or verdict['new_quote'] not in evidence)):
            repair = getattr(llm, 'repair_temporal_change', None)
            if callable(repair):
                verdict = _call_with_thinking(repair, text[span.start:span.end], evidence, verdict, 'Temporal quotes must be exact evidence substrings with past and present markers.', thinking=thinking)
        old_quote = verdict.get('old_quote') if isinstance(verdict, dict) else None
        new_quote = verdict.get('new_quote') if isinstance(verdict, dict) else None
        reason = verdict.get('reason') if isinstance(verdict, dict) else None
        sentences = re.split(r'(?<=[.!?。！？])\s*|\n+', evidence)
        matched = [i for i, sentence in enumerate(sentences) if (isinstance(old_quote, str) and old_quote and old_quote in sentence) or (isinstance(new_quote, str) and new_quote and new_quote in sentence)]
        # A qualifier may be a separate adjacent sentence, e.g. "Only with friends."
        inspected = {j for i in matched for j in (i, i + 1) if j < len(sentences)}
        quoted_sentences = [sentences[i] for i in sorted(inspected)]
        if (isinstance(verdict, dict) and verdict.get('kind', verdict.get('type')) == 'TEMPORAL_REPLACEMENT' and isinstance(old_quote, str) and isinstance(new_quote, str)
                and old_quote in evidence and new_quote in evidence and past.search(old_quote) and present.search(new_quote)
                and not any(conditional.search(sentence) for sentence in quoted_sentences)
                and isinstance(reason, str) and reason.strip()):
            decision = ScopeDecision(decision.span_id, 'ATTR_CONFLICT', reason)
        result.append(decision)
    return result


def resolve_independent_uncertainty(llm, text, evidence, spans, decisions, scores, *, thinking=True):
    classify = getattr(llm, 'classify_independence', None)
    changed = {d.span_id for d in decisions if d.label in {'ATTR_CONFLICT', 'CONDITION_SHIFT', 'CASCADED_INVALID'}}
    if not callable(classify) or not changed:
        return decisions
    related = set(changed)
    while True:
        expanded = related | {s.id for s in spans if s.modifies_id in related}
        expanded |= {s.modifies_id for s in spans if s.id in related and s.modifies_id is not None}
        if expanded == related:
            break
        related = expanded
    changed_text = [text[s.start:s.end] for s in spans if s.id in changed]
    by_id = {s.id: s for s in spans}
    result = []
    for decision in decisions:
        score = scores.get(decision.span_id)
        if (decision.label == 'UNCERTAIN' and decision.span_id not in related
                and isinstance(score, (int, float)) and score < .2):
            s = by_id[decision.span_id]
            verdict = _call_with_thinking(classify, text[s.start:s.end], changed_text, evidence, thinking=thinking)
            if (isinstance(verdict, dict) and verdict.get('verdict') == 'INDEPENDENT'
                    and isinstance(verdict.get('reason'), str) and verdict['reason'].strip()):
                decision = ScopeDecision(decision.span_id, 'LOCKED_INVARIANT', verdict['reason'])
        result.append(decision)
    return result
