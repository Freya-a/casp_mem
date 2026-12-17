import json
from pathlib import Path
from scripts.halumem_probe_interim import make_preliminary


def test_interim_summary_preserves_official_rates_and_audit(tmp_path):
    (tmp_path/'inference_times.json').write_text(json.dumps({'mem0':{'seconds':60},'casp':{'seconds':120}}))
    overall = {'memory_integrity':{'recall(all)':.8},
               'memory_accuracy':{'weighted_accuracy(all)':.7,'interference_accuracy(all)':.9},
               'memory_update':{'correct_update_memory_ratio(all)':.6,'hallucination_update_memory_ratio(all)':.2,'omission_update_memory_ratio(all)':.1},
               'question_answering':{'correct_qa_ratio(all)':.5,'hallucination_qa_ratio(all)':.1,'omission_qa_ratio(all)':.4}}
    for method in ('mem0','casp'):
        p=tmp_path/method/'official_scoring/results/memzero-probe';p.mkdir(parents=True)
        data={'overall_score':overall,'memory_integrity_records':[{'memory_integrity_score':2}],
              'memory_accuracy_records':[{'memory_accuracy_score':2}],
              'memory_update_records':[{'memory_update_type':'Correct'}],
              'question_answering_records':[{'result_type':'Correct'}]}
        (p/'memzero_eval_stat_result.json').write_text(json.dumps(data))
    c=tmp_path/'casp';(c/'users').mkdir();(c/'work/u').mkdir(parents=True)
    sessions=[{'method_add_result':{'action_audit':{'actions':[{'action':{'event':'UPDATE'},'status':'noop_unchanged'},
               {'action':{'event':'ADD'},'status':'written'}, {'action':{'event':'UPDATE'},'status':'rejected','stage':'step2'}]}}}]
    (c/'users/u.json').write_text(json.dumps({'sessions':sessions}))
    (c/'work/u/scope_review.jsonl').write_text(json.dumps({'thinking':True,'status':'completed'})+'\n')
    out=make_preliminary(tmp_path)
    assert out['comparison']['mem0']['false_memory_resistance']==.9
    assert out['casp_audit']['actions']['proposed_UPDATE']==2
    assert out['casp_audit']['actions']['noop_unchanged']==1
    assert out['casp_audit']['rejected_stages']['step2']==1
    assert out['casp_audit']['thinking_request_ratio']==1
