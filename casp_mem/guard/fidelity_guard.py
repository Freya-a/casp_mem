from casp_mem.errors import GuardViolation
from casp_mem.guard.obsolete_value import check_obsolete_employment
def audit(nli, old, candidate, evidence, spans, locked, locations, threshold=.8, window=120, hard_lock=True, entailment_threshold=.5, local_audit=True, llm=None, patches=None):
    check_obsolete_employment(old, candidate, evidence)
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
        if local_audit:
            local = candidate[max(0,start-window):min(len(candidate),end+window)]
            local_score = nli.score(local, sentences.get(s.id, original))
            if local_score['contradiction'] >= threshold or local_score['entailment'] < entailment_threshold:
                raise GuardViolation('locked span fails local window audit')
    if max(nli.score(candidate, evidence)['contradiction'], nli.score(evidence, candidate)['contradiction']) >= threshold:
        raise GuardViolation('candidate conflicts with evidence')

    # The semantic checks are separate verdicts so one success cannot mask another failure.
    reviewer = getattr(llm, 'audit_update', None)
    if local_audit and callable(reviewer):
        patches = patches or []
        changes = [{'span_id': p.span_id, 'operation': p.operation, 'text': p.text} for p in patches]
        retained = [old[s.start:s.end] for s in spans if s.id in locked]
        verdict = reviewer(old, candidate, evidence, changes, retained)
        for key in ('evidence_support', 'retained_consistency', 'seam_coherence'):
            if not isinstance(verdict, dict) or verdict.get(key) is not True:
                raise GuardViolation(f'{key} audit failed')
