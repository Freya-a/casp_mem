"""Regression checks for the five invariant questions previously leaking names."""
import json
from pathlib import Path

DATASET = Path(__file__).resolve().parents[1] / 'dataset/memory_update_72/benchmark.jsonl'
IDS = {'halu-14-005-000', 'halu-09-024-000', 'halu-14-044-000',
       'halu-06-034-000', 'halu-04-053-000'}


def test_repaired_invariant_questions_hide_answer_and_remain_supported():
    rows = [json.loads(line) for line in DATASET.read_text(encoding='utf-8').splitlines() if line.strip()]
    selected = [row for row in rows if row['id'] in IDS]
    assert {row['id'] for row in selected} == IDS and len(selected) == len(IDS)
    for row in selected:
        question = row['qa_invariant']['question']
        answer = row['qa_invariant']['answer']
        assert answer.casefold() not in question.casefold()
        assert any(answer.casefold() in span['text'].casefold()
                   and span['clause_id'] not in row['gold_affected_ids']
                   and row['old_memory'][span['start_char']:span['end_char_exclusive']] == span['text']
                   for span in row['gold_invariant_spans'])
