"""Pinned local HaluMem official QA prompt and JSON response parsing."""
import ast
import json
import re
from pathlib import Path

LABELS = ('Correct', 'Hallucination', 'Omission')
UPDATE_LABELS = (*LABELS, 'Other')
VERSION = 'halumem-718f16ff-official-qa-json-v1'
UPDATE_VERSION = 'halumem-718f16ff-official-update-json-v1'
UPSTREAM = Path(__file__).resolve().parents[3] / 'mem0_halumem_diagnosis/HaluMem/eval/eval_tools.py'


def template(name='EVALUATION_PROMPT_FOR_QUESTION'):
    # Avoid importing the official module, which also initializes its LLM client.
    for node in ast.parse(UPSTREAM.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError('official HaluMem QA template unavailable')


def make_prompt(question, answer, points, response):
    return template().format(question=question, reference_answer=answer,
                             key_memory_points='\n'.join(points), response=response)


def make_update_prompt(memories, updated_memory, original_memories):
    return template('EVALUATION_PROMPT_FOR_UPDATE_MEMORY').format(
        memories='\n'.join(memories), updated_memory=updated_memory,
        original_memory='\n'.join(original_memories))


def parse(raw, labels=LABELS):
    # Matches llms.py's fenced JSON extraction in the local official checkout.
    match = re.search(r'```json\s*(\{.*?\})\s*```', raw, re.DOTALL) if isinstance(raw, str) else None
    if not match:
        return None
    try:
        result = json.loads(match.group(1))
    except (ValueError, TypeError):
        return None
    label = result.get('evaluation_result') if isinstance(result, dict) else None
    return label if label in labels else None
