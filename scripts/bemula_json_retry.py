"""Bounded JSON-format retries for the Bemula inference run."""
import copy
import json
import re
from casp_mem.errors import JSONRetriesExhausted, IncompleteModelResponse


def retry_json_response(create, kwargs, record, *, allow_prefix=False, split_on_length=False):
    """Attempt once plus two repairs; sampling settings are never changed."""
    for attempt in range(3):
        request=copy.deepcopy(kwargs)
        if attempt:
            request['messages'][-1]['content'] += ('\n\nReturn exactly one complete, valid JSON object. '
                'Escape strings correctly and do not add commentary. Repair attempt '+str(attempt)+'.')
        try:
            response=create(**request)
        except ValueError as exc:
            if not isinstance(exc, IncompleteModelResponse) and str(exc) != 'model response truncated or incomplete':raise
            if split_on_length and getattr(exc, 'finish_reason', None) == 'length':
                record({'attempt':attempt+1, 'reason':'length', 'status':'split'})
                raise
            record({'attempt':attempt+1,'reason':type(exc).__name__+': '+str(exc)})
            continue
        try:
            choice=response.choices[0]
            if getattr(choice,'finish_reason',None) != 'stop':
                raise ValueError('model response truncated or incomplete')
            content=choice.message.content
            if not isinstance(content,str):raise ValueError('missing JSON content')
            content=content.strip()
            fence=re.fullmatch(r'```[a-zA-Z0-9]*\n([\s\S]*?)\n```',content)
            if fence:content=fence.group(1).strip()
            if allow_prefix:
                start=content.find('{')
                if start<0:raise ValueError('no JSON object')
                value,_=json.JSONDecoder().raw_decode(content,start)
            else:value=json.loads(content)
            if not isinstance(value,dict):raise ValueError('JSON is not an object')
            return response
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            record({'attempt':attempt+1,'reason':type(exc).__name__+': '+str(exc)})
    raise JSONRetriesExhausted('BEMULA_JSON_RETRIES_EXHAUSTED: invalid JSON after 3 attempts')
