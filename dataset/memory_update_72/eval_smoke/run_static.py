#!/usr/bin/env python3
"""Offline fake-judge integration smoke test on the real 72-row benchmark.

Predictions and judgments are synthetic and contain no measured model results.
The HTTP server listens only on localhost; no external API or model is used.
"""
import json,subprocess,sys,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[2]
DATA=HERE.parent/'benchmark.jsonl'
OUT=HERE/'results'

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  prompt=body['messages'][0]['content']
  if '# Information for Evaluation' in prompt:
   label='Hallucination' if 'SIM_HALLUCINATION' in prompt else 'Omission' if 'SIM_OMISSION' in prompt else 'Correct'
   answer='```json\n'+json.dumps({'evaluation_result':label})+'\n```'
  elif 'database_memories' in prompt:
   answer=json.dumps({'evidence':'synthetic evidence','reason':'synthetic result','verdict':'yes'})
  else:answer='yes'
  raw=json.dumps({'choices':[{'message':{'content':answer}}]}).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

def main():
 rows=[json.loads(x) for x in DATA.open(encoding='utf8') if x.strip()];predictions=[]
 for i,row in enumerate(rows):
  pred={'id':row['id'],'qa_updated_pred':row['qa_updated']['answer'],
   'qa_invariant_before_pred':row['qa_invariant']['answer'],'qa_invariant_pred':row['qa_invariant']['answer'],
   'official_qa_pred':('SIM_CORRECT','SIM_HALLUCINATION','SIM_OMISSION')[i%3],
   'updated_memory':' '.join(span['text'] for span in row['gold_invariant_spans']),
   'pred_affected_ids':row['gold_affected_ids'],'guard_rejected':False,
   'model_calls':[{'purpose':'update','output_tokens':10}],'elapsed_seconds':1.0,
   'database_readback':[{'memory':row['new_evidence']+' '+' '.join(span['text'] for span in row['gold_invariant_spans'])}]}
  predictions.append(pred)
 HERE.mkdir(exist_ok=True);pred=HERE/'predictions.synthetic.jsonl'
 pred.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in predictions),encoding='utf8')
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 try:
  command=[sys.executable,str(PROJECT/'eval/evaluate.py'),'--run-id','static-smoke','--dataset',str(DATA),'--predictions',str(pred),'--output-dir',str(OUT),'--judge-mode','external','--judge-base-url',f'http://127.0.0.1:{server.server_port}/v1','--judge-model','static-fake','--judge-api-key','static-fake']
  subprocess.run(command,cwd=PROJECT,check=True)
 finally:server.shutdown();server.server_close()
 result=json.loads((OUT/'metrics.json').read_text())
 assert len(rows)==72 and result['groups']['Overall']['sample_count']==72
 for name,m in result['groups']['Overall']['metrics'].items():
  assert m['n']>0 and m['n_unavailable']==0,(name,m)
 halu=result['groups']['source:HaluMem-Medium']['metrics']
 assert all(halu[k]['n_all']==36 and halu[k]['n']==36 for k in ('halumem_official_correct_rate','halumem_official_hallucination_rate','halumem_official_omission_rate'))
 assert result['groups']['source:LongMemEval']['metrics']['longmemeval_official_qa_accuracy']['n']==36
 print('STATIC SMOKE PASSED: 72 samples, all applicable metrics have valid results; 36 LongMemEval, 36 HaluMem. Synthetic data only.')
if __name__=='__main__':main()
