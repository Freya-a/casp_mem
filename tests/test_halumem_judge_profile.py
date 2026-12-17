import json
from types import SimpleNamespace

import pytest

from scripts import halumem_judge_profile as profile
from scripts.halumem_official_resumable import run


def test_key_environment_wins_and_dashscope_is_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(profile, 'ROOT', tmp_path / 'project')
    profile.ROOT.mkdir()
    (profile.ROOT / '.env').write_text('DEEPSEEK_API_KEY=file-key\nDASHSCOPE_API_KEY=file-dash\n')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'env-key')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'existing-dash')
    profile.configure_deepseek()
    import os
    assert os.environ['OPENAI_API_KEY'] == 'env-key'
    assert os.environ['DASHSCOPE_API_KEY'] == 'existing-dash'
    assert os.environ['OPENAI_BASE_URL'] == 'https://api.deepseek.com'
    assert os.environ['OPENAI_MODEL'] == 'deepseek-flash'


@pytest.mark.parametrize('filename', ['.env', '.env.server.medium-full'])
def test_key_loaded_from_file_without_overwriting_dashscope(monkeypatch, tmp_path, filename):
    monkeypatch.setattr(profile, 'ROOT', tmp_path / 'project')
    profile.ROOT.mkdir()
    (profile.ROOT / filename).write_text('DEEPSEEK_API_KEY=file-key\nDASHSCOPE_API_KEY=file-dash\n')
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'existing-dash')
    profile.configure_deepseek()
    import os
    assert os.environ['OPENAI_API_KEY'] == 'file-key'
    assert os.environ['DASHSCOPE_API_KEY'] == 'existing-dash'


def test_json_mode_and_fenced_adapter():
    seen = {}
    message = SimpleNamespace(content='{"score": 1}')
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=message)])
    def create(*args, **kwargs):
        seen.update(kwargs)
        return response
    original = {'model': 'deepseek-flash', 'messages': [{'role': 'user', 'content': 'Judge in JSON'}]}
    assert profile.deepseek_json_call(create, (), original) is response
    assert seen['response_format'] == {'type': 'json_object'}
    assert seen['extra_body']['thinking'] == {'type': 'disabled'}
    assert len(original['messages']) == 1
    assert json.loads(message.content.split('```')[1].removeprefix('json').strip()) == {'score': 1}


@pytest.mark.parametrize('content,reason', [('  ', 'stop'), ('{}', 'length'), ('[]', 'stop')])
def test_rejects_empty_truncated_or_nonobject(content, reason):
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason=reason, message=SimpleNamespace(content=content))])
    with pytest.raises(ValueError):
        profile.deepseek_json_call(lambda **kwargs: response, (), {'messages': []})


def test_deepseek_refuses_existing_qwen_cache(monkeypatch, tmp_path):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'key')
    staging = tmp_path / 'staging'
    (staging / 'judgement_cache').mkdir(parents=True)
    source = tmp_path / 'source.jsonl'
    source.write_text('{}\n')
    with pytest.raises(ValueError, match='unlabelled cache'):
        run(source, staging, 'casp', judge_profile='deepseek-flash')
