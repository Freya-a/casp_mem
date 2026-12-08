from casp_mem.errors import GuardViolation
def audit(nli, old, candidate, evidence, spans, locked, locations, threshold=.8, window=120, hard_lock=True, entailment_threshold=.5):
    sentences, current = {}, []
    for span in spans:
        current.append(span)
        if old[span.start:span.end].rstrip().endswith(('.', '!', '?', '。', '！', '？', ';', '；')):
            if all(item.id in locked for item in current):
                for item in current:
                    sentences[item.id] = old[current[0].start:current[-1].end]
            current = []
    if current and all(item.id in locked for item in current):
        for item in current:
            sentences[item.id] = old[current[0].start:current[-1].end]
    for s in spans:
        if s.id not in locked:
            continue
        start, end = locations[s.id]
        original = old[s.start:s.end]
        if hard_lock and candidate[start:end] != original:
            raise GuardViolation('locked characters changed')
        local = candidate[max(0,start-window):min(len(candidate),end+window)]
        local_score = nli.score(local, sentences.get(s.id, original))
        if local_score['contradiction'] >= threshold or local_score['entailment'] < entailment_threshold:
            raise GuardViolation('locked span fails local window audit')
    if max(nli.score(candidate, evidence)['contradiction'], nli.score(evidence, candidate)['contradiction']) >= threshold:
        raise GuardViolation('candidate conflicts with evidence')
