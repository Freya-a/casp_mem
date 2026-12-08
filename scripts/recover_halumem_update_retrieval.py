#!/usr/bin/env python3
"""Reconstruct HaluMem update retrieval from a copy of a stored run, without running updates."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def attach_retrieval(sample,prediction,backend):
    point=sample.get('source',{}).get('original_memory_point',{})
    target=point.get('memory_content')
    if point.get('is_update')!='True' or not isinstance(target,str) or not target.strip():
        raise ValueError('invalid original HaluMem update target')
    uid=prediction.get('user_id');saved=prediction.get('database_readback')
    if not isinstance(uid,str) or not isinstance(saved,list):raise ValueError('missing user or saved snapshot')
    current=backend.read(uid)
    def indexed(rows):
        result={}
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not isinstance(row.get('memory'),str) or not isinstance(row.get('created_at'),str) or not row['created_at']:
                raise ValueError('invalid snapshot entry')
            if row['id'] in result:raise ValueError('duplicate snapshot ID')
            result[row['id']]=(row['memory'],row['created_at'])
        return result
    saved_index=indexed(saved)
    if indexed(current)!=saved_index:raise ValueError('stored database differs from prediction snapshot')
    hits=backend.search_update(target,uid)
    if not isinstance(hits,list) or len(hits)>10:raise ValueError('invalid update retrieval')
    normalized=[];seen=set()
    for hit in hits:
        if not isinstance(hit,dict) or hit.get('id') not in saved_index or hit.get('memory')!=saved_index[hit['id']][0]:
            raise ValueError('retrieved memory outside saved snapshot')
        if hit['id'] in seen:raise ValueError('duplicate retrieved memory')
        seen.add(hit['id'])
        normalized.append({'id':hit['id'],'memory':hit['memory'],'timestamp':saved_index[hit['id']][1]})
    return {**prediction,'halumem_update_retrieval':{'query':target,'hits':normalized}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,required=True);parser.add_argument('--predictions',type=Path,required=True)
    parser.add_argument('--source-run',type=Path,required=True);parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--config',type=Path,required=True);parser.add_argument('--method',choices=['casp','mem0'],required=True)
    args=parser.parse_args()
    from casp_mem.config import load_config
    from scripts.run_benchmark import RealBackend
    args.output_dir.mkdir(parents=True,exist_ok=True)
    scratch=args.output_dir/'retrieval_store'
    if scratch.exists():raise ValueError('retrieval copy already exists; choose a fresh output directory')
    scratch.mkdir()
    shutil.copytree(args.source_run/'memory_qdrant',scratch/'memory_qdrant')
    if args.method=='casp':shutil.copytree(args.source_run/'anchor_qdrant',scratch/'anchor_qdrant')
    samples=[json.loads(x) for x in args.dataset.read_text().splitlines() if x.strip()]
    predictions=[json.loads(x) for x in args.predictions.read_text().splitlines() if x.strip()]
    by_id={x['sample_id']:x for x in predictions}
    if len(by_id)!=len(predictions) or set(by_id)!={x['id'] for x in samples}:raise ValueError('prediction IDs do not match dataset')
    backend=RealBackend(args.method,load_config(args.config),scratch)
    rows=[];count=0
    for sample in samples:
        p=by_id[sample['id']]
        if sample.get('source',{}).get('dataset')=='HaluMem-Medium':
            p=attach_retrieval(sample,p,backend);count+=1
        rows.append(p)
    if count!=36:raise ValueError(f'expected 36 HaluMem rows, found {count}')
    path=args.output_dir/'predictions.jsonl';tmp=path.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in rows));tmp.replace(path)
    manifest={'source_predictions':str(args.predictions.resolve()),'source_predictions_sha256':hashlib.sha256(args.predictions.read_bytes()).hexdigest(),
              'dataset_sha256':hashlib.sha256(args.dataset.read_bytes()).hexdigest(),'method':args.method,
              'query':'original_memory_point.memory_content','limit':10,'retrieved_samples':count}
    (args.output_dir/'retrieval_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'samples':len(rows),'retrieved_samples':count,'output':str(path)},ensure_ascii=False))


if __name__=='__main__':main()
