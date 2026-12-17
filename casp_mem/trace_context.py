"""Request-local context for probe diagnostics, without storing prompt contents."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

_context = ContextVar('casp_trace_context', default={})
_request = ContextVar('casp_trace_request', default=None)


def current_context():
    return dict(_context.get())


def set_stage(stage):
    _context.set({**_context.get(), 'stage': stage})


def set_request_metadata(metadata):
    _request.set(metadata)


def request_metadata():
    return _request.get() or {}


@contextmanager
def trace_context(**values):
    token = _context.set({**_context.get(), **values})
    try:
        yield
    finally:
        _context.reset(token)


def traced_stage(stage):
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            with trace_context(stage=stage):
                return func(*args, **kwargs)
        return wrapped
    return decorate
