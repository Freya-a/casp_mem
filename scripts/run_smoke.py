#!/usr/bin/env python3
"""Run isolated smoke cases through Mem0Adapter.add or the CASP pipeline."""
import argparse
from dataclasses import asdict, is_dataclass
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import sys
import traceback
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
                  OMP_NUM_THREADS='4', TOKENIZERS_PARALLELISM='false')

from casp_mem.config import load_config
from scripts.run_casp_update import build, import_mem0


def json_default(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, set):
        return sorted(value)
    return str(value)


def run_case(mode, adapter, memory, old, evidence, user_id):
    if mode == 'local':
        result = adapter.pipeline.run(old, evidence)
        return asdict(result) if is_dataclass(result) else vars(result)
    memory.add(old, user_id=user_id, infer=False)
    return adapter.add(evidence, user_id=user_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('end-to-end', 'local'), default='end-to-end')
    parser.add_argument('--config', default=str(ROOT / 'config/casp_mem.yaml'))
    parser.add_argument('--dataset', default=str(ROOT / 'dataset/memory_update_pilot/smoke.jsonl'))
    parser.add_argument('--old', help='Direct old memory; requires --evidence')
    parser.add_argument('--evidence', help='Direct new evidence; requires --old')
    parser.add_argument('--ids', nargs='+', help='Restrict dataset to sample ids')
    parser.add_argument('--output-dir', default=str(ROOT / 'results' / 'smoke_runs'))
    parser.add_argument('--force-thinking', action='store_true', help='Use with a service that enforces thinking for all calls')
    args = parser.parse_args()
    if (args.old is None) != (args.evidence is None):
        parser.error('--old and --evidence must be provided together')
    if args.old is not None:
        rows = [{'id': 'direct', 'old_memory': args.old, 'new_evidence': args.evidence}]
    else:
        rows = [json.loads(line) for line in Path(args.dataset).read_text(encoding='utf8').splitlines() if line.strip()]
        if args.ids:
            rows = [row for row in rows if row['id'] in args.ids]
            if set(args.ids) != {row['id'] for row in rows}:
                parser.error('one or more requested ids were not found')

    run_id = datetime.now().strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex[:8]
    folder = Path(args.output_dir) / (args.mode + '-' + run_id)
    folder.mkdir(parents=True)
    cfg = load_config(args.config)
    (folder / 'config.json').write_text(json.dumps({'config': cfg, 'mode': args.mode,
        'force_thinking': args.force_thinking, 'dataset': args.dataset if args.old is None else None}, indent=2, ensure_ascii=False))
    sample = {'id': None}

    def trace(kind, **fields):
        event = {'sample_id': sample['id'], 'kind': kind, **fields}
        with (folder / 'trace.jsonl').open('a', encoding='utf8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False, default=json_default) + '\n')
        if kind in {'facts', 'retrieval', 'action_decision', 'warning', 'result'}:
            print(json.dumps(event, ensure_ascii=False, default=str), flush=True)

    class Warnings(logging.Handler):
        def emit(self, record):
            trace('warning', logger=record.name, message=record.getMessage())
    handler = Warnings(logging.WARNING)
    logging.getLogger('casp_mem').addHandler(handler)
    logging.getLogger('casp_mem').setLevel(logging.WARNING)

    import casp_mem.pipeline as pipeline_module
    for stage in ('detect', 'sensitivities', 'solve', 'review', 'generate', 'audit'):
        original = getattr(pipeline_module, stage)
        def traced(*a, _original=original, _stage=stage, **kw):
            try:
                result = _original(*a, **kw)
                trace('pipeline_stage', stage=_stage, outcome='success', result=result)
                return result
            except Exception as exc:
                trace('pipeline_stage', stage=_stage, outcome='failed', error=repr(exc))
                raise
        setattr(pipeline_module, stage, traced)

    if args.force_thinking:
        from casp_mem.clients.llm_client import QwenClient
        original_json = QwenClient._json
        def all_thinking(self, instruction, payload, thinking=False, schema=None):
            return original_json(self, instruction, payload, thinking=True)
        QwenClient._json = all_thinking

    mem0 = import_mem0(cfg, folder / 'mem0_internal')
    import mem0.memory.main as mem0_main
    mem0_main.mem0_dir = str(folder / 'mem0_internal')
    adapter = build(cfg, folder, mem0)
    memory = adapter.memory
    from openai import OpenAI
    adapter.pipeline.llm.client = OpenAI(base_url=cfg['models']['llm_service_url'], api_key='local-only', timeout=900)

    original_search = adapter.search
    def search(query, **kwargs):
        hits = original_search(query, **kwargs)
        trace('retrieval', fact=query, hits=hits)
        return hits
    adapter.search = search
    for client_name, client in [('mem0', memory.llm.client), ('casp', adapter.pipeline.llm.client)]:
        original_create = client.chat.completions.create
        def checked(*a, _create=original_create, _name=client_name, **kw):
            response = _create(*a, **kw)
            choice = response.choices[0]
            content = choice.message.content or ''
            messages = kw.get('messages', [])
            trace('model_call', client=_name, messages=messages, content=content, finish_reason=choice.finish_reason)
            if choice.finish_reason != 'stop':
                raise RuntimeError('LLM completion truncated: ' + str(choice.finish_reason))
            if _name == 'mem0':
                kind = 'facts' if len(messages) > 1 else 'action_decision'
                trace(kind, prompt=messages, response=content)
            return response
        client.chat.completions.create = checked

    for row in rows:
        sample['id'] = row['id']
        uid = run_id + '-' + row['id']
        record = {'sample_id': row['id'], 'old_memory': row['old_memory'], 'new_evidence': row['new_evidence']}
        trace('start', old_memory=row['old_memory'], new_evidence=row['new_evidence'])
        try:
            record['result'] = run_case(args.mode, adapter, memory, row['old_memory'], row['new_evidence'], uid)
            record['status'] = 'success'
        except Exception as exc:
            record.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            if hasattr(exc, 'completed'):
                record['completed_actions'] = exc.completed
            trace('exception', traceback=traceback.format_exc())
        if args.mode == 'end-to-end':
            try:
                record['database_readback'] = memory.get_all(user_id=uid)['results']
            except Exception as exc:
                record.update(status='failed', readback_error=repr(exc))
        with (folder / 'predictions.jsonl').open('a', encoding='utf8') as stream:
            stream.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')
        trace('result', **record)
    print('RUN_DIR', folder, flush=True)


if __name__ == '__main__':
    main()
