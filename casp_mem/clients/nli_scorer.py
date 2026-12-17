import logging
import threading

logger = logging.getLogger(__name__)


class NLIScorer:
    def __init__(self, model_path, max_length=512, batch_size=8):
        import torch
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError('batch_size must be a positive integer')
        self.torch = torch
        self._cuda_lock = threading.Lock()
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_path), local_files_only=True)
        self.model = AutoModelForSequenceClassification.from_pretrained(str(model_path), local_files_only=True).eval()
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        try:
            self.model.to(self.device)
        except torch.cuda.OutOfMemoryError:
            if self.device != 'cuda':
                raise
            self._fallback_cpu()
        self.max_length = max_length
        self.batch_size = batch_size
        labels = {str(v).lower(): int(k) for k, v in self.model.config.id2label.items()}
        self.labels = {}
        for name in ('entailment', 'contradiction', 'neutral'):
            matches = [idx for label, idx in labels.items() if name in label]
            if len(matches) != 1:
                raise ValueError(f'NLI model does not identify {name} label: {labels}')
            self.labels[name] = matches[0]

    def _fallback_cpu(self):
        logger.warning('CUDA memory exhausted for NLI; falling back to CPU')
        self.model.to('cpu')
        self.device = 'cpu'
        self.torch.cuda.empty_cache()

    def score_batch(self, pairs):
        if self.device == 'cuda':
            with self._cuda_lock:
                return self._score_batch(pairs)
        return self._score_batch(pairs)

    def _score_batch(self, pairs):
        pairs = list(pairs)
        results = []
        for start in range(0, len(pairs), self.batch_size):
            batch = pairs[start:start + self.batch_size]
            while True:
                try:
                    inputs = self.tokenizer([p for p, _ in batch], [h for _, h in batch],
                                            return_tensors='pt', padding=True, truncation=True,
                                            max_length=self.max_length)
                    inputs = {key: value.to(self.device) for key, value in inputs.items()}
                    with self.torch.inference_mode():
                        probabilities = self.torch.softmax(self.model(**inputs).logits, dim=-1).cpu().tolist()
                    results.extend({name: row[index] for name, index in self.labels.items()} for row in probabilities)
                    break
                except self.torch.cuda.OutOfMemoryError:
                    if self.device != 'cuda':
                        raise
                    # Release inputs before moving model so the CPU retry is independent.
                    inputs = None
                    self._fallback_cpu()
        return results

    def score(self, premise, hypothesis):
        return self.score_batch([(premise, hypothesis)])[0]
