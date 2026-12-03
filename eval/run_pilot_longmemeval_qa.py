"""Generate pilot answers from saved readbacks, and score them with the existing QA judge."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
MODEL = 'qwen-plus'
DATASET = ROOT / 'dataset/memory_update_pilot/pilot.jsonl'
INPUTS = {
    'casp': ROOT / 'results/e2e_repair_round2_20261202/combined/predictions.jsonl',
    'mem0': ROOT / 'results/e2e_repair_20261202/native-20261202T095836-aa766815/predictions.jsonl',
}
SYSTEM = ('Answer the question using only the retrieved memory records. '
          'Do not assume facts absent from the records. If records conflict and the answer '
          'cannot be determined from them, say so. Give a concise answer.')

def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def generate(task):
    method, sample, kind, memories = task
    question = sample[kind]['question']
    user = 'Retrieved memory records (JSON array):\n' + json.dumps(memories, ensure_ascii=False) + '\n\nQuestion: ' + question
    body = {'model': MODEL, 'temperature': 0, 'max_tokens': 256,
            'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': user}]}
    request = urllib.request.Request(BASE + '/chat/completions', data=json.dumps(body, ensure_ascii=False).encode(),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + os.environ['DASHSCOPE_API_KEY']})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.load(response)
        choice = result['choices'][0]
        answer = choice['message']['content']
        if not isinstance(answer, str) or not answer.strip() or choice.get('finish_reason') != 'stop':
            raise ValueError('missing, empty, or truncated answer')
        return {'method': method, 'sample_id': sample['id'], 'kind': kind, 'request': body,
                'response': result, 'answer': answer.strip()}
    except Exception as exc:
        return {'method': method, 'sample_id': sample['id'], 'kind': kind, 'request': body,
                'error_type': type(exc).__name__, 'http_status': getattr(exc, 'code', None)}

def main():
    samples = [s for s in read_jsonl(DATASET) if s.get('source', {}).get('dataset', '').startswith('LongMemEval')]
    if len(samples) != 10 or len({s['id'] for s in samples}) != 10:
        raise ValueError('expected ten distinct LongMemEval samples')
    for sample in samples:
        for kind in ('qa_updated', 'qa_invariant'):
            if not all(isinstance(sample.get(kind, {}).get(k), str) and sample[kind][k].strip() for k in ('question', 'answer')):
                raise ValueError('missing question or reference answer')
    tasks = []
    for method, path in INPUTS.items():
        rows = read_jsonl(path)
        by_id = {x['sample_id']: x for x in rows}
        if len(rows) != len(by_id):
            raise ValueError('duplicate prediction id')
        for sample in samples:
            db = by_id[sample['id']]['database_readback']
            if not isinstance(db, list) or not all(isinstance(x.get('memory'), str) for x in db):
                raise ValueError('invalid database readback')
            for kind in ('qa_updated', 'qa_invariant'):
                tasks.append((method, sample, kind, [x['memory'] for x in db]))
    dirs = {m: ROOT / 'results' / ('pilot_longmemeval_qa_' + m) for m in INPUTS}
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    # Each request is appended immediately, and successful requests can be resumed.
    done = {}
    for method, path in dirs.items():
        log = path / 'generation.jsonl'
        if log.exists():
            for row in read_jsonl(log):
                if row.get('answer'):
                    done[(method, row['sample_id'], row['kind'])] = row
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pending = [t for t in tasks if (t[0], t[1]['id'], t[2]) not in done]
        futures = [pool.submit(generate, task) for task in pending]
        for future in concurrent.futures.as_completed(futures):
            row = future.result()
            with (dirs[row['method']] / 'generation.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
                f.flush()
                os.fsync(f.fileno())
            print(row['method'], row['sample_id'], row['kind'], 'ok' if row.get('answer') else row['error_type'], flush=True)
            if row.get('answer'):
                done[(row['method'], row['sample_id'], row['kind'])] = row
    if len(done) != len(tasks):
        raise RuntimeError(f'incomplete generation: {len(done)}/{len(tasks)}')
    for method, directory in dirs.items():
        predictions = [{'sample_id': s['id'], 'qa_updated_pred': done[(method, s['id'], 'qa_updated')]['answer'],
                        'qa_invariant_pred': done[(method, s['id'], 'qa_invariant')]['answer']} for s in samples]
        (directory / 'predictions.jsonl').write_text(''.join(json.dumps(x, ensure_ascii=False)+'\n' for x in predictions), encoding='utf-8')
        (directory / 'dataset.jsonl').write_text(''.join(json.dumps(x, ensure_ascii=False)+'\n' for x in samples), encoding='utf-8')
        metadata = {'source_dataset': str(DATASET), 'source_dataset_sha256': digest(DATASET),
                    'source_readback': str(INPUTS[method]), 'source_readback_sha256': digest(INPUTS[method]),
                    'generator_model': MODEL, 'endpoint': BASE, 'temperature': 0, 'max_tokens': 256,
                    'answers_generated': len(predictions)*2, 'generation_log': str(directory/'generation.jsonl')}
        (directory / 'generation_metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print('generation complete', flush=True)

if __name__ == '__main__':
    main()
