"""Exercise both live Step 2 review modes without running a probe."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from casp_mem.clients.llm_client import QwenClient
from casp_mem.grounding.scope_reviewer import _validate
from casp_mem.grounding.seed_detector import ConflictScores
from casp_mem.pipeline import Pipeline
from casp_mem.schemas import Span

client = QwenClient('http://127.0.0.1:18888/v1', 'Qwen3-8B-local', timeout=50, max_output_tokens=768)
# vLLM uses the standard max_tokens field.
original = client.client.chat.completions.create
def vllm(*args, **kwargs):
    extra = dict(kwargs.get('extra_body') or {})
    kwargs['max_tokens'] = extra.pop('casp_max_new_tokens', 768)
    kwargs['extra_body'] = extra
    return original(*args, **kwargs)
client.client.chat.completions.create = vllm
span = [Span(0, 0, len('Likes tea.'))]
pipeline = Pipeline(client, None, {'scope_review_thinking':'auto'})
for confidence in (.99, .5):
    scores = ConflictScores()
    scores[0] = confidence
    scores.confidences[0] = [confidence]
    thinking = pipeline._thinking_for(scores, {0})
    rows = client.review('Likes tea.', 'Likes coffee.', span, {0}, thinking=thinking)
    _validate(rows, span, {0}, 'Likes tea.', allow_selected_locked=True)
    print({'confidence': confidence, 'thinking': thinking, 'decisions': rows}, flush=True)
client.client.close()
