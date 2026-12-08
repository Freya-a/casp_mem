import pytest


def test_only_explicit_casp_limit_changes_server_generation_budget():
    from scripts.casp_server_limits import generation_limit
    assert generation_limit({'max_tokens':256})==10000
    assert generation_limit({'max_tokens':256,'casp_max_new_tokens':1024})==1024


@pytest.mark.parametrize('value',[0,-1,True,'512',10001])
def test_invalid_casp_generation_limit_is_rejected(value):
    from scripts.casp_server_limits import generation_limit
    with pytest.raises(ValueError):generation_limit({'casp_max_new_tokens':value})


def test_server_applies_casp_limit_and_reports_truncation_without_loading_a_model(tmp_path,monkeypatch):
    import contextlib, importlib, json, threading, urllib.request
    from types import SimpleNamespace
    server_module=importlib.import_module('scripts.casp_qwen3_server')
    monkeypatch.setattr(server_module,'LOG',tmp_path/'requests.jsonl')
    monkeypatch.setattr(server_module,'torch',SimpleNamespace(set_num_threads=lambda n:None,manual_seed=lambda n:None,
        cuda=SimpleNamespace(manual_seed_all=lambda n:None),inference_mode=contextlib.nullcontext))
    class Ids:
        shape=(1,1)
        def to(self,device):return self
    class Tokens:
        def __len__(self):return 2
        def __getitem__(self,key):return 3
    class Output:
        def __getitem__(self,key):return Tokens()
    class Tokenizer:
        pad_token_id=0;eos_token_id=99
        def apply_chat_template(self,*a,**kw):return Ids()
        def decode(self,*a,**kw):return '{"ok":true}'
    class Model:
        limit=None
        def generate(self,*a,**kw):self.limit=kw['max_new_tokens'];return Output()
    server=server_module.HTTPServer(('127.0.0.1',0),server_module.Handler)
    server.tokenizer=Tokenizer();server.model=Model()
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        body=json.dumps({'model':'Qwen3-8B-local','messages':[{'role':'user','content':'x'}], 'casp_max_new_tokens':2}).encode()
        request=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/v1/chat/completions',data=body,headers={'Content-Type':'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as response:data=json.load(response)
        assert server.model.limit==2 and data['choices'][0]['finish_reason']=='length'
    finally:server.shutdown();server.server_close();thread.join()


def test_runtime_metadata_records_configured_attention_backend_and_cuda_flags():
    from types import SimpleNamespace
    from scripts.casp_qwen3_server import runtime_metadata
    cuda=SimpleNamespace(get_device_name=lambda i:'test GPU',flash_sdp_enabled=lambda:True,
        mem_efficient_sdp_enabled=lambda:False,math_sdp_enabled=lambda:True)
    torch=SimpleNamespace(__version__='test',version=SimpleNamespace(cuda='test-cuda'),
                          cuda=cuda,backends=SimpleNamespace(cuda=cuda),get_num_threads=lambda:4)
    model=SimpleNamespace(config=SimpleNamespace(_attn_implementation='sdpa'))
    result=runtime_metadata(model,torch,'test-transformers')
    assert result['attention_implementation']=='sdpa'
    assert result['flash_sdp_enabled'] is True and result['memory_efficient_sdp_enabled'] is False
    assert result['gpu_name']=='test GPU' and result['torch_threads']==4
