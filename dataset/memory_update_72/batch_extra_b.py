#!/usr/bin/env python3
"""Search existing HaluMem recalls for explicit attitude reversals, then apply all gates."""
import concurrent.futures,re
import batch_build,pipeline,preannotate
from pathlib import Path
OUT=batch_build.OUT

def is_explicit_b_candidate(c):
    s=c['source'];old=' '.join(x['text'] for x in s['old_source_fields'] if 'original_memories' in x['json_pointer']).lower();new=' '.join(x['text'] for x in s['new_source_turns']).lower()
    return bool(re.search(r'\b(?:dislike|disliked|hate|avoid)',old) and re.search(r'\b(?:used to|no longer|not anymore|now (?:like|love|enjoy|appreciate)|but now|now i (?:like|enjoy))\b',new))

def main():
    if not batch_build.APIKEY:raise SystemExit('DASHSCOPE_API_KEY required')
    _,halu,_,hdoc=batch_build.load_sources();done={x['id']:x for x in preannotate.read(OUT/'decisions.jsonl')}
    pending=[c for c in halu if c['id'] not in done and is_explicit_b_candidate(c)]
    print('B_SCREEN',len(pending),flush=True)
    for i in range(0,len(pending),20):
        chunk=pending[i:i+20]
        with concurrent.futures.ThreadPoolExecutor(max_workers=batch_build.WORKERS) as pool:
            for f in concurrent.futures.as_completed([pool.submit(batch_build.run_candidate,c,hdoc[c['source']['dataset_line_one_based']-1]) for c in chunk]):
                r=f.result();done[r['id']]=r;batch_build.append(OUT/'decisions.jsonl',r);print('B_SEARCH',r['id'],r['status'],r.get('reason',''),flush=True)
        if any(done[c['id']]['status']=='api_error' for c in chunk):print('API error; stop for safe resume',flush=True);break
if __name__=='__main__':main()
