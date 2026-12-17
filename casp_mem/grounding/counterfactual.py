def sensitivities(nli, text, evidence, spans, seeds):
    result = {}
    pairs = []
    pending = []
    for target in spans:
        if target.id in seeds:
            result[target.id] = 0.0
            continue
        original = ''.join(text[s.start:s.end] for s in spans if s.id != target.id)
        counter = ''.join(evidence if s.id in seeds else text[s.start:s.end] for s in spans if s.id != target.id)
        hypothesis = text[target.start:target.end]
        pending.append(target.id)
        pairs.extend(((original, hypothesis), (counter, hypothesis)))
    batch_score = getattr(nli, 'score_batch', None)
    scores = iter(batch_score(pairs) if callable(batch_score) else [nli.score(*pair) for pair in pairs])
    for target_id in pending:
        result[target_id] = max(0.0, next(scores)['entailment'] - next(scores)['entailment'])
    return result
