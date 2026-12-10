"""Subprocess bridge to the separately installed LightMem baseline."""
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LIGHTMEM_ROOT = ROOT.parents[1] / 'external' / 'LightMem'
LIGHTMEM_PYTHON = str(LIGHTMEM_ROOT / '.venv-lightmem' / 'bin' / 'python')
LIGHTMEM_WORKER = ROOT / 'scripts' / 'lightmem_worker.py'


class LightMemBackend:
    update_failure_type = None
    def __init__(self, method, cfg, outdir):
        if method != 'lightmem':
            raise ValueError('invalid method')
        self.models = cfg['models']
        if 'qwen3-4b' in self.models['llm_served_name'].lower().replace('_', '-'):
            raise ValueError('Qwen3-4B service is prohibited for this task')
        self.outdir = Path(outdir)
        self.process = None
        self.user_id = None
        self.log = None

    def close(self):
        if self.process is not None:
            if self.process.stdin:
                self.process.stdin.close()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=15)
            self.process = None
        if self.log:
            self.log.close()
            self.log = None
        self.user_id = None

    def _call(self, op, **kwargs):
        if self.process is None or self.process.poll() is not None:
            raise RuntimeError('LightMem worker is not running; inspect its log')
        try:
            self.process.stdin.write(json.dumps({'op': op, **kwargs}, ensure_ascii=False) + '\n')
            self.process.stdin.flush()
            line = self.process.stdout.readline()
            response = json.loads(line)
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise RuntimeError('invalid or missing LightMem worker response; inspect its log') from exc
        if not isinstance(response, dict) or response.get('ok') is not True:
            message = response.get('error', 'invalid worker response') if isinstance(response, dict) else 'invalid worker response'
            if op == 'update':
                if self.update_failure_type is None: raise RuntimeError(message)
                raise self.update_failure_type(message, response.get('model_calls') if isinstance(response, dict) else None)
            raise RuntimeError(message)
        return response.get('result')

    def _user(self, user_id):
        if user_id != self.user_id:
            raise ValueError('LightMem user isolation mismatch')

    def seed(self, old, user_id):
        self.close()
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', user_id):
            raise ValueError('invalid user id')
        self.user_id = user_id
        directory = self.outdir / 'lightmem_attempts' / user_id
        directory.mkdir(parents=True, exist_ok=False)
        self.log = (directory / 'worker.log').open('a', encoding='utf8')
        env = os.environ.copy()
        env.pop('OPENROUTER_API_KEY', None)
        env.update(CUDA_VISIBLE_DEVICES='', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                   TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='4', NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
                   TIKTOKEN_CACHE_DIR=str(LIGHTMEM_ROOT / '.cache' / 'tiktoken'),
                   PYTHONPATH=str(LIGHTMEM_ROOT / 'src'))
        embedding = Path(self.models['embedding_path'])
        if not embedding.is_absolute(): embedding = ROOT / embedding
        arguments = [str(LIGHTMEM_PYTHON), '-u', str(LIGHTMEM_WORKER), '--db', str(directory / 'qdrant'),
                     '--model', self.models['llm_served_name'], '--url', self.models['llm_service_url'], '--embedding', str(embedding),
                     '--compressor', str(LIGHTMEM_ROOT / 'models' / 'llmlingua-2-bert-base-multilingual-cased-meetingbank')]
        self.process = subprocess.Popen(arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                        text=True, encoding='utf8', env=env)
        return self._call('seed', text=old)

    def read(self, user_id):
        self._user(user_id)
        return self._call('read')

    def search(self, question, user_id):
        self._user(user_id)
        return self._call('search', question=question)

    def search_update(self, question, user_id):
        self._user(user_id)
        return self._call('search', question=question, limit=10)

    def answer(self, question, hits):
        return self._call('answer', question=question, hits=hits)

    def update(self, evidence, user_id):
        self._user(user_id)
        return self._call('update', text=evidence)
