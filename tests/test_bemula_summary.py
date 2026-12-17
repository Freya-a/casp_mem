
def test_action_summary_counts_success_skips_stages_and_unprocessed():
    from scripts.bemula_summary import summarize_actions
    records=[{'action_audit':{'actions':[
        {'action':{'event':'ADD'},'status':'written','stage':'complete'},
        {'action':{'event':'ADD'},'status':'skipped_dependent','stage':'independence'},
        {'action':{'event':'UPDATE'},'status':'rejected','stage':'step2'},
        {'action':{'event':'DELETE'},'status':'rejected','stage':'delete_guard'},
        {'action':{'event':'UPDATE'},'status':'pending'},
    ]}}]
    counts=summarize_actions(records)
    assert counts['ADD']['written']==1 and counts['ADD']['skipped']==1
    assert counts['UPDATE']['skipped']==2 and counts['UPDATE']['stages']['step2']==1
    assert counts['UPDATE']['unprocessed']==1
    assert counts['DELETE']['skipped']==1 and counts['DELETE']['stages']['delete_guard']==1
