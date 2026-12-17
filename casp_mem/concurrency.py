"""Small ordered thread-pool helper that propagates request-local context."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context


def ordered_map(function, items, *, max_workers):
    if type(max_workers) is not int or max_workers < 1:
        raise ValueError('max_workers must be a positive integer')
    items = list(items)
    if not items:
        return []
    if max_workers == 1 or len(items) == 1:
        return [function(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as executor:
        futures = [executor.submit(copy_context().run, function, item) for item in items]
        return [future.result() for future in futures]
