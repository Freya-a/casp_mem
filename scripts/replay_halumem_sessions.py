#!/usr/bin/env python3
"""Replay selected sessions on separate copies of a completed final state.

This is a diagnostic using future state, not a historical benchmark replay.
It never starts or stops an inference service and forces local NLI onto CPU.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
def validate_output(output, source):
    output, source = Path(output).resolve(), Path(source).resolve()
    if output.exists():
        raise ValueError('output directory must be new')
    if output.is_relative_to(ROOT / 'results') or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError('output directory must be isolated from original results and source')
    return output


def main():
    os.environ['CUDA_VISIBLE_DEVICES'] = ''
    os.environ['NO_PROXY'] = '127.0.0.1,localhost'
    os.environ['no_proxy'] = '127.0.0.1,localhost'
    from scripts.run_halumem_probe import load_user, process_user
    from scripts.halumem_full_local import OFFICIAL
    if str(OFFICIAL) not in sys.path:
        sys.path.insert(0, str(OFFICIAL))
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-run', type=Path, help='Completed CASP output containing run.json and work/')
    p.add_argument('--output-dir', type=Path, required=True, help='Directory outside project results')
    p.add_argument('--sessions', type=int, nargs='+', default=[25, 39, 48, 53, 60, 62])
    p.add_argument('--prepare-only', action='store_true', help='Copy final state without contacting or starting any model service')
    p.add_argument('--prepared', action='store_true', help='Run previously prepared copies')
    args = p.parse_args()
    if args.prepared and (args.source_run or args.prepare_only):
        p.error('--prepared cannot be combined with --source-run or --prepare-only')
    if args.prepared:
        output = args.output_dir.resolve()
        if output.is_relative_to(ROOT / 'results'):
            p.error('prepared directory must be outside project results')
        prepared = json.loads((output / 'preparation.json').read_text())
        manifest, user, numbers = prepared['manifest'], prepared['user'], prepared['sessions']
    else:
        if not args.source_run:
            p.error('--source-run is required when preparing a new replay')
        source = args.source_run.resolve()
        output = validate_output(args.output_dir, source)
        manifest = json.loads((source / 'run.json').read_text())
        _, _, users = load_user(manifest['dataset_path'])
        user = users[0]
        numbers = args.sessions
        if len(set(numbers)) != len(numbers) or any(i < 1 or i > len(user['sessions']) for i in numbers):
            p.error('session numbers must be distinct and in the original dataset')
        if manifest.get('method') != 'casp':
            p.error('source run must be CASP')
        source_work = source / 'work' / user['uuid']
        if not (source_work / 'memory_qdrant').is_dir() or not (source_work / 'anchor_qdrant').is_dir():
            raise RuntimeError('source final state is incomplete')
        output.mkdir(parents=True)
        for number in numbers:
            case = output / f'session_{number:03d}'
            case.mkdir()
            shutil.copytree(source_work, case / 'work')
        diagnostic_files = ('casp_mem/integration/action_batches.py', 'casp_mem/integration/mem0_adapter.py',
                            'scripts/halumem_probe_backends.py', 'scripts/halumem_probe_retry.py',
                            'scripts/run_benchmark.py', 'scripts/run_halumem_probe.py')
        prepared = {'manifest': manifest, 'user': user, 'sessions': numbers,
                    'source_run': str(source), 'future_state_diagnostic': True,
                    'diagnostic_source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                                  for name in diagnostic_files}}
        (output / 'preparation.json').write_text(json.dumps(prepared, ensure_ascii=False) + '\n')
        if args.prepare_only:
            print(json.dumps({'output_dir': str(output), 'prepared_sessions': numbers, 'inference_performed': False}))
            return
    # This check is read-only and never launches or stops a service.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:18888/v1/models', timeout=3) as response:
        models = json.load(response)
    if not any(row.get('id') == 'Qwen3-8B-local' for row in models.get('data', [])):
        raise RuntimeError('the existing 8B service does not expose Qwen3-8B-local')
    summary = []
    for number in numbers:
        case = output / f'session_{number:03d}'
        work = case / 'work'
        if (case / 'started.json').exists():
            raise RuntimeError(f'session {number} was already started; prepare a fresh copy to avoid replaying partial writes')
        (case / 'started.json').write_text(json.dumps({'session_idx': number}) + '\n')
        os.environ['HALU_JSON_RETRY_LOG'] = str(case / 'json_retries.jsonl')
        isolated = deepcopy(user)
        isolated['sessions'] = [deepcopy(user['sessions'][number - 1])]
        result = process_user(isolated, work, 'casp', manifest['config'],
                              session_indices=[number], total_sessions=len(user['sessions']))
        (case / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        session = result['sessions'][0]
        row = {'session_idx': number, 'skipped_inference_error': bool(session.get('skipped_inference_error')),
               'write_error': session.get('write_error'), 'future_state_diagnostic': True}
        summary.append(row)
        (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'output_dir': str(output), 'sessions': summary}, ensure_ascii=False))


if __name__ == '__main__':
    main()
