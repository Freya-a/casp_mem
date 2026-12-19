import json
from types import SimpleNamespace

import pytest

from casp_mem.errors import IncompleteModelResponse
from scripts.run_bemula import MemoryAdapter
from scripts.run_benchmark import RealBackend


def test_qa_length_retry_uses_same_hits_and_logs_usage(tmp_path):
    calls = []
    hits = [{'memory': 'shared result'}]
    class Backend:
        def search(self, question, user_id):
            return hits
        def answer(self, question, selected, max_tokens=256):
            calls.append((question, selected, max_tokens))
            if len(calls) < 3:
                raise IncompleteModelResponse(finish_reason='length', output_tokens=max_tokens,
                                              input_tokens=123, max_tokens=max_tokens)
            self.last_qa_metadata = {'finish_reason':'stop', 'input_tokens':123, 'output_tokens':42}
            return 'real answer'
    adapter = MemoryAdapter(Backend(), 'casp', tmp_path)
    adapter.begin_instance(SimpleNamespace(instance_id='i')); adapter.reset()
    assert adapter.query('question') == 'real answer'
    assert [c[2] for c in calls] == [256, 512, 1024]
    assert all(c[0] == 'question' and c[1] is hits for c in calls)
    rows = [json.loads(line) for line in (tmp_path/'qa_attempts.jsonl').read_text().splitlines()]
    assert [r['finish_reason'] for r in rows] == ['length', 'length', 'stop']
    assert [r['output_tokens'] for r in rows] == [256, 512, 42]
    assert [r['status'] for r in rows] == ['incomplete', 'incomplete', 'success']


def test_qa_retries_exhausted_raise_with_metadata_no_fake_answer(tmp_path):
    class Backend:
        def search(self, *args): return []
        def answer(self, question, hits, max_tokens=256):
            raise IncompleteModelResponse(finish_reason='length', output_tokens=max_tokens, max_tokens=max_tokens)
    adapter = MemoryAdapter(Backend(), 'casp', tmp_path)
    adapter.begin_instance(SimpleNamespace(instance_id='i')); adapter.reset()
    with pytest.raises(IncompleteModelResponse, match="finish_reason='length'.*output_tokens=1024"):
        adapter.query('question')
    rows = [json.loads(line) for line in (tmp_path/'qa_attempts.jsonl').read_text().splitlines()]
    assert [r['max_tokens'] for r in rows] == [256, 512, 1024]
    assert all(r['status'] == 'incomplete' for r in rows)


def test_qa_non_length_error_is_not_retried(tmp_path):
    calls=[]
    class Backend:
        def search(self, *args): return []
        def answer(self, question, hits, max_tokens=256):
            calls.append(max_tokens)
            raise IncompleteModelResponse(finish_reason='content_filter', output_tokens=7, max_tokens=max_tokens)
    adapter=MemoryAdapter(Backend(),'casp',tmp_path)
    adapter.begin_instance(SimpleNamespace(instance_id='i')); adapter.reset()
    with pytest.raises(IncompleteModelResponse): adapter.query('question')
    assert calls == [256]
    row=json.loads((tmp_path/'qa_attempts.jsonl').read_text())
    assert row['finish_reason']=='content_filter' and row['output_tokens']==7


def test_real_backend_answer_uses_requested_budget_and_records_usage():
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='answer'))],
                               usage=SimpleNamespace(prompt_tokens=30, completion_tokens=8))
    backend=RealBackend.__new__(RealBackend)
    backend.model='local'; backend.llm=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert backend.answer('question',[{'memory':'fact'}],max_tokens=512)=='answer'
    assert calls[0]['max_tokens']==512
    assert backend.last_qa_metadata == {'finish_reason':'stop','input_tokens':30,'output_tokens':8}
