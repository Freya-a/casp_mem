#!/usr/bin/env python3
"""Generate Bemula answers using existing memory backends; never start a service.

Run scoring separately with ``python -m eval.bemula_evaluate``. Each dialogue
variant and retry receives a fresh user ID; successful instances are checkpointed.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sys
import subprocess
import time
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
            # This exact validation error is raised during batch planning,
            # before the adapter executes any memory actions.
            if (self.method == 'casp' and self.outdir is not None
                    and exc.completed_actions is None
                    and re.fullmatch(r"multiple actions target the same memory id '[^']+'", str(exc))):
                with (self.outdir / 'duplicate_target_skips.jsonl').open('a', encoding='utf8') as f:
                    f.write(json.dumps({'instance_id': self.instance_id, 'variant': self.variant,
                                        'user_id': self.user_id, 'write_index': self.write_index,
                                        'error': str(exc), 'model_calls': exc.model_calls},
                                       ensure_ascii=False, default=str) + '\n')
                    f.flush(); os.fsync(f.fileno())
                return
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
        from casp_mem.errors import IncompleteModelResponse
        def record(attempt, budget, status, **metadata):
            event = {'instance_id':self.instance_id, 'variant':self.variant,
                     'question_sha256':hashlib.sha256(question.encode('utf8')).hexdigest(),
                     'attempt':attempt, 'max_tokens':budget, 'status':status, **metadata}
            if self.outdir is not None:
                with (self.outdir / 'qa_attempts.jsonl').open('a', encoding='utf8') as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + '\n')
                    stream.flush(); os.fsync(stream.fileno())
        for attempt, budget in enumerate((256, 512, 1024), 1):
            try:
                answer = (self.backend.answer(question, hits) if attempt == 1 else
                          self.backend.answer(question, hits, max_tokens=budget))
            except IncompleteModelResponse as exc:
                record(attempt, budget, 'incomplete', finish_reason=exc.finish_reason,
                       choices_empty=exc.choices_empty, input_tokens=exc.input_tokens,
                       output_tokens=exc.output_tokens, actual_max_tokens=exc.max_tokens)
                if exc.finish_reason != 'length' or attempt == 3:
                    raise
            else:
                metadata = getattr(self.backend, 'last_qa_metadata', None) or {}
                record(attempt, budget, 'success', finish_reason=metadata.get('finish_reason', 'stop'),
                       input_tokens=metadata.get('input_tokens'), output_tokens=metadata.get('output_tokens'))
                return answer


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


def run_instance_processes(pending, outdir, concurrency, make_command, save):
    """Run independent, isolated instance processes; never cancel a healthy peer."""
    workers_dir = outdir / 'workers'
    workers_dir.mkdir(exist_ok=True)
    running, errors = {}, []
    queue = iter(pending)
    exhausted = False
    log_path = outdir / 'instance_processes.jsonl'
    def log(event, **values):
        with log_path.open('a', encoding='utf8') as f:
            f.write(json.dumps({'time': time.time(), 'event': event, **values}, ensure_ascii=False) + '\n')
            f.flush(); os.fsync(f.fileno())
    def launch(inst):
        directory = workers_dir / (hashlib.sha256(inst.instance_id.encode()).hexdigest()[:16] + '-' + uuid.uuid4().hex)
        directory.mkdir()
        stdout_path, stderr_path = directory / 'stdout.log', directory / 'stderr.log'
        with stdout_path.open('xb') as stdout, stderr_path.open('xb') as stderr:
            proc = subprocess.Popen(make_command(inst, directory), cwd=ROOT, stdin=subprocess.DEVNULL,
                                    stdout=stdout, stderr=stderr)
        running[proc.pid] = {'process': proc, 'instance': inst, 'directory': directory, 'peak': 0}
        log('started', instance_id=inst.instance_id, pid=proc.pid, stdout=str(stdout_path), stderr=str(stderr_path))
        print(json.dumps({'status':'instance_started', 'instance_id':inst.instance_id, 'pid':proc.pid,
                          'stdout':str(stdout_path), 'stderr':str(stderr_path)}), flush=True)
    try:
        last_sample = 0.0
        while running or not exhausted:
            while len(running) < concurrency and not exhausted:
                inst = next(queue, None)
                if inst is None: exhausted = True
                else: launch(inst)
            now = time.monotonic()
            for pid, job in list(running.items()):
                proc, inst = job['process'], job['instance']
                try:
                    status = Path(f'/proc/{pid}/status').read_text().splitlines()
                    hwm = next((int(line.split()[1]) for line in status if line.startswith('VmHWM:')), 0)
                    job['peak'] = max(job['peak'], hwm)
                except (OSError, ValueError, IndexError): pass
                code = proc.poll()
                if code is None: continue
                signal_name = None
                if code < 0:
                    try: signal_name = signal.Signals(-code).name
                    except ValueError: signal_name = str(-code)
                result = job['directory'] / 'result.json'
                error = None
                if code == 0:
                    try:
                        payload = json.loads(result.read_text(encoding='utf8'))
                        if payload['instance_id'] != inst.instance_id or not isinstance(payload['records'], list):
                            raise ValueError('invalid worker result')
                        save(inst, payload['records'])
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        error = f'invalid or missing worker result: {exc!r}'
                else: error = f'worker exited {code}'
                log('exited', instance_id=inst.instance_id, pid=pid, returncode=code, signal=signal_name,
                    observed_peak_rss_kib=job['peak'], stderr=str(job['directory']/'stderr.log'), error=error)
                if error:
                    errors.append({'instance_id':inst.instance_id, 'returncode':code, 'signal':signal_name,
                                   'stderr':str(job['directory']/'stderr.log'), 'error':error})
                del running[pid]
            if now - last_sample >= 10:
                mem = {}
                try:
                    for line in Path('/proc/meminfo').read_text().splitlines():
                        key, _, rest = line.partition(':')
                        if key in ('MemAvailable','SwapFree'): mem[key+'_kib'] = int(rest.split()[0])
                except (OSError, ValueError, IndexError): pass
                log('memory_sample', workers=[{'pid':pid, 'instance_id':j['instance'].instance_id,
                                                'observed_peak_rss_kib':j['peak']} for pid,j in running.items()], **mem)
                last_sample = now
            if running: time.sleep(1)
    finally:
        # Only an interrupted or failed scheduler cancels remaining owned children.
        for job in running.values():
            if job['process'].poll() is None: job['process'].terminate()
        for job in running.values():
            try: job['process'].wait(timeout=30)
            except subprocess.TimeoutExpired:
                job['process'].kill(); job['process'].wait()
    if errors: raise RuntimeError(f'instances failed: {errors}')


def run(dataset, outdir, method, limit, config, backend_factory, retrieval=None, instance_concurrency=1, action_concurrency=None, resume_runner_sha256=None, resume_backend_sha256=None, worker_command_factory=None):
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
            changed = [key for key in ('runner_sha256', 'backend_sha256') if old.get(key) != spec[key]]
            accepted = {'runner_sha256': resume_runner_sha256, 'backend_sha256': resume_backend_sha256}
            if changed and all(accepted[key] is not None and accepted[key] == old.get(key) for key in changed):
                previous = dict(old)
                candidate = dict(old, **{key:spec[key] for key in changed})
                fixed_keys = lambda d: {k:v for k,v in d.items() if k not in ('limit','instance_ids')}
                if fixed_keys(candidate) != fixed_keys(spec) or spec['instance_ids'][:len(old['instance_ids'])] != old['instance_ids']:
                    raise ValueError('manifest inputs changed; runner migration refused')
                archive = outdir / ('manifest_before_runner_' + old['runner_sha256'] + '.json')
                if archive.exists() and json.loads(archive.read_text(encoding='utf8')) != previous:
                    raise ValueError('runner migration archive mismatch')
                if not archive.exists(): _write(archive, json.dumps(previous, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
                old = candidate
                _write(manifest, json.dumps(candidate, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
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
            for inst in instances:
                if checkpoint(inst).exists():
                    print(json.dumps({'instance_id':inst.instance_id, 'status':'checkpoint_skipped'}), flush=True)
            def make_command(inst, directory):
                if worker_command_factory is not None:
                    return worker_command_factory(inst, directory)
                command = [sys.executable, '-u', str(ROOT/'scripts/run_bemula.py'), '--method', method,
                           '--dataset', str(dataset.resolve()), '--config', str(Path(config).resolve()),
                           '--output-dir', str(outdir.resolve()), '--worker-instance', inst.instance_id,
                           '--worker-dir', str(directory.resolve()), '--concurrency', str(action_concurrency or 4)]
                if limit is not None: command += ['--limit', str(limit)]
                if retrieval is not None:
                    command += ['--retrieval-limit', str(retrieval['limit']), '--query-prompt',
                                'on' if retrieval['query_prompt'] else 'off']
                return command
            run_instance_processes(pending, outdir, instance_concurrency, make_command, save)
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
    parser.add_argument('--resume-runner-sha256', help='Explicitly accept this prior runner hash for checkpoint continuation')
    parser.add_argument('--resume-backend-sha256', help='Explicitly accept this prior backend hash for checkpoint continuation')
    parser.add_argument('--worker-instance', help=argparse.SUPPRESS)
    parser.add_argument('--worker-dir', type=Path, help=argparse.SUPPRESS)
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
    if args.worker_instance is not None:
        if args.worker_dir is None: parser.error('--worker-dir required for instance worker')
        instances, by_instance = load_data(args.dataset, args.limit)
        inst = next((item for item in instances if item.instance_id == args.worker_instance), None)
        if inst is None: raise ValueError('worker instance is not in selected dataset')
        if os.environ.get('CASP_BEMULA_JSON_RETRY') == '1':
            os.environ['BEMULA_JSON_RETRY_LOG'] = str(args.worker_dir / 'json_retries.jsonl')
        adapter = MemoryAdapter(backend_factory(args.worker_dir), args.method, args.worker_dir)
        records = official.run_instance(adapter, inst, by_instance[inst.instance_id], CollectOnlyJudge())
        rows = [record.model_dump(mode='json', exclude={'correct', 'leakage'}) for record in records]
        _write(args.worker_dir / 'result.json', json.dumps({'instance_id':inst.instance_id, 'records':rows}, ensure_ascii=False) + '\n')
        return
    count = run(args.dataset, args.output_dir, args.method, args.limit, args.config,
                backend_factory, retrieval=retrieval, instance_concurrency=args.instance_concurrency,
                action_concurrency=args.concurrency, resume_runner_sha256=args.resume_runner_sha256,
                resume_backend_sha256=args.resume_backend_sha256)
    print(json.dumps({'instances': count, 'predictions': str(args.output_dir / 'predictions.jsonl')}))
    if args.judge_profile:
        import subprocess
        subprocess.run([sys.executable, '-m', 'eval.bemula_evaluate', '--run-dir', str(args.output_dir),
                        '--dataset', str(args.dataset), '--judge-profile', args.judge_profile,
                        '--output-dir', str(args.output_dir / 'score_deepseek_flash')], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
