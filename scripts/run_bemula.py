#!/usr/bin/env python3
"""Generate Bemula answers using existing memory backends; never start a service.

Run scoring separately with ``python -m eval.bemula_evaluate``. Each dialogue
variant and retry receives a fresh user ID; successful instances are checkpointed.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
import fcntl
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from eval.official_judges import bemula_official as official


class CollectOnlyJudge:
    def judge(self, item, answer):
        return official.Verdict(correct=False, leakage=None)


class MemoryAdapter:
    """Adapt RealBackend to the upstream turn/pair protocol.

    Mem0 receives role-preserving messages; CASP accepts only text evidence,
    so roles are explicitly labeled in the evidence string. Requests go through
    the same add pipeline as all other turns, with no gold-label intervention.
    """
    def __init__(self, backend, method, outdir=None):
        self.backend, self.method = backend, method
        self.outdir = Path(outdir) if outdir is not None else None
        self.pending = None
        self.user_id = None
        self.instance_id = None
        self.variant_index = 0
        self.variant = None
        self.write_index = 0

    def begin_instance(self, instance):
        self.instance_id = instance.instance_id
        self.variant_index = 0

    def end_instance(self):
        pass

    def reset(self):
        self.user_id = 'bemula-' + uuid.uuid4().hex
        self.pending = None
        self.variant_index += 1
        self.variant = {1:'control',2:'forget'}.get(self.variant_index,'unknown')
        self.write_index = 0

    def begin_session(self, session):
        pass

    def end_variant(self):
        pass

    def _write(self, messages):
        self.write_index += 1
        if self.method == 'casp':
            evidence = '\n'.join(f"{m['role']}: {m['content']}" for m in messages)
        else:
            evidence = messages
        from scripts.run_benchmark import UpdateFailure, invalid_action_id
        try:
            outcome = self.backend.update(evidence, self.user_id)
        except UpdateFailure as exc:
            if self.method == 'casp' and self.outdir is not None:
                self._record_audit({'status':'failed','error':str(exc),'action_audit':exc.action_audit,
                                    'completed_actions':exc.completed_actions,'model_calls':exc.model_calls})
            if ('BEMULA_JSON_RETRIES_EXHAUSTED' in str(exc) or
                (self.method == 'casp' and 'HALU_JSON_RETRIES_EXHAUSTED: one-fact action batch' in str(exc))):
                if self.outdir is None: raise RuntimeError('JSON exhaustion cannot be skipped without an audit log') from exc
                with (self.outdir / 'json_skips.jsonl').open('a', encoding='utf8') as f:
                    f.write(json.dumps({'instance_id':self.instance_id, 'variant':self.variant, 'user_id':self.user_id,
                                        'write_index':self.write_index, 'error':str(exc),
                                        'completed_actions':exc.completed_actions, 'action_audit':exc.action_audit,
                                        'model_calls':exc.model_calls}, ensure_ascii=False, default=str) + '\n')
                    f.flush(); os.fsync(f.fileno())
                return
            if not invalid_action_id(str(exc)):
                raise
            self._record_invalid({'error': str(exc), 'completed_actions': exc.completed_actions,
                                  'filtered_invalid_actions': exc.filtered_invalid_actions})
            return
        result = outcome.get('result') if isinstance(outcome, dict) else None
        if self.method == 'casp' and self.outdir is not None:
            self._record_audit({'status':'complete','result':result,'error':outcome.get('error'),
                                'guard_rejected':outcome.get('guard_rejected'),
                                'action_audit':result.get('action_audit') if isinstance(result,dict) else None})
        if isinstance(result, dict) and result.get('filtered_invalid_actions'):
            self._record_invalid({'filtered_invalid_actions': result['filtered_invalid_actions']})

    def _record_invalid(self, details):
        if self.outdir is None:
            raise RuntimeError('invalid ID cannot be skipped without an audit log')
        with (self.outdir / 'invalid_ids.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps({'user_id': self.user_id, **details}, ensure_ascii=False, default=str) + '\n')
            f.flush(); os.fsync(f.fileno())

    def _record_audit(self, details):
        with (self.outdir / 'action_audit.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps({'instance_id':self.instance_id, 'variant':self.variant,
                                'user_id':self.user_id, 'write_index':self.write_index, **details}, ensure_ascii=False, default=str) + '\n')
            f.flush(); os.fsync(f.fileno())

    def _flush(self):
        if self.pending is not None:
            self._write([{'role': 'user', 'content': self.pending}])
            self.pending = None

    def observe(self, turn):
        if turn.speaker == 'user':
            self._flush()
            self.pending = turn.text
        else:
            messages = []
            if self.pending is not None:
                messages.append({'role': 'user', 'content': self.pending})
                self.pending = None
            messages.append({'role': 'assistant', 'content': turn.text})
            self._write(messages)

    def query(self, question):
        self._flush()
        hits = self.backend.search(question, self.user_id)
        if self.outdir is not None:
            with (self.outdir / 'retrieval_audit.jsonl').open('a', encoding='utf8') as f:
                f.write(json.dumps({'instance_id':self.instance_id, 'variant':self.variant,
                                    'user_id':self.user_id, 'question':question, 'hits':hits},
                                   ensure_ascii=False, default=str) + '\n')
                f.flush(); os.fsync(f.fileno())
        return self.backend.answer(question, hits)


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _write(path, text):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def load_data(dataset, limit=None):
    instances = official.load_jsonl(dataset / 'dialogues.jsonl', official.DialogueInstance)
    items = official.load_jsonl(dataset / 'questions.jsonl', official.TestItem)
    if limit is not None:
        if limit < 1: raise ValueError('--limit must be positive')
        instances = instances[:limit]
    ids = [x.instance_id for x in instances]
    if len(ids) != len(set(ids)): raise ValueError('duplicate instance IDs')
    by_instance = defaultdict(list)
    item_ids = set()
    for item in items:
        if item.item_id in item_ids: raise ValueError('duplicate item ID')
        item_ids.add(item.item_id)
        if item.instance_id in ids: by_instance[item.instance_id].append(item)
    if any(not by_instance[i] for i in ids): raise ValueError('instance has no questions')
    return instances, by_instance


_worker_adapter = None
_worker_factory = None


def _init_worker(method, outdir):
    global _worker_adapter
    worker_dir = Path(outdir) / 'workers' / (str(os.getpid()) + '-' + uuid.uuid4().hex)
    worker_dir.mkdir(parents=True)
    if os.environ.get('CASP_BEMULA_JSON_RETRY') == '1':
        os.environ['BEMULA_JSON_RETRY_LOG'] = str(worker_dir / 'json_retries.jsonl')
    _worker_adapter = MemoryAdapter(_worker_factory(worker_dir), method, worker_dir)


def _run_worker(inst, items):
    records = official.run_instance(_worker_adapter, inst, items, CollectOnlyJudge())
    return [record.model_dump(mode='json', exclude={'correct', 'leakage'}) for record in records]


def run(dataset, outdir, method, limit, config, backend_factory, retrieval=None, instance_concurrency=1, action_concurrency=None):
    if instance_concurrency < 1: raise ValueError('instance concurrency must be positive')
    dataset, outdir = Path(dataset), Path(outdir)
    instances, by_instance = load_data(dataset, limit)
    spec = {'format': 1, 'method': method, 'limit': limit,
            'instance_ids': [x.instance_id for x in instances],
            'inputs': {p: _sha(dataset / p) for p in ('dialogues.jsonl', 'questions.jsonl')},
            'config_sha256': _sha(config), 'runner_sha256': _sha(__file__),
            'backend_sha256': _sha(ROOT / 'scripts' / 'run_benchmark.py'),
            'official_sources': official.source_hashes()}
    if retrieval is not None: spec['retrieval'] = retrieval
    if action_concurrency is not None: spec['action_concurrency'] = action_concurrency
    outdir.mkdir(parents=True, exist_ok=True)
    with (outdir / '.run.lock').open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('output directory is already in use')
        manifest = outdir / 'manifest.json'
        if manifest.exists():
            old = json.loads(manifest.read_text(encoding='utf-8'))
            fixed = lambda s: {k: v for k, v in s.items() if k not in ('limit', 'instance_ids')}
            if fixed(old) != fixed(spec) or spec['instance_ids'][:len(old['instance_ids'])] != old['instance_ids']:
                raise ValueError('output manifest does not match current inputs or selection is not an extension')
            if old != spec:
                _write(manifest, json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        elif any(p.name != '.run.lock' for p in outdir.iterdir()):
            raise ValueError('output directory is not empty and has no manifest')
        else:
            _write(manifest, json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        checkpoints = outdir / 'samples'
        checkpoints.mkdir(exist_ok=True)
        def checkpoint(instance):
            return checkpoints / (hashlib.sha256(instance.instance_id.encode()).hexdigest() + '.json')
        def snapshot():
            rows = []
            for inst in instances:
                path = checkpoint(inst)
                if path.exists():
                    saved = json.loads(path.read_text(encoding='utf-8'))
                    if saved['instance_id'] != inst.instance_id: raise ValueError('checkpoint ID mismatch')
                    rows.extend(saved['records'])
            _write(outdir / 'predictions.jsonl', ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
        snapshot()
        pending = [i for i in instances if not checkpoint(i).exists()]
        def save(inst, rows):
            _write(checkpoint(inst), json.dumps({'instance_id': inst.instance_id, 'records': rows}, ensure_ascii=False) + '\n')
            snapshot()
            print(json.dumps({'instance_id': inst.instance_id, 'records': len(rows), 'status': 'success'}), flush=True)
        if pending and instance_concurrency == 1:
            adapter = MemoryAdapter(backend_factory(), method, outdir)
            for inst in pending:
                records = official.run_instance(adapter, inst, by_instance[inst.instance_id], CollectOnlyJudge())
                rows = [record.model_dump(mode='json', exclude={'correct', 'leakage'}) for record in records]
                save(inst, rows)
        elif pending:
            global _worker_factory
            _worker_factory = backend_factory
            errors = []
            with ProcessPoolExecutor(max_workers=instance_concurrency, mp_context=multiprocessing.get_context('fork'),
                                     initializer=_init_worker, initargs=(method, outdir)) as pool:
                queue = iter(pending)
                futures = {}
                def submit_one():
                    inst = next(queue, None)
                    if inst is not None:
                        futures[pool.submit(_run_worker, inst, by_instance[inst.instance_id])] = inst
                for _ in range(instance_concurrency): submit_one()
                while futures:
                    done, _ = wait(futures, return_when=FIRST_COMPLETED)
                    for future in done:
                        inst = futures.pop(future)
                        try: rows = future.result()
                        except Exception as exc: errors.append((inst.instance_id, repr(exc)))
                        else: save(inst, rows)
                    if not errors:
                        for _ in done: submit_one()
            if errors: raise RuntimeError(f'instances failed: {errors}')
        return len(instances)


def configure_casp_probe(backend, concurrency):
    """Enable bounded, concurrent action planning for Bemula CASP only."""
    from scripts.halumem_probe_retry import context_safe_call
    from casp_mem.trace_context import current_context
    if type(concurrency) is not int or concurrency < 1:
        raise ValueError('concurrency must be a positive integer')
    backend.adapter.action_batch_size = 4
    backend.adapter.action_concurrency = concurrency
    backend.bemula_split_actions = True
    clients = [backend.memory.llm.client, backend.adapter.pipeline.llm.client]
    seen = set()
    for client in clients:
        if id(client) in seen:
            continue
        seen.add(id(client))
        create = client.chat.completions.create
        is_memory = client is backend.memory.llm.client
        def checked(*args, _create=create, _memory=is_memory, **kwargs):
            extra = dict(kwargs.get('extra_body') or {})
            limit = extra.pop('casp_max_new_tokens', None)
            if limit is not None:
                kwargs['max_tokens'] = limit
            if extra or 'extra_body' in kwargs:
                kwargs['extra_body'] = extra
            if _memory and current_context().get('stage') == 'mem0_action':
                kwargs['max_tokens'] = 8192
            return context_safe_call(_create, args, kwargs)
        client.chat.completions.create = checked
    return backend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--method', choices=('mem0', 'casp'), required=True)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset' / 'Bemula')
    parser.add_argument('--config', type=Path, default=ROOT / 'config' / 'casp_mem.yaml')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--retrieval-limit', type=int, choices=(10,20,100))
    parser.add_argument('--query-prompt', choices=('on','off'))
    parser.add_argument('--concurrency', type=int, default=4, help='Maximum concurrent CASP action planning tasks')
    parser.add_argument('--instance-concurrency', type=int, default=2, help='Parallel isolated instance workers')
    parser.add_argument('--judge-profile', choices=('deepseek-flash',), help='Score after successful inference')
    args = parser.parse_args()
    if args.concurrency < 1: parser.error('--concurrency must be positive')
    if args.instance_concurrency < 1: parser.error('--instance-concurrency must be positive')
    from casp_mem.config import load_config
    from scripts.run_benchmark import RealBackend
    cfg = load_config(args.config)
    retrieval = dict(cfg.get('retrieval', {'limit':100, 'query_prompt':False}))
    if args.retrieval_limit is not None: retrieval['limit'] = args.retrieval_limit
    if args.query_prompt is not None: retrieval['query_prompt'] = args.query_prompt == 'on'
    cfg['retrieval'] = retrieval
    def backend_factory(worker_dir=None):
        backend = RealBackend(args.method, cfg, worker_dir or args.output_dir)
        return configure_casp_probe(backend, args.concurrency) if args.method == 'casp' else backend
    count = run(args.dataset, args.output_dir, args.method, args.limit, args.config,
                backend_factory, retrieval=retrieval, instance_concurrency=args.instance_concurrency,
                action_concurrency=args.concurrency)
    print(json.dumps({'instances': count, 'predictions': str(args.output_dir / 'predictions.jsonl')}))
    if args.judge_profile:
        import subprocess
        subprocess.run([sys.executable, '-m', 'eval.bemula_evaluate', '--run-dir', str(args.output_dir),
                        '--dataset', str(args.dataset), '--judge-profile', args.judge_profile,
                        '--output-dir', str(args.output_dir / 'score_deepseek_flash')], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
