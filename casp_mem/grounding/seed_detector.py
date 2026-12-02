def detect(nli, evidence, text, spans, threshold):
    scores = {}
    for s in spans:
        targets = [text[s.start:s.end], *s.preconditions]
        comparisons = [nli.score(evidence, target) for target in targets]
        scores[s.id] = max(result['contradiction'] for result in comparisons)
        if s.kind == 'CONDITION':
            scores[s.id] = max(scores[s.id], comparisons[0]['entailment'])
    return {i for i, p in scores.items() if p >= threshold}, scores


def top_candidates(scores, k=2):
    if type(k) is not int or k < 1:
        raise ValueError('candidate count must be positive')
    return set(sorted(scores, key=lambda span_id: (-scores[span_id], span_id))[:k])
