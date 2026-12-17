"""Summarize official HaluMem results and CASP audit records."""
import collections
import json
from pathlib import Path
import sys

METHODS = ('mem0', 'casp', 'amem', 'lightmem', 'memorybank')


def summarize(root):
    root = Path(root)
    timing = json.loads((root / 'inference_times.json').read_text())
    comparison = {}
    for method in METHODS:
        out = root / method
        path = out / 'official_scoring/results/memzero-probe/memzero_eval_stat_result.json'
        result = json.loads(path.read_text())
        overall = result['overall_score']
        comparison[method] = {
            'extraction_recall': overall['memory_integrity']['recall(all)'],
            'extraction_accuracy': overall['memory_accuracy']['weighted_accuracy(all)'],
            'false_memory_resistance': overall['memory_accuracy']['interference_accuracy(all)'],
            'update_correct': overall['memory_update']['correct_update_memory_ratio(all)'],
            'update_hallucination': overall['memory_update']['hallucination_update_memory_ratio(all)'],
            'update_omission': overall['memory_update']['omission_update_memory_ratio(all)'],
            'qa_correct': overall['question_answering']['correct_qa_ratio(all)'],
            'qa_hallucination': overall['question_answering']['hallucination_qa_ratio(all)'],
            'qa_omission': overall['question_answering']['omission_qa_ratio(all)'],
            'inference_seconds': timing[method]['seconds'],
            'official_counts': {'extraction': len(result['memory_integrity_records']),
                                'accuracy': len(result['memory_accuracy_records']),
                                'updating': len(result['memory_update_records']),
                                'qa': len(result['question_answering_records'])}}
    casp = root/'casp'
    user = json.loads(next((casp/'users').glob('*.json')).read_text())
    proposed, written, rejected = collections.Counter(), collections.Counter(), collections.Counter()
    noops = 0
    for session in user['sessions']:
        audit = session.get('method_add_result', {}).get('action_audit') or {}
        for entry in audit.get('actions', []):
            action = entry.get('action', {})
            event = action.get('event')
            if event in ('ADD', 'UPDATE', 'DELETE'):
                proposed[event] += 1
                if entry.get('status') == 'written': written[event] += 1
            if entry.get('status') == 'noop_unchanged': noops += 1
            if entry.get('status') == 'rejected': rejected[entry.get('stage', 'unknown')] += 1
    reviews = []
    for path in (casp/'work').glob('*/scope_review.jsonl'):
        reviews.extend(json.loads(line) for line in path.read_text().splitlines() if line.strip())
    review_sessions = {x.get('session') for x in reviews if x.get('session') is not None}
    thinking_sessions = {x.get('session') for x in reviews if x.get('session') is not None and x.get('thinking')}
    stats = {'proposed_actions': dict(proposed), 'written_actions': dict(written),
             'noop_unchanged': noops, 'rejected_stages': dict(rejected),
             'semantic_review_requests': len(reviews), 'thinking_requests': sum(x.get('thinking') is True for x in reviews),
             'thinking_request_ratio': sum(x.get('thinking') is True for x in reviews)/len(reviews) if reviews else None,
             'sessions_with_review': len(review_sessions), 'sessions_with_thinking': len(thinking_sessions),
             'thinking_session_ratio': len(thinking_sessions)/len(review_sessions) if review_sessions else None,
             'skipped_sessions': sum(bool(s.get('skipped_inference_error')) for s in user['sessions'])}
    result = {'comparison': comparison, 'casp_audit': stats,
              'note': 'Rates use official all denominators; FMR is interference_accuracy(all). Audit counts final executed action proposals.'}
    (root/'comparison.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    return result


if __name__ == '__main__':
    print(json.dumps(summarize(sys.argv[1]), ensure_ascii=False, indent=2))
