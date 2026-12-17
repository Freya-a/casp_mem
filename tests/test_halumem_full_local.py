import json

from scripts import halumem_full_local as runner


def test_completed_users_survive_restart_and_partial_work_is_discarded(tmp_path):
    complete = tmp_path / 'users' / 'done.json'
    complete.parent.mkdir()
    complete.write_text(json.dumps({'uuid': 'done', 'sessions': []}))
    partial = tmp_path / 'work' / 'partial'
    partial.mkdir(parents=True)
    (partial / 'dirty').write_text('incomplete database')
    calls = []
    def process(user, work):
        calls.append(user['uuid'])
        assert not (work / 'dirty').exists()
        return {'uuid': user['uuid'], 'sessions': []}
    runner.run_users([{'uuid': 'done'}, {'uuid': 'partial'}], tmp_path, process)
    assert calls == ['partial']
    assert json.loads(complete.read_text())['uuid'] == 'done'
    assert json.loads((tmp_path / 'users' / 'partial.json').read_text())['uuid'] == 'partial'


def test_generated_qa_session_is_added_but_omitted_from_scoring():
    source = {'is_generated_qa_session': True, 'dialogue': [{'role': 'user', 'content': 'hi'}], 'memory_points': []}
    result = runner.official_session(source, {'results': []}, 2)
    assert result == {'is_generated_qa_session': True, 'add_dialogue_duration_ms': 2}


def test_metric_validation_rejects_invalid_judgements():
    from scripts import halumem_overnight
    valid = {'overall_score': {'memory_integrity': {}, 'memory_accuracy': {}, 'memory_extraction_f1': 0.1,
                               'memory_update': {}, 'question_answering': {}},
             'memory_integrity_records': [{'memory_integrity_score': 1}],
             'memory_accuracy_records': [{'memory_accuracy_score': 2}],
             'memory_update_records': [{'memory_update_type': 'Correct'}],
             'question_answering_records': [{'result_type': 'Correct'}]}
    halumem_overnight.check_scores(valid)
    valid['question_answering_records'][0]['result_type'] = None
    import pytest
    with pytest.raises(ValueError, match='invalid'):
        halumem_overnight.check_scores(valid)


def test_smoke_selection_requires_actual_memory_update_and_answer():
    import pytest
    user = {'sessions': [{'dialogue': [], 'memory_points': [], 'extracted_memories': [], 'questions': []}]}
    with pytest.raises(ValueError, match='update'):
        runner.select_smoke_examples(user)
