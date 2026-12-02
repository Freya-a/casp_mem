import glob, json, os, sys
from pathlib import Path
root = Path('/home/shu1004/ld/system/casp_mem_project')
base = root / 'results/smoke_local_resume_20261201'
expected = [json.loads(line)['id'] for line in (root/'dataset/memory_update_pilot/smoke.jsonl').read_text(encoding='utf8').splitlines() if line.strip()]
rows = {}
sources = {}
for filename in sorted(glob.glob(str(base/'local-*/predictions.jsonl')), key=os.path.getmtime):
    for line in Path(filename).read_text(encoding='utf8').splitlines():
        try: r = json.loads(line)
        except json.JSONDecodeError: continue
        error = r.get('error', '').lower()
        if any(reason in error for reason in ('connection error', 'timed out', 'connection refused', 'connection reset')):
            continue
        if r.get('sample_id') in expected:
            rows[r['sample_id']] = r
            sources[r['sample_id']] = Path(filename).parent
missing = [sample_id for sample_id in expected if sample_id not in rows]
if sys.argv[1] == 'missing':
    print(' '.join(missing))
elif missing:
    raise SystemExit('missing samples: ' + ', '.join(missing))
else:
    dest = base/'combined'
    dest.mkdir(exist_ok=True)
    tmp = dest/'predictions.jsonl.tmp'
    tmp.write_text(''.join(json.dumps(rows[i], ensure_ascii=False)+'\n' for i in expected), encoding='utf8')
    tmp.replace(dest/'predictions.jsonl')
    traces = []
    for sample_id in expected:
        trace_file = sources[sample_id]/'trace.jsonl'
        if not trace_file.exists():
            continue
        for line in trace_file.read_text(encoding='utf8').splitlines():
            try: event = json.loads(line)
            except json.JSONDecodeError: continue
            if event.get('sample_id') == sample_id:
                event['run_source'] = str(sources[sample_id].relative_to(base))
                traces.append(event)
    tmp_trace = dest/'trace.jsonl.tmp'
    tmp_trace.write_text(''.join(json.dumps(event, ensure_ascii=False)+'\n' for event in traces), encoding='utf8')
    tmp_trace.replace(dest/'trace.jsonl')
    print(dest)
