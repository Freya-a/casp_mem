"""Probe-only bounded structured-output retry with auditable failures."""
import copy
import json
import os
import re
import threading
from casp_mem.errors import JSONRetriesExhausted, IncompleteModelResponse
from casp_mem.trace_context import current_context, request_metadata, set_request_metadata, trace_context

_lock = threading.Lock()


class ContextWindowExceeded(RuntimeError):
    pass


def context_safe_call(create, args, kwargs):
    # vLLM reports the exact prompt length on this specific 400 response.
    # Reissue only this rejected request with the available output budget.
    try:
        return create(*args, **kwargs)
    except Exception as exc:
        if getattr(exc, 'status_code', None) != 400:
            raise
        message = str(exc)
        limit = re.search(r"maximum context length is (\d+) tokens", message)
        used = re.search(r"request has (\d+) input tokens", message)
        if not limit or not used:
            raise
        remaining = int(limit.group(1)) - int(used.group(1))
        if remaining < 1:
            record({'reason': 'context_window_exceeded', 'input_tokens': int(used.group(1)),
                    'context_limit': int(limit.group(1))})
            raise ContextWindowExceeded('HALU_CONTEXT_WINDOW_EXCEEDED: input exceeds model context') from exc
        if not re.search(r"max_(?:completion_)?tokens.*too large", message):
            raise
        retry = dict(kwargs)
        retry.pop('max_completion_tokens', None)
        retry['max_tokens'] = min(kwargs.get('max_tokens') or remaining, remaining)
        kwargs['max_tokens'] = retry['max_tokens']
        record({'reason': 'context_budget_adjusted', 'input_tokens': int(used.group(1)),
                'context_limit': int(limit.group(1)), 'max_tokens': retry['max_tokens']})
        return create(*args, **retry)


def record(event):
    path = os.environ.get('HALU_JSON_RETRY_LOG')
    if path:
        with _lock, open(path, 'a', encoding='utf8') as stream:
            defaults = {'session_idx': None, 'stage': None, 'attempt': None, 'max_tokens': None,
                        'thinking': None, 'finish_reason': None, 'choices_empty': None,
                        'input_tokens': None, 'output_tokens': None, 'error_type': None}
            stream.write(json.dumps({**defaults, **current_context(), **event}, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())


def record_attempt(request, attempt, *, response=None, error=None, status):
    choices = getattr(response, 'choices', None) if response is not None else None
    choice = choices[0] if choices else None
    usage = getattr(response, 'usage', None)
    extra = request.get('extra_body') or {}
    chat = extra.get('chat_template_kwargs') or {}
    actual = request_metadata()
    event = {'attempt': attempt, 'status': status, 'max_tokens': getattr(error, 'max_tokens', None) or actual.get('max_tokens', request.get('max_tokens')),
             'thinking': actual.get('thinking', chat.get('enable_thinking')),
             'finish_reason': getattr(error, 'finish_reason', getattr(choice, 'finish_reason', None)),
             'choices_empty': getattr(error, 'choices_empty', not bool(choices) if response is not None else None),
             'input_tokens': getattr(error, 'input_tokens', getattr(usage, 'prompt_tokens', None)),
             'output_tokens': getattr(error, 'output_tokens', getattr(usage, 'completion_tokens', None)),
             'error_type': type(error).__name__ if error is not None else None}
    record(event)


def call(create, args, kwargs, *, validator=None):
    for attempt in range(3):
        set_request_metadata(None)
        request = copy.deepcopy(kwargs)
        response = None
        if attempt:
            request['messages'][-1]['content'] += '\nReturn exactly one valid complete JSON object. Repair attempt ' + str(attempt) + '.'
        try:
            thinking = ((request.get('extra_body') or {}).get('chat_template_kwargs') or {}).get('enable_thinking')
            with trace_context(attempt=attempt + 1, max_tokens=request.get('max_tokens'), thinking=thinking):
                response = context_safe_call(create, args, request)
            choice = response.choices[0]
            if choice.finish_reason != 'stop':
                usage = getattr(response, 'usage', None)
                raise IncompleteModelResponse(finish_reason=choice.finish_reason,
                    input_tokens=getattr(usage, 'prompt_tokens', None),
                    output_tokens=getattr(usage, 'completion_tokens', None), max_tokens=request.get('max_tokens'))
            content = choice.message.content
            if not isinstance(content, str):
                raise ValueError('missing JSON content')
            content = content.strip()
            match = re.fullmatch(r'```(?:json)?\s*([\s\S]*?)\s*```', content, re.I)
            if match:
                content = match.group(1)
            start = content.find('{')
            if start < 0:
                raise ValueError('missing JSON object')
            value, end = json.JSONDecoder().raw_decode(content, start)
            content = content[start:end]
            if not isinstance(value, dict):
                raise ValueError('JSON object required')
            if validator:
                validator(content)
            choice.message.content = content
            record_attempt(request, attempt + 1, response=response, status='success')
            return response
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            if (current_context().get('batch_split_on_length') and
                    getattr(exc, 'finish_reason', None) == 'length'):
                record_attempt(request, attempt + 1, response=response, error=exc, status='split')
                raise
            record_attempt(request, attempt + 1, response=response, error=exc, status='retry')
        except Exception as exc:
            record_attempt(request, attempt + 1, response=response, error=exc, status='error')
            raise
    raise JSONRetriesExhausted('HALU_JSON_RETRIES_EXHAUSTED: invalid JSON after 3 attempts')
