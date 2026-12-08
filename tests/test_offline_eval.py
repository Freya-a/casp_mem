import json
from pathlib import Path

from eval.evaluate import evaluate, scope_scores
from eval.judge_client import CachedJudge
from eval.report import generate_reports


def sample(i='s1', typ='A'):
    return {'id':i,'scenario_type':typ,'review_status':'待人工复核',
            'old_memory':'Change me. Keep me.',
            'old_clauses':[{'id':'c1','text':'Change me.','start_char':0,'end_char_exclusive':10},
                           {'id':'c2','text':'Keep me.','start_char':11,'end_char_exclusive':19}],
            'gold_affected_ids':['c1'],
            'gold_invariant_spans':[{'clause_id':'c2','text':'Keep me.','start_char':11,'end_char_exclusive':19}],
            'qa_updated':{'question':'updated?','answer':'new'},
            'qa_invariant':{'question':'invariant?','answer':'yes'}}


def m(metrics, group, key):
    return metrics['groups'][group]['metrics'][key]


def audit_response(verdict,prompt=None):
    evidence='database text'
    if prompt and 'OUTDATED_FACT_CLEARED:' in prompt:
        data=json.loads(prompt.rsplit('\nDATA: ',1)[1])
        evidence='; '.join(data['database_memories']) or 'no memories'
    return json.dumps({'evidence':evidence,'reason':'checked the readback','verdict':verdict})


def test_database_audit_sorts_and_numbers_each_memory_for_all_orders():
    from eval.evaluate import _database_audit
    class Judge:
        def __init__(self):self.prompts=[]
        def judge_audit(self,prompt,version):
            self.prompts.append(prompt)
            return {'evidence':'[0] checked; [1] checked','reason':'inspected','verdict':'no'}
    records=[{'memory':'z old'},{'memory':'a new'}]
    first,second=Judge(),Judge()
    _database_audit(dict(sample(),new_evidence='New fact.'),{'database_readback':records},first)
    _database_audit(dict(sample(),new_evidence='New fact.'),{'database_readback':list(reversed(records))},second)
    assert first.prompts==second.prompts
    data=json.loads(first.prompts[1].split('\nDATA: ',1)[1])
    assert data['database_memories']==['[0] a new','[1] z old']
    assert 'every numbered' in first.prompts[1].lower()


def test_database_audit_does_not_accept_clearing_without_all_numbered_entries():
    from eval.evaluate import _database_audit
    class Judge:
        def judge_audit(self,prompt,version):return {'evidence':'[0] checked','reason':'checked','verdict':'yes'}
    values,_,_=_database_audit(dict(sample(),new_evidence='New fact.'),{'database_readback':[{'memory':'old'},{'memory':'new'}]},Judge())
    assert values['outdated_fact_cleared'] is None


def test_incomplete_numbered_audit_is_retried_instead_of_cached(tmp_path):
    from eval.evaluate import _database_audit
    calls=[]
    def transport(prompt):
        if 'OUTDATED_FACT_CLEARED:' in prompt:
            calls.append(prompt)
            evidence='[0] checked' if len(calls)==1 else '[0] checked; [1] checked'
        else:evidence='checked'
        return json.dumps({'evidence':evidence,'reason':'checked','verdict':'yes'})
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},transport)
    sample_row=dict(sample(),new_evidence='New fact.')
    pred={'database_readback':[{'memory':'old'},{'memory':'new'}]}
    assert _database_audit(sample_row,pred,judge)[0]['outdated_fact_cleared'] is None
    assert _database_audit(sample_row,pred,judge)[0]['outdated_fact_cleared']==1
    assert len(calls)==2


def test_scores_missing_guard_and_efficiency(tmp_path):
    s1=sample(); s2=sample('s2','B'); s3=sample('s3','C')
    predictions=[{'id':'s1','qa_updated':'new','qa_invariant_before':'yes','qa_invariant_after':'no',
                  'updated_memory':'Changed. Keep me.','pred_affected_ids':['c1'],'guard_rejected':False,
                  'model_calls':[{'output_tokens':4},{'completion_tokens':6},{'role':'judge','output_tokens':500}],
                  'elapsed_seconds':2.5},
                 {'id':'s2','qa_updated':'wrong','qa_invariant_before':'no','qa_invariant_after':'yes',
                  'updated_memory':'Changed. Keep me', 'pred_affected_ids':[], 'guard_rejected':True,
                  'model_calls':[{'output_tokens':3},{'output_tokens':None}]}]
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'test'},transport=lambda p: 'yes' if 'Model Response: new' in p or 'Model Response: yes' in p else 'no')
    result=evaluate([s1,s2,s3],predictions,judge)
    assert m(result,'Overall','qa_accuracy')['value']==0.5
    assert m(result,'Overall','qa_accuracy')['n']==2
    assert m(result,'Overall','token_f1')['n']==2
    assert m(result,'Overall','forgetting_rate')['value']==1
    assert m(result,'Overall','forgetting_rate')['n']==1
    assert m(result,'Overall','invariant_span_retention')['value']==0.5
    assert m(result,'Overall','zero_damage_rate')['value']==0.5
    assert m(result,'Overall','scope_f1')['value']==0.5
    assert m(result,'Overall','guard_rejected_rate')['value']==0.5
    assert m(result,'Overall','output_tokens')['value']==10
    assert m(result,'Overall','output_tokens')['n']==1
    assert m(result,'Overall','elapsed_seconds')['value']==2.5
    assert m(result,'Overall','halumem_official_hallucination_rate')['value'] is None
    assert result['groups']['Overall']['sample_count']==3
    assert result['diagnostics']['missing_predictions']==['s3']
    assert result['annotations']['pending_manual_review']==3


def test_scope_empty_unknown_and_misaligned():
    assert scope_scores([],[],[]) == (1,1,1)
    assert scope_scores([],['c1'],['c1']) == (0,0,0)
    assert scope_scores(['c1'],[],['c1']) == (0,0,0)
    assert scope_scores(['bad'],['c1'],['c1']) is None
    assert scope_scores([0],['c1'],['c1']) is None


def test_failed_judge_retries_and_cache_isolated(tmp_path):
    calls=[]
    def transport(prompt):
        calls.append(prompt)
        if len(calls)==1: raise RuntimeError('failed')
        return 'yes'
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'a','temperature':0},transport)
    assert judge.judge('q','a','x') is None
    assert judge.judge('q','a','x') is True
    assert judge.judge('q','a','x') is True
    assert len(calls)==2
    assert len((tmp_path/'cache.jsonl').read_text().splitlines())==2
    judge2=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'b','temperature':0},transport)
    assert judge2.judge('q','a','x') is True
    assert len(calls)==3
    assert CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'a','temperature':1},transport).judge('q','a','x') is True
    assert len(calls)==4
    assert CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'a','temperature':0},transport).judge('q','a','y') is True
    assert len(calls)==5


def test_invalid_answer_and_duplicate_or_unknown_predictions(tmp_path):
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'test'},lambda p:'maybe')
    result=evaluate([sample()],[{'id':'s1','qa_updated':'new','pred_affected_ids':['c9']}, {'id':'s1','qa_updated':'new'}, {'id':'other'}],judge)
    assert m(result,'Overall','qa_accuracy')['n']==0
    assert m(result,'Overall','scope_f1')['n']==0
    assert result['diagnostics']['duplicate_prediction_ids']==['s1']
    assert result['diagnostics']['unknown_prediction_ids']==['other']


def test_report_outputs_valid_counts(tmp_path):
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'test'},lambda p:'yes')
    metrics=evaluate([sample()],[],judge)
    (tmp_path/'run').mkdir();(tmp_path/'run'/'metrics.json').write_text(json.dumps(metrics))
    generate_reports([tmp_path/'run'/'metrics.json'],tmp_path/'out.csv',tmp_path/'out.md')
    assert 'qa_accuracy' in (tmp_path/'out.csv').read_text()
    assert 'n=' in (tmp_path/'out.md').read_text()


def test_cache_recovers_from_truncated_line(tmp_path):
    path=tmp_path/'cache.jsonl'
    path.write_bytes(b'{"key":"incomplete"')
    calls=[]
    judge=CachedJudge(path,{'mode':'mock','model':'a'},lambda p: calls.append(p) or 'yes')
    assert judge.judge('q','a','b') is True
    judge2=CachedJudge(path,{'mode':'mock','model':'a'},lambda p: calls.append(p) or 'no')
    assert judge2.judge('q','a','b') is True
    assert len(calls)==1


def test_before_incorrect_is_not_missing_even_without_after_answer(tmp_path):
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:'no')
    data=evaluate([sample()],[{'id':'s1','qa_invariant_before':'wrong'}],judge)
    entry=m(data,'Overall','forgetting_rate')
    assert entry['n']==0 and entry['n_ineligible_before_incorrect']==1
    assert entry['n_unavailable']==0


def test_numeric_scope_requires_exact_span_mapping(tmp_path):
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:'yes')
    p={'id':'s1','pred_affected_ids':[0], 'pred_clauses':[{'id':0,'start_char':0,'end_char_exclusive':10}]}
    assert m(evaluate([sample()],[p],judge),'Overall','scope_f1')['value']==1
    p['pred_clauses'][0]['end_char_exclusive']=9
    assert m(evaluate([sample()],[p],judge),'Overall','scope_f1')['value'] is None


def test_cache_retries_judge_parse_failure(tmp_path):
    outputs=iter(['unclear','yes'])
    cache=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'test'},lambda p:next(outputs))
    assert cache.judge('q','a','b') is None
    assert cache.judge('q','a','b') is True


def test_missing_span_denominator_is_in_spans(tmp_path):
    s=sample(); s['old_memory']='Change me. Keep me. Preserve me.'
    s['old_clauses'].append({'id':'c3','text':'Preserve me.','start_char':20,'end_char_exclusive':32})
    s['gold_invariant_spans'].append({'clause_id':'c3','text':'Preserve me.','start_char':20,'end_char_exclusive':32})
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:'yes')
    result=evaluate([s],[{'id':'s1'}],judge)
    metric=m(result,'Overall','invariant_span_retention')
    assert metric['n']==0 and metric['n_unavailable']==2


def test_actual_pilot_with_no_predictions_has_no_fabricated_scores(tmp_path):
    source=Path(__file__).parents[1]/'dataset/memory_update_pilot/pilot.jsonl'
    rows=[json.loads(line) for line in source.read_text().splitlines()]
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p: (_ for _ in ()).throw(AssertionError('must not call judge')))
    data=evaluate(rows,[],judge)
    assert data['groups']['Overall']['sample_count']==len(rows)
    assert len(data['diagnostics']['missing_predictions'])==len(rows)
    assert data['annotations']['pending_manual_review']==len(rows)
    assert all(metric['value'] is None and metric['n']==0 for metric in data['groups']['Overall']['metrics'].values())


def test_cache_skips_non_object_json_lines(tmp_path):
    path=tmp_path/'cache'
    path.write_text('[]\nnull\n')
    judge=CachedJudge(path,{'mode':'mock','model':'test'},lambda p:'yes')
    assert judge.judge('q','a','b') is True


def test_openai_compatible_local_request(tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(b'{"choices":[{"message":{"content":"yes"}}]}')
        def log_message(self,*args): pass
    server=HTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        judge=CachedJudge(tmp_path/'cache',{'mode':'local','base_url':f'http://127.0.0.1:{server.server_port}/v1','model':'fake-local'})
        assert judge.judge('question','answer','response') is True
        assert requests[0][0]=='/v1/chat/completions'
        assert requests[0][1]['model']=='fake-local'
        assert 'Model Response: response' in requests[0][1]['messages'][0]['content']
    finally:
        server.shutdown();server.server_close();thread.join()


def test_evaluate_external_judge_requests_are_greedy_even_if_config_enables_sampling(tmp_path, monkeypatch):
    from eval.evaluate import main
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import sys, threading
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(b'{"choices":[{"message":{"content":"yes"}}]}')
        def log_message(self,*args): pass
    server=HTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        annotations=tmp_path/'data.jsonl';annotations.write_text(json.dumps(sample())+'\n')
        predictions=tmp_path/'predictions.jsonl';predictions.write_text(json.dumps({'id':'s1','qa_updated_pred':'new'})+'\n')
        config=tmp_path/'config.yaml';config.write_text('judge_mode: external\njudges:\n  external:\n    mode: external\n    temperature: 0.8\n')
        for key in ('EVAL_JUDGE_BASE_URL','EVAL_JUDGE_MODEL','EVAL_JUDGE_API_KEY'):monkeypatch.delenv(key,raising=False)
        monkeypatch.setattr(sys,'argv',['evaluate','--run-id','test','--dataset',str(annotations),'--predictions',str(predictions),'--config',str(config),'--output-dir',str(tmp_path/'out'),'--judge-base-url',f'http://127.0.0.1:{server.server_port}/v1','--judge-model','Qwen2.5-32B-Instruct-AWQ','--judge-api-key','local-only'])
        main()
        assert requests and all(request['temperature']==0.0 for request in requests)
        metrics=json.loads((tmp_path/'out/metrics.json').read_text())
        assert metrics['inputs']['judge_config']['temperature']==0.0
    finally:
        server.shutdown();server.server_close();thread.join()


def test_missing_annotation_fields_are_reported_unavailable(tmp_path):
    s=sample();s['qa_updated']=None;s['qa_invariant']=None;s['old_clauses']=None;s['gold_affected_ids']=None;s['old_memory']=None
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'test'},lambda p:'yes')
    result=evaluate([s],[{'id':'s1','updated_memory':'something','pred_affected_ids':[]}],judge)
    for key in ('qa_accuracy','forgetting_rate','zero_damage_rate','scope_f1'):
        assert m(result,'Overall',key)['value'] is None


def test_fallback_is_counted_separately_and_not_as_update(tmp_path):
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'yes')
    result=evaluate([sample()],[{'id':'s1','fallback_add':True,'guard_rejected':True,
        'result':{'results':[{'event':'ADD','fallback_add':True}]}}],judge)
    assert result['per_sample'][0]['operation_status']=='fallback_add'
    counts=result['groups']['Overall']['audit_counts']
    assert counts['fallback_add']['count']==1
    assert counts['casp_gate_rejected']['count']==1
    assert counts['update_reported']['count']==0


def test_confirmed_update_requires_changed_readback_and_excludes_rollback(tmp_path):
    rows=[sample('a'),sample('b'),sample('c'),sample('d')]
    initial=[{'id':'seed','memory':'old'}]
    predictions=[
        {'id':'a','initial_database_readback':initial,'database_readback':[{'id':'seed','memory':'new'}],'result':{'results':[{'id':'seed','event':'UPDATE'}]}},
        {'id':'b','initial_database_readback':initial,'database_readback':initial,'result':{'results':[{'id':'seed','event':'UPDATE'}]}},
        {'id':'c','initial_database_readback':initial,'database_readback':initial,'guard_rejected':True,'rollback_applied':True,'result':{'results':[{'id':'seed','event':'UPDATE'}]}},
        {'id':'d','result':{'results':[{'id':'seed','event':'UPDATE'}]}},
    ]
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock'},lambda p:'yes')
    result=evaluate(rows,predictions,judge)
    assert [x['confirmed_update'] for x in result['per_sample']]==[True,False,False,None]
    counts=result['groups']['Overall']['audit_counts']
    assert counts['confirmed_update']=={'count':1,'denominator':4}
    assert counts['confirmed_update_unknown']=={'count':1,'denominator':4}


def test_report_counts_preannotations_per_group(tmp_path):
    import csv
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:'yes')
    a=sample();b=sample('s2','B');b['review_status']='reviewed'
    metrics=evaluate([a,b],[],judge);path=tmp_path/'metrics.json';path.write_text(json.dumps(metrics))
    generate_reports([path],tmp_path/'out.csv',tmp_path/'out.md')
    with (tmp_path/'out.csv').open() as f: rows=list(csv.DictReader(f))
    assert next(r for r in rows if r['group']=='A')['pending_manual_review']=='1'
    assert next(r for r in rows if r['group']=='B')['pending_manual_review']=='0'


def test_database_audit_reads_every_memory_and_preserves_unknown(tmp_path):
    seen=[]
    def transport(prompt):
        seen.append(prompt)
        if 'OUTDATED_FACT_CLEARED' in prompt: return 'maybe'
        return audit_response('yes',prompt)
    s=sample(typ='C'); s['new_evidence']='Change me to something new.'; s['source']={'dataset':'example'}
    p={'sample_id':'s1','status':'success','result':{'results':[{'event':'UPDATE'}]},
       'database_readback':[{'memory':'First memory'}, {'memory':'Second memory'}]}
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'test'},transport)
    result=evaluate([s],[p],judge)
    row=result['per_sample'][0]
    assert row['values']['new_fact_adopted'] == 1
    assert row['values']['outdated_fact_cleared'] is None
    assert row['values']['coexisting_fact_retained'] == 1
    assert row['values']['joint_update_success'] is None
    assert row['values']['qa_accuracy'] is None
    assert all('First memory' in p and 'Second memory' in p for p in seen)
    assert result['groups']['source:example']['metrics']['joint_update_success']['n_unavailable']==1
    assert result['groups']['Overall']['audit_counts']['judge_failure_or_uncertain']['count']==1
    assert result['groups']['Overall']['audit_counts']['judge_failure_or_uncertain']['denominator']==1


def test_database_audit_joint_failure_and_upstream_categories(tmp_path):
    samples=[dict(sample('a'),new_evidence='new'),dict(sample('b'),new_evidence='new'),dict(sample('c'),new_evidence='new')]
    predictions=[{'id':'a','status':'success','result':{'results':[{'event':'ADD'}]},'database_readback':[{'memory':'a'}]},
                 {'id':'b','status':'failed','error':"invalid Mem0 action id '2'",'database_readback':[{'memory':'b'}]},
                 {'id':'c','status':'failed','error':'Rejected: conflicting span unchanged','database_readback':[{'memory':'c'}]}]
    judge=CachedJudge(tmp_path/'cache.jsonl',{'mode':'mock','model':'test'},lambda p:audit_response('no' if 'OUTDATED_FACT_CLEARED' in p else 'yes',p))
    result=evaluate(samples,predictions,judge)
    counts=result['groups']['Overall']['audit_counts']
    assert counts['upstream_no_update_or_invalid_id']=={'count':2,'denominator':3}
    assert counts['upstream_no_update']=={'count':1,'denominator':3}
    assert counts['upstream_invalid_id']=={'count':1,'denominator':3}
    assert counts['casp_gate_rejected']=={'count':1,'denominator':3}
    assert m(result,'Overall','joint_update_success')['value']==0
    assert m(result,'Overall','joint_update_success')['n']==3


def test_logged_mem0_missing_action_id_is_counted_as_invalid_id():
    from eval.evaluate import _operation_status
    error="Mem0 logged an update error: Error processing memory action: {'id': '3', 'text': 'new', 'event': 'UPDATE'}, Error: '3'"
    assert _operation_status({'status':'failed','error':error})=='upstream_invalid_id'
    other="Mem0 logged an update error: Error processing memory action: {'id': '3', 'event': 'UPDATE'}, Error: 'unrelated'"
    assert _operation_status({'status':'failed','error':other})=='unknown'


def test_judge_overrides_and_prediction_path_cli(tmp_path, monkeypatch, capsys):
    from eval.evaluate import main
    import sys, uuid, shutil
    annotations=tmp_path/'annotations.jsonl'; annotations.write_text(json.dumps(sample())+'\n')
    predictions=tmp_path/'predictions.jsonl'; predictions.write_text(json.dumps({'id':'s1'})+'\n')
    config=tmp_path/'config.yaml'; config.write_text('judge_mode: local\njudges:\n  local:\n    mode: local\n    base_url: http://old/v1\n    model: old\n')
    monkeypatch.setenv('EVAL_JUDGE_BASE_URL','https://env.example/v1')
    monkeypatch.setenv('EVAL_JUDGE_MODEL','env-model')
    monkeypatch.setenv('EVAL_JUDGE_API_KEY','secret')
    run_id='test_override_'+uuid.uuid4().hex
    run_dir=Path(__file__).parents[1]/'results'/run_id
    monkeypatch.setattr(sys,'argv',['evaluate','--run-id',run_id,'--dataset',str(annotations),'--predictions',str(predictions),'--config',str(config),'--judge-model','cli-model'])
    try:
        main()
        result=json.loads(Path(json.loads(capsys.readouterr().out)['output']).read_text())
        assert result['inputs']['predictions']==str(predictions)
        assert result['inputs']['judge_resolved_model']=='cli-model'
        assert result['inputs']['judge_config']['base_url']=='https://env.example/v1'
        assert 'secret' not in json.dumps(result)
    finally:
        shutil.rmtree(run_dir,ignore_errors=True)


def test_report_includes_audit_counts_with_denominators(tmp_path):
    import csv
    s=dict(sample(),new_evidence='new')
    p={'id':'s1','status':'success','result':{'results':[{'event':'ADD'}]},'database_readback':[{'memory':'new'}]}
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:audit_response('yes',p))
    metrics=evaluate([s],[p],judge); path=tmp_path/'metrics.json'; path.write_text(json.dumps(metrics))
    generate_reports([path],tmp_path/'out.csv',tmp_path/'out.md')
    with (tmp_path/'out.csv').open() as f: rows=list(csv.DictReader(f))
    row=next(r for r in rows if r['group']=='Overall' and r['metric']=='upstream_no_update_or_invalid_id')
    assert row['value']=='1' and row['n']=='1'
    assert 'upstream_no_update_or_invalid_id' in (tmp_path/'out.md').read_text()


def test_actual_pilot_database_shapes_and_statuses(tmp_path):
    root=Path(__file__).parents[1]
    samples=[json.loads(x) for x in (root/'dataset/memory_update_pilot/pilot.jsonl').read_text().splitlines()]
    predictions=[json.loads(x) for x in (root/'results/e2e_repair_round2_20261202/combined/predictions.jsonl').read_text().splitlines()]
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:audit_response('yes',p))
    result=evaluate(samples,predictions,judge)
    counts=result['groups']['Overall']['audit_counts']
    assert result['groups']['Overall']['sample_count']==11
    assert m(result,'Overall','joint_update_success')['n']==11
    assert m(result,'Overall','qa_accuracy')['n']==0
    assert counts['upstream_no_update_or_invalid_id']['count']==2
    assert counts['casp_gate_rejected']['count']==2
    assert counts['update_reported']['count']==7


def test_qa_prediction_aliases_and_audit_retries_are_cached(tmp_path):
    calls=[]
    def transport(prompt):
        calls.append(prompt)
        if 'OUTDATED_FACT_CLEARED' in prompt and sum('OUTDATED_FACT_CLEARED' in p for p in calls)==1:
            return 'uncertain'
        return audit_response('yes',prompt) if 'database_memories' in prompt else 'yes'
    s=dict(sample(),new_evidence='new')
    p={'id':'s1','qa_updated_pred':'new','qa_invariant_before_pred':'yes','qa_invariant_pred':'yes',
       'database_readback':[{'memory':'changed'},{'memory':'Keep me.'}]}
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},transport)
    first=evaluate([s],[p],judge)
    assert first['per_sample'][0]['values']['qa_accuracy']==1
    assert first['per_sample'][0]['values']['forgetting_rate']==0
    assert first['per_sample'][0]['values']['joint_update_success'] is None
    count=len(calls)
    second=evaluate([s],[p],CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},transport))
    assert second['per_sample'][0]['values']['joint_update_success']==1
    assert len(calls)==count+1


def test_structured_audit_requires_evidence_reason_and_retries_invalid_cache(tmp_path):
    responses=iter(['yes', '{"evidence":"old quote","verdict":"yes"}',
                    '{"evidence":"memory quote","reason":"supports fact","verdict":"yes"}'])
    cache=tmp_path/'cache'
    judge=CachedJudge(cache,{'mode':'mock','model':'x'},lambda p:next(responses))
    assert judge.judge_audit('prompt','v2') is None
    assert judge.judge_audit('prompt','v2') is None
    result=judge.judge_audit('prompt','v2')
    assert result=={'evidence':'memory quote','reason':'supports fact','verdict':'yes'}
    resumed=CachedJudge(cache,{'mode':'mock','model':'x'},lambda p: (_ for _ in ()).throw(AssertionError('cached')))
    assert resumed.judge_audit('prompt','v2')==result
    assert resumed.judge_prompt('prompt','v1') is None


def test_audit_records_evidence_for_each_criterion(tmp_path):
    s=dict(sample(),new_evidence='new')
    p={'id':'s1','database_readback':[{'memory':'new and Keep me.'}]}
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'test'},lambda p:json.dumps({'evidence':('[0] ' if 'OUTDATED_FACT_CLEARED:' in p else '')+'new and Keep me.','reason':'supported','verdict':'yes'}))
    row=evaluate([s],[p],judge)['per_sample'][0]
    assert row['values']['joint_update_success']==1
    assert row['audit_evidence']['new_fact_adopted']['evidence']=='new and Keep me.'
    assert row['audit_evidence']['outdated_fact_cleared']['reason']=='supported'
