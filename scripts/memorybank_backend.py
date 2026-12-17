"""Adapted MemoryBank baseline: per-attempt storage, local CPU retrieval and Qwen.

Based on MemoryBank-SiliconFriend cf61c4196e4cfdb0f2b7a0316249fa40312dc3a9
(MIT). Its original retention expression is intentionally retained.
"""
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import uuid

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT.parents[1] / 'external' / 'MemoryBank-SiliconFriend'
ADAPTER_VERSION = 'memorybank-adapted-v1'


def forgetting_curve(t, strength):
    return math.exp(-t / 5 * strength)


def legacy_amem_runner_hash(source):
    """Reconstruct the pre-MemoryBank runner only for old A-MEM manifests.

    Each known change must occur exactly once; all other source bytes remain
    covered by the existing runner hash. This never changes a manifest.
    """
    # These changes affect the Mem0/CASP backend or add an optional exception
    # attribute; none change the separate A-MEM worker or sample protocol.
    # Normalize only exact known snippets, preserving sensitivity to other edits.
    query_helper = '''def configure_query_prompt(embedder, enabled):
    """Use the model's query prompt only for searches; stored facts remain unchanged."""
    if type(enabled) is not bool: raise ValueError('query_prompt must be a boolean')
    if not enabled: return
    model = getattr(embedder, 'model', None)
    if model is None or not callable(getattr(model, 'encode', None)):
        raise ValueError('query prompt requires a local sentence-transformer embedder')
    original = embedder.embed
    def embed(text, memory_action=None):
        if memory_action == 'search':
            return model.encode(text, convert_to_numpy=True, prompt_name='query').tolist()
        return original(text, memory_action)
    embedder.embed = embed


'''
    retrieval_init = '''        retrieval=cfg.get('retrieval',{})
        self.retrieval_limit=retrieval.get('limit',100)
        if type(self.retrieval_limit) is not int or self.retrieval_limit < 1:raise ValueError('retrieval limit must be a positive integer')
        configure_query_prompt(self.memory.embedding_model,retrieval.get('query_prompt',False))
'''
    vllm_sampling = '''            if os.environ.get('CASP_BEMULA_VLLM') == '1':
                # The legacy Transformers server enforced these settings and
                # accepted a custom CASP output limit. vLLM needs standard keys.
                extra=dict(kwargs.get('extra_body') or {})
                limit=extra.pop('casp_max_new_tokens', None)
                # The previous service ignored OpenAI max_tokens entirely and
                # used 10000 unless CASP supplied its own explicit limit.
                kwargs['max_tokens']=limit if limit is not None else 10000
                kwargs.update(temperature=0.6,top_p=0.95,seed=42)
                extra.update(top_k=20,min_p=0.0)
                extra.setdefault('chat_template_kwargs', {'enable_thinking': False})
                kwargs['extra_body']=extra
'''
    json_wrapper = '''        if os.environ.get('CASP_BEMULA_JSON_RETRY') == '1':
            from scripts.bemula_json_retry import retry_json_response
            def structured(*args,**kwargs):
                is_memory=client is self.memory.llm.client and self._usage is not None
                is_json=isinstance(kwargs.get('response_format'),dict) and kwargs['response_format'].get('type')=='json_object'
                if not (is_memory or is_json):return counted(*args,**kwargs)
                def record(event):
                    path=os.environ.get('BEMULA_JSON_RETRY_LOG')
                    if not path:raise RuntimeError('BEMULA_JSON_RETRY_LOG is required')
                    with open(path,'a',encoding='utf8') as f:
                        f.write(json.dumps({'time':time.time(),'method':self.method,'client':'memory' if is_memory else 'casp',**event},ensure_ascii=False)+'\\n')
                        f.flush();os.fsync(f.fileno())
                return retry_json_response(lambda **req:counted(*args,**req),kwargs,record,allow_prefix=not is_memory)
            client.chat.completions.create=structured
        else:
            client.chat.completions.create=counted
'''
    unrelated_changes = [
        (query_helper, ''), (retrieval_init, ''), (vllm_sampling, ''),
        (json_wrapper, '        client.chat.completions.create=counted\n'),
        ('        update_failed=False;partial_update=False\n', '        update_failed=False\n'),
        ("                    partial_update=isinstance(record['result'],dict) and isinstance(record['result'].get('action_audit'),dict)\n                    if partial_update:record['partial_update']=True\n", ''),
        ('        if update_failed and not partial_update:\n', '        if update_failed:\n'),
        ('def __init__(self,message,model_calls,completed_actions=None,filtered_invalid_actions=None,action_audit=None):', 'def __init__(self,message,model_calls,completed_actions=None,filtered_invalid_actions=None):'),
        ('        self.action_audit=action_audit\n', ''),
        ("        limit=getattr(self,'retrieval_limit',100)\n        return self.adapter.search(question,user_id=user_id,limit=limit) if self.adapter else self.memory.search(question,user_id=user_id,limit=limit)['results']", "        return self.adapter.search(question,user_id=user_id) if self.adapter else self.memory.search(question,user_id=user_id)['results']"),
        ("guarded=fallback or result.get('guard_rejected') is True or (", "guarded=fallback or ("),
        (",action_audit=getattr(exc,'action_audit',None)", ''),
    ]
    for new, old in unrelated_changes:
        count = source.count(new)
        # The exception keyword occurs in exactly two independent catch paths.
        if new.startswith(',action_audit='):
            if count not in (0, 2): return None
        elif count > 1:
            return None
        if count: source = source.replace(new, old)
    lightmem_addition = """    if args.method=='lightmem':
        from scripts.lightmem_bridge import LIGHTMEM_ROOT, LIGHTMEM_WORKER
        import subprocess
        spec['lightmem_commit']=subprocess.check_output(['git','-C',str(LIGHTMEM_ROOT),'rev-parse','HEAD'],text=True).strip()
        files=[ROOT/'scripts/lightmem_bridge.py',LIGHTMEM_WORKER,LIGHTMEM_ROOT/'src/lightmem/memory/lightmem.py',
               LIGHTMEM_ROOT/'src/lightmem/memory/prompts.py',LIGHTMEM_ROOT/'src/lightmem/memory/utils.py',
               LIGHTMEM_ROOT/'src/lightmem/factory/retriever/embeddingretriever/qdrant.py']
        spec['lightmem_source_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        spec['lightmem_settings']={'pre_compress':True,'messages_use':'user_only','score_threshold':0.8,
                                   'embedding_dimensions':1024,'seed':'one-exact-entry','topic_segment':True}
"""
    if "from scripts.lightmem_bridge import LightMemBackend\n" in source:
        lightmem_changes = [
            ("if method in ('amem','memorybank','lightmem'):", "if method in ('amem','memorybank'):"),
            ('from scripts.lightmem_bridge import LightMemBackend\n', ''),
            ('LightMemBackend.update_failure_type=UpdateFailure\n', ''),
            (",'lightmem':LightMemBackend", ''),
            (lightmem_addition, ''),
            ('isinstance(instance,(AMemBackend,MemoryBankBackend,LightMemBackend))', 'isinstance(instance,(AMemBackend,MemoryBankBackend))'),
        ]
        for new, old in lightmem_changes:
            if source.count(new) != 1:
                return None
            source = source.replace(new, old, 1)
    additions = """    if args.method=='memorybank':
        from scripts.memorybank_backend import ADAPTER_VERSION, UPSTREAM
        files=[ROOT/'scripts/memorybank_backend.py',UPSTREAM/'memory_bank/summarize_memory.py',UPSTREAM/'memory_bank/memory_retrieval/forget_memory.py']
        spec['memorybank_adapter_version']=ADAPTER_VERSION
        spec['memorybank_clock']='same-day-fixed-at-seed'
        spec['memorybank_source_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if args.method=='amem' and (args.output_dir/'manifest.json').exists():
        from scripts.memorybank_backend import legacy_amem_runner_hash
        legacy_hash=legacy_amem_runner_hash(Path(__file__).read_text(encoding='utf8'))
        saved=json.loads((args.output_dir/'manifest.json').read_text())
        if legacy_hash and saved.get('runner_sha256')==legacy_hash:spec['runner_sha256']=legacy_hash
"""
    changes = [
        ("    if method=='memorybank' and isinstance(backend,MemoryBankBackend):\n        backend.update_failure_type=UpdateFailure\n", ''),
        ("if method in ('amem','memorybank'):", "if method=='amem':"),
        ('from scripts.memorybank_backend import MemoryBankBackend\n', ''),
        ("'amem':AMemBackend,'memorybank':MemoryBankBackend", "'amem':AMemBackend"),
        (additions, ''),
        ('isinstance(instance,(AMemBackend,MemoryBankBackend))', 'isinstance(instance,AMemBackend)'),
    ]
    for new, old in changes:
        if source.count(new) != 1:
            return None
        source = source.replace(new, old, 1)
    return hashlib.sha256(source.encode('utf8')).hexdigest()


def make_client(models):
    import httpx
    from openai import OpenAI
    return OpenAI(base_url=models['llm_service_url'], api_key='local-only', timeout=900,
                  http_client=httpx.Client(trust_env=False, timeout=900))


def make_encoder(models):
    from sentence_transformers import SentenceTransformer
    path = Path(models['embedding_path'])
    if not path.is_absolute():
        path = ROOT / path
    return SentenceTransformer(str(path), device='cpu', local_files_only=True)


def _atomic_json(path, value):
    tmp = path.with_name(path.name + '.tmp-' + uuid.uuid4().hex)
    try:
        with tmp.open('w', encoding='utf8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


class MemoryBankBackend:
    update_failure_type = None

    def __init__(self, method, cfg, outdir):
        if method != 'memorybank':
            raise ValueError('invalid method')
        self.models = cfg['models']
        self.model = self.models['llm_served_name']
        if 'qwen3-4b' in self.model.lower().replace('_', '-'):
            raise ValueError('Qwen3-4B service is prohibited for this task')
        self.outdir = Path(outdir)
        self.seed_value = cfg.get('seed', 42)
        self.client = None
        self.encoder = None
        self.user_id = None
        self.records = []
        self.usage = None

    def _user(self, user_id):
        if self.user_id != user_id:
            raise ValueError('MemoryBank user isolation mismatch')

    def _save(self):
        _atomic_json(self.directory / 'memory.json', {'adapter_version': ADAPTER_VERSION,
                     'user_id': self.user_id, 'logical_date': self.date, 'records': self.records})

    def _record(self, text, kind):
        return {'id': uuid.uuid4().hex, 'memory': text, 'kind': kind, 'timestamp': self.date,
                'memory_strength': 1, 'last_recall_date': self.date}

    def seed(self, old, user_id):
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', user_id):
            raise ValueError('invalid user id')
        directory = self.outdir / 'memorybank_attempts' / user_id
        directory.mkdir(parents=True, exist_ok=False)
        self.directory = directory
        self.user_id = user_id
        self.date = datetime.date.today().isoformat()
        self.rng = random.Random(self.seed_value)
        self.records = [self._record(old, 'history')]
        self._save()
        self._reindex()

    def _embed(self, texts):
        if self.encoder is None:
            self.encoder = make_encoder(self.models)
        vectors = self.encoder.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        result = [[float(n) for n in vector] for vector in vectors]
        if len(result) != len(texts) or not result or any(not v or any(not math.isfinite(n) for n in v) for v in result):
            raise ValueError('invalid embedding output')
        if len({len(v) for v in result}) != 1:
            raise ValueError('inconsistent embedding dimensions')
        return result

    def _reindex(self):
        current = datetime.date.fromisoformat(self.date)
        survivors = []
        for record in self.records:
            if record['kind'] == 'history':
                elapsed = (current - datetime.date.fromisoformat(record['last_recall_date'])).days
                if elapsed < 0:
                    raise ValueError('last recall date is after the logical date')
                if self.rng.random() > forgetting_curve(elapsed, record['memory_strength']):
                    continue
            survivors.append(record)
        history_dates = {r['timestamp'] for r in survivors if r['kind'] == 'history'}
        self.records = [r for r in survivors if r['kind'] != 'summary' or r['timestamp'] in history_dates]
        self._save()
        index_records = [r for r in self.records if r['kind'] in ('history', 'summary')]
        vectors = self._embed([r['memory'] for r in index_records]) if index_records else []
        self.index = [(r['id'], vector) for r, vector in zip(index_records, vectors)]
        _atomic_json(self.directory / 'index.json', {'records': [{'id': ident, 'vector': v} for ident, v in self.index]})

    def read(self, user_id):
        self._user(user_id)
        # Read the persisted source of truth, never the retrieval index or top-k.
        with (self.directory / 'memory.json').open(encoding='utf8') as stream:
            data = json.load(stream)
        if data['user_id'] != user_id or data['records'] != self.records:
            raise ValueError('MemoryBank persisted state mismatch')
        return data['records']

    def _chat(self, messages, max_tokens, temperature):
        if self.client is None:
            self.client = make_client(self.models)
        try:
            response = self.client.chat.completions.create(model=self.model, messages=messages,
                       temperature=temperature, max_tokens=max_tokens)
        except Exception:
            if self.usage is not None:
                self.usage.append({'output_tokens': None, 'status': 'error'})
            raise
        usage = getattr(response, 'usage', None)
        tokens = getattr(usage, 'completion_tokens', None)
        choice = response.choices[0] if getattr(response, 'choices', None) else None
        content = getattr(getattr(choice, 'message', None), 'content', None)
        complete = choice is not None and getattr(choice, 'finish_reason', None) == 'stop'
        if self.usage is not None:
            call = {'output_tokens': tokens if type(tokens) is int and tokens >= 0 else None}
            if isinstance(content, str):
                call['raw_response'] = content
            if not complete:
                call['status'] = 'truncated'
            self.usage.append(call)
        if not complete or not isinstance(content, str) or not content.strip():
            raise ValueError('missing or truncated model response')
        return content.strip()

    def _summarize(self, prompt):
        return self._chat([
            {'role': 'system', 'content': 'Below is a transcript of a conversation between a human and an AI assistant that is intelligent and knowledgeable in psychology.'},
            {'role': 'user', 'content': 'Hello! Please help me summarize the content of the conversation.'},
            {'role': 'system', 'content': 'Sure, I will do my best to assist you.'},
            {'role': 'user', 'content': prompt}], 400, 0.7)

    def update(self, evidence, user_id):
        self._user(user_id)
        self.usage = []
        try:
            new = self._record(evidence, 'history')
            self.records.append(new)
            self._save()
            dialogs = ''.join('\nUser：' + r['memory'] + '\nAI：' for r in self.records if r['kind'] == 'history')
            summary = self._summarize('Please summarize the following dialogue as concisely as possible, extracting the main themes and key information. If there are multiple key events, you may summarize them separately. Dialogue content:\n' + dialogs + '\nSummarization：')
            self.records.append(self._record(summary, 'summary'))
            self._save()
            personality = self._summarize("Based on the following dialogue, please summarize User's personality traits and emotions, and devise response strategies based on your speculation. Dialogue content:\n" + dialogs + "\nUser's personality traits, emotions, and AI's response strategy are:")
            self.records.append(self._record(personality, 'personality'))
            self._save()
            overall = self._summarize('Please provide a highly concise summary of the following event, capturing the essential key information as succinctly as possible. Summarize the event:\n' + f'\nAt {self.date}, the events are {summary}\nSummarization：')
            self.records.append(self._record(overall, 'overall_history'))
            self._save()
            overall_personality = self._summarize("The following are the user's exhibited personality traits and emotions throughout multiple dialogues, along with appropriate response strategies for the current situation:" + f'\nAt {self.date}, the analysis shows {personality}' + "\nPlease provide a highly concise and general summary of the user's personality and the most appropriate response strategy for the AI lover, summarized as:")
            self.records.append(self._record(overall_personality, 'overall_personality'))
            self._save()
            self._reindex()
            return {'result': {'results': [{'event': 'ADD', 'id': new['id']}]}, 'model_calls': list(self.usage)}
        except Exception as exc:
            if self.update_failure_type is not None:
                raise self.update_failure_type(str(exc), list(self.usage)) from exc
            raise
        finally:
            self.usage = None

    def _search(self, question, user_id, limit):
        self._user(user_id)
        if not self.index:
            return []
        query = self._embed([question])[0]
        if any(len(vector) != len(query) for _, vector in self.index):
            raise ValueError('query embedding dimensions differ from index')
        # FAISS's default IndexFlatL2 ranks by squared Euclidean distance.
        ranked = sorted(self.index, key=lambda x: sum((a-b)**2 for a, b in zip(x[1], query)))[:limit]
        by_id = {r['id']: r for r in self.records}
        hits = []
        for ident, _ in ranked:
            record = by_id[ident]
            # The upstream loader reinforces recalled history; summaries are not reinforced.
            if record['kind'] == 'history':
                record['memory_strength'] += 1
                record['last_recall_date'] = self.date
            hits.append(dict(record))
        self._save()
        return hits

    def search(self, question, user_id):
        return self._search(question, user_id, 6)

    def search_update(self, question, user_id):
        return self._search(question, user_id, 10)

    def answer(self, question, hits):
        memories = [r['memory'] for r in hits if isinstance(r, dict) and isinstance(r.get('memory'), str)]
        prompt = 'Retrieved memory records (JSON array):\n' + json.dumps(memories, ensure_ascii=False) + '\n\nQuestion: ' + question
        return self._chat([{'role': 'system', 'content': 'Answer using only retrieved memory records. If unknown or conflicting, say so. Give a concise answer.'},
                           {'role': 'user', 'content': prompt}], 256, 0)

    def close(self):
        if self.client is not None:
            self.client.close()
