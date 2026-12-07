"""Exercise batch runner outputs through the real evaluator with no network."""
import json
from scripts.run_benchmark import run_dataset
from eval.evaluate import evaluate
from eval.judge_client import CachedJudge


def sample(sid, dataset):
    return {'id':sid,'scenario_type':'A','old_memory':'Old fact. Keep fact.','new_evidence':'New fact.',
            'source':{'dataset':dataset,'original_question_type':'knowledge-update',
                      'official_qa':{'question':'Original?','answer':'official',
                       'evidence':[{'memory_content':'point'}] if dataset=='HaluMem-Medium' else None,
                       'key_memory_points':['point'] if dataset=='HaluMem-Medium' else None}},
            'old_clauses':[{'id':'c1','text':'Old fact.','start_char':0,'end_char_exclusive':9},
                           {'id':'c2','text':'Keep fact.','start_char':10,'end_char_exclusive':20}],
            'gold_affected_ids':['c1'],
            'gold_invariant_spans':[{'clause_id':'c2','text':'Keep fact.','start_char':10,'end_char_exclusive':20}],
            'qa_updated':{'question':'Updated?','answer':'new'},'qa_invariant':{'question':'Invariant?','answer':'keep'}}


class MemoryBackend:
    def __init__(self):self.users={}
    def seed(self,text,uid):self.users[uid]=[{'id':'seed','memory':text}]
    def read(self,uid):return self.users[uid]
    def search(self,question,uid):return self.users[uid]
    def answer(self,question,hits):return {'Updated?':'new','Invariant?':'keep','Original?':'official'}[question]
    def update(self,evidence,uid):
        self.users[uid]=[{'id':'seed','memory':'New fact. Keep fact.'}]
        return {'result':{'results':[{'event':'UPDATE','id':'seed','patches':[{'span_id':0}]}]},
                'model_calls':[{'output_tokens':4},{'output_tokens':6}],'guard_rejected':False}


def test_runner_predictions_feed_real_evaluator_for_both_sources(tmp_path):
    samples=[sample('l','LongMemEval'),sample('h','HaluMem-Medium')]
    predictions=run_dataset(samples,'casp',tmp_path/'run',MemoryBackend(),
                            {'dataset_sha256':'mock','method':'casp','config_sha256':'mock'})
    def judge_response(prompt):
        if '# Information for Evaluation' in prompt:return '```json\n{"evaluation_result":"Correct"}\n```'
        if 'database_memories' in prompt:return json.dumps({'evidence':'[0] Keep fact.','reason':'mock','verdict':'yes'})
        return 'yes'
    result=evaluate(samples,predictions,CachedJudge(tmp_path/'judge_cache',{'mode':'mock'},judge_response))
    metrics=result['groups']['Overall']['metrics']
    for name in ('qa_accuracy','forgetting_rate','invariant_span_retention','zero_damage_rate','scope_f1',
                 'joint_update_success','output_tokens','elapsed_seconds'):
        assert metrics[name]['n']==2 and metrics[name]['n_unavailable']==0,(name,metrics[name])
    assert metrics['output_tokens']['value']==10
    assert metrics['scope_f1']['value']==1
    assert metrics['longmemeval_official_qa_accuracy']['n']==1
    h=result['groups']['source:HaluMem-Medium']['metrics']['halumem_official_correct_rate']
    assert h['value_valid']==h['value_all']==1 and h['n']==h['n_all']==1
    assert len({p['user_id'] for p in predictions})==2


def test_current_benchmark_uses_isolated_mock_runs_for_both_methods(tmp_path):
    from pathlib import Path
    dataset=Path(__file__).resolve().parents[1]/'dataset/memory_update_72/benchmark.jsonl'
    samples=[json.loads(line) for line in dataset.read_text(encoding='utf8').splitlines() if line.strip()]
    class StaticBackend:
        def __init__(self):self.users={};self.searches=[]
        def seed(self,text,uid):
            assert uid not in self.users
            self.users[uid]=[{'id':'seed','memory':text}]
        def read(self,uid):return self.users[uid]
        def search(self,question,uid):self.searches.append((question,uid));return self.users[uid]
        def answer(self,question,hits):return 'synthetic response'
        def update(self,evidence,uid):
            self.users[uid]=[{'id':'seed','memory':self.users[uid][0]['memory']+' '+evidence}]
            return {'result':{'results':[{'event':'UPDATE','id':'seed','patches':[{'span_id':0}]}]},
                    'model_calls':[{'output_tokens':3},{'output_tokens':2}],'guard_rejected':False}
    def fake_judge(prompt):
        if '# Information for Evaluation' in prompt:return '```json\n{"evaluation_result":"Correct"}\n```'
        if 'database_memories' in prompt:return json.dumps({'evidence':'[0] mock','reason':'mock','verdict':'yes'})
        return 'yes'
    assert len(samples)>=72
    for method in ('casp','mem0'):
        backend=StaticBackend()
        preds=run_dataset(samples,method,tmp_path/method,backend,{'method':method,'dataset_sha256':'static','config_sha256':'static'})
        assert len(preds)==len(samples) and all(p['status']=='success' for p in preds)
        assert len({p['user_id'] for p in preds})==len(samples)
        assert len(backend.searches)==4*len(samples)  # before, updated, invariant, official
        metrics=evaluate(samples,preds,CachedJudge(tmp_path/(method+'-cache'),{'mode':'mock'},fake_judge))['groups']['Overall']['metrics']
        for name in ('qa_accuracy','forgetting_rate','invariant_span_retention','zero_damage_rate',
                     'joint_update_success','output_tokens','elapsed_seconds'):
            assert metrics[name]['n']>=len(samples) and metrics[name]['n_unavailable']==0,(method,name,metrics[name])
        assert metrics['output_tokens']['value']==5
        assert metrics['halumem_official_correct_rate']['n_all']==sum(x['source']['dataset']=='HaluMem-Medium' for x in samples)
