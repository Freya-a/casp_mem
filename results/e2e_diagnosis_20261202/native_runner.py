#!/usr/bin/env python3
"""Run the same 11 cases through the copied native Mem0 in an isolated store."""
import json
import logging
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.update(NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MEM0_TELEMETRY='false',
                  OMP_NUM_THREADS='4', TOKENIZERS_PARALLELISM='false')
from casp_mem.config import load_config
from scripts.run_casp_update import build, import_mem0

run_id = datetime.now().strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex[:8]
folder = Path(__file__).parent / ('native-' + run_id)
folder.mkdir()
cfg = load_config(ROOT / 'config/casp_mem.yaml')
cfg['baseline'] = True
(folder / 'config.json').write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
mem0 = import_mem0(cfg, folder / 'mem0_internal')
import mem0.memory.main as mem0_main
mem0_main.mem0_dir = str(folder / 'mem0_internal')
memory = build(cfg, folder, mem0)

class Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []
    def emit(self, record):
        self.records.append(self.format(record))

errors = Errors()
logging.getLogger('mem0').addHandler(errors)
sample = {'id': None}
create = memory.llm.client.chat.completions.create
def traced(*args, **kwargs):
    response = create(*args, **kwargs)
    choice = response.choices[0]
    with (folder / 'trace.jsonl').open('a') as f:
        f.write(json.dumps({'sample_id': sample['id'], 'messages': kwargs.get('messages'),
                            'content': choice.message.content, 'finish_reason': choice.finish_reason}, ensure_ascii=False) + '\n')
    if choice.finish_reason != 'stop':
        raise RuntimeError('LLM completion truncated: ' + str(choice.finish_reason))
    return response
memory.llm.client.chat.completions.create = traced
rows = [json.loads(line) for line in (ROOT / 'dataset/memory_update_pilot/smoke.jsonl').read_text().splitlines() if line.strip()]
assert len(rows) == 11 and len({row['id'] for row in rows}) == 11
for row in rows:
    sample['id'] = row['id']
    uid = run_id + '-' + row['id']
    record = {'sample_id': row['id'], 'old_memory': row['old_memory'], 'new_evidence': row['new_evidence']}
    errors.records.clear()
    try:
        record['initial_write'] = memory.add(row['old_memory'], user_id=uid, infer=False)
        initial = memory.get_all(user_id=uid)['results']
        if len(initial) != 1 or initial[0]['memory'] != row['old_memory']:
            raise RuntimeError('initial database readback mismatch')
        record['initial_id'] = initial[0]['id']
        record['result'] = memory.add(row['new_evidence'], user_id=uid)
        if errors.records:
            raise RuntimeError('Mem0 reported errors: ' + '; '.join(errors.records))
        record['status'] = 'success'
    except Exception as exc:
        record.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        traceback.print_exc()
    try:
        record['database_readback'] = memory.get_all(user_id=uid)['results']
    except Exception as exc:
        record.update(status='failed', readback_error=repr(exc))
    with (folder / 'predictions.jsonl').open('a') as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')
        f.flush()
        os.fsync(f.fileno())
    print(row['id'], record['status'], flush=True)
print('RUN_DIR', folder, flush=True)
