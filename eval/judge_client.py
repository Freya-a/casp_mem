"""OpenAI-compatible judge and append-only, retryable per-answer cache."""
import hashlib
import json
import os
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit
import ipaddress
import time

from eval.official_judges.longmemeval import PROMPT, PROMPT_VERSION
from eval.official_judges import halumem

class CachedJudge:
    def __init__(self, cache_path, config, transport=None):
        self.path = Path(cache_path)
        self.config = dict(config)
        self.transport = transport or self._request
        self.completed = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            with self.path.open('rb') as f:
                for line in f:
                    try:
                        row = json.loads(line.decode('utf-8'))
                        if isinstance(row,dict) and row.get('status') == 'ok' and type(row.get('value')) is bool:
                            self.completed[row['key']] = row.get('audit',row['value'])
                        elif isinstance(row,dict) and row.get('status') == 'ok' and row.get('kind') == 'halumem_official' and row.get('value') in halumem.LABELS:
                            self.completed[row['key']] = row['value']
                        elif isinstance(row,dict) and row.get('status') == 'ok' and row.get('kind') == 'halumem_update' and row.get('value') in halumem.UPDATE_LABELS:
                            self.completed[row['key']] = row['value']
                        elif isinstance(row,dict) and row.get('status') == 'ok' and row.get('kind') == 'bemula_official' and isinstance(row.get('value'),str):
                            self.completed[row['key']] = row['value']
                    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                        continue

    def _request(self, prompt, max_tokens=None):
        cfg = self.config
        base = cfg.get('base_url') or os.environ.get(cfg.get('base_url_env',''), '')
        model = cfg.get('model') or os.environ.get(cfg.get('model_env',''), '')
        if not base or not model:
            raise ValueError('judge base URL or model is not configured')
        env_name = cfg.get('api_key_env')
        key = cfg.get('api_key') if 'api_key' in cfg else (os.environ.get(env_name, '') if env_name else 'local-only')
        if cfg.get('mode') == 'external' and not key:
            raise ValueError('external judge API key is missing')
        payload = {'model':model,'messages':[{'role':'user','content':prompt}],
                   'temperature':cfg.get('temperature',0),'max_tokens':max_tokens if max_tokens is not None else cfg.get('max_tokens',10)}
        if cfg.get('bemula_deepseek_json'):
            payload['thinking'] = {'type': 'disabled'}
            payload['response_format'] = {'type': 'json_object'}
        req = urllib.request.Request(base.rstrip('/')+'/chat/completions',
             data=json.dumps(payload,ensure_ascii=False).encode(),
             headers={'Content-Type':'application/json','Authorization':'Bearer '+key})
        hostname=urlsplit(base).hostname or ''
        try:
            loopback=ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            loopback=hostname.lower()=='localhost'
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})) if loopback else urllib.request.build_opener()
        with opener.open(req,timeout=cfg.get('timeout_seconds',120)) as response:
            data=json.load(response)
        return data['choices'][0]['message']['content']

    def judge(self, question, answer, response):
        prompt = PROMPT.format(question,answer,response)
        return self.judge_prompt(prompt, PROMPT_VERSION)

    def judge_prompt(self, prompt, prompt_version):
        return self._judge(prompt,prompt_version,structured=False)

    def judge_audit(self, prompt, prompt_version):
        return self._judge(prompt,prompt_version,structured=True)

    def judge_bemula(self, prompt, prompt_version, max_tokens=4096):
        """Cache the upstream JSON response; malformed or failed calls are retryable."""
        from eval.official_judges.bemula_official import parse_response
        cfg = {k:v for k,v in self.config.items() if k != 'api_key'}
        for k in ('base_url','model'):
            if not cfg.get(k) and cfg.get(k+'_env'):
                cfg['resolved_'+k]=os.environ.get(cfg[k+'_env'],'')
        key=hashlib.sha256(json.dumps({'prompt_version':prompt_version,'prompt':prompt,
            'config':cfg,'max_tokens':max_tokens,'kind':'bemula_official'},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if key in self.completed:return self.completed[key]
        try:
            attempts = 3 if self.config.get('bemula_deepseek_json') else 1
            for attempt in range(attempts):
                try:
                    raw=self._request(prompt,max_tokens) if self.transport==self._request else self.transport(prompt)
                    parsed = parse_response(raw)
                    if self.config.get('bemula_deepseek_json') and (
                        parsed.get('verdict') not in ('correct','incorrect') or parsed.get('leakage') not in ('yes','no')):
                        raise ValueError('invalid Bemula judge verdict')
                    break
                except Exception:
                    if attempt + 1 == attempts: raise
                    time.sleep(2 ** attempt)
            self.completed[key]=raw
            row={'key':key,'status':'ok','kind':'bemula_official','value':raw,'prompt_version':prompt_version}
        except Exception as exc:
            raw=None
            row={'key':key,'status':'error','kind':'bemula_official','error_type':type(exc).__name__,'prompt_version':prompt_version}
        with self.path.open('a+b') as f:
            f.seek(0,os.SEEK_END)
            if f.tell():
                f.seek(-1,os.SEEK_END)
                if f.read(1)!=b'\n':f.write(b'\n')
            f.write((json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8'));f.flush();os.fsync(f.fileno())
        return raw

    def judge_halu(self, question, answer, points, response):
        try:
            prompt = halumem.make_prompt(question, answer, points, response)
        except (OSError, ValueError, TypeError, SyntaxError):
            return None
        return self._judge_halu_label(prompt,halumem.VERSION,'halumem_official',halumem.LABELS,'halu_max_tokens')

    def judge_halu_update(self, memories, target, original_memories):
        try:
            prompt=halumem.make_update_prompt(memories,target,original_memories)
        except (OSError, ValueError, TypeError, SyntaxError):
            return None
        return self._judge_halu_label(prompt,halumem.UPDATE_VERSION,'halumem_update',halumem.UPDATE_LABELS,'halu_update_max_tokens')

    def _judge_halu_label(self,prompt,version,kind,labels,max_key):
        cfg = {k:v for k,v in self.config.items() if k != 'api_key'}
        for k in ('base_url','model'):
            if not cfg.get(k) and cfg.get(k+'_env'):
                cfg['resolved_'+k]=os.environ.get(cfg[k+'_env'],'')
        key=hashlib.sha256(json.dumps({'prompt_version':version,'prompt':prompt,'config':cfg,'max_tokens':cfg.get(max_key,1536)},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if key in self.completed:return self.completed[key]
        try:
            raw=self._request(prompt,cfg.get(max_key,1536)) if self.transport==self._request else self.transport(prompt)
            value=halumem.parse(raw,labels)
            if value is None:raise ValueError('invalid HaluMem judge response')
            self.completed[key]=value
            row={'key':key,'status':'ok','kind':kind,'value':value,'prompt_version':version,'raw':raw}
        except Exception as exc:
            value=None
            row={'key':key,'status':'error','kind':kind,'error_type':type(exc).__name__,'prompt_version':version}
        with self.path.open('a+b') as f:
            f.seek(0,os.SEEK_END)
            if f.tell():
                f.seek(-1,os.SEEK_END)
                if f.read(1)!=b'\n': f.write(b'\n')
            f.write((json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8'));f.flush();os.fsync(f.fileno())
        return value

    def _judge(self, prompt, prompt_version, structured):
        # Never persist a secret; resolved endpoint and model must distinguish cache entries.
        cfg = {k:v for k,v in self.config.items() if k != 'api_key'}
        if not cfg.get('base_url') and cfg.get('base_url_env'):
            cfg['resolved_base_url']=os.environ.get(cfg['base_url_env'],'')
        if not cfg.get('model') and cfg.get('model_env'):
            cfg['resolved_model']=os.environ.get(cfg['model_env'],'')
        key=hashlib.sha256(json.dumps({'prompt_version':prompt_version,'prompt':prompt,'config':cfg, **({'format':'audit_json','max_tokens':cfg.get('audit_max_tokens',512)} if structured else {})},
                                      sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if key in self.completed:
            return self.completed[key]
        try:
            raw=self._request(prompt,cfg.get('audit_max_tokens',512)) if structured and self.transport==self._request else self.transport(prompt)
            if structured:
                if not isinstance(raw,str): raise ValueError('judge response is not JSON')
                payload=raw.strip()
                if payload.startswith('```') and payload.endswith('```'):
                    payload=payload.split('\n',1)[1].rsplit('```',1)[0].strip()
                obj=json.loads(payload)
                if not isinstance(obj,dict) or not all(isinstance(obj.get(k),str) and obj[k].strip() for k in ('evidence','reason','verdict')) or obj['verdict'] not in ('yes','no'):
                    raise ValueError('judge response requires evidence, reason and yes/no verdict')
                if 'OUTDATED_FACT_CLEARED:' in prompt:
                    context=json.loads(prompt.rsplit('\nDATA: ',1)[1])
                    if not all(f'[{i}]' in obj['evidence'] for i in range(len(context['database_memories']))):
                        raise ValueError('audit evidence does not cover every numbered memory')
                value={k:obj[k].strip() for k in ('evidence','reason','verdict')}
                row={'key':key,'status':'ok','value':value['verdict']=='yes','audit':value,'prompt_version':prompt_version,'raw':raw}
            else:
                if not isinstance(raw,str) or raw.strip().lower().rstrip('.') not in ('yes','no'):
                    raise ValueError('judge response is not an unambiguous yes/no')
                value=raw.strip().lower().rstrip('.') == 'yes'
                row={'key':key,'status':'ok','value':value,'prompt_version':prompt_version,'raw':raw}
            self.completed[key]=value
        except Exception as exc:
            value=None
            row={'key':key,'status':'error','error_type':type(exc).__name__,'prompt_version':prompt_version}
        # Append immediately, even on failure; failures are retried on the next call.
        with self.path.open('a+b') as f:
            f.seek(0,os.SEEK_END)
            if f.tell():
                f.seek(-1,os.SEEK_END)
                if f.read(1)!=b'\n': f.write(b'\n')
            f.write((json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8'))
            f.flush();os.fsync(f.fileno())
        return value
