import json,os,time,uuid,traceback
import sys
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from scripts.casp_server_limits import generation_limit
LOG=Path(os.environ.get('CASP_SERVER_LOG', str(ROOT/'results/casp_server_requests.jsonl')))
torch=None

def runtime_metadata(model,torch_module,transformers_version):
 cuda=torch_module.backends.cuda
 return {'attention_implementation':getattr(model.config,'_attn_implementation',None),
         'flash_sdp_enabled':cuda.flash_sdp_enabled(),
         'memory_efficient_sdp_enabled':cuda.mem_efficient_sdp_enabled(),
         'math_sdp_enabled':cuda.math_sdp_enabled(),
         'gpu_name':torch_module.cuda.get_device_name(0),'torch_threads':torch_module.get_num_threads(),
         'torch_version':torch_module.__version__,'torch_cuda_version':torch_module.version.cuda,
         'transformers_version':transformers_version}

class Handler(BaseHTTPRequestHandler):
 def reply(self,status,data):
  raw=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
 def do_GET(self):
  if self.path=='/v1/models': return self.reply(200,{'object':'list','data':[{'id':'Qwen3-8B-local','object':'model','owned_by':'local'}]})
  return self.reply(404,{'error':{'message':'not found'}})
 def do_POST(self):
  start=time.time(); log={'time':start}
  try:
   if self.path!='/v1/chat/completions': raise ValueError('unknown route')
   req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
   if req.get('model')!='Qwen3-8B-local' or req.get('stream'): raise ValueError('unsupported request')
   thinking=req.get('chat_template_kwargs',{}).get('enable_thinking',False)
   ids=self.server.tokenizer.apply_chat_template(req['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=thinking,return_tensors='pt')
   if hasattr(ids,'keys'): ids=ids['input_ids']
   ids=ids.to('cuda'); max_new=generation_limit(req)
   if ids.shape[-1]+max_new>16384: raise ValueError('prompt plus output exceeds context 16384')
   torch.manual_seed(42); torch.cuda.manual_seed_all(42)
   with torch.inference_mode():
    out=self.server.model.generate(ids,max_new_tokens=max_new,do_sample=True,temperature=.6,top_p=.95,top_k=20,min_p=0.,pad_token_id=self.server.tokenizer.pad_token_id)
   gen=out[0,ids.shape[-1]:]; text=self.server.tokenizer.decode(gen,skip_special_tokens=True)
   finish='length' if len(gen)>=max_new and int(gen[-1]) not in (self.server.tokenizer.eos_token_id,) else 'stop'
   log.update(prompt_tokens=int(ids.shape[-1]),completion_tokens=len(gen),finish_reason=finish,seconds=round(time.time()-start,2),requested_thinking=req.get('chat_template_kwargs'),enforced_thinking=thinking,contains_think_close='</think>' in text)
   if thinking:
    if '</think>' not in text:
     if finish!='length': raise ValueError(f'missing </think>; finish_reason={finish}; generated_tokens={len(gen)}')
     reasoning,content=text.removeprefix('<think>').strip(),''
    else:
     reasoning,content=text.split('</think>',1); reasoning=reasoning.removeprefix('<think>').strip(); content=content.strip()
     if not reasoning or (not content and finish!='length'): raise ValueError('missing reasoning or final content')
   else:
    reasoning=''; content=text.strip()
    if '</think>' in content: content=content.split('</think>',1)[1].strip()
    if not content: raise ValueError('missing final content')
   log.update(reasoning_chars=len(reasoning),final_chars=len(content))
   self.reply(200,{'id':'chatcmpl-'+uuid.uuid4().hex,'object':'chat.completion','created':int(time.time()),'model':'Qwen3-8B-local','choices':[{'index':0,'message':{'role':'assistant','content':content,'reasoning_content':reasoning},'finish_reason':finish}],'usage':{'prompt_tokens':int(ids.shape[-1]),'completion_tokens':len(gen),'total_tokens':int(ids.shape[-1])+len(gen)}})
  except Exception as e:
   log['error']=f'{type(e).__name__}: {e}'; traceback.print_exc(); self.reply(400,{'error':{'message':str(e),'type':'local_inference_error'}})
  finally:
   with LOG.open('a') as f: f.write(json.dumps(log,ensure_ascii=False)+'\n')
def main():
 global torch
 os.environ['HF_HUB_OFFLINE']='1'
 os.environ['TRANSFORMERS_OFFLINE']='1'
 os.environ['TOKENIZERS_PARALLELISM']='false'
 import torch as torch_module
 import transformers
 from transformers import AutoTokenizer,AutoModelForCausalLM
 torch=torch_module
 torch.set_num_threads(4)
 LOG.parent.mkdir(parents=True,exist_ok=True)
 print('Loading model',flush=True)
 tok=AutoTokenizer.from_pretrained(ROOT/'model/Qwen3-8B',local_files_only=True)
 model=AutoModelForCausalLM.from_pretrained(ROOT/'model/Qwen3-8B',dtype=torch.bfloat16,local_files_only=True).to('cuda').eval()
 print('RUNTIME_METADATA '+json.dumps(runtime_metadata(model,torch,transformers.__version__),ensure_ascii=False),flush=True)
 server=HTTPServer(('127.0.0.1',18888),Handler); server.tokenizer=tok; server.model=model
 print('READY 127.0.0.1:18888',flush=True); server.serve_forever()

if __name__=='__main__':main()
