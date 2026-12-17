"""Configuration and response adaptation for the HaluMem judge profiles."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEEPSEEK_URL = 'https://api.deepseek.com'
DEEPSEEK_MODEL = 'deepseek-flash'


def configure_deepseek():
    # Read only the required key: other settings, especially DashScope, stay intact.
    if not os.environ.get('DEEPSEEK_API_KEY'):
        from dotenv import dotenv_values
        for path in (ROOT / '.env', ROOT / '.env.server.medium-full',
                     ROOT.parent / '.env', ROOT.parent / '.env.server.medium-full'):
            if path.is_file():
                value = dotenv_values(path, interpolate=False).get('DEEPSEEK_API_KEY')
                if value:
                    os.environ['DEEPSEEK_API_KEY'] = value
                    break
    key = os.environ.get('DEEPSEEK_API_KEY')
    if not key:
        raise ValueError('DEEPSEEK_API_KEY is missing from the environment and supported .env files')
    os.environ.update(OPENAI_BASE_URL=DEEPSEEK_URL, OPENAI_MODEL=DEEPSEEK_MODEL,
                      OPENAI_API_KEY=key)
    for name, value in {'OPENAI_TEMPERATURE': '0', 'OPENAI_MAX_TOKENS': '4096',
                        'OPENAI_TIMEOUT': '600', 'RETRY_TIMES': '3',
                        'WAIT_TIME_LOWER': '1', 'WAIT_TIME_UPPER': '5'}.items():
        os.environ.setdefault(name, value)


def deepseek_json_call(create, args, kwargs):
    """Translate JSON mode to the fenced JSON expected by upstream HaluMem."""
    request = dict(kwargs)
    request['response_format'] = {'type': 'json_object'}
    request['extra_body'] = {**request.get('extra_body', {}), 'thinking': {'type': 'disabled'}}
    request['messages'] = [dict(message) for message in request['messages']]
    request['messages'].append({'role': 'user', 'content':
        'Return only the JSON object described above, without Markdown code fences.'})
    response = create(*args, **request)
    choice = response.choices[0]
    if choice.finish_reason != 'stop':
        raise ValueError('DeepSeek JSON response was truncated')
    try:
        value = json.loads(choice.message.content or '')
    except (TypeError, ValueError) as exc:
        raise ValueError('DeepSeek returned empty or invalid JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('DeepSeek JSON response must be an object')
    choice.message.content = '```json\n' + json.dumps(value, ensure_ascii=False) + '\n```'
    return response
