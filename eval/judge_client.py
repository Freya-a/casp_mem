"""OpenAI-compatible judge and append-only, retryable per-answer cache."""
import hashlib
import json
import os
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit
import ipaddress

from eval.official_judges.longmemeval import PROMPT, PROMPT_VERSION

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
                            self.completed[row['key']] = row['value']
                    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                        continue

    def _request(self, prompt):
        cfg = self.config
        base = cfg.get('base_url') or os.environ.get(cfg.get('base_url_env',''), '')
        model = cfg.get('model') or os.environ.get(cfg.get('model_env',''), '')
        if not base or not model:
            raise ValueError('judge base URL or model is not configured')
        env_name = cfg.get('api_key_env')
        key = os.environ.get(env_name, '') if env_name else cfg.get('api_key', 'local-only')
        if cfg.get('mode') == 'external' and not key:
            raise ValueError('external judge API key is missing')
        payload = {'model':model,'messages':[{'role':'user','content':prompt}],
                   'temperature':cfg.get('temperature',0),'max_tokens':cfg.get('max_tokens',10)}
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
        # Never persist a secret; resolved endpoint and model must distinguish cache entries.
        cfg = {k:v for k,v in self.config.items() if k != 'api_key'}
        if not cfg.get('base_url') and cfg.get('base_url_env'):
            cfg['resolved_base_url']=os.environ.get(cfg['base_url_env'],'')
        if not cfg.get('model') and cfg.get('model_env'):
            cfg['resolved_model']=os.environ.get(cfg['model_env'],'')
        key=hashlib.sha256(json.dumps({'prompt_version':PROMPT_VERSION,'prompt':prompt,'config':cfg},
                                      sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if key in self.completed:
            return self.completed[key]
        try:
            raw=self.transport(prompt)
            if not isinstance(raw,str) or raw.strip().lower().rstrip('.') not in ('yes','no'):
                raise ValueError('judge response is not an unambiguous yes/no')
            value=raw.strip().lower().rstrip('.') == 'yes'
            row={'key':key,'status':'ok','value':value,'prompt_version':PROMPT_VERSION,'raw':raw}
            self.completed[key]=value
        except Exception as exc:
            value=None
            row={'key':key,'status':'error','error_type':type(exc).__name__,'prompt_version':PROMPT_VERSION}
        # Append immediately, even on failure; failures are retried on the next call.
        with self.path.open('a+b') as f:
            f.seek(0,os.SEEK_END)
            if f.tell():
                f.seek(-1,os.SEEK_END)
                if f.read(1)!=b'\n': f.write(b'\n')
            f.write((json.dumps(row,ensure_ascii=False)+'\n').encode('utf-8'))
            f.flush();os.fsync(f.fileno())
        return value
