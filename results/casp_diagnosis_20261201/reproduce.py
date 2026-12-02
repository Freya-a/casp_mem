import os,sys,json,time,logging,traceback,uuid
from pathlib import Path
from dataclasses import asdict,is_dataclass
from datetime import datetime,timezone
os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',MEM0_TELEMETRY='false',OMP_NUM_THREADS='4',TOKENIZERS_PARALLELISM='false')
root=Path('/home/shu1004/ld/system/casp_mem_project');sys.path.insert(0,str(root));os.chdir(root)
from casp_mem.config import load_config
from scripts.run_casp_update import import_mem0,build
from casp_mem.clients.llm_client import QwenClient
from casp_mem.segmentation.segmenter import segment
import casp_mem.pipeline as pipeline
out=root/'results/casp_diagnosis_20261201'; phase=sys.argv[1] if len(sys.argv)>1 else 'reproduction'; ids=['pilot-A-945e3d21','pilot-C-ba61f0b9','pilot-B-f685340e']
if phase in ('rerun','final'):ids=None
runid=phase+'-'+datetime.now().strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:8]; folder=out/runid;folder.mkdir()
trace=folder/'trace.jsonl'; state={'sample_id':None}
def plain(x):
 if is_dataclass(x):return asdict(x)
 if isinstance(x,dict):return {str(k):plain(v) for k,v in x.items()}
 if isinstance(x,(list,tuple,set)):return [plain(v) for v in x]
 return x
def log(kind,**kwargs):
 event={'sample_id':state['sample_id'],'kind':kind,**plain(kwargs)}
 with trace.open('a',encoding='utf8') as f:f.write(json.dumps(event,ensure_ascii=False,default=str)+'\n');f.flush()
def compare(expected,rows,key):
 got=[r.get(key) for r in rows if isinstance(r,dict)] if isinstance(rows,list) else []
 return {'expected_ids':expected,'received_ids':got,'missing_ids':[i for i in expected if i not in got],'extra_ids':[i for i in got if i not in expected],'duplicates':[i for i in set(got) if got.count(i)>1]}
orig_json=QwenClient._json
def all_thinking(self,instruction,payload,thinking=False):return orig_json(self,instruction,payload,thinking=True)
QwenClient._json=all_thinking
orig_annotate=pipeline.annotate
orig_review=pipeline.review
def wrap_annotate(llm,text,spans,enabled):
 log('annotation_validation_start',text=text,spans=spans,enabled=enabled)
 try:
  res=orig_annotate(llm,text,spans,enabled);log('annotation_validation_pass',parsed_spans=res);return res
 except Exception as e:log('annotation_validation_failure',error=repr(e));raise
def wrap_review(llm,text,evidence,spans,selected):
 log('review_validation_start',text=text,evidence=evidence,spans=spans,selected=selected)
 try:
  res=orig_review(llm,text,evidence,spans,selected);log('review_validation_pass',parsed_decisions=res);return res
 except Exception as e:log('review_validation_failure',error=repr(e));raise
pipeline.annotate=wrap_annotate;pipeline.review=wrap_review
import casp_mem.segmentation.preconditions as pre_module
import casp_mem.grounding.scope_reviewer as review_module
orig_pre_validate=pre_module._validate
orig_review_validate=review_module._validate
def trace_pre_validate(rows,spans,enabled):
 diff=compare([s.id for s in spans],rows,'id')
 counts=[{'id':r.get('id'),'kind':r.get('kind'),'preconditions':r.get('preconditions','<missing>')} for r in rows if isinstance(r,dict)] if isinstance(rows,list) else []
 try:
  result=orig_pre_validate(rows,spans,enabled);log('annotation_check',outcome='pass',diff=diff,preconditions=counts);return result
 except Exception as e:log('annotation_check',outcome='reject',error=repr(e),diff=diff,preconditions=counts);raise
def trace_review_validate(rows,spans,selected):
 diff=compare([s.id for s in spans],rows,'span_id')
 try:
  result=orig_review_validate(rows,spans,selected);log('review_check',outcome='pass',diff=diff,selected=selected);return result
 except Exception as e:log('review_check',outcome='reject',error=repr(e),diff=diff,selected=selected);raise
pre_module._validate=trace_pre_validate
review_module._validate=trace_review_validate
for stage in ('detect','sensitivities','solve','generate','audit'):
 old=getattr(pipeline,stage)
 def traced(*args,_old=old,_stage=stage,**kwargs):
  try:
   result=_old(*args,**kwargs);log('pipeline_stage',stage=_stage,outcome='pass',result=result);return result
  except Exception as e:log('pipeline_stage',stage=_stage,outcome='reject',error=repr(e));raise
 setattr(pipeline,stage,traced)
class Capture(logging.Handler):
 def __init__(self):super().__init__(logging.ERROR);self.errors=[]
 def emit(self,record):self.errors.append(self.format(record))
cap=Capture();logging.getLogger('mem0').addHandler(cap)
cfg=load_config(root/'config/casp_mem.yaml');cfg['models']['llm_service_url']='http://127.0.0.1:18888/v1'
meta={'purpose':phase,'run_id':runid,'prior_run':'20261130T144105-ecafd984','model':'model/Qwen3-8B','thinking':True,'temperature':0.6,'top_p':0.95,'top_k':20,'min_p':0,'seed':42,'context_length':16384,'max_output_tokens':10000,'concurrency':1,'config':cfg}
(folder/'config.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2))
mem0=import_mem0(cfg,folder/'mem0_internal');import mem0.memory.main as mm;mm.mem0_dir=str(folder/'mem0_internal')
obj=build(cfg,folder,mem0);memory=obj.memory
from openai import OpenAI
obj.pipeline.llm.client=OpenAI(base_url='http://127.0.0.1:18888/v1',api_key='local-only',timeout=900)
for kind,client in [('mem0',memory.llm.client),('casp',obj.pipeline.llm.client)]:
 create=client.chat.completions.create
 def checked(*a,_create=create,_kind=kind,**kw):
  response=_create(*a,**kw);choice=response.choices[0];message=choice.message;content=message.content or ''
  if choice.finish_reason!='stop':log('llm_truncated',client=_kind,finish=choice.finish_reason,content=content);raise RuntimeError('LLM completion truncated: '+str(choice.finish_reason))
  parsed=None;parse_error=None
  try:parsed=json.loads(content)
  except Exception as e:parse_error=repr(e)
  item={'client':_kind,'messages':kw.get('messages'),'final_content':content,'parsed':parsed,'parse_error':parse_error,'finish_reason':choice.finish_reason,'reasoning_present':bool((getattr(message,'model_extra',None) or {}).get('reasoning_content'))}
  if _kind=='casp' and isinstance(parsed,dict):
   messages=kw.get('messages',[]);payload=json.loads(messages[-1]['content']); spans=payload.get('spans',[]);expected=[s.get('id') for s in spans]
   if 'spans' in parsed:
    rows=parsed['spans'];item['validation_diff']=compare(expected,rows,'id');item['precondition_count']=[{'id':r.get('id'),'kind':r.get('kind'),'preconditions':r.get('preconditions','<missing>'),'issue':('must contain 1-2' if r.get('kind')=='ASSERTION' and (not isinstance(r.get('preconditions',[]),list) or not 1<=len(r.get('preconditions',[]))<=2) else None)} for r in rows if isinstance(r,dict)] if isinstance(rows,list) else []
   if 'decisions' in parsed:item['validation_diff']=compare(expected,parsed['decisions'],'span_id')
  log('model_final',**item);return response
 client.chat.completions.create=checked
v=memory.embedding_model.embed('dimension check','add');assert len(v)==memory.vector_store.client.get_collection('memory').config.params.vectors.size==1024
rows=[json.loads(x) for x in (root/'dataset/memory_update_pilot/smoke.jsonl').read_text().splitlines() if x.strip()]
if ids is not None:rows=sorted((r for r in rows if r['id'] in ids),key=lambda r:ids.index(r['id']))
else:
 priority=['pilot-B-2698e78f','pilot-A-945e3d21','pilot-C-ba61f0b9','pilot-B-f685340e'];rows.sort(key=lambda r:(0,priority.index(r['id'])) if r['id'] in priority else (1,0))
for row in rows:
 state['sample_id']=row['id'];uid=runid+'-'+row['id'];cap.errors.clear()
 rec={'sample_id':row['id'],'old_memory':row['old_memory'],'new_evidence':row['new_evidence'],'old_facts_to_preserve':[x['text'] for x in row['gold_invariant_spans']],'source':row['source'],'user_id':uid,'status':'failed','initial_write':None,'actual_update_result':None,'database_readback':None,'error':None}
 log('sample_start',old_memory=row['old_memory'],new_evidence=row['new_evidence'],spans=segment(row['old_memory']),candidate_clauses=row['old_clauses'],candidate_invariants=row['gold_invariant_spans'])
 try:
  rec['initial_write']=memory.add(row['old_memory'],user_id=uid,infer=False)
  initial=memory.get_all(user_id=uid)['results'];assert len(initial)==1 and initial[0]['memory']==row['old_memory']
  rec['actual_update_result']=obj.add(row['new_evidence'],user_id=uid)
  if cap.errors:raise RuntimeError('; '.join(cap.errors))
  rec['status']='success'
 except Exception as e:
  rec['error']=f'{type(e).__name__}: {e}'
  if hasattr(e,'completed'):rec['completed_actions']=e.completed
  traceback.print_exc()
 finally:
  try:rec['database_readback']=memory.get_all(user_id=uid)['results']
  except Exception as e:rec['status']='failed';rec['readback_error']=repr(e)
  log('sample_result',status=rec['status'],result=rec['actual_update_result'],error=rec['error'],database_readback=rec['database_readback'])
  with (folder/'predictions.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(rec,ensure_ascii=False,default=str)+'\n');f.flush();os.fsync(f.fileno())
  print('DONE',row['id'],rec['status'],rec['error'],flush=True)
print('ALL DONE',folder,flush=True)
