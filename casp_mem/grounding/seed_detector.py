class ConflictScores(dict):
    def __init__(self):
        super().__init__()
        self.confidences = {}


def detect(nli, evidence, text, spans, threshold):
    scores = ConflictScores()
    targets_by_span = [[text[s.start:s.end], *s.preconditions] for s in spans]
    pairs = [(evidence, target) for targets in targets_by_span for target in targets]
    batch_score = getattr(nli, 'score_batch', None)
    results = iter(batch_score(pairs) if callable(batch_score) else [nli.score(*pair) for pair in pairs])
    for s, targets in zip(spans, targets_by_span):
        comparisons = [next(results) for _ in targets]
        scores.confidences[s.id] = [result[key] for result in comparisons for key in ('contradiction', 'entailment')]
        scores[s.id] = max(result['contradiction'] for result in comparisons)
        if s.kind == 'CONDITION':
            scores[s.id] = max(scores[s.id], comparisons[0]['entailment'])
    return {i for i, p in scores.items() if p >= threshold}, scores


def top_candidates(scores, k=2):
    if type(k) is not int or k < 1:
        raise ValueError('candidate count must be positive')
    return set(sorted(scores, key=lambda span_id: (-scores[span_id], span_id))[:k])


def related_candidates(scores, text, evidence, spans, k=2):
    """Prefer lexical topic overlap when NLI supplies no reliable conflict seed.

    This only chooses candidates; the semantic reviewer must authorize the update.
    """
    from casp_mem.grounding.scope_reviewer import _terms
    if type(k) is not int or k < 1:
        raise ValueError('candidate count must be positive')
    evidence_terms = _terms(evidence)
    overlap = {s.id: len(_terms(text[s.start:s.end]) & evidence_terms) for s in spans}
    return set(sorted(scores, key=lambda i: (-overlap.get(i, 0), -scores[i], i))[:k])
