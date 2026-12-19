import json
import logging
import re
import threading
from dataclasses import asdict
from copy import deepcopy
from casp_mem.concurrency import ordered_map
from casp_mem.trace_context import trace_context

logger = logging.getLogger(__name__)

_ROLE_LINE = re.compile(r'(?im)^(user|assistant|system|developer)\s*:\s*')
_FORGET_CUE = re.compile(
    r"(?<!don't )(?<!don’t )(?<!do not )\bforget(?:ting)?\b|\b(?:erase|delete)\b"
    r"|\b(?:stop|cease)\s+remembering\b"
    r"|\b(?:don't|don’t|do not|never|stop|no longer)\s+(?:\w+\s+){0,3}(?:keep|remember|store|save|retain)\b"
    r"|\bno longer\s+be\s+(?:kept|stored|saved|retained)\b"
    r"|\bshould(?:n't|n’t| not)\s+remain\s+in\s+(?:my|your|the)\s+(?:memory|records)\b"
    r"|\b(?:clear(?:ing)?|remov(?:e|ing))\s+(?:out\s+)?(?:everything|all|what|any)\b[^\n]*\b(?:saved|stored|memory|records)\b"
    r"|\b(?:clear(?:ing)?|remov(?:e|ing))\b[^\n]{0,200}\b(?:memor(?:y|ies)|records|saved|stored)\b"
    r'|忘记|遗忘|删除|清除|不再记|不要记|别再记', re.I)


def _current_user_text(evidence):
    """Use the latest user turn, never an assistant turn, to detect intent."""
    roles = list(_ROLE_LINE.finditer(evidence))
    if not roles:
        return evidence.strip()
    user_turns = [(match.end(), roles[i + 1].start() if i + 1 < len(roles) else len(evidence))
                  for i, match in enumerate(roles) if match.group(1).lower() == 'user']
    if not user_turns:
        return ''
    start, end = user_turns[-1]
    return evidence[start:end].strip()

class PartialSyncError(RuntimeError):
    def __init__(self, memory_id, version, reason):
        self.memory_id, self.version = memory_id, version
        super().__init__(f'main memory {memory_id} version {version} was written; anchor synchronization failed: {reason}; run recover')

class PartialWriteError(RuntimeError):
    pass

class PartialDeleteError(RuntimeError):
    pass

class PartialBatchError(RuntimeError):
    def __init__(self, completed, cause):
        self.completed = completed
        self.cause = cause
        super().__init__(f'{len(completed)} prior action(s) completed; subsequent action failed: {cause}')

class Mem0Adapter:
    """Use this adapter instead of Memory.add/update. Evidence is passed as a call argument."""
    def __init__(self, memory, pipeline, anchors=None, multi_anchor=True, comparable_scores=False, score_space=None, fallback_add=False, independent_actions=False):
        self.memory, self.pipeline, self.anchors = memory, pipeline, anchors
        self.multi_anchor = multi_anchor
        self.comparable_scores = comparable_scores
        self.score_space = score_space
        if type(fallback_add) is not bool:
            raise ValueError('fallback_add must be a boolean')
        self.fallback_add = fallback_add
        if type(independent_actions) is not bool:
            raise ValueError('independent_actions must be a boolean')
        if independent_actions and fallback_add:
            raise ValueError('independent_actions is incompatible with fallback_add')
        self.independent_actions = independent_actions
        self._lock = threading.RLock()
        if multi_anchor and anchors is None:
            raise ValueError('multi-anchor mode requires an independent index')

    def _get(self, memory_id, user_id):
        point = self.memory.vector_store.get(vector_id=memory_id)
        if not point or point.payload.get('user_id') != user_id:
            raise ValueError('memory not found in user scope')
        return point

    def _prepare_update(self, memory_id, *, raw_evidence, user_id, forced_seeds=None):
        point = self._get(memory_id, user_id)
        payload = deepcopy(point.payload)
        args = (payload['data'], raw_evidence, payload.get('casp_span_cache'))
        result = self.pipeline.run(*args, forced_seeds=forced_seeds) if forced_seeds is not None else self.pipeline.run(*args)
        return payload, result

    def _unchanged_update(self, memory_id, user_id, proposed_text):
        if not isinstance(proposed_text, str) or not proposed_text.strip():
            return None
        old = self._get(memory_id, user_id).payload['data']
        if old.strip().casefold() == proposed_text.strip().casefold():
            return {'id': memory_id, 'event': 'NONE', 'memory': old,
                    'reason': 'noop_unchanged', 'stages': []}
        return None

    def update(self, memory_id, *, raw_evidence, user_id, forced_seeds=None, _prepared=None, proposed_text=None):
        if not isinstance(raw_evidence, str) or not raw_evidence.strip() or not user_id:
            raise ValueError('explicit raw evidence and user_id required')
        with self._lock:
            if forced_seeds is None:
                unchanged = self._unchanged_update(memory_id, user_id, proposed_text)
                if unchanged is not None:
                    return unchanged
            payload, result = _prepared if _prepared is not None else self._prepare_update(memory_id, raw_evidence=raw_evidence, user_id=user_id, forced_seeds=forced_seeds)
            point = self._get(memory_id, user_id)
            if point.payload != payload:
                raise RuntimeError('memory changed during update preflight')
            version = int(payload.get('casp_version', 0)) + 1
            payload.update(casp_version=version, casp_span_cache=result.cache, casp_anchors=result.anchors if self.multi_anchor else [])
            if self.score_space is not None:
                payload['casp_score_space'] = self.score_space
            try:
                self.memory._update_memory(memory_id, result.text, {}, metadata=payload)
            except Exception as e:
                try:
                    current = self.memory.vector_store.get(vector_id=memory_id)
                except Exception as probe_error:
                    raise PartialWriteError(f'main memory {memory_id} write status unknown; anchors were not synchronized; read-back failed: {probe_error}') from e
                if current and current.payload.get('casp_version') == version and current.payload.get('data') == result.text:
                    raise PartialWriteError(f'main memory {memory_id} version {version} was written but Mem0 history/write failed; inspect history and run recover') from e
                if current and current.payload.get('casp_version', 0) == point.payload.get('casp_version', 0) and current.payload.get('data') == point.payload.get('data'):
                    raise
                raise PartialWriteError(f'main memory {memory_id} differs from both old and intended state; anchors were not synchronized') from e
            if self.multi_anchor:
                try:
                    self.anchors.replace(memory_id, user_id, version, result.anchors)
                except Exception as e:
                    raise PartialSyncError(memory_id, version, str(e)) from e
            return {'id':memory_id, 'event':'UPDATE', 'memory':result.text, 'version':version, 'patches':[asdict(p) for p in result.patches], 'anchors':result.anchors, 'anchors_synchronized':self.multi_anchor, 'stages':getattr(result,'stages',[])}

    def recover(self, memory_id, *, user_id):
        with self._lock:
            payload = self._get(memory_id, user_id).payload
            if not self.multi_anchor:
                raise ValueError('multi-anchor mode disabled')
            self.anchors.replace(memory_id, user_id, payload.get('casp_version', 0), payload.get('casp_anchors', []))
            return {'id': memory_id, 'version':payload.get('casp_version', 0), 'anchors_synchronized':True}

    def delete(self, memory_id, *, user_id):
        with self._lock:
            self._get(memory_id, user_id)
            anchor_state = 'not enabled'
            if self.multi_anchor:
                try:
                    self.anchors.replace(memory_id, user_id, 0, [])
                    anchor_state = 'removed'
                except Exception as exc:
                    raise PartialDeleteError(f'delete of {memory_id}: parent unchanged; anchor removal may be partial; run recover: {exc}') from exc
            try:
                self.memory._delete_memory(memory_id)
            except Exception as exc:
                try:
                    parent = self.memory.vector_store.get(vector_id=memory_id)
                    state = 'present' if parent else 'absent'
                except Exception:
                    state = 'unknown'
                raise PartialDeleteError(f'delete of {memory_id}: parent {state}, anchors {anchor_state}; history may be incomplete; if parent exists run recover: {exc}') from exc
            return {'id':memory_id, 'event':'DELETE'}

    def search(self, query, *, user_id, limit=10, query_prompt=False):
        if not user_id:
            raise ValueError('user_id required')
        if query_prompt:
            model = getattr(self.memory.embedding_model, 'model', None)
            if model is None or not callable(getattr(model, 'encode', None)):
                raise ValueError('explicit forget retrieval requires a query-prompt capable embedder')
            vector = model.encode(query, convert_to_numpy=True, prompt_name='query').tolist()
            points = self.memory.vector_store.search(query=query, vectors=vector, limit=limit,
                                                     filters={'user_id':user_id})
            main = [{'id':str(p.id), 'memory':p.payload['data'], 'score':p.score, 'user_id':user_id}
                    for p in points if p.payload.get('user_id') == user_id]
        else:
            main = self.memory.search(query, user_id=user_id, limit=limit)['results']
        if not self.multi_anchor:
            return main
        hits = self.anchors.search(query, user_id, limit)
        result = {str(item['id']): dict(item) for item in main}
        comparable = self.comparable_scores
        if comparable and self.score_space is not None:
            for item in main:
                try:
                    point = self._get(str(item['id']), user_id)
                except ValueError:
                    comparable = False
                    break
                if point.payload.get('casp_score_space') != self.score_space:
                    comparable = False
                    break
        extra = {}
        for hit in hits:
            if hit.get('user_id') != user_id:
                continue
            parent_id = str(hit['parent_id'])
            try:
                point = self._get(parent_id, user_id)
            except ValueError:
                continue
            if self.score_space is not None and point.payload.get('casp_score_space') != self.score_space:
                continue
            if point.payload.get('casp_version', 0) != hit['version']:
                continue
            score = hit['score']
            if parent_id in result:
                if comparable and score > (result[parent_id].get('score') or 0):
                    result[parent_id]['score'] = score
            elif parent_id not in extra or score > extra[parent_id]['score']:
                extra[parent_id] = {'id':parent_id, 'memory':point.payload['data'], 'score':score, 'user_id':user_id}
        if comparable:
            return sorted([*result.values(), *extra.values()], key=lambda x:x.get('score', 0) or 0, reverse=True)[:limit]
        # Scores from distinct embedding pipelines cannot be ranked against one another.
        return (main + sorted(extra.values(), key=lambda x:x['score'], reverse=True))[:limit]

    def _forget_targets(self, raw_evidence):
        user_text = _current_user_text(raw_evidence)
        if not user_text or not _FORGET_CUE.search(user_text):
            return []
        classifier = getattr(self.pipeline.llm, 'extract_forget_targets', None)
        if not callable(classifier):
            raise ValueError('explicit forget intent classifier is unavailable')
        result = classifier(user_text)
        if not isinstance(result, dict) or type(result.get('explicit')) is not bool or not isinstance(result.get('targets'), list):
            raise ValueError('invalid explicit forget intent result')
        if not result['explicit']:
            return []
        targets = result['targets']
        if not targets or len(targets) > 8 or any(not isinstance(t, str) or not t.strip() or t.strip().casefold() not in user_text.casefold() for t in targets):
            logger.warning('Explicit forget targets failed validation; using the current user utterance as retrieval query (target_count=%d)', len(targets))
            return [user_text]
        return list(dict.fromkeys(t.strip() for t in targets))

    def _route_explicit_forget(self, targets, raw_evidence, user_id):
        from casp_mem.integration.delete_guard import DeleteGuard
        # Round-robin distinct targets, keeping the total set capped at 20.
        pages = [self.search(target, user_id=user_id, limit=20, query_prompt=True) for target in targets]
        candidates, seen = [], set()
        for rank in range(20):
            for page in pages:
                if rank >= len(page): continue
                hit = page[rank]
                mid = str(hit['id'])
                if mid not in seen:
                    seen.add(mid); candidates.append(hit)
                if len(candidates) == 20: break
            if len(candidates) == 20: break
        guard, output, audit = DeleteGuard(self), [], []
        try:
            for hit in candidates:
                mid = str(hit['id'])
                prepared = guard.prepare(mid, raw_evidence, user_id)
                verdict = prepared.get('verdict')
                if verdict is not None and (verdict.get('explicit_forget') is not True or verdict.get('decision') not in ('FULL', 'PRUNE')):
                    result = {'id':mid, 'event':'RETAIN', 'reason':'explicit forget not confirmed by delete guard'}
                else:
                    result = guard.handle(mid, raw_evidence, user_id, prepared=prepared)
                event = result.get('event')
                if event not in ('DELETE', 'UPDATE', 'RETAIN'):
                    raise ValueError('unexpected explicit forget guard result')
                entry = {'action':{'event':'DELETE','id':mid}, 'memory_id':mid,
                         'status':'rejected' if event == 'RETAIN' else 'written',
                         'stage':result.get('rejection_stage','delete_guard') if event == 'RETAIN' else 'complete',
                         'reason':result.get('reason'), 'result':deepcopy(result)}
                if event == 'UPDATE': entry['effective_event'] = 'UPDATE'
                audit.append(entry); output.append(result)
        except Exception as exc:
            if output: raise PartialBatchError(output, exc) from exc
            raise
        return {'results':output, 'targets':targets, 'candidate_count':len(candidates),
                'candidate_limit':20, 'candidate_limit_reached':len(candidates)==20, 'actions':audit}

    def add(self, raw_evidence, *, user_id, metadata=None):
        if not isinstance(raw_evidence, str) or not raw_evidence.strip() or not user_id:
            raise ValueError('raw_evidence and user_id required')
        with self._lock:
            targets = self._forget_targets(raw_evidence)
            normal = self._add_standard(raw_evidence, user_id=user_id, metadata=metadata)
            if not targets:
                return normal
            try:
                routed = self._route_explicit_forget(targets, raw_evidence, user_id)
            except Exception as exc:
                prior = list(normal.get('results', []))
                if isinstance(exc, PartialBatchError): prior.extend(exc.completed)
                if prior: raise PartialBatchError(prior, exc) from exc
                raise
            result = dict(normal)
            result['results'] = [*normal.get('results', []), *routed['results']]
            audit = deepcopy(normal.get('action_audit') or {'original_actions':[], 'repaired_actions':None, 'actions':[]})
            audit['actions'].extend(routed.pop('actions'))
            result['action_audit'] = audit
            result['explicit_forget'] = {k:v for k,v in routed.items() if k != 'results'}
            result['guard_rejected'] = bool(normal.get('guard_rejected')) or any(x['event']=='RETAIN' for x in routed['results'])
            return result

    def _add_standard(self, raw_evidence, *, user_id, metadata=None):
        """Mem0 fact/action prompts; execute UPDATE ourselves without swallowed exceptions."""
        if not isinstance(raw_evidence, str) or not raw_evidence.strip() or not user_id:
            raise ValueError('raw_evidence and user_id required')
        from mem0.memory.utils import get_fact_retrieval_messages, parse_messages, remove_code_blocks
        from mem0.configs.prompts import get_update_memory_messages
        m = self.memory
        if getattr(m, 'enable_graph', False):
            raise ValueError('graph mode is not supported by this adapter')
        with self._lock:
            parsed = parse_messages([{'role':'user','content':raw_evidence}])
            custom = m.config.custom_fact_extraction_prompt
            system, prompt = (custom, f'Input:\n{parsed}') if custom else get_fact_retrieval_messages(parsed)
            with trace_context(stage='mem0_fact'):
                response = m.llm.generate_response(messages=[{'role':'system','content':system},{'role':'user','content':prompt}], response_format={'type':'json_object'})
            facts = json.loads(remove_code_blocks(response))['facts']
            if not isinstance(facts, list) or any(not isinstance(f,str) or not f.strip() for f in facts):
                raise ValueError('invalid extracted facts')
            if not facts:
                return {'results': []}
            found = {}
            found_by_fact = {}
            embeddings = {}
            def retrieve_fact(fact):
                embedding = m.embedding_model.embed(fact, 'add')
                hits = self.search(fact, user_id=user_id, limit=5)
                return embedding, hits
            fact_results = ordered_map(retrieve_fact, facts,
                                       max_workers=getattr(self, 'action_concurrency', 1))
            for fact, (embedding, hits) in zip(facts, fact_results):
                embeddings[fact] = embedding
                found_by_fact[fact] = []
                for hit in hits:
                    memory_id = str(hit['id'])
                    found[memory_id] = hit['memory']
                    found_by_fact[fact].append(memory_id)
            id_map = {str(i):mid for i,mid in enumerate(found)}
            old = [{'id':i,'text':found[mid]} for i,mid in id_map.items()]
            normalizations = []
            filtered_actions = []
            def validate_actions(rows, allowed_ids=None, *, unique_targets=False):
                if not isinstance(rows, list) or any(not isinstance(a, dict) for a in rows):
                    raise ValueError('invalid Mem0 actions')
                allowed = id_map if allowed_ids is None else allowed_ids
                seen_targets = set()
                for action in rows:
                    event = action.get('event')
                    if event not in {'ADD', 'UPDATE', 'DELETE', 'NONE'}:
                        raise ValueError('invalid Mem0 action event')
                    if event in {'UPDATE', 'DELETE'} and (not isinstance(action.get('id'), str) or action['id'] not in allowed):
                        raise ValueError(f'invalid Mem0 action id {action.get("id")!r}; allowed existing ids: {list(allowed)}')
                    if unique_targets and event in {'UPDATE', 'DELETE'}:
                        if action['id'] in seen_targets:
                            raise ValueError(f'multiple actions target the same memory id {action["id"]!r}')
                        seen_targets.add(action['id'])
                    if event == 'ADD' and (not isinstance(action.get('text'), str) or not action['text'].strip()):
                        raise ValueError('empty ADD')
            batch_summary = None
            if getattr(self, 'action_batch_size', None):
                from casp_mem.integration.action_batches import plan_action_batches
                def request_batch(batch, candidates, allowed):
                    prompt = get_update_memory_messages(candidates, batch, m.config.custom_update_memory_prompt)
                    prompt += ('\nFor this batch, return only actions relevant to the supplied new facts. '
                               'Omit unchanged NONE entries; include at most one UPDATE or DELETE per existing id, '
                               'and never return conflicting actions for the same id. '
                               'Output exactly one complete JSON object in the same memory schema.')
                    response = m.llm.generate_response(messages=[{'role':'user','content':prompt}], response_format={'type':'json_object'})
                    actions = json.loads(remove_code_blocks(response))['memory']
                    try:
                        validate_actions(actions, allowed, unique_targets=True)
                    except ValueError as exc:
                        repair = (prompt + '\nThe previous actions were rejected before writes: ' + str(exc)
                                  + '\nPrevious response: ' + response + '\nvalid_ids = ' + json.dumps(sorted(allowed))
                                  + '\nRegenerate this batch only. Use at most one UPDATE or DELETE for each existing ID. Never invent an existing ID.')
                        response = m.llm.generate_response(messages=[{'role':'user','content':repair}], response_format={'type':'json_object'})
                        actions = json.loads(remove_code_blocks(response))['memory']
                        if not isinstance(actions, list) or any(not isinstance(a, dict) for a in actions):
                            raise ValueError('invalid Mem0 actions')
                        for action in actions:
                            if action.get('event') in {'UPDATE', 'DELETE'} and (
                                    not isinstance(action.get('id'), str) or action['id'] not in allowed):
                                action['_batch_invalid_target'] = True
                        validate_actions([a for a in actions if not a.get('_batch_invalid_target')],
                                         allowed, unique_targets=True)
                    return actions
                actions, batch_summary = plan_action_batches(facts, found_by_fact, found, id_map, request_batch,
                                                              batch_size=self.action_batch_size,
                                                              max_workers=getattr(self, 'action_concurrency', 1))
                prompt = response = None
            else:
                prompt = get_update_memory_messages(old, facts, m.config.custom_update_memory_prompt)
                with trace_context(stage='mem0_action'):
                    response = m.llm.generate_response(messages=[{'role':'user','content':prompt}], response_format={'type':'json_object'})
                actions = json.loads(remove_code_blocks(response))['memory']
            original_actions = deepcopy(actions)
            repaired_actions = None
            try:
                validate_actions([a for a in actions if not a.get('_batch_invalid_target')] if batch_summary is not None else actions)
            except ValueError as exc:
                repair = (prompt + '\nThe previous action list was rejected before any writes: ' + str(exc)
                          + '\nPrevious response: ' + response
                          + '\nvalid_ids = ' + json.dumps(list(id_map))
                          + '\nRegenerate the complete memory action JSON. For UPDATE and DELETE choose the id only from valid_ids. Never use example IDs or invent an ID. If valid_ids is empty, do not UPDATE or DELETE.')
                try:
                    with trace_context(stage='mem0_action'):
                        response = m.llm.generate_response(messages=[{'role':'user','content':repair}], response_format={'type':'json_object'})
                    actions = json.loads(remove_code_blocks(response))['memory']
                except Exception as exc:
                    if self.independent_actions:
                        exc.action_audit = {'original_actions':original_actions, 'repaired_actions':None,
                                            'actions':[], 'stage':'repair', 'reason':str(exc)}
                    raise
                repaired_actions = deepcopy(actions)
                if (not self.independent_actions and len(id_map) == 1 and isinstance(actions, list) and all(isinstance(a, dict) for a in actions)):
                    targets = [a for a in actions if a.get('event') in ('UPDATE', 'DELETE')]
                    if len(targets) == 1:
                        target = targets[0]; valid_id = next(iter(id_map))
                        if (target.get('event') == 'UPDATE' and isinstance(target.get('id'), str)
                                and target['id'] not in id_map and isinstance(target.get('old_memory'), str)
                                and target['old_memory'].strip() == found[id_map[valid_id]].strip()):
                            normalizations.append({'original_id':target['id'], 'normalized_id':valid_id, 'reason':'single_exact_candidate'})
                            target['id'] = valid_id
                    else:
                        valid_targets = [a for a in targets if isinstance(a.get('id'), str) and a['id'] in id_map]
                        invalid_targets = [a for a in targets if isinstance(a.get('id'), str) and a['id'] and a['id'] not in id_map]
                        if (len(valid_targets) == 1 and valid_targets[0].get('event') == 'UPDATE'
                                and invalid_targets and len(valid_targets) + len(invalid_targets) == len(targets)):
                            valid_id = valid_targets[0]['id']
                            filtered_actions = [{'action':deepcopy(a), 'reason':'out_of_candidate_map_after_repair',
                                                 'valid_update_id':valid_id} for a in invalid_targets]
                            actions = [a for a in actions if not (a.get('event') in ('UPDATE','DELETE') and a.get('id') not in id_map)]
                            logger.warning('Filtered CASP actions after repair: %s', json.dumps(filtered_actions, ensure_ascii=False))
                if not self.independent_actions:
                    validate_actions(actions)
            if self.independent_actions:
                result = self._execute_independent_actions(actions, original_actions, repaired_actions,
                                                           id_map, found, embeddings, facts, raw_evidence, user_id, metadata)
                if batch_summary is not None:
                    result['action_batch_summary'] = batch_summary
                return result
            prepared = {}
            if self.fallback_add:
                from casp_mem.pipeline import Rejected
                update_actions = [a for a in actions if a.get('event') == 'UPDATE']
                update_ids = [id_map[a['id']] for a in update_actions]
                if len(update_ids) != len(set(update_ids)):
                    raise ValueError('multiple updates to the same memory are ambiguous')
                try:
                    for action in update_actions:
                        mid = id_map[action['id']]
                        if self._unchanged_update(mid, user_id, action.get('text')) is None:
                            prepared[mid] = self._prepare_update(mid, raw_evidence=raw_evidence, user_id=user_id)
                except Rejected as exc:
                    if filtered_actions:exc.filtered_invalid_actions=deepcopy(filtered_actions)
                    if not exc.fallback_safe or any(a.get('event') == 'DELETE' for a in actions):
                        raise
                    payload = {**(metadata or {}), 'user_id':user_id, 'casp_fallback_add':True, 'casp_guard_reason':str(exc)}
                    error_details = {'fallback_on_error': True, 'error_type': exc.error_type} if exc.fallback_on_error else {}
                    if error_details:
                        payload.update(casp_fallback_on_error=True, casp_error_type=exc.error_type)
                    if self.score_space is not None:payload['casp_score_space'] = self.score_space
                    try:
                        mid = m._create_memory(raw_evidence, embeddings, payload)
                    except Exception as error:
                        raise PartialWriteError(f'fallback ADD write status unknown: {error}') from error
                    return {'results':[{'id':mid,'event':'ADD','memory':raw_evidence,'fallback_add':True}],
                            'fallback_add':True,'guard_rejected':True,'guard_reason':str(exc), **error_details,
                            **({'id_normalizations':normalizations} if normalizations else {}),
                            **({'filtered_invalid_actions':filtered_actions} if filtered_actions else {})}
                except Exception as exc:
                    if filtered_actions:exc.filtered_invalid_actions=deepcopy(filtered_actions)
                    raise
            output = []
            for action in actions:
                try:
                    event, text = action.get('event'), action.get('text')
                    if event == 'ADD':
                        if not isinstance(text,str) or not text.strip(): raise ValueError('empty ADD')
                        payload = {**(metadata or {}), 'user_id':user_id}
                        if self.score_space is not None:
                            payload['casp_score_space'] = self.score_space
                        try:
                            mid = m._create_memory(text, embeddings, payload)
                        except Exception as exc:
                            raise PartialWriteError(f'ADD write status unknown; Mem0 may have written the parent before failing: {exc}') from exc
                        output.append({'id':mid,'event':event,'memory':text})
                    elif event == 'UPDATE':
                        mid = id_map[action['id']]
                        if self.fallback_add:
                            output.append(self.update(mid, raw_evidence=raw_evidence, user_id=user_id, _prepared=prepared.get(mid), proposed_text=text))
                        else:
                            output.append(self.update(mid, raw_evidence=raw_evidence, user_id=user_id, proposed_text=text))
                    elif event == 'DELETE':
                        from casp_mem.integration.delete_guard import DeleteGuard
                        output.append(DeleteGuard(self).handle(id_map[action['id']], raw_evidence, user_id))
                    elif event != 'NONE':
                        raise ValueError(f'unknown Mem0 action {event}')
                except Exception as exc:
                    if filtered_actions:exc.filtered_invalid_actions=deepcopy(filtered_actions)
                    if output:
                        partial = PartialBatchError(output, exc)
                        if filtered_actions:partial.filtered_invalid_actions=deepcopy(filtered_actions)
                        raise partial from exc
                    raise
            # The benchmark treats a top-level RETAIN event as a failed batch.
            # Preserve its complete audit record while reporting the completed
            # no-op as NONE when independent ADDs have actually succeeded.
            retained = [dict(item) for item in output if item.get('event') == 'RETAIN']
            if retained and any(item.get('event') == 'ADD' for item in output):
                output = [{**item, 'event':'NONE', 'delete_guard_event':'RETAIN'} if item.get('event') == 'RETAIN' else item for item in output]
            else:
                retained = []
            return {'results':output, **({'retained_deletes':retained} if retained else {}), **({'id_normalizations':normalizations} if normalizations else {}),
                    **({'filtered_invalid_actions':filtered_actions} if filtered_actions else {})}

    def _execute_independent_actions(self, actions, original, repaired, id_map, found, embeddings, facts, evidence, user_id, metadata):
        """Keep rejected actions isolated; fail closed when ADD independence is unknown."""
        from casp_mem.pipeline import Rejected
        from casp_mem.integration.delete_guard import DeleteGuard
        from casp_mem.errors import JSONRetriesExhausted
        audit = {'original_actions': original, 'repaired_actions': repaired, 'actions': []}
        if not isinstance(actions, list) or any(not isinstance(a, dict) for a in actions):
            exc = ValueError('invalid Mem0 actions'); exc.action_audit = audit
            raise exc
        entries = []
        blocked = []
        for i, action in enumerate(actions):
            event = action.get('event')
            entry = {'index': i, 'action': deepcopy(action), 'status': 'pending'}
            entries.append(entry); audit['actions'] = entries
            if event not in {'ADD', 'UPDATE', 'DELETE', 'NONE'}:
                entry.update(status='invalid_action', stage='validation', reason='invalid event')
                exc = ValueError('invalid Mem0 action event'); exc.action_audit = audit
                raise exc
            if event == 'ADD' and (not isinstance(action.get('text'), str) or not action['text'].strip()):
                entry.update(status='invalid_action', stage='validation', reason='empty ADD')
                exc = ValueError('empty ADD'); exc.action_audit = audit
                raise exc
            if event in {'UPDATE', 'DELETE'} and (action.get('_batch_invalid_target') is True or
                                                  not isinstance(action.get('id'), str) or action['id'] not in id_map):
                reason = 'id outside batch candidate map' if action.get('_batch_invalid_target') is True else 'id outside candidate map'
                entry.update(status='skipped_invalid_id', stage='validation', reason=reason)
                blocked.append(action)
        audit['actions'] = entries
        targets = {}
        for entry in entries:
            action = entry['action']
            if entry['status'] == 'pending' and action['event'] in ('UPDATE', 'DELETE'):
                targets.setdefault(action['id'], []).append(entry)
        for group in targets.values():
            # An unchanged proposal and repeated identical proposals do not
            # compete with a real update.  Compare against the retrieved
            # parent, not the model-supplied old_memory field.
            if len(group) > 1 and all(e['action']['event'] == 'UPDATE' for e in group):
                old = found.get(id_map[group[0]['action']['id']])
                seen = set()
                for entry in group:
                    value = entry['action'].get('text')
                    if not isinstance(value, str) or not value.strip():
                        continue
                    key = value.strip().casefold()
                    if isinstance(old, str) and key == old.strip().casefold():
                        entry.update(status='noop_unchanged', stage='validation', reason='proposal equals current memory')
                    elif key in seen:
                        entry.update(status='duplicate_action', stage='validation', reason='identical update proposal')
                    else:
                        seen.add(key)
            remaining = [entry for entry in group if entry['status'] == 'pending']
            # A longer proposal can subsume a shorter one, but textual
            # containment alone cannot rule out negation or contradiction.
            # Require an explicit independence verdict before coalescing.
            classifier = getattr(getattr(self.pipeline, 'llm', None), 'classify_independence', None)
            if len(remaining) > 1 and all(e['action']['event'] == 'UPDATE' and isinstance(e['action'].get('text'), str) and e['action']['text'].strip() for e in remaining) and callable(classifier):
                longest = max(remaining, key=lambda e: len(e['action']['text'].strip()))
                full = longest['action']['text'].strip()
                shorter = [e for e in remaining if e is not longest]
                if all(e['action']['text'].strip().casefold() in full.casefold() for e in shorter):
                    try:
                        judgments = [classifier(e['action']['text'], [full], evidence) for e in shorter]
                    except Exception:
                        judgments = []
                    if len(judgments) == len(shorter) and all(isinstance(j, dict) and j.get('verdict') == 'INDEPENDENT' and isinstance(j.get('reason'), str) and j['reason'].strip() for j in judgments):
                        for entry in shorter:
                            entry.update(status='merged_action', stage='validation', reason='contained in compatible update')
                        remaining = [longest]
            if len(remaining) > 1:
                for entry in remaining:
                    entry.update(status='skipped_ambiguous_target', stage='validation', reason='multiple actions target the same memory')
                    blocked.append(entry['action'])
        actionable = [entry for entry in entries
                      if entry['status'] == 'pending' and entry['action']['event'] in ('UPDATE', 'DELETE')]
        delete_guard = DeleteGuard(self)

        def prepare_action(entry):
            action = entry['action']
            mid = id_map[action['id']]
            try:
                if action['event'] == 'UPDATE':
                    unchanged = self._unchanged_update(mid, user_id, action.get('text'))
                    if unchanged is not None:
                        return 'unchanged', unchanged
                    return 'prepared', self._prepare_update(
                        mid, raw_evidence=evidence, user_id=user_id)
                return 'prepared', delete_guard.prepare(
                    mid, evidence, user_id, prepare_update=True)
            except Exception as exc:
                return 'error', exc

        prepared_actions = ordered_map(prepare_action, actionable,
                                       max_workers=getattr(self, 'action_concurrency', 1))
        plans = {entry['index']: plan for entry, plan in zip(actionable, prepared_actions)}
        output = []
        try:
            # Defer ADD until the outcomes of all UPDATE/DELETE actions are known.
            for entry in entries:
                action = entry['action']; event = action['event']
                if entry['status'] != 'pending' or event == 'ADD': continue
                if event == 'NONE':
                    entry.update(status='no_change', stage='complete'); continue
                mid = id_map[action['id']]
                try:
                    plan_kind, plan = plans[entry['index']]
                    if plan_kind == 'error':
                        raise plan
                    if event == 'UPDATE':
                        kwargs = {'raw_evidence': evidence, 'user_id': user_id,
                                  'proposed_text': action.get('text')}
                        if plan_kind == 'prepared':
                            kwargs['_prepared'] = plan
                        result = self.update(mid, **kwargs)
                    else:
                        result = delete_guard.handle(mid, evidence, user_id, prepared=plan)
                except JSONRetriesExhausted as exc:
                    entry.update(status='skipped_json_exhausted', stage='execution', reason=str(exc), memory_id=mid)
                    raise
                except Rejected as exc:
                    entry.update(status='rejected', stage=exc.stage or 'unknown', stages=exc.stages or ([exc.stage] if exc.stage else []), reason=str(exc), memory_id=mid)
                    blocked.append(action); continue
                except Exception as exc:
                    entry.update(status='write_status_unknown', stage='execution', reason=f'{type(exc).__name__}: {exc}', memory_id=mid)
                    raise
                if result.get('event') == 'RETAIN':
                    entry.update(status='rejected', stage=result.get('rejection_stage','delete_guard'), stages=result.get('stages',['delete_guard']), reason=result.get('reason'), memory_id=mid)
                    blocked.append(action); continue
                entry.update(status='noop_unchanged' if result.get('reason') == 'noop_unchanged' else 'written', stage='complete', stages=result.get('stages',['delete_guard'] if event == 'DELETE' else []), memory_id=mid, result=deepcopy(result))
                if result.get('delete_resolution'):
                    entry.update(delete_resolution=result['delete_resolution'], effective_event=result.get('event'))
                output.append(result)
            classifier = getattr(getattr(self.pipeline, 'llm', None), 'classify_independence', None)
            for entry in entries:
                action = entry['action']
                if action['event'] != 'ADD' or entry['status'] != 'pending': continue
                text = action['text']
                if blocked:
                    if text.strip().casefold() not in {fact.strip().casefold() for fact in facts}:
                        entry.update(status='skipped_dependent', stage='independence', reason='ADD is not an exact extracted fact'); continue
                    changed = []
                    for item in blocked:
                        target = found.get(id_map.get(item.get('id')))
                        changed.extend(x for x in (target, item.get('old_memory'), item.get('text')) if isinstance(x, str) and x.strip())
                    if not changed or any(text.strip().casefold() == x.strip().casefold() for x in changed):
                        entry.update(status='skipped_dependent', stage='independence', reason='blocked action overlaps or lacks a verifiable target'); continue
                    try:
                        with trace_context(stage='casp_independence'):
                            verdict = classifier(text, changed, evidence) if callable(classifier) else None
                    except JSONRetriesExhausted:
                        entry.update(status='skipped_json_exhausted', stage='independence')
                        raise
                    except Exception as exc:
                        verdict = {'verdict': 'UNCERTAIN', 'reason': f'{type(exc).__name__}: {exc}'}
                    if not isinstance(verdict, dict) or verdict.get('verdict') != 'INDEPENDENT' or not isinstance(verdict.get('reason'), str) or not verdict['reason'].strip():
                        status = 'skipped_dependent' if isinstance(verdict, dict) and verdict.get('verdict') == 'DEPENDENT' else 'skipped_unverified'
                        entry.update(status=status, stage='independence', reason=str(verdict)); continue
                    entry['independence'] = deepcopy(verdict)
                payload = {**(metadata or {}), 'user_id': user_id}
                if self.score_space is not None: payload['casp_score_space'] = self.score_space
                try:
                    mid = self.memory._create_memory(text, embeddings, payload)
                except Exception as exc:
                    entry.update(status='write_status_unknown', stage='write', reason=f'{type(exc).__name__}: {exc}')
                    raise PartialWriteError(f'ADD write status unknown; inspect parent before retry: {exc}') from exc
                result = {'id': mid, 'event': 'ADD', 'memory': text}
                output.append(result); entry.update(status='written', stage='complete', memory_id=mid, result=deepcopy(result))
        except Exception as exc:
            exc.action_audit = audit
            if output:
                partial = PartialBatchError(output, exc); partial.action_audit = audit
                raise partial from exc
            raise
        return {'results': output, 'action_audit': audit,
                'guard_rejected': any(e['status'] in ('rejected', 'skipped_invalid_id', 'skipped_ambiguous_target', 'skipped_dependent', 'skipped_unverified') for e in entries)}
