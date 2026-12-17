"""Plan bounded Mem0 actions before any writes occur."""
from casp_mem.errors import IncompleteModelResponse, JSONRetriesExhausted
from casp_mem.concurrency import ordered_map
from casp_mem.trace_context import trace_context
import json


def plan_action_batches(facts, found_by_fact, found, id_map, request, *, batch_size=4, max_workers=1):
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError('batch_size must be positive')
    if type(max_workers) is not int or max_workers < 1:
        raise ValueError('max_workers must be positive')
    inverse = {memory_id: short_id for short_id, memory_id in id_map.items()}

    def process(batch, depth):
        candidate_ids = []
        seen = set()
        for fact in batch:
            for memory_id in found_by_fact.get(fact, []):
                if memory_id not in seen:
                    seen.add(memory_id)
                    candidate_ids.append(inverse[memory_id])
        old = [{'id': short_id, 'text': found[id_map[short_id]]} for short_id in candidate_ids]
        try:
            with trace_context(stage='mem0_action', batch_size=len(batch), split_depth=depth,
                               batch_split_on_length=True):
                result = request(batch, old, set(candidate_ids))
        except IncompleteModelResponse as exc:
            if exc.finish_reason != 'length':
                raise
            if len(batch) == 1:
                raise JSONRetriesExhausted('HALU_JSON_RETRIES_EXHAUSTED: one-fact action batch exceeded output budget') from exc
            middle = len(batch) // 2
            left_rows, left_batches = process(batch[:middle], depth + 1)
            right_rows, right_batches = process(batch[middle:], depth + 1)
            return (left_rows + right_rows,
                    [{'facts': len(batch), 'candidates': len(old), 'split_depth': depth, 'status': 'split_length'},
                     *left_batches, *right_batches])
        if not isinstance(result, list):
            raise ValueError('invalid Mem0 action batch')
        return result, [{'facts': len(batch), 'candidates': len(old), 'split_depth': depth, 'status': 'completed'}]

    initial_batches = [facts[start:start + batch_size] for start in range(0, len(facts), batch_size)]
    processed = ordered_map(lambda batch: process(batch, 0), initial_batches, max_workers=max_workers)
    rows = [action for batch_rows, _ in processed for action in batch_rows]
    batches = [record for _, batch_records in processed for record in batch_records]

    # Collapse identical proposals. Different operations/texts against the
    # same memory remain separate, so the existing ambiguous-target guard
    # rejects them instead of silently choosing one.
    unique = []
    seen = set()
    for action in rows:
        if not isinstance(action, dict):
            raise ValueError('invalid Mem0 action batch')
        event, target = action.get('event'), action.get('id')
        content = action.get('text')
        text = content.strip().casefold() if isinstance(content, str) else content
        key = json.dumps([event, None if event == 'ADD' else target, text,
                          bool(action.get('_batch_invalid_target'))], ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append(action)
    return unique, {'batches': batches, 'duplicate_actions_removed': len(rows) - len(unique)}
