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
