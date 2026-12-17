from types import SimpleNamespace
import threading

import pytest

torch = pytest.importorskip('torch')
from casp_mem.clients.nli_scorer import NLIScorer


def test_batch_scoring_preserves_order_and_retries_cuda_oom_on_cpu(monkeypatch):
    class Input:
        def __init__(self, values): self.values = values
        def to(self, device): return self
    class Model:
        def __init__(self): self.calls = 0; self.moves = []
        def to(self, device): self.moves.append(device); return self
        def __call__(self, input_ids):
            self.calls += 1
            if self.calls == 1:
                raise torch.cuda.OutOfMemoryError('simulated')
            return SimpleNamespace(logits=torch.tensor([[float(x), 0., 0.] for x in input_ids.values]))
    scorer = NLIScorer.__new__(NLIScorer)
    scorer.torch = torch
    scorer._cuda_lock = threading.Lock()
    scorer.device = 'cuda'
    scorer.model = Model()
    scorer.batch_size = 2
    scorer.max_length = 32
    scorer.labels = {'entailment': 0, 'contradiction': 1, 'neutral': 2}
    scorer.tokenizer = lambda premises, hypotheses, **kwargs: {'input_ids': Input([int(p) for p in premises])}
    monkeypatch.setattr(torch.cuda, 'empty_cache', lambda: None)
    values = scorer.score_batch([('1', 'a'), ('2', 'b'), ('3', 'c')])
    assert scorer.device == 'cpu' and scorer.model.moves == ['cpu']
    assert len(values) == 3
    assert values[0]['entailment'] < values[1]['entailment'] < values[2]['entailment']
    assert scorer.model.calls == 3
    assert scorer.score_batch([]) == []


def test_cuda_nli_scoring_is_serialized_during_parallel_casp_preflight():
    import time
    from casp_mem.concurrency import ordered_map

    active = 0
    peak = 0
    guard = threading.Lock()

    class Input:
        def to(self, device):
            return self

    class Model:
        def __call__(self, **kwargs):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            time.sleep(0.01)
            with guard:
                active -= 1
            return SimpleNamespace(logits=torch.tensor([[1., 0., 0.]]))

    scorer = NLIScorer.__new__(NLIScorer)
    scorer.torch = torch
    scorer._cuda_lock = threading.Lock()
    scorer.device = 'cuda'
    scorer.model = Model()
    scorer.batch_size = 1
    scorer.max_length = 8
    scorer.labels = {'entailment': 0, 'contradiction': 1, 'neutral': 2}
    scorer.tokenizer = lambda *args, **kwargs: {'input_ids': Input()}

    scores = ordered_map(lambda i: scorer.score(str(i), 'hypothesis'), range(4), max_workers=4)

    assert len(scores) == 4 and peak == 1
