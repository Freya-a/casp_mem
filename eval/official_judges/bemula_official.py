"""Use the checked-out Bemula implementation for prompts, verdicts and metrics.

No prompts or formulae are reimplemented here. The checkout is a runtime
requirement and its source hashes are recorded in run manifests.
"""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sys

UPSTREAM = Path(__file__).resolve().parents[4] / 'external' / 'bemula-benchmark'
if not (UPSTREAM / 'bemula' / 'eval' / 'judge.py').is_file():
    raise RuntimeError(f'Bemula checkout not found: {UPSTREAM}')
if 'bemula' not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        'bemula', UPSTREAM / 'bemula' / '__init__.py',
        submodule_search_locations=[str(UPSTREAM / 'bemula')])
    module = importlib.util.module_from_spec(spec)
    sys.modules['bemula'] = module
    spec.loader.exec_module(module)
elif Path(sys.modules['bemula'].__file__).resolve() != (UPSTREAM / 'bemula' / '__init__.py').resolve():
    raise RuntimeError('a different Bemula package is already imported')

from bemula.eval.judge import LLMJudge, Verdict  # noqa: E402
from bemula.eval.metrics import compute_metrics  # noqa: E402
from bemula.eval.runner import ItemRecord, run_instance  # noqa: E402
from bemula.llm import parse_json  # noqa: E402
from bemula.schemas import DialogueInstance, TestItem, load_jsonl  # noqa: E402


def source_hashes():
    paths = ('bemula/eval/judge.py', 'bemula/eval/metrics.py',
             'bemula/eval/runner.py', 'bemula/llm.py', 'bemula/schemas.py',
             'bemula/questions/generator.py', 'bemula/dialogues/planner.py',
             'bemula/baselines/base.py')
    return {p: hashlib.sha256((UPSTREAM / p).read_bytes()).hexdigest() for p in paths}


def parse_response(raw):
    if not isinstance(raw, str):
        raise ValueError('Bemula judge response is not text')
    value = parse_json(raw)
    if not isinstance(value, dict):
        raise ValueError('Bemula judge response is not an object')
    return value


class _CachedLLM:
    def __init__(self, cache):
        self.cache = cache

    def chat(self, messages, *, temperature, max_tokens, task):
        if temperature != 0.0 or task != 'judge' or len(messages) != 1:
            raise ValueError('Unexpected upstream judge call')
        raw = self.cache.judge_bemula(messages[0]['content'], prompt_version(), max_tokens)
        if raw is None:
            raise RuntimeError('Bemula judge failed; retry scoring to resume from cache')
        return raw


def prompt_version():
    return 'bemula-official-' + source_hashes()['bemula/eval/judge.py']


class CachedOfficialJudge:
    """Official prompt and verdict parsing with the project's persistent cache."""
    def __init__(self, cache):
        self.delegate = LLMJudge(_CachedLLM(cache), temperature=0.0)

    def judge(self, item, answer):
        before = self.delegate.failures
        verdict = self.delegate.judge(item, answer)
        if self.delegate.failures != before:
            raise RuntimeError('Bemula judge failed; retry scoring to resume from cache')
        return verdict
