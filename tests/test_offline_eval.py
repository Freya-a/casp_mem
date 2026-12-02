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


def test_missing_annotation_fields_are_reported_unavailable(tmp_path):
    s=sample();s['qa_updated']=None;s['qa_invariant']=None;s['old_clauses']=None;s['gold_affected_ids']=None;s['old_memory']=None
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'test'},lambda p:'yes')
    result=evaluate([s],[{'id':'s1','updated_memory':'something','pred_affected_ids':[]}],judge)
    for key in ('qa_accuracy','forgetting_rate','zero_damage_rate','scope_f1'):
        assert m(result,'Overall',key)['value'] is None


def test_report_counts_preannotations_per_group(tmp_path):
    import csv
    judge=CachedJudge(tmp_path/'cache',{'mode':'mock','model':'x'},lambda p:'yes')
    a=sample();b=sample('s2','B');b['review_status']='reviewed'
    metrics=evaluate([a,b],[],judge);path=tmp_path/'metrics.json';path.write_text(json.dumps(metrics))
    generate_reports([path],tmp_path/'out.csv',tmp_path/'out.md')
    with (tmp_path/'out.csv').open() as f: rows=list(csv.DictReader(f))
    assert next(r for r in rows if r['group']=='A')['pending_manual_review']=='1'
    assert next(r for r in rows if r['group']=='B')['pending_manual_review']=='0'
