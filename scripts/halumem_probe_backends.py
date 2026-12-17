"""HaluMem probe adapters; leave the standard benchmark backends unchanged."""
import datetime
import os
from pathlib import Path
import random
import re
import subprocess

from scripts.amem_bridge import AMemBackend, AMEM_PYTHON, AMEM_ROOT
from scripts.lightmem_bridge import LightMemBackend, LIGHTMEM_PYTHON, LIGHTMEM_ROOT
from scripts.memorybank_backend import MemoryBankBackend
from scripts.run_benchmark import RealBackend

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / 'scripts/halumem_probe_worker.py'
LIMIT = 20
URL = 'http://127.0.0.1:18888/v1'
MODEL = 'Qwen3-8B-local'


def memory_output_limit(current, stage, casp_enabled):
    if stage == 'mem0_action' and casp_enabled:
        return 8192
    return max(current or 0, 4096)


def probe_config(cfg, max_concurrency=None):
    from copy import deepcopy
    cfg = deepcopy(cfg)
    if max_concurrency is None:
        max_concurrency = cfg.get('probe_concurrency', 4)
    if type(max_concurrency) is not int or max_concurrency < 1:
        raise ValueError('probe_concurrency must be a positive integer')
    cfg['probe_concurrency'] = max_concurrency
    cfg['models'].update(llm_service_url=URL, llm_served_name=MODEL,
                         embedding_path='model/Qwen3-Embedding-0.6B')
    cfg['retrieval'] = {'limit': LIMIT, 'query_prompt': True}
    return cfg


class ProbeWorker:
    def start(self, user_id):
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', user_id):
            raise ValueError('invalid user id')
        self.close()
        self.user_id = user_id
        directory = self.outdir / (self.method + '_attempts') / user_id
        directory.mkdir(parents=True, exist_ok=False)
        self.log = (directory / 'worker.log').open('a', encoding='utf8')
        env = os.environ.copy()
        env.pop('OPENROUTER_API_KEY', None)
        external = AMEM_ROOT if self.method == 'amem' else LIGHTMEM_ROOT / 'src'
        env.update(CUDA_VISIBLE_DEVICES='', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                   TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4',
                   NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
                   PYTHONPATH=str(external), HALU_JSON_RETRY_LOG=str(self.outdir / 'json_retries.jsonl'))
        if self.method == 'lightmem':
            env['TIKTOKEN_CACHE_DIR'] = str(LIGHTMEM_ROOT / '.cache/tiktoken')
        python = AMEM_PYTHON if self.method == 'amem' else LIGHTMEM_PYTHON
        args = [str(python), '-u', str(WORKER), '--method', self.method,
                '--db', str(directory / ('chroma' if self.method == 'amem' else 'qdrant')),
                '--model', MODEL, '--url', URL, '--embedding', str(ROOT / self.models['embedding_path'])]
        if self.method == 'lightmem':
            args += ['--compressor', str(LIGHTMEM_ROOT / 'models/llmlingua-2-bert-base-multilingual-cased-meetingbank')]
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                        text=True, encoding='utf8', env=env)
        self._call('init')

    def search(self, question, user_id):
        self._user(user_id)
        return self._call('search', question=question, limit=LIMIT)

    search_update = search


class ProbeAMem(ProbeWorker, AMemBackend):
    method = 'amem'

    def checkpoint(self, user_id):
        self._user(user_id)
        return self._call('checkpoint')

    def restore_checkpoint(self, user_id, state):
        self._user(user_id)
        return self._call('restore', state=state)


class ProbeLightMem(ProbeWorker, LightMemBackend):
    method = 'lightmem'


class ProbeMemoryBank(MemoryBankBackend):
    def _chat(self, messages, max_tokens, temperature):
        # Some Qwen summaries exceed the original 400-token cap.
        return super()._chat(messages, max(max_tokens, 1024), temperature)

    def start(self, user_id):
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', user_id):
            raise ValueError('invalid user id')
        self.directory = self.outdir / 'memorybank_attempts' / user_id
        self.directory.mkdir(parents=True, exist_ok=False)
        self.user_id = user_id
        self.date = datetime.date.today().isoformat()
        self.rng = random.Random(self.seed_value)
        self.records, self.index = [], []
        from scripts.memorybank_backend import make_client
        from scripts.halumem_probe_retry import context_safe_call
        self.client = make_client(self.models)
        create = self.client.chat.completions.create
        self.client.chat.completions.create = lambda *args, **kwargs: context_safe_call(create, args, kwargs)
        self._save()

    def _search(self, question, user_id, limit):
        self._query_mode = True
        try:
            return super()._search(question, user_id, limit)
        finally:
            self._query_mode = False

    def _embed(self, texts):
        if not getattr(self, '_query_mode', False):
            return super()._embed(texts)
        if self.encoder is None:
            from scripts.memorybank_backend import make_encoder
            self.encoder = make_encoder(self.models)
        vectors = self.encoder.encode(texts, convert_to_numpy=True, show_progress_bar=False, prompt_name='query')
        return [[float(v) for v in row] for row in vectors]

    def search(self, question, user_id):
        return self._search(question, user_id, LIMIT)

    search_update = search


def create_backend(method, cfg, work, user_id):
    cfg = probe_config(cfg)
    if method in ('mem0', 'casp'):
        backend = RealBackend(method, cfg, work)
        backend.search_update = backend.search
        from scripts.halumem_probe_retry import call, context_safe_call
        clients = [(backend.memory.llm.client, False)]
        if backend.adapter:
            clients.append((backend.adapter.pipeline.llm.client, True))
        for client, is_casp in clients:
            create = client.chat.completions.create
            def checked(*args, _create=create, _casp=is_casp, **kwargs):
                extra = dict(kwargs.get('extra_body') or {})
                limit = extra.pop('casp_max_new_tokens', None)
                if limit is not None:
                    kwargs['max_tokens'] = limit
                extra.setdefault('chat_template_kwargs', {'enable_thinking': False})
                kwargs['extra_body'] = extra
                fmt = kwargs.get('response_format')
                is_memory_action = not _casp and backend._usage is not None
                if is_memory_action:
                    from casp_mem.trace_context import current_context
                    # Mem0 requests fact/action JSON without always specifying
                    # response_format; full session action lists can exceed 1024.
                    kwargs['max_tokens'] = memory_output_limit(kwargs.get('max_tokens'),
                                                               current_context().get('stage'), bool(backend.adapter))
                if is_memory_action or (isinstance(fmt, dict) and fmt.get('type') in ('json_object', 'json_schema')):
                    return call(_create, args, kwargs)
                return context_safe_call(_create, args, kwargs)
            client.chat.completions.create = checked
        if backend.adapter:
            backend.adapter.action_batch_size = 4
            backend.adapter.action_concurrency = cfg['probe_concurrency']
            llm = backend.adapter.pipeline.llm
            decide = llm._decisions
            def audited(instruction, payload, thinking=False):
                event = {'thinking': thinking, 'status': 'started', 'session': getattr(backend, 'session_index', None)}
                path = work / 'scope_review.jsonl'
                try:
                    result = decide(instruction, payload, thinking=thinking)
                    event['status'] = 'completed'
                    return result
                except Exception as exc:
                    event.update(status='failed', error=f'{type(exc).__name__}: {exc}')
                    raise
                finally:
                    with path.open('a', encoding='utf8') as f:
                        import json
                        f.write(json.dumps(event, ensure_ascii=False)+'\n')
                        f.flush()
                        os.fsync(f.fileno())
            llm._decisions = audited
    else:
        cls = {'amem': ProbeAMem, 'lightmem': ProbeLightMem, 'memorybank': ProbeMemoryBank}[method]
        backend = cls(method, cfg, work)
        try:
            backend.start(user_id)
        except Exception:
            backend.close()
            raise
    return backend


def close_backend(backend):
    close = getattr(backend, 'close', None)
    if callable(close):
        close()
        return
    adapter = getattr(backend, 'adapter', None)
    if adapter and adapter.anchors:
        adapter.anchors.client.close()
    backend.memory.vector_store.client.close()
    backend.llm.close()
    if adapter:
        adapter.pipeline.llm.client.close()
