#!/usr/bin/env python3
"""Check all four official per-item judge outputs on real smoke predictions."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'mem0_halumem_diagnosis/HaluMem/eval'))
os.environ.update(OPENAI_API_KEY='local-only', OPENAI_BASE_URL='http://127.0.0.1:18888/v1',
                  OPENAI_MODEL='Qwen3-8B-local', OPENAI_TEMPERATURE='0.6', OPENAI_MAX_TOKENS='4096',
                  OPENAI_TIMEOUT='600', RETRY_TIMES='2', WAIT_TIME_LOWER='1', WAIT_TIME_UPPER='3')
from scripts.halumem_full_local import select_smoke_examples, atomic_json
from eval_tools import (evaluation_for_memory_integrity, evaluation_for_memory_accuracy,
                        evaluation_for_update_memory, evaluation_for_question)


def main():
    run = Path(sys.argv[1])
    users = list((run / 'users').glob('*.json'))
    if len(users) != 1:
        raise ValueError('Smoke test must contain one completed user')
    user = json.loads(users[0].read_text())
    session, update, qa = select_smoke_examples(user)
    memories = '\n'.join(session['extracted_memories'])
    points = '\n'.join(p['memory_content'] for p in session['memory_points'] if p['memory_source'] != 'interference')
    dialogue = '\n'.join(f"[{turn['timestamp']}]{turn['role']}: {turn['content']}" for turn in session['dialogue'])
    results = {}
    results['memory_integrity'] = evaluation_for_memory_integrity(memories, session['memory_points'][0]['memory_content'])
    if str(results['memory_integrity'].get('score')) not in ('0', '1', '2'):
        raise ValueError('Invalid memory integrity score')
    results['memory_accuracy'] = evaluation_for_memory_accuracy(dialogue, points, session['extracted_memories'][0])
    if (str(results['memory_accuracy'].get('accuracy_score')) not in ('0', '1', '2') or
            str(results['memory_accuracy'].get('is_included_in_golden_memories')).lower() not in ('true', 'false')):
        raise ValueError('Invalid memory accuracy score')
    results['memory_update'] = evaluation_for_update_memory('\n'.join(update['memories_from_system']), update['memory_content'], '\n'.join(update['original_memories']))
    if results['memory_update'].get('evaluation_result') not in ('Correct', 'Hallucination', 'Omission', 'Other'):
        raise ValueError('Invalid update score')
    results['question_answering'] = evaluation_for_question(qa['question'], qa['answer'], '\n'.join(p['memory_content'] for p in qa['evidence']), qa['system_response'])
    if results['question_answering'].get('evaluation_result') not in ('Correct', 'Hallucination', 'Omission'):
        raise ValueError('Invalid QA score')
    atomic_json(run / 'official_smoke_judgements.json', results)
    print('Official item-level smoke judgements validated for extraction, updating and QA', flush=True)


if __name__ == '__main__':
    main()
