from dataclasses import replace
import logging

logger = logging.getLogger(__name__)


def annotate(llm, text, spans, enabled):
    rows = llm.annotate(text, spans, enabled)
    try:
        return _validate(rows, spans, enabled)
    except ValueError as exc:
        repair = getattr(llm, 'repair_annotation', None)
        if not callable(repair):
            raise
        rows = repair(text, spans, enabled, rows, str(exc))
        return _validate(rows, spans, enabled)


def _validate(rows, spans, enabled):
    if not isinstance(rows, list) or len(rows) != len(spans):
        raise ValueError('annotation must cover each span exactly once')
    ids = {s.id for s in spans}
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or row.get('id') not in ids or row['id'] in by_id:
            raise ValueError('invalid annotation id')
        if row.get('kind') not in {'ASSERTION', 'CONDITION'} or row.get('scope') not in {'NONE', 'LOCAL', 'FORWARD', 'GLOBAL'}:
            raise ValueError('invalid annotation type or scope')
        target = row.get('modifies_id')
        if target is not None and (target not in ids or target == row['id']):
            raise ValueError('invalid modification target')
        pre = row.get('preconditions')
        if enabled and (not isinstance(pre, list) or len(pre) > 2 or any(not isinstance(p, str) or not p.strip() for p in pre) or (row['kind'] == 'ASSERTION' and not pre)):
            logger.warning('Missing or invalid preconditions for span %s; using empty list', row['id'])
            pre = []
        by_id[row['id']] = {**row, 'preconditions': pre if enabled else []}
    return [replace(s, kind=by_id[s.id]['kind'], scope=by_id[s.id]['scope'], modifies_id=by_id[s.id].get('modifies_id'), preconditions=tuple(by_id[s.id].get('preconditions', [])) if enabled else ()) for s in spans]
