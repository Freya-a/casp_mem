from types import SimpleNamespace
import pytest
from casp_mem.clients.llm_client import QwenClient

class FakeCompletions:
    def __init__(self, message): self.message = message
    def create(self, **kwargs): return SimpleNamespace(choices=[SimpleNamespace(message=self.message)])

def make_client(message):
    obj=QwenClient.__new__(QwenClient)
    obj.model='qwen'
    obj.client=SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions(message)))
    return obj

def test_thinking_review_rejects_server_ignoring_mode():
    client=make_client(SimpleNamespace(content='{"ok":true}', model_extra={}))
    with pytest.raises(ValueError, match='thinking'):
        client._json('instruction', {}, thinking=True)

def test_thinking_review_accepts_separate_reasoning_or_think_tags():
    client=make_client(SimpleNamespace(content='{"ok":true}', model_extra={'reasoning_content':'some reasoning'}))
    assert client._json('instruction', {}, thinking=True) == {'ok':True}
    client=make_client(SimpleNamespace(content='<think>some reasoning</think>{"ok":true}', model_extra={}))
    assert client._json('instruction', {}, thinking=True) == {'ok':True}

def test_non_thinking_request_rejects_thinking_output():
    client=make_client(SimpleNamespace(content='{"ok":true}', model_extra={'reasoning_content':'some reasoning'}))
    with pytest.raises(ValueError, match='non-thinking'):
        client._json('instruction', {}, thinking=False)


@pytest.mark.parametrize('content', [
    '{"spans":[{"text":"brace } in string"}]}}',
    '```json\n{"spans":[{"text":"brace } in string"}]}\n``` trailing text',
])
def test_json_extracts_one_complete_object_with_trailing_noise(content):
    client = make_client(SimpleNamespace(content=content, model_extra={'reasoning_content': 'reasoning'}))
    assert client._json('instruction', {}, thinking=True) == {'spans': [{'text': 'brace } in string'}]}


def test_json_does_not_salvage_nested_object_from_invalid_outer_object():
    client = make_client(SimpleNamespace(content='{"outer": {"valid": true}', model_extra={}))
    with pytest.raises(ValueError):
        client._json('instruction', {})


def test_preservation_review_is_non_thinking_and_distinguishes_replaced_values():
    client=make_client(SimpleNamespace(content='{}',model_extra={}))
    captured={}
    def call(instruction,payload,thinking=False):
        captured.update(instruction=instruction,thinking=thinking)
        return {'verdict':'PRESERVED','missing':[],'reason':'only time changed'}
    client._json=call
    client.review_patch_preservation('At 8:30.','At 7:30.','Now at 7:30.')
    assert captured['thinking'] is False
    assert '8:30' in captured['instruction'] and '7:30' in captured['instruction']
    assert 'therapy' in captured['instruction'].lower()


def test_client_rejects_truncated_json_even_when_payload_is_parseable():
    client=make_client(SimpleNamespace(content='{"ok":true}',model_extra={}))
    client.client.chat.completions.create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}',model_extra={}),finish_reason='length')])
    with pytest.raises(ValueError,match='truncat'):
        client._json('instruction',{})


def test_client_passes_optional_casp_token_limit_without_affecting_other_clients():
    client=make_client(SimpleNamespace(content='{"ok":true}',model_extra={}))
    client.max_output_tokens=500; captured={}
    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}',model_extra={}),finish_reason='stop')])
    client.client.chat.completions.create=create
    assert client._json('instruction',{})=={'ok':True}
    assert captured['extra_body']['casp_max_new_tokens']==500


def test_scope_decisions_missing_retries_once_and_accepts_recovery():
    from casp_mem.schemas import Span
    client = make_client(SimpleNamespace(content='{}', model_extra={}))
    calls = []
    def request(instruction, payload, thinking=False, schema=None):
        calls.append((instruction, thinking))
        return {} if len(calls) == 1 else {'decisions': [{'span_id': 0, 'label': 'ATTR_CONFLICT', 'reason': 'changed'}]}
    client._json = request
    assert client.review('old', 'new', [Span(0, 0, 3)], {0})[0]['label'] == 'ATTR_CONFLICT'
    assert len(calls) == 2 and not any(thinking for _, thinking in calls)
    assert 'previous response' in calls[1][0]


@pytest.mark.parametrize('method', ['review', 'screen_candidates', 'repair_review', 'repair_candidate_screen'])
def test_scope_decisions_missing_after_retry_fails_closed(method):
    from casp_mem.errors import GuardViolation
    from casp_mem.schemas import Span
    client = make_client(SimpleNamespace(content='{}', model_extra={}))
    calls = []
    def request(*args, **kwargs):
        calls.append(1)
        return {'decisions': None}
    client._json = request
    args = ['old', 'new', [Span(0, 0, 3)], {0}]
    if method.startswith('repair_'):
        args += [[], 'invalid']
    with pytest.raises(GuardViolation, match='missing decisions'):
        getattr(client, method)(*args)
    assert len(calls) == 2


def test_non_thinking_scope_review_requests_vllm_json_schema():
    from casp_mem.clients.llm_client import DECISIONS_SCHEMA
    from casp_mem.schemas import Span
    client = make_client(SimpleNamespace(content='{}', model_extra={}))
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        message = SimpleNamespace(content='{"decisions":[{"span_id":0,"label":"ATTR_CONFLICT","reason":"changed"}]}', model_extra={})
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')])
    client.client.chat.completions.create = create
    client.review('old', 'new', [Span(0, 0, 3)], {0})
    request = calls[0]
    assert request['extra_body']['chat_template_kwargs']['enable_thinking'] is False
    assert request['response_format']['type'] == 'json_schema'
    assert request['response_format']['json_schema']['schema'] == DECISIONS_SCHEMA
    assert DECISIONS_SCHEMA['required'] == ['decisions']


@pytest.mark.parametrize(('row', 'expected'), [
    ({'op': 'REPLACE_ATTR'}, 'REPLACE_ATTR'),
    ({'operation': 'PRUNE_OR_ADAPT', 'op': 'REPLACE_ATTR'}, 'PRUNE_OR_ADAPT'),
    ({'operation': 'REPLACE_ATTR'}, 'REPLACE_ATTR'),
])
def test_patch_schema_and_operation_key_compatibility(row, expected):
    from casp_mem.clients.llm_client import PATCHES_SCHEMA
    from casp_mem.schemas import ScopeDecision
    client = make_client(SimpleNamespace(content='{}', model_extra={}))
    captured = {}
    def request(instruction, payload, thinking=False, schema=None):
        captured['schema'] = schema
        return {'patches': [dict(span_id=0, text='new', **row)]}
    client._json = request
    patch = client.patches('new', [{'id': 0, 'text': 'old', 'editable': True}],
                           [ScopeDecision(0, 'ADDITIVE', 'new detail')], True)[0]
    assert patch.operation == expected
    assert captured['schema'] == PATCHES_SCHEMA


def test_thinking_scope_review_uses_json_schema_and_keeps_reasoning():
    from casp_mem.clients.llm_client import DECISIONS_SCHEMA
    from casp_mem.schemas import Span
    client = make_client(SimpleNamespace(content='{}', model_extra={}))
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        message = SimpleNamespace(content='{"decisions":[{"span_id":0,"label":"ADDITIVE","reason":"new detail"}]}', model_extra={'reasoning_content':'reasoning'})
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')])
    client.client.chat.completions.create = create
    assert client.review('old', 'new', [Span(0, 0, 3)], {0}, thinking=True)[0]['label'] == 'ADDITIVE'
    assert calls[0]['response_format']['json_schema']['schema'] == DECISIONS_SCHEMA
    assert calls[0]['extra_body']['chat_template_kwargs']['enable_thinking'] is True
