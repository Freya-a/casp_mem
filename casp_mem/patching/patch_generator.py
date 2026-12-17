from casp_mem.errors import GuardViolation
import re
import logging
from dataclasses import asdict, replace
from casp_mem.schemas import PatchOp
from casp_mem.patching.patch_checker import check
from casp_mem.guard.obsolete_value import check_obsolete_employment

OPS = {'REPLACE_ATTR', 'SPLIT_CONDITION', 'PRUNE_OR_ADAPT', 'REPAIR_REFERENCE'}
logger = logging.getLogger(__name__)
_FUNCTION_AND_TIME_WORDS = set('the and for with from that this those these their they them was were has have had are is am be been being but not its his her she him into than then also more less other some same every each once twice weekly daily monthly yearly week weeks day days month months year years one two three four five six seven eight nine ten first second third morning evening afternoon usually currently now previously before after used to'.split())


def _unmentioned_content(original, candidate, evidence):
    def words(value):
        return {w.casefold() for w in re.findall(r'[^\W_]+', value) if len(w) >= 3 and not w.isdigit()}
    return sorted(words(original) - words(candidate) - words(evidence) - _FUNCTION_AND_TIME_WORDS)

def check_preservation(llm, nli, original, candidate, evidence, span_id):
    preservation = getattr(llm, 'review_patch_preservation', None)
    if not callable(preservation):
        return
    # Low-conflict cases need extra caution: a reviewer may call an
    # omitted, unmentioned detail "implicitly" preserved.
    if nli.score(evidence, original)['contradiction'] < .2:
        missing_words = _unmentioned_content(original, candidate, evidence)
        if missing_words:
            classify = getattr(llm, 'classify_missing_detail', None)
            for word in missing_words:
                match = re.search(r'(?<!\w)' + re.escape(word) + r'(?!\w)', original, re.I)
                detail = match.group() if match else ''
                judgment = classify(original, candidate, evidence, detail) if callable(classify) and detail else None
                quote = judgment.get('evidence_quote') if isinstance(judgment, dict) else None
                if (not isinstance(judgment, dict) or judgment.get('verdict') != 'OBSOLETE'
                        or not isinstance(quote, str) or len(quote.strip()) < 3 or quote not in evidence
                        or not isinstance(judgment.get('reason'), str) or not judgment['reason'].strip()):
                    raise GuardViolation(f'patch may omit unmentioned old details in span {span_id}: {missing_words}')
    verdict = preservation(original, candidate, evidence)
    missing = verdict.get('missing') if isinstance(verdict, dict) else None
    accepted = isinstance(verdict, dict) and verdict.get('verdict') == 'PRESERVED' and missing == []
    if (not accepted and isinstance(verdict, dict) and verdict.get('verdict') in ('PRESERVED', 'MISSING')
            and isinstance(missing, list) and missing and all(isinstance(m, str) and m and m in original for m in missing)
            and callable(getattr(llm, 'classify_missing_detail', None))):
        accepted = True
        for detail in missing:
            judgment = llm.classify_missing_detail(original, candidate, evidence, detail)
            quote = judgment.get('evidence_quote') if isinstance(judgment, dict) else None
            if (not isinstance(judgment, dict) or judgment.get('verdict') != 'OBSOLETE'
                    or not isinstance(quote, str) or len(quote.strip()) < 3 or quote not in evidence
                    or not isinstance(judgment.get('reason'), str) or not judgment['reason'].strip()):
                accepted = False
                break
    if not accepted:
        reason = verdict.get('reason', '') if isinstance(verdict, dict) else ''
        grounded = [m for m in missing if isinstance(m, str) and m and m in original] if isinstance(missing, list) else []
        raise GuardViolation(f'patch may omit unaffected details in span {span_id}: {grounded}; {reason}')

def generate(llm, nli, text, evidence, spans, decisions, options):
    logger.debug('patch_scope_decisions=%s', [asdict(d) for d in decisions])
    affected = {d.span_id for d in decisions if d.label != 'LOCKED_INVARIANT'}
    context_ids = set(affected)
    for idx, s in enumerate(spans):
        if s.id in affected:
            context_ids.update(spans[j].id for j in (idx-1, idx+1) if 0 <= j < len(spans))
    context = [{'id':s.id, 'text':text[s.start:s.end], 'editable':s.id in affected} for s in spans if s.id in context_ids]
    def validate(patches):
        if not isinstance(patches, list) or any(not isinstance(p, PatchOp) for p in patches):
            raise GuardViolation('patches must cover affected spans exactly once')
        ids = [p.span_id for p in patches]
        if set(ids) != affected or len(ids) != len(affected):
            missing = sorted(affected - set(ids))
            extra = sorted(set(ids) - affected)
            duplicates = sorted(i for i in set(ids) if ids.count(i) > 1)
            raise GuardViolation(f'patches must cover affected spans exactly once; expected {sorted(affected)}; missing {missing}; extra {extra}; duplicates {duplicates}')
        for p in patches:
            decision = next(d for d in decisions if d.span_id == p.span_id)
            span = next(s for s in spans if s.id == p.span_id)
            if p.operation not in OPS:
                raise GuardViolation(f'invalid patch: unsupported operation {p.operation!r} for span {p.span_id}; use one of {sorted(OPS)}')
            if not isinstance(p.text, str):
                raise GuardViolation(f'invalid patch: text must be a string for span {p.span_id}')
            if not p.text.strip() and not (p.text == '' and p.operation == 'PRUNE_OR_ADAPT' and p.op_mode == 'PRUNE' and decision.label in {'ATTR_CONFLICT', 'CASCADED_INVALID'} and isinstance(decision.reason, str) and decision.reason.strip()):
                raise GuardViolation(f'invalid patch: empty text for span {p.span_id} is allowed only for reasoned ATTR_CONFLICT or CASCADED_INVALID with PRUNE_OR_ADAPT/PRUNE')
            if decision.label in {'ATTR_CONFLICT', 'CASCADED_INVALID'} and p.text.strip() == text[span.start:span.end].strip():
                raise GuardViolation(f'conflicting span {p.span_id} is unchanged; replace the outdated fact')
            if decision.label == 'REPAIR_REFERENCE' or p.operation == 'REPAIR_REFERENCE':
                original = text[span.start:span.end]
                pronoun = p.old_branch
                entity = p.new_branch
                if (decision.label != 'REPAIR_REFERENCE' or p.operation != 'REPAIR_REFERENCE'
                        or not isinstance(pronoun, str) or not isinstance(entity, str)
                        or not re.fullmatch(r'(?i:he|him|his|she|her|hers|it|its|they|them|their|theirs|this|that|these|those)|他|她|它|他们|她们|它们|这|那|这个|那个', pronoun)
                        or original.count(pronoun) != 1 or not entity.strip()
                        or (pronoun.isascii() and not re.search(r'(?<!\w)' + re.escape(pronoun) + r'(?!\w)', original))
                        or not any(d.span_id != decision.span_id and d.label not in {'LOCKED_INVARIANT', 'REPAIR_REFERENCE'} for d in decisions)
                        or (entity not in text and entity not in evidence)
                        or p.text != original.replace(pronoun, entity, 1)):
                    raise GuardViolation('reference repair must replace exactly one pronoun with a source-backed entity')
            if p.op_mode not in (None, 'PRUNE', 'ADAPT') or (p.op_mode is not None and p.operation != 'PRUNE_OR_ADAPT'):
                raise GuardViolation('invalid patch mode')
            if decision.label == 'CONDITION_SHIFT' and p.operation != 'SPLIT_CONDITION':
                raise GuardViolation('condition shift requires a condition split')
            if p.operation == 'SPLIT_CONDITION':
                if not options.get('split_condition', True):
                    raise GuardViolation('condition splitting disabled')
                if not all(isinstance(x, str) and len(x.strip()) >= 3 for x in (p.old_branch, p.new_branch)) or p.old_branch == p.new_branch or p.old_branch not in text or p.new_branch not in evidence or p.old_branch not in p.text or p.new_branch not in p.text:
                    raise GuardViolation('condition split requires explicit source-backed old and new branches')
                if decision.label != 'CONDITION_SHIFT':
                    raise GuardViolation('condition split requires condition-shift review')
                marker = re.compile(r'\b(?:if|when|unless|while|before|after|during|on|at|in|every|since|until|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\d|如果|假如|除非|当|期间|以前|之后|之前|每天|每周|每月|每年|在|时候|上午|下午|晚上|早上|周[一二三四五六日天]|星期', re.I)
                if not p.anchors or any(not isinstance(a, str) or not a.strip() or not marker.search(a) or (a not in text and a not in evidence) or a not in p.text for a in p.anchors):
                    raise GuardViolation('condition anchors must appear in source and patch')
            elif p.anchors:
                raise GuardViolation('anchors require a condition split')
    def attempt(repair=None):
        patches = llm.patches(evidence, context, decisions, options.get('split_condition', True), repair=repair)
        logger.debug('patch_attempt=%s parsed_patches=%r', 2 if repair else 1, patches)
        if isinstance(patches, list):
            normalized = []
            span_map = {s.id: s for s in spans}
            for patch in patches:
                # An empty PRUNE_OR_ADAPT with omitted mode has only one
                # meaningful interpretation when another patch supplies the
                # replacement verbatim from evidence. All decision and scope
                # checks still run below.
                if (isinstance(patch, PatchOp) and patch.operation == 'PRUNE_OR_ADAPT'
                        and patch.text == '' and patch.op_mode is None
                        and any(isinstance(other, PatchOp) and other.span_id != patch.span_id
                                and isinstance(other.text, str) and len(other.text.strip()) >= 3
                                and other.text.strip() in evidence for other in patches)):
                    patch = replace(patch, op_mode='PRUNE')
                if (isinstance(patch, PatchOp) and patch.operation == 'REPLACE_ATTR'
                        and isinstance(patch.text, str) and isinstance(patch.new_branch, str)
                        and patch.new_branch.strip() and patch.text.strip() == patch.new_branch.strip()):
                    span = span_map.get(patch.span_id)
                    old_value, new_value = patch.old_branch, patch.new_branch
                    original = text[span.start:span.end] if span else ''
                    if isinstance(old_value, str) and old_value.strip() and old_value.strip() == original.strip():
                        normalized.append(patch)
                        continue
                    if (not isinstance(old_value, str) or not old_value.strip() or original.count(old_value) != 1
                            or new_value not in evidence):
                        raise GuardViolation('attribute fragment requires unique source-backed old and new branches')
                    patch = replace(patch, text=original.replace(old_value, new_value, 1))
                normalized.append(patch)
            patches = normalized
        validate(patches)
        for patch in patches:
            span = next(s for s in spans if s.id == patch.span_id)
            check_obsolete_employment(text[span.start:span.end], patch.text, evidence)
        if options.get('patch_check', True) and any(p.text and not check(nli, evidence, text, p, options.get('contradiction_threshold', .8)) for p in patches):
            raise GuardViolation('patch NLI contradiction')
        preservation = getattr(llm, 'review_patch_preservation', None)
        if options.get('patch_check', True) and options.get('local_audit', True) and callable(preservation):
            span_map = {s.id: s for s in spans}
            for p in patches:
                span = span_map[p.span_id]
                original = text[span.start:span.end]
                check_preservation(llm, nli, original, p.text, evidence, p.span_id)
        return patches

    if not options.get('local_audit', True):
        return attempt()
    try:
        return attempt()
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning('Patch validation failed; retrying once: %s', exc)
        return attempt(repair=f'Patch rejected: {exc}. Regenerate all affected patches and correct this error.')
