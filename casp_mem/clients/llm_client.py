import json
import re
from dataclasses import asdict
from casp_mem.schemas import PatchOp

class QwenClient:
    def __init__(self, base_url, model, api_key='local-only', timeout=120, max_output_tokens=None):
        from openai import OpenAI
        self.client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)
        self.model = model
        if max_output_tokens is not None and (type(max_output_tokens) is not int or max_output_tokens < 1):
            raise ValueError('max_output_tokens must be a positive integer')
        self.max_output_tokens = max_output_tokens
        self.annotation_cache_key = {'model': model, 'endpoint': base_url, 'prompt_version': 2}

    def _json(self, instruction, payload, thinking=False):
        extra_body = {'chat_template_kwargs': {'enable_thinking': thinking}}
        if getattr(self, 'max_output_tokens', None) is not None:
            extra_body['casp_max_new_tokens'] = self.max_output_tokens
        response = self.client.chat.completions.create(
            model=self.model, temperature=0, response_format={'type':'json_object'},
            extra_body=extra_body,
            messages=[{'role':'system','content':instruction + '\nReturn only one JSON object.'},
                      {'role':'user','content':json.dumps(payload, ensure_ascii=False)}])
        if not response.choices or getattr(response.choices[0], 'finish_reason', 'stop') not in ('stop', None):
            raise ValueError('model response truncated or incomplete')
        message = response.choices[0].message
        content = message.content or ''
        extra = getattr(message, 'model_extra', None) or {}
        reasoning = extra.get('reasoning_content') or extra.get('reasoning') or getattr(message, 'reasoning_content', None) or ''
        match = re.match(r'^\s*<think>(.*?)</think>\s*', content, flags=re.S)
        if match:
            reasoning = reasoning or match.group(1)
            content = content[match.end():]
        has_reasoning = isinstance(reasoning, str) and bool(reasoning.strip())
        if thinking and not has_reasoning:
            raise ValueError('thinking mode was requested but server returned no observable reasoning; refusing review')
        if not thinking and has_reasoning:
            raise ValueError('non-thinking mode was requested but server returned reasoning')
        start = content.find('{')
        if start < 0:
            raise ValueError('model response contains no JSON object')
        result, _ = json.JSONDecoder().raw_decode(content, start)
        return result

    def annotate(self, text, spans, preconditions):
        payload = {'spans':[{'id':s.id, 'text':text[s.start:s.end]} for s in spans], 'preconditions_enabled':preconditions}
        return self._json('Annotate every span with id, kind ASSERTION or CONDITION, scope NONE/LOCAL/FORWARD/GLOBAL, modifies_id (span id or null), and preconditions (up to 2 verifiable implicit premises if enabled; otherwise []). Use [] when no premise is supported; never invent one. Return {"spans": [...]}', payload)['spans']

    def repair_annotation(self, text, spans, preconditions, previous, error):
        payload = {'spans': [{'id': s.id, 'text': text[s.start:s.end]} for s in spans],
                   'preconditions_enabled': preconditions, 'previous': previous, 'validation_error': error}
        return self._json('Correct the rejected annotation. Return exactly one entry for every original span id with kind ASSERTION or CONDITION, scope NONE/LOCAL/FORWARD/GLOBAL, modifies_id or null, and preconditions. Include up to two verifiable premises if enabled, or [] when unsupported. Do not invent premises or facts. Return {"spans": [...]}', payload)['spans']

    def review(self, text, evidence, spans, selected, *, thinking=True):
        payload = {'evidence':evidence, 'spans':[{'id':s.id, 'text':text[s.start:s.end], 'selected':s.id in selected, 'annotation':asdict(s)} for s in spans]}
        return self._json('Review scope only. For each span output span_id, label and reason. Labels: ATTR_CONFLICT, CONDITION_SHIFT, CASCADED_INVALID, LOCKED_INVARIANT, UNCERTAIN. Selected spans cannot be locked; include any additional dependent spans. Preserve an independent old fact as LOCKED_INVARIANT when the new evidence does not contradict or invalidate it; absence from the new evidence alone is not uncertainty. Use UNCERTAIN when its relation to the change is genuinely unclear. Output no rewritten text. Return {"decisions": [...]}', payload, thinking=thinking)['decisions']

    def review_fast(self, text, evidence, spans, selected):
        return self.review(text, evidence, spans, selected, thinking=False)

    def screen_candidates(self, text, evidence, spans, selected, previous=None, error=None):
        payload = {'evidence': evidence, 'spans': [{'id': s.id, 'text': text[s.start:s.end],
                   'candidate': s.id in selected, 'annotation': asdict(s)} for s in spans],
                   'previous': previous, 'validation_error': error}
        return self._json('Evaluate possible conflicts without assuming candidates are actually wrong. Return one decision for every span: span_id, label and reason. Labels are ATTR_CONFLICT, CONDITION_SHIFT, CASCADED_INVALID, LOCKED_INVARIANT, UNCERTAIN. Use ATTR_CONFLICT or CONDITION_SHIFT only when supported by explicit evidence. Preserve independent old facts as LOCKED_INVARIANT if the evidence does not contradict or invalidate them; absence from the new evidence alone is not uncertainty. Use UNCERTAIN when the relation to the change is genuinely unclear. Review dependent spans too. Do not rewrite text. Return {"decisions": [...]}', payload, thinking=True)['decisions']

    def repair_candidate_screen(self, text, evidence, spans, selected, previous, error):
        payload = {'evidence': evidence, 'spans': [{'id': s.id, 'text': text[s.start:s.end],
                   'candidate': s.id in selected, 'annotation': asdict(s)} for s in spans],
                   'previous': previous, 'validation_error': error}
        return self._json('Correct the previous rejected review, reconsidering every span independently. An old fact not mentioned in the new evidence is not itself uncertain: if independent of the changed fact, label it LOCKED_INVARIANT and preserve it. For example, a change in meal preference does not invalidate an independent employer name. Use UNCERTAIN if a fact may depend on the changed fact or its relationship is genuinely unclear; do not assume independence. Mark direct explicit contradictions ATTR_CONFLICT, coexisting conditional differences CONDITION_SHIFT, invalid dependent facts CASCADED_INVALID. Return exactly one span_id, label, and reason for each span in {"decisions": [...]}.', payload, thinking=True)['decisions']

    def repair_review(self, text, evidence, spans, selected, previous, error):
        payload = {'evidence': evidence, 'spans': [{'id': s.id, 'text': text[s.start:s.end],
                   'selected': s.id in selected, 'annotation': asdict(s)} for s in spans],
                   'previous': previous, 'validation_error': error}
        return self._json('Correct the rejected review. Return exactly one decision for every original span id, including selected and unselected spans. Each decision has span_id, label, and reason. Labels: ATTR_CONFLICT, CONDITION_SHIFT, CASCADED_INVALID, LOCKED_INVARIANT, UNCERTAIN. Selected spans cannot be locked. Review dependencies as well as direct conflicts. Preserve independent old facts as LOCKED_INVARIANT when the evidence does not contradict or invalidate them; absence from the new evidence alone is not uncertainty. If the relation to the change is unclear use UNCERTAIN. Do not invent facts. Return {"decisions": [...]}', payload, thinking=True)['decisions']

    def classify_temporal_change(self, old_span, evidence):
        return self._json('Decide whether this is a past-to-current replacement or a condition under which old and new facts may coexist. Return kind TEMPORAL_REPLACEMENT, CONDITIONAL, or UNCERTAIN, reason, old_quote and new_quote. TEMPORAL_REPLACEMENT only when evidence explicitly describes both a former state and a current state, not alternatives conditional on situations. Quotes must be exact evidence substrings containing the past and present markers respectively. If unclear choose UNCERTAIN.', {'old_span': old_span, 'evidence': evidence}, thinking=True)

    def repair_temporal_change(self, old_span, evidence, previous, error):
        sentences = [s for s in re.split(r'(?<=[.!?。！？])\s*|\n+', evidence) if s]
        payload = {'old_span': old_span, 'sentences': [{'id': i, 'text': s} for i, s in enumerate(sentences)],
                   'previous': previous, 'validation_error': error}
        result = self._json('Correct the previous temporal judgment using only the provided original sentences. Return kind TEMPORAL_REPLACEMENT, CONDITIONAL, or UNCERTAIN, reason, past_sentence_id and present_sentence_id. Use TEMPORAL_REPLACEMENT only if the old and current states are explicit and not conditional alternatives; select the exact sentence IDs containing the former and current markers. If unclear return UNCERTAIN.', payload, thinking=True)
        if isinstance(result, dict):
            past_id, present_id = result.get('past_sentence_id'), result.get('present_sentence_id')
            if type(past_id) is int and type(present_id) is int and 0 <= past_id < len(sentences) and 0 <= present_id < len(sentences):
                result['old_quote'], result['new_quote'] = sentences[past_id], sentences[present_id]
        return result

    def classify_independence(self, old_span, changed_spans, evidence):
        return self._json('Does the change in the changed facts require the separate old fact to be changed or removed? Decide whether the old fact can safely remain true together with the new evidence. Return {"verdict":"INDEPENDENT"|"DEPENDENT"|"UNCERTAIN", "reason":"..."}. INDEPENDENT only when the fact is clearly separate and not contradicted or invalidated by the change. Absence from evidence is not itself a contradiction. If dependency or contradiction is possible, return DEPENDENT or UNCERTAIN.', {'old_fact': old_span, 'changed_facts': changed_spans, 'new_evidence': evidence}, thinking=True)

    def review_patch_preservation(self, old_span, candidate, evidence):
        return self._json('Check whether the replacement preserves every old detail that the new evidence does not invalidate. An old value directly replaced by new evidence may be omitted: for example 8:30 changed to 7:30 need not preserve 8:30. Do not require retaining a directly replaced obsolete value. Still check other coexisting details within the same span: changing the frequency of therapy must preserve therapy. Return {"verdict":"PRESERVED"|"MISSING"|"UNCERTAIN", "missing":["exact old-span substring"], "reason":"..."}. Use PRESERVED only if no still-valid detail was dropped. If uncertain use UNCERTAIN.', {'old_span': old_span, 'replacement': candidate, 'new_evidence': evidence}, thinking=False)

    def classify_missing_detail(self, old_span, candidate, evidence, missing):
        return self._json('Independently assess one omitted old detail. Return {"verdict":"OBSOLETE"|"STILL_VALID"|"UNCERTAIN", "evidence_quote":"exact substring of new evidence", "reason":"..."}. OBSOLETE only if the evidence explicitly replaces or invalidates the omitted detail itself, not merely a related detail. If the omitted text includes any independent detail that may remain true, choose STILL_VALID or UNCERTAIN. Do not infer evidence or invent quotations.', {'old_span': old_span, 'replacement': candidate, 'new_evidence': evidence, 'omitted_old_detail': missing}, thinking=True)

    def classify_delete(self, old, evidence):
        from casp_mem.segmentation.segmenter import segment
        spans = [{'id': s.id, 'text': old[s.start:s.end]} for s in segment(old)]
        return self._json('Decide whether the original user evidence requests or justifies deleting the entire memory, only part, or is uncertain. Return decision FULL, PRUNE, or UNCERTAIN, reason, and whole_confirmed as a boolean. FULL only when every fact should be removed, including a clear user request to forget the entire memory. If any fact remains valid choose PRUNE and identify only invalid span ids in invalid_span_ids; if a span mixes valid and invalid facts or scope is unclear choose UNCERTAIN. If unsure choose UNCERTAIN.', {'memory':old, 'spans':spans, 'raw_evidence':evidence}, thinking=True)

    def patches(self, evidence, context, decisions, split, repair=None):
        editable = [c for c in context if c['editable']]
        ids = {c['id'] for c in editable}
        payload = {'evidence':evidence,'local_context':editable,'decisions':[asdict(d) for d in decisions if d.span_id in ids], 'split_enabled':split, 'repair_instruction':repair}
        rows = self._json('Return exactly one patch per supplied span id. Other spans are preserved by code; do not output them. For ordinary replacement return only span_id, operation REPLACE_ATTR, and text containing the entire replacement sentence. Preserve all old details within that sentence unless the new evidence invalidates them; change only the conflicting attribute. For removal use operation PRUNE_OR_ADAPT, op_mode PRUNE, and empty text. For SPLIT_CONDITION also include anchors, old_branch and new_branch: both branches must be exact source substrings present in text and anchors must be source substrings in text. Use SPLIT_CONDITION only for explicit coexisting conditions. Preserve punctuation; if unsafe return empty array. Return {"patches": [...]}', payload)['patches']
        return [PatchOp(span_id=p['span_id'], operation=p['operation'], text=p['text'], anchors=tuple(p.get('anchors', [])), old_branch=p.get('old_branch'), new_branch=p.get('new_branch'), op_mode=p.get('op_mode')) for p in rows]
