"""Resolve inferred deletes without changing the native Mem0 implementation."""
from casp_mem.pipeline import Rejected
from casp_mem.segmentation.segmenter import segment
from casp_mem.trace_context import traced_stage
import re


class DeleteGuard:
    def __init__(self, adapter):
        self.adapter = adapter

    @traced_stage('delete_guard')
    def prepare(self, memory_id, raw_evidence, user_id, *, prepare_update=False):
        old = self.adapter._get(memory_id, user_id).payload['data']
        try:
            verdict = self.adapter.pipeline.llm.classify_delete(old, raw_evidence)
            if not isinstance(verdict, dict) or not isinstance(verdict.get('reason'), str) or not verdict['reason'].strip():
                raise ValueError('invalid delete assessment')
            decision = verdict.get('decision')
            if decision not in {'FULL', 'PRUNE', 'TEMPORAL_UPDATE', 'UNCERTAIN'}:
                raise ValueError('invalid delete assessment decision')
            if decision == 'TEMPORAL_UPDATE':
                # Fail closed unless both judgments cite the original evidence.
                # Explicit requests to forget are handled by the delete path.
                if verdict.get('explicit_forget') is not False or re.search(
                    r'\b(?:forget|erase|delete|remove)\s+(?:this|that|my|the|all|everything)\b|忘记|删除|清除',
                    raw_evidence, re.I):
                    raise ValueError('temporal update is not valid for an explicit forget request')
                past, current = verdict.get('past_quote'), verdict.get('current_quote')
                if not all(isinstance(x, str) and x.strip() and x in raw_evidence for x in (past, current)) or past == current:
                    raise ValueError('temporal update requires exact distinct evidence quotes')
                classify = getattr(self.adapter.pipeline.llm, 'classify_temporal_change', None)
                confirmation = classify(old, raw_evidence) if callable(classify) else None
                if not isinstance(confirmation, dict) or confirmation.get('kind') != 'TEMPORAL_REPLACEMENT':
                    raise ValueError('temporal update not independently confirmed')
                if not all(isinstance(confirmation.get(k), str) and confirmation[k].strip()
                           and confirmation[k] in raw_evidence for k in ('old_quote', 'new_quote')):
                    raise ValueError('temporal confirmation requires exact evidence quotes')
                if confirmation['old_quote'] == confirmation['new_quote']:
                    raise ValueError('temporal confirmation quotes must differ')
            ids = verdict.get('invalid_span_ids')
            if decision == 'PRUNE':
                valid_ids = {s.id for s in segment(old)}
                if not isinstance(ids, list) or not ids or any(type(i) is not int or i not in valid_ids for i in ids) or len(set(ids)) != len(ids) or set(ids) == valid_ids:
                    raise ValueError('partial delete scope is ambiguous')
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return {'old': old, 'result': {'id': memory_id, 'event': 'RETAIN', 'memory': old, 'reason': str(exc)}}
        prepared_update = None
        if prepare_update and decision in {'TEMPORAL_UPDATE', 'PRUNE'}:
            try:
                prepared_update = self.adapter._prepare_update(
                    memory_id, raw_evidence=raw_evidence, user_id=user_id,
                    forced_seeds=ids if decision == 'PRUNE' else None)
            except Rejected as exc:
                stage = exc.stage or 'unknown'
                return {'old': old, 'result': {
                    'id': memory_id, 'event': 'RETAIN', 'memory': old, 'reason': str(exc),
                    'rejection_stage': stage, 'stages': ['delete_guard', *exc.stages]}}
        return {'old': old, 'verdict': verdict, 'prepared_update': prepared_update}

    @traced_stage('delete_guard')
    def handle(self, memory_id, raw_evidence, user_id, *, prepared=None):
        prepared = prepared if prepared is not None else self.prepare(memory_id, raw_evidence, user_id)
        if 'result' in prepared:
            return prepared['result']
        old, verdict = prepared['old'], prepared['verdict']
        decision = verdict['decision']
        if decision == 'FULL' and verdict.get('whole_confirmed') is True:
            return self.adapter.delete(memory_id, user_id=user_id)
        if decision == 'TEMPORAL_UPDATE':
            try:
                kwargs = {'raw_evidence': raw_evidence, 'user_id': user_id}
                if prepared.get('prepared_update') is not None:
                    kwargs['_prepared'] = prepared['prepared_update']
                result = self.adapter.update(memory_id, **kwargs)
            except Rejected as exc:
                return {'id': memory_id, 'event': 'RETAIN', 'memory': old, 'reason': str(exc),
                        'rejection_stage': exc.stage or 'unknown', 'stages': ['delete_guard', *exc.stages]}
            result['delete_resolution'] = 'TEMPORAL_UPDATE'
            result['stages'] = ['delete_guard', *result.get('stages', [])]
            return result
        if decision == 'PRUNE':
            try:
                kwargs = {'raw_evidence': raw_evidence, 'user_id': user_id,
                          'forced_seeds': verdict['invalid_span_ids']}
                if prepared.get('prepared_update') is not None:
                    kwargs['_prepared'] = prepared['prepared_update']
                result = self.adapter.update(memory_id, **kwargs)
            except Rejected as exc:
                return {'id': memory_id, 'event': 'RETAIN', 'memory': old, 'reason': str(exc), 'rejection_stage':exc.stage or 'unknown', 'stages':['delete_guard', *exc.stages]}
            result['delete_resolution'] = 'PRUNED_OR_ADAPTED'
            result['stages'] = ['delete_guard', *result.get('stages', [])]
            return result
        return {'id': memory_id, 'event': 'RETAIN', 'memory': old, 'reason': verdict['reason']}
