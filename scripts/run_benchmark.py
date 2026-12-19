#!/usr/bin/env python3
"""Run isolated memory-update experiments and save evaluator-compatible predictions.

No service is started by this script. Each attempt gets a new user ID. The
output directory is bound to method, config and input hashes and may be resumed.
"""
import argparse
import ast
import collections
import fcntl
import hashlib
import json
import logging
import os
import re
from pathlib import Path
import sys
import time
import uuid
from dataclasses import asdict, is_dataclass

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


class UpdateFailure(RuntimeError):
    def __init__(self,message,model_calls,completed_actions=None,filtered_invalid_actions=None,action_audit=None):
        super().__init__(message)
        self.model_calls=model_calls
        self.completed_actions=completed_actions
        self.filtered_invalid_actions=filtered_invalid_actions
        self.action_audit=action_audit


def jsonable(obj):
    if is_dataclass(obj):return asdict(obj)
    if isinstance(obj,set):return sorted(obj)
    return str(obj)


def token_total(calls):
    if not isinstance(calls,list):return None
    total=0
    for item in calls:
        n=item.get('output_tokens') if isinstance(item,dict) else None
        if type(n) is not int or n<0:return None
        total+=n
    return total


def invalid_action_id(error):
    if 'invalid Mem0 action id' in error:return True
    for match in re.finditer(r'Error processing memory action: (\{.*?\}), Error: (\'[^\']*\'|"[^"]*")',error):
        try: action=ast.literal_eval(match.group(1)); missing=ast.literal_eval(match.group(2))
        except (ValueError,SyntaxError):continue
        if isinstance(action,dict) and action.get('event') in ('UPDATE','DELETE') and isinstance(action.get('id'),str) and action['id']==missing:return True
    return False


def scope_from_result(sample,result,seed_id):
    """Map recorded CASP patch IDs via real segment offsets; no gold scope used."""
    if not isinstance(result,dict) or not isinstance(result.get('results'),list):return None,'missing_actions'
    updates=[x for x in result['results'] if isinstance(x,dict) and x.get('event')=='UPDATE']
    if len(updates)!=1 or updates[0].get('id')!=seed_id:return None,'no_unique_seed_update'
    patches=updates[0].get('patches')
    if not isinstance(patches,list) or not patches:return None,'no_recorded_patches'
    from casp_mem.segmentation.segmenter import segment
    spans={s.id:s for s in segment(sample['old_memory'])};ids=[]
    clauses=sample.get('old_clauses')
    if not isinstance(clauses,list):return None,'invalid_old_clauses'
    for patch in patches:
        idx=patch.get('span_id') if isinstance(patch,dict) else None
        if type(idx) is not int or idx not in spans:return None,'invalid_patch_span'
        s=spans[idx]
        # Segment boundaries include separating whitespace; discard only that
        # whitespace, then require an otherwise exact annotated interval/text.
        text=sample['old_memory'];start=s.start;end=s.end
        while start<end and text[start].isspace():start+=1
        while end>start and text[end-1].isspace():end-=1
        matches=[c.get('id') for c in clauses if isinstance(c,dict) and c.get('start_char')==start and c.get('end_char_exclusive')==end and c.get('text')==text[start:end]]
        if len(matches)!=1 or not isinstance(matches[0],str):return None,'non_exact_span_alignment'
        ids.append(matches[0])
    if len(ids)!=len(set(ids)):return None,'duplicate_scope'
    return ids,None


def run_sample(sample,method,backend,user_id):
    """Run a single attempt; failed attempts retain partial evidence for auditing."""
    if method=='memorybank' and isinstance(backend,MemoryBankBackend):
        backend.update_failure_type=UpdateFailure
    record={'sample_id':sample['id'],'method':method,'user_id':user_id,'status':'failed',
            'guard_rejected':None,'pred_affected_ids':None,'total_output_tokens':None}
    phase='seed'
    try:
        def ask(question):
            if not isinstance(question,str) or not question.strip():raise ValueError('empty question')
            hits=backend.search(question,user_id)
            if not isinstance(hits,list):raise ValueError('invalid retrieval result')
            answer=backend.answer(question,hits)
            if not isinstance(answer,str) or not answer.strip():raise ValueError('empty answer')
            return answer
        backend.seed(sample['old_memory'],user_id)
        initial=backend.read(user_id)
        if not isinstance(initial,list) or len(initial)!=1 or initial[0].get('memory')!=sample['old_memory'] or not initial[0].get('id'):
            raise ValueError('initial database readback does not match old_memory')
        seed_id=initial[0]['id'];record['initial_database_readback']=initial
        phase='qa_invariant_before'
        question=sample['qa_invariant']['question']
        record['qa_invariant_before_pred']=ask(question)
        phase='update'
        snapshot=backend.snapshot(user_id) if hasattr(backend,'snapshot') else None
        update_failed=False;partial_update=False
        start=time.perf_counter()
        try:outcome=backend.update(sample['new_evidence'],user_id)
        except UpdateFailure as exc:
            record['model_calls']=exc.model_calls
            record['total_output_tokens']=token_total(exc.model_calls)
            if exc.completed_actions is not None:record['completed_actions']=exc.completed_actions
            if exc.filtered_invalid_actions is not None:record['filtered_invalid_actions']=exc.filtered_invalid_actions
            if not invalid_action_id(str(exc)):raise
            record.update(failed_phase='update',error_type=type(exc).__name__,error=str(exc))
            outcome=None;update_failed=True
        finally:
            elapsed=time.perf_counter()-start;record['elapsed_seconds']=elapsed;record['latency_ms']=elapsed*1000
        if outcome is not None:
            if not isinstance(outcome,dict):raise ValueError('invalid update outcome')
            record['result']=outcome.get('result');record['model_calls']=outcome.get('model_calls')
            record['total_output_tokens']=token_total(record['model_calls'])
            if outcome.get('error'):record['error']=outcome['error']
            if method=='casp':
                guard=outcome.get('guard_rejected')
                record['guard_rejected']=guard if type(guard) is bool else None
                fallback=outcome.get('fallback_add') is True
                if fallback:
                    record['fallback_add']=True
                    record['guard_reason']=outcome.get('result',{}).get('guard_reason')
                record['pred_affected_ids'],record['scope_unavailable_reason']=scope_from_result(sample,record['result'],seed_id)
                if guard and not fallback:
                    update_failed=True
                    partial_update=isinstance(record['result'],dict) and isinstance(record['result'].get('action_audit'),dict)
                    if partial_update:record['partial_update']=True
                    record.update(failed_phase='update',error_type='GuardRejected',error=outcome.get('error') or 'Guard rejected update')
        if update_failed and not partial_update:
            if snapshot is None:raise RuntimeError('cannot restore update: snapshot unavailable')
            backend.restore(user_id,snapshot)
            record['rollback_applied']=True
        phase='readback'
        db=backend.read(user_id)
        if not isinstance(db,list) or any(not isinstance(x,dict) or not isinstance(x.get('memory'),str) for x in db):raise ValueError('invalid database readback')
        record['database_readback']=db
        record['updated_memory']='\n'.join(x['memory'] for x in db)
        for name,field in (('qa_updated','qa_updated_pred'),('qa_invariant','qa_invariant_after_pred')):
            phase=field;question=sample[name]['question'];record[field]=ask(question)
        official=sample.get('source',{}).get('official_qa')
        if isinstance(official,dict) and isinstance(official.get('question'),str):
            phase='official_qa_pred';question=official['question'];record[phase]=ask(question)
        if method in ('amem','memorybank','lightmem'):
            source=sample.get('source',{})
            if not isinstance(source,dict):source={}
            point=source.get('original_memory_point') if isinstance(source,dict) else None
            query=point.get('memory_content') if isinstance(point,dict) else None
            if source.get('dataset')=='HaluMem-Medium' and isinstance(query,str) and query.strip():
                phase='halumem_update_retrieval'
                hits=backend.search_update(query,user_id)
                if not isinstance(hits,list):raise ValueError('invalid HaluMem update retrieval')
                record[phase]={'query':query,'hits':hits}
        if not update_failed:record['status']='success'
    except Exception as exc:
        record.update(failed_phase=phase,error_type=type(exc).__name__,error=str(exc))
        if phase=='update':
            try:record['database_readback']=backend.read(user_id)
            except Exception as read_exc:record.update(readback_error_type=type(read_exc).__name__,readback_error=str(read_exc))
    return record


def _atomic(path,value):
    path=Path(path);tmp=path.with_name(path.name+'.tmp-'+uuid.uuid4().hex)
    with tmp.open('w',encoding='utf8') as f:f.write(value);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)


def _read(path):
    with Path(path).open(encoding='utf8') as f:return [json.loads(line) for line in f if line.strip()]


def run_dataset(samples,method,outdir,backend,spec):
    """Checkpoint by sample, retrying failures only, with per-attempt user isolation."""
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    ids=[x.get('id') for x in samples]
    if any(not isinstance(x,str) or not x for x in ids) or len(ids)!=len(set(ids)):raise ValueError('sample IDs must be unique nonempty strings')
    with (outdir/'.run.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('output directory is already in use')
        manifest=outdir/'manifest.json'
        if manifest.exists():
            if json.loads(manifest.read_text())!=spec:raise ValueError('run manifest differs from current inputs or method')
        else:_atomic(manifest,json.dumps(spec,ensure_ascii=False,sort_keys=True,indent=2)+'\n')
        sample_dir=outdir/'samples';sample_dir.mkdir(exist_ok=True)
        def record_path(sid):return sample_dir/(hashlib.sha256(sid.encode()).hexdigest()+'.json')
        def snapshot():
            records=[json.loads(record_path(sid).read_text()) for sid in ids if record_path(sid).exists()]
            _atomic(outdir/'predictions.jsonl',''.join(json.dumps(x,ensure_ascii=False,default=jsonable)+'\n' for x in records))
        snapshot()
        pending=[s for s in samples if not record_path(s['id']).exists() or json.loads(record_path(s['id']).read_text()).get('status')!='success']
        if pending and callable(backend):backend=backend()
        for sample in samples:
            path=record_path(sample['id'])
            if path.exists():
                previous=json.loads(path.read_text())
                if previous.get('sample_id')!=sample['id']:raise ValueError('sample checkpoint ID mismatch')
                if previous.get('status')=='success':continue
            user_id='bench-'+uuid.uuid4().hex
            record=run_sample(sample,method,backend,user_id)
            with (outdir/'attempts.jsonl').open('a',encoding='utf8') as f:
                f.write(json.dumps(record,ensure_ascii=False,default=jsonable)+'\n');f.flush();os.fsync(f.fileno())
            _atomic(path,json.dumps(record,ensure_ascii=False,default=jsonable)+'\n');snapshot()
            print(json.dumps({'sample_id':sample['id'],'status':record['status'],'failed_phase':record.get('failed_phase')},ensure_ascii=False),flush=True)
        snapshot()
        return _read(outdir/'predictions.jsonl')


def configure_casp_client(adapter):
    llm=adapter.pipeline.llm
    llm.client=llm.client.with_options(timeout=900)


def configure_query_prompt(embedder, enabled):
    """Use the model's query prompt only for searches; stored facts remain unchanged."""
    if type(enabled) is not bool: raise ValueError('query_prompt must be a boolean')
    if not enabled: return
    model = getattr(embedder, 'model', None)
    if model is None or not callable(getattr(model, 'encode', None)):
        raise ValueError('query prompt requires a local sentence-transformer embedder')
    original = embedder.embed
    def embed(text, memory_action=None):
        if memory_action == 'search':
            return model.encode(text, convert_to_numpy=True, prompt_name='query').tolist()
        return original(text, memory_action)
    embedder.embed = embed


class RealBackend:
    """Mem0/CASP implementation; all communication occurs only on execution."""
    def __init__(self,method,cfg,outdir):
        from copy import deepcopy
        from scripts.run_casp_update import build,import_mem0
        cfg=deepcopy(cfg);cfg['baseline']=method=='mem0';self.method=method
        models=cfg['models'];name=models['llm_served_name']
        if 'qwen3-4b' in name.lower().replace('_','-'):raise ValueError('Qwen3-4B service is prohibited for this task')
        os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',MEM0_TELEMETRY='false',OMP_NUM_THREADS='4',TOKENIZERS_PARALLELISM='false')
        outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
        mem0=import_mem0(cfg,outdir/'mem0_internal')
        import mem0.memory.main as main
        main.mem0_dir=str(outdir/'mem0_internal')
        obj=build(cfg,outdir,mem0);self.memory=obj if method=='mem0' else obj.memory;self.adapter=None if method=='mem0' else obj
        retrieval=cfg.get('retrieval',{})
        self.retrieval_limit=retrieval.get('limit',100)
        if type(self.retrieval_limit) is not int or self.retrieval_limit < 1:raise ValueError('retrieval limit must be a positive integer')
        configure_query_prompt(self.memory.embedding_model,retrieval.get('query_prompt',False))
        if self.adapter:configure_casp_client(self.adapter)
        self.llm=self.memory.llm.client;self.model=name;self._usage=None
        clients=[self.memory.llm.client]
        if self.adapter:clients.append(self.adapter.pipeline.llm.client)
        seen=set()
        for client in clients:
            if id(client) in seen:continue
            seen.add(id(client));self.instrument(client)
    def instrument(self,client):
        create=client.chat.completions.create
        def counted(*args,**kwargs):
            if os.environ.get('CASP_BEMULA_VLLM') == '1':
                # The legacy Transformers server enforced these settings and
                # accepted a custom CASP output limit. vLLM needs standard keys.
                extra=dict(kwargs.get('extra_body') or {})
                limit=extra.pop('casp_max_new_tokens', None)
                # The previous service ignored OpenAI max_tokens entirely and
                # used 10000 unless CASP supplied its own explicit limit.
                kwargs['max_tokens']=limit if limit is not None else kwargs.get('max_tokens',10000)
                kwargs.update(temperature=0.6,top_p=0.95,seed=42)
                extra.update(top_k=20,min_p=0.0)
                extra.setdefault('chat_template_kwargs', {'enable_thinking': False})
                kwargs['extra_body']=extra
            from casp_mem.trace_context import set_request_metadata
            chat = (kwargs.get('extra_body') or {}).get('chat_template_kwargs') or {}
            set_request_metadata({'max_tokens': kwargs.get('max_tokens'), 'thinking': chat.get('enable_thinking')})
            try:response=create(*args,**kwargs)
            except Exception:
                if self._usage is not None:self._usage.append({'output_tokens':None,'status':'error'})
                raise
            usage=getattr(response,'usage',None)
            n=getattr(usage,'completion_tokens',None) if usage is not None else None
            choice=response.choices[0] if getattr(response,'choices',None) else None
            truncated=choice is None or getattr(choice,'finish_reason',None)!='stop'
            if self._usage is not None:
                item={'output_tokens':n if type(n) is int and n>=0 else None}
                content=getattr(getattr(choice,'message',None),'content',None)
                if isinstance(content,str):item['raw_response']=content
                if truncated:item['status']='truncated'
                self._usage.append(item)
            if truncated:
                from casp_mem.errors import IncompleteModelResponse
                from casp_mem.trace_context import current_context
                capture = os.environ.get('HALU_TRUNCATED_SAMPLE')
                content = getattr(getattr(choice, 'message', None), 'content', None)
                if (capture and current_context().get('stage') == 'mem0_action' and
                        getattr(choice, 'finish_reason', None) == 'length' and isinstance(content, str)):
                    try:
                        fd = os.open(capture, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                        with os.fdopen(fd, 'w', encoding='utf8') as out:
                            json.dump({'context': current_context(), 'content': content}, out, ensure_ascii=False)
                    except FileExistsError:
                        pass
                    except OSError as exc:
                        logging.getLogger(__name__).warning('Could not save optional truncated output sample: %s', type(exc).__name__)
                raise IncompleteModelResponse(
                    finish_reason=getattr(choice, 'finish_reason', None), choices_empty=choice is None,
                    input_tokens=getattr(usage, 'prompt_tokens', None), output_tokens=n,
                    max_tokens=kwargs.get('max_tokens'))
            return response
        if os.environ.get('CASP_BEMULA_JSON_RETRY') == '1':
            from scripts.bemula_json_retry import retry_json_response
            def structured(*args,**kwargs):
                is_memory=client is self.memory.llm.client and self._usage is not None
                is_json=isinstance(kwargs.get('response_format'),dict) and kwargs['response_format'].get('type')=='json_object'
                if not (is_memory or is_json):return counted(*args,**kwargs)
                def record(event):
                    path=os.environ.get('BEMULA_JSON_RETRY_LOG')
                    if not path:raise RuntimeError('BEMULA_JSON_RETRY_LOG is required')
                    with open(path,'a',encoding='utf8') as f:
                        f.write(json.dumps({'time':time.time(),'method':self.method,'client':'memory' if is_memory else 'casp',**event},ensure_ascii=False)+'\n')
                        f.flush();os.fsync(f.fileno())
                from casp_mem.trace_context import current_context
                split = bool(getattr(self, 'bemula_split_actions', False) and current_context().get('batch_split_on_length'))
                return retry_json_response(lambda **req:counted(*args,**req),kwargs,record,allow_prefix=not is_memory,split_on_length=split)
            client.chat.completions.create=structured
        else:
            client.chat.completions.create=counted
    def seed(self,old,user_id):self.memory.add(old,user_id=user_id,infer=False)
    def snapshot(self,user_id):
        from qdrant_client import models
        store=self.memory.vector_store
        def collect(client,collection):
            points=[];offset=None
            condition=models.Filter(must=[models.FieldCondition(key='user_id',match=models.MatchValue(value=user_id))])
            while True:
                page,offset=client.scroll(collection_name=collection,scroll_filter=condition,limit=256,offset=offset,with_payload=True,with_vectors=True)
                points.extend(page)
                if offset is None:return points
        snapshots=[(store.client,store.collection_name,collect(store.client,store.collection_name))]
        if self.adapter and self.adapter.multi_anchor:
            anchors=self.adapter.anchors
            snapshots.append((anchors.client,anchors.collection,collect(anchors.client,anchors.collection)))
        return snapshots
    def restore(self,user_id,snapshot):
        from qdrant_client import models
        for client,collection,points in snapshot:
            condition=models.Filter(must=[models.FieldCondition(key='user_id',match=models.MatchValue(value=user_id))])
            client.delete(collection_name=collection,points_selector=models.FilterSelector(filter=condition),wait=True)
            if points:
                client.upsert(collection_name=collection,points=[models.PointStruct(id=p.id,vector=p.vector,payload=p.payload) for p in points],wait=True)
    def read(self,user_id):return self.memory.get_all(user_id=user_id)['results']
    def search(self,question,user_id):
        limit=getattr(self,'retrieval_limit',100)
        return self.adapter.search(question,user_id=user_id,limit=limit) if self.adapter else self.memory.search(question,user_id=user_id,limit=limit)['results']
    def search_update(self,question,user_id):
        return self.adapter.search(question,user_id=user_id,limit=10) if self.adapter else self.memory.search(question,user_id=user_id,limit=10)['results']
    def answer(self,question,hits,max_tokens=256):
        if not isinstance(hits,list):raise ValueError('invalid retrieved hits')
        memories=[x['memory'] for x in hits if isinstance(x,dict) and isinstance(x.get('memory'),str)]
        prompt=('Retrieved memory records (JSON array):\n'+json.dumps(memories,ensure_ascii=False)+'\n\nQuestion: '+question)
        self.last_qa_metadata = None
        response=self.llm.chat.completions.create(model=self.model,temperature=0,max_tokens=max_tokens,
            messages=[{'role':'system','content':'Answer using only retrieved memory records. If unknown or conflicting, say so. Give a concise answer.'},{'role':'user','content':prompt}])
        choice=response.choices[0];answer=choice.message.content
        usage=getattr(response,'usage',None)
        self.last_qa_metadata={'finish_reason':getattr(choice,'finish_reason',None),
                               'input_tokens':getattr(usage,'prompt_tokens',None),
                               'output_tokens':getattr(usage,'completion_tokens',None)}
        if choice.finish_reason!='stop' or not isinstance(answer,str) or not answer.strip():raise ValueError('missing or truncated QA answer')
        return answer.strip()
    def update(self,evidence,user_id):
        from casp_mem.pipeline import Rejected
        from casp_mem.integration.mem0_adapter import PartialBatchError
        class ErrorCapture(logging.Handler):
            def __init__(self):super().__init__(logging.ERROR);self.errors=[]
            def emit(self,record):self.errors.append(record.getMessage())
        handler=ErrorCapture();logger=logging.getLogger('mem0');logger.addHandler(handler)
        self._usage=[]
        try:
            result=self.adapter.add(evidence,user_id=user_id) if self.adapter else self.memory.add(evidence,user_id=user_id)
            if handler.errors:
                completed=result.get('results') if isinstance(result,dict) else None
                raise UpdateFailure('Mem0 logged an update error: '+'; '.join(handler.errors),list(self._usage),completed_actions=completed)
            if not isinstance(result,dict) or not isinstance(result.get('results'),list):
                raise UpdateFailure('invalid update result',list(self._usage))
            events=result.get('results',[]) if isinstance(result,dict) else []
            fallback=self.adapter is not None and result.get('fallback_add') is True
            guarded=fallback or result.get('guard_rejected') is True or (any(isinstance(x,dict) and x.get('event')=='RETAIN' and x.get('reason') for x in events) if isinstance(events,list) else False)
            return {'result':result,'model_calls':list(self._usage),'guard_rejected':bool(guarded) if self.adapter else None, 'fallback_add':fallback}
        except Rejected as exc:
            if not self.adapter:raise
            filtered=getattr(exc,'filtered_invalid_actions',None)
            return {'result':{'results':[],'filtered_invalid_actions':filtered} if filtered else None,'model_calls':list(self._usage),'guard_rejected':True,'error':'Rejected: '+str(exc)}
        except PartialBatchError as exc:
            if self.adapter and isinstance(exc.cause,Rejected):
                return {'result':{'results':exc.completed, **({'filtered_invalid_actions':exc.filtered_invalid_actions} if getattr(exc,'filtered_invalid_actions',None) else {})},'model_calls':list(self._usage),'guard_rejected':True,'error':'Rejected: '+str(exc)}
            raise UpdateFailure(str(exc),list(self._usage),completed_actions=exc.completed,filtered_invalid_actions=getattr(exc,'filtered_invalid_actions',None),action_audit=getattr(exc,'action_audit',None)) from exc
        except UpdateFailure:raise
        except Exception as exc:raise UpdateFailure(str(exc),list(self._usage),filtered_invalid_actions=getattr(exc,'filtered_invalid_actions',None),action_audit=getattr(exc,'action_audit',None)) from exc
        finally:self._usage=None;logger.removeHandler(handler)


from scripts.amem_bridge import AMemBackend
from scripts.memorybank_backend import MemoryBankBackend
from scripts.lightmem_bridge import LightMemBackend
AMemBackend.update_failure_type=UpdateFailure
LightMemBackend.update_failure_type=UpdateFailure
METHODS={'casp':RealBackend,'mem0':RealBackend,'amem':AMemBackend,'memorybank':MemoryBankBackend,'lightmem':LightMemBackend}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--method',required=True,choices=sorted(METHODS))
    parser.add_argument('--dataset',required=True,type=Path)
    parser.add_argument('--config',default=str(ROOT/'config/casp_mem.yaml'),type=Path)
    parser.add_argument('--output-dir',required=True,type=Path)
    args=parser.parse_args()
    from casp_mem.config import load_config
    cfg=load_config(args.config);data=args.dataset.read_bytes();samples=_read(args.dataset)
    spec={'schema_version':1,'method':args.method,'dataset_sha256':hashlib.sha256(data).hexdigest(),
          'config_sha256':hashlib.sha256(json.dumps(cfg,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
          'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'adapter_sha256':hashlib.sha256((ROOT/'casp_mem/integration/mem0_adapter.py').read_bytes()).hexdigest()}
    if args.method=='amem':
        from scripts.amem_bridge import AMEM_ROOT, AMEM_WORKER
        files=[ROOT/'scripts/amem_bridge.py',AMEM_WORKER]+[AMEM_ROOT/'agentic_memory'/name for name in ('memory_system.py','retrievers.py','llm_controller.py')]
        spec['amem_source_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if args.method=='memorybank':
        from scripts.memorybank_backend import ADAPTER_VERSION, UPSTREAM
        files=[ROOT/'scripts/memorybank_backend.py',UPSTREAM/'memory_bank/summarize_memory.py',UPSTREAM/'memory_bank/memory_retrieval/forget_memory.py']
        spec['memorybank_adapter_version']=ADAPTER_VERSION
        spec['memorybank_clock']='same-day-fixed-at-seed'
        spec['memorybank_source_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if args.method=='lightmem':
        from scripts.lightmem_bridge import LIGHTMEM_ROOT, LIGHTMEM_WORKER
        import subprocess
        spec['lightmem_commit']=subprocess.check_output(['git','-C',str(LIGHTMEM_ROOT),'rev-parse','HEAD'],text=True).strip()
        files=[ROOT/'scripts/lightmem_bridge.py',LIGHTMEM_WORKER,LIGHTMEM_ROOT/'src/lightmem/memory/lightmem.py',
               LIGHTMEM_ROOT/'src/lightmem/memory/prompts.py',LIGHTMEM_ROOT/'src/lightmem/memory/utils.py',
               LIGHTMEM_ROOT/'src/lightmem/factory/retriever/embeddingretriever/qdrant.py']
        spec['lightmem_source_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        spec['lightmem_settings']={'pre_compress':True,'messages_use':'user_only','score_threshold':0.8,
                                   'embedding_dimensions':1024,'seed':'one-exact-entry','topic_segment':True}
    if args.method=='amem' and (args.output_dir/'manifest.json').exists():
        from scripts.memorybank_backend import legacy_amem_runner_hash
        legacy_hash=legacy_amem_runner_hash(Path(__file__).read_text(encoding='utf8'))
        saved=json.loads((args.output_dir/'manifest.json').read_text())
        if legacy_hash and saved.get('runner_sha256')==legacy_hash:spec['runner_sha256']=legacy_hash
    # Check manifest before initializing local models or connecting services.
    manifest=args.output_dir/'manifest.json'
    if manifest.exists() and json.loads(manifest.read_text())!=spec:raise ValueError('run manifest differs from current inputs or method')
    instances=[]
    def backend():
        instance=METHODS[args.method](args.method,cfg,args.output_dir)
        instances.append(instance)
        return instance
    try:records=run_dataset(samples,args.method,args.output_dir,backend,spec)
    finally:
        for instance in instances:
            if isinstance(instance,(AMemBackend,MemoryBankBackend,LightMemBackend)):instance.close()
    failed=sum(x['status']!='success' for x in records)
    print(json.dumps({'samples':len(samples),'success':len(records)-failed,'failed':failed,'output':str(args.output_dir/'predictions.jsonl')},ensure_ascii=False))
    if failed:raise SystemExit(1)
if __name__=='__main__':main()
