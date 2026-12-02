import os,sys,json,logging,time,traceback,uuid
from pathlib import Path
from datetime import datetime,timezone
os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',MEM0_TELEMETRY='false',OMP_NUM_THREADS='4',TOKENIZERS_PARALLELISM='false')
root=Path('/home/shu1004/ld/system/casp_mem_project'); sys.path.insert(0,str(root)); os.chdir(root)
from casp_mem.config import load_config
from scripts.run_casp_update import import_mem0,build
from casp_mem.clients.llm_client import QwenClient
orig_json=QwenClient._json
def all_thinking(self,instruction,payload,thinking=False): return orig_json(self,instruction,payload,thinking=True)
QwenClient._json=all_thinking
class Capture(logging.Handler):
 def __init__(self): super().__init__(logging.ERROR); self.errors=[]
 def emit(self,record): self.errors.append(self.format(record))
cap=Capture(); logging.getLogger('mem0').addHandler(cap)
rows=[json.loads(x) for x in (root/'dataset/memory_update_pilot/smoke.jsonl').read_text().splitlines() if x.strip()]
assert len(rows)==11 and len({r['id'] for r in rows})==11
runid=datetime.now().strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:8]
requestlog=Path('/tmp/casp_smoke_current/server_requests.jsonl')
config=load_config(root/'config/casp_mem.yaml')
config['models']['llm_service_url']='http://127.0.0.1:18888/v1'
outdirs={k:root/'results'/('smoke_'+k) for k in ('mem0','casp')}
for d in outdirs.values():
 d.mkdir(parents=True,exist_ok=True)
 if (d/'predictions.jsonl').exists(): raise RuntimeError(f'refusing to overwrite {d}/predictions.jsonl')
meta={'run_id':runid,'base_model':'model/Qwen3-8B','embedding_model':'model/Qwen3-Embedding-0.6B','embedding_dimensions':1024,'auxiliary_nli':'model/mDeBERTa-v3-base-mnli-xnli (CASP entailment/contradiction)','model_service':'http://127.0.0.1:18888/v1','server_engine':'Transformers BF16 CUDA','context_length':16384,'max_output_tokens':10000,'concurrency':1,'temperature':0.6,'top_p':0.95,'top_k':20,'min_p':0,'seed':42,'seed_policy':'torch.manual_seed(42) per request','enable_thinking':True,'thinking_policy':'forced at service for all calls; CASP experimental QwenClient uses thinking=True for every operation','dataset':'dataset/memory_update_pilot/smoke.jsonl','baseline':'project copied Mem0 v0.1.118 adapted to Qwen3; direct Memory.add; no CASP guards','store':'separate persistent local Qdrant and SQLite per method/run; unique user per sample','config':config}
for d in outdirs.values():
 (d/('run-'+runid+'-config.json')).write_text(json.dumps(meta,ensure_ascii=False,indent=2))
objects={}; errors={}
for method in ('mem0','casp'):
 try:
  cfg=dict(config); cfg['baseline']=(method=='mem0'); d=outdirs[method]/('run-'+runid); d.mkdir()
  mem0=import_mem0(cfg,d/'mem0_internal'); import mem0.memory.main as mem0_main; mem0_main.mem0_dir=str(d/'mem0_internal'); obj=build(cfg,d,mem0); memory=obj if method=='mem0' else obj.memory
  if method=='casp':
   from openai import OpenAI
   obj.pipeline.llm.client=OpenAI(base_url='http://127.0.0.1:18888/v1',api_key='local-only',timeout=900)
  # A length-limited completion must not be passed into a memory update.
  clients=[memory.llm.client]+([obj.pipeline.llm.client] if method=='casp' else [])
  for client in clients:
   create=client.chat.completions.create
   def checked(*a,_create=create,**kw):
    response=_create(*a,**kw)
    if response.choices[0].finish_reason!='stop': raise RuntimeError('LLM completion truncated: '+str(response.choices[0].finish_reason))
    return response
   client.chat.completions.create=checked
  dimension=len(memory.embedding_model.embed('dimension check','add'))
  actual=memory.vector_store.client.get_collection('memory').config.params.vectors.size
  if dimension!=1024 or actual!=dimension: raise RuntimeError(f'embedding/qdrant mismatch: {dimension}/{actual}')
  objects[method]=(obj,memory,d)
  print('INITIALIZED',method,'dimension',dimension,'store',d,flush=True)
 except Exception as e:
  errors[method]=f'{type(e).__name__}: {e}'; traceback.print_exc(); print('INIT FAILED',method,errors[method],flush=True)
for row in rows:
 for method in ('mem0','casp'):
  now=datetime.now(timezone.utc).isoformat(); uid=runid+'-'+row['id']
  rec={'sample_id':row['id'],'old_memory':row['old_memory'],'new_evidence':row['new_evidence'],'old_facts_to_preserve':[x['text'] for x in row['gold_invariant_spans']],'method':method,'run_id':runid,'user_id':uid,'started_at':now,'initial_write':None,'actual_update_result':None,'database_readback':None,'status':'failed','error':None,'llm_calls':[]}
  before=len(requestlog.read_text().splitlines()) if requestlog.exists() else 0; cap.errors.clear()
  try:
   if method in errors: raise RuntimeError('initialization failed: '+errors[method])
   obj,memory,d=objects[method]
   rec['initial_write']=memory.add(row['old_memory'],user_id=uid,infer=False)
   initial=memory.get_all(user_id=uid)['results']
   if len(initial)!=1 or initial[0]['memory']!=row['old_memory']: raise RuntimeError('initial database readback mismatch')
   rec['actual_update_result']=obj.add(row['new_evidence'],user_id=uid)
   if cap.errors: raise RuntimeError('Mem0 reported errors: '+'; '.join(cap.errors))
   rec['status']='success'
  except Exception as e:
   rec['error']=f'{type(e).__name__}: {e}'
   if hasattr(e,'completed'): rec['completed_actions']=e.completed
   print('ERROR',method,row['id'],rec['error'],flush=True)
  finally:
   if method in objects:
    try: rec['database_readback']=objects[method][1].get_all(user_id=uid)['results']
    except Exception as e: rec['readback_error']=f'{type(e).__name__}: {e}'; rec['status']='failed'
   if requestlog.exists():
    rec['llm_calls']=[json.loads(x) for x in requestlog.read_text().splitlines()[before:]]
    if any(x.get('finish_reason')=='length' for x in rec['llm_calls']): rec['status']='failed'; rec['error']=(rec['error']+'; ' if rec['error'] else '')+'LLM output truncated (finish_reason=length)'
   rec['finished_at']=datetime.now(timezone.utc).isoformat()
   with (outdirs[method]/'predictions.jsonl').open('a',encoding='utf-8') as f: f.write(json.dumps(rec,ensure_ascii=False,default=str)+'\n'); f.flush(); os.fsync(f.fileno())
   print('DONE',method,row['id'],rec['status'],'calls',len(rec['llm_calls']),flush=True)
print('ALL DONE',flush=True)
