from dataclasses import dataclass, field
from casp_mem.segmentation.segmenter import BOUNDARY, SEGMENTATION_VERSION, cached_segment, cache_record, segment
from casp_mem.segmentation.preconditions import annotate
from casp_mem.grounding.seed_detector import detect, related_candidates
from casp_mem.grounding.counterfactual import sensitivities
from casp_mem.grounding.scope_solver import solve
from casp_mem.grounding.scope_reviewer import review, screen, resolve_temporal_shifts, resolve_independent_uncertainty, _require_complete, _validate, _call_with_thinking, _terms
import logging
from casp_mem.errors import GuardViolation, JSONRetriesExhausted
from casp_mem.trace_context import traced_stage, set_stage

logger = logging.getLogger(__name__)
from casp_mem.patching.patch_generator import generate, check_preservation
from casp_mem.patching.assembler import assemble
from casp_mem.guard.fidelity_guard import audit
from casp_mem.schemas import Span, ScopeDecision

class Rejected(Exception):
    def __init__(self, message, *, fallback_safe=False, fallback_on_error=False, error_type=None, stage=None, stages=None):
        super().__init__(message)
        self.fallback_safe = fallback_safe
        self.fallback_on_error = fallback_on_error
        self.error_type = error_type
        self.stage = stage
        self.stages = list(stages or [])


@dataclass
class Result:
    text: str
    patches: list
    anchors: list
    cache: dict
    decisions: list
    stages: list = field(default_factory=list)

class Pipeline:
    def __init__(self, llm, nli, options):
        self.llm, self.nli, self.options = llm, nli, options
        self.review_mode = options.get('scope_review_thinking', 'auto')
        self.ambiguity_low = options.get('scope_ambiguity_low', 0.3)
        self.ambiguity_high = options.get('scope_ambiguity_high', 0.7)
        if self.review_mode not in {'auto', 'always', 'never'}:
            raise ValueError('scope_review_thinking must be auto, always or never')
        if (type(self.ambiguity_low) not in (int, float) or type(self.ambiguity_high) not in (int, float)
                or not 0 <= self.ambiguity_low <= self.ambiguity_high <= 1):
            raise ValueError('invalid scope ambiguity interval')

    def _thinking_for(self, scores, ids):
        if self.review_mode != 'auto':
            return self.review_mode == 'always'
        confidences = getattr(scores, 'confidences', {})
        return any(self.ambiguity_low <= value <= self.ambiguity_high
                   for span_id in ids for value in confidences.get(span_id, [scores[span_id]]))

    @traced_stage('casp_step1')
    def run(self, old, evidence, cache=None, *, forced_seeds=None):
        if not isinstance(old, str) or not old.strip() or not isinstance(evidence, str) or not evidence.strip():
            raise Rejected('old memory and raw evidence are required', stage='input')
        stage = 'step1'
        stages = [stage]
        try:
            if not self.options.get('scope_localization', True):
                if forced_seeds is not None:
                    raise GuardViolation('partial delete requires scope localization')
                spans = [Span(0, 0, len(old))]
                decisions = [ScopeDecision(0, 'ATTR_CONFLICT', 'scope localization disabled')]
                stage = 'patch_check'
                set_stage('casp_step3')
                stages.append(stage)
                patches = generate(self.llm, self.nli, old, evidence, spans, decisions, self.options)
                candidate, locations = assemble(old, spans, patches, set())
                stage = 'step4'
                set_stage('casp_step4')
                stages.append(stage)
                audit(self.nli, old, candidate, evidence, spans, set(), locations,
                      self.options.get('contradiction_threshold', .8),
                      entailment_threshold=self.options.get('entailment_threshold', .5), llm=self.llm, patches=patches)
                if not candidate.strip():
                    raise ValueError('empty candidate requires a confirmed full delete')
                return Result(candidate, patches, [a for p in patches for a in p.anchors] if self.options.get('multi_anchor', True) else [], None, decisions, stages)
            enabled = self.options.get('preconditions', True)
            model = getattr(self.llm, 'annotation_cache_key', None)
            annotation_config = {'schema': 1, 'model': model, 'annotator': type(self.llm).__module__ + '.' + type(self.llm).__qualname__, 'preconditions': enabled, 'boundary': BOUNDARY.pattern, 'boundary_flags': BOUNDARY.flags, 'segmentation_version': SEGMENTATION_VERSION}
            cached = None
            if cache and model and forced_seeds is None:
                try:
                    cached = cached_segment(old, cache, segmenter=lambda _: [], annotation_config=annotation_config)
                except (ValueError, TypeError, AttributeError):
                    pass
            spans = cached if cached is not None else annotate(self.llm, old, segment(old), enabled)
            stage = 'step2'
            set_stage('casp_step2')
            stages.append(stage)
            threshold = self.options.get('contradiction_threshold', .8)
            seeds, scores = detect(self.nli, evidence, old, spans, threshold)
            if forced_seeds is not None:
                forced = set(forced_seeds)
                if not forced or not forced <= {s.id for s in spans}:
                    raise ValueError('invalid forced delete seeds')
                seeds |= forced
            screened = None
            if not seeds and callable(getattr(self.llm, 'screen_candidates', None)):
                candidates = related_candidates(scores, old, evidence, spans, self.options.get('fallback_top_k', 2))
                logger.warning('No hard conflict seed; sending candidates %s for semantic review', sorted(candidates))
                screened = _require_complete(screen(self.llm, old, evidence, spans, candidates,
                                                   thinking=self._thinking_for(scores, candidates),
                                                   escalate_uncertain=self.review_mode == 'auto'))
                screened = resolve_independent_uncertainty(self.llm, old, evidence, spans, screened, scores, thinking=self.review_mode != 'never')
                # A weak NLI score plus a conservative first screen is not
                # conclusive when the evidence discusses the same attribute.
                # Re-review; never convert uncertainty into a conflict by fiat.
                retry = getattr(self.llm, 'repair_candidate_screen', None)
                viable = {'ATTR_CONFLICT', 'CONDITION_SHIFT', 'ADDITIVE'}
                overlap = any(len(_terms(old[s.start:s.end]) & _terms(evidence)) >= 2 for s in spans if s.id in candidates)
                if (callable(retry) and overlap and
                        (any(d.label == 'UNCERTAIN' for d in screened) or not any(d.span_id in candidates and d.label in viable for d in screened))):
                    rows = _call_with_thinking(retry, old, evidence, spans, candidates,
                                               [vars(d) for d in screened],
                                               'Recheck explicit old-to-new changes and preserve unrelated details; retain uncertainty when unsupported.',
                                               thinking=self.review_mode != 'never')
                    screened = _require_complete(_validate(rows, spans, candidates, old, allow_selected_locked=True))
                    screened = resolve_independent_uncertainty(self.llm, old, evidence, spans, screened, scores, thinking=self.review_mode != 'never')
                if any(d.label == 'UNCERTAIN' for d in screened):
                    raise GuardViolation('semantic scope uncertain')
                seeds = {d.span_id for d in screened if d.span_id in candidates and d.label in {'ATTR_CONFLICT', 'CONDITION_SHIFT', 'ADDITIVE'}}
            if not seeds:
                raise GuardViolation('no reliable conflict seed')
            deltas = sensitivities(self.nli, old, evidence, spans, seeds) if self.options.get('counterfactual', True) else {s.id:0.0 for s in spans}
            index = {s.id:i for i,s in enumerate(spans)}
            a = [self.options.get('modification_cost', 0.5)] * len(spans)
            b = [self.options.get('miss_cost', 1.0) * max(scores[s.id], deltas[s.id]) for s in spans]
            weight = self.options.get('dependency_weight', 1.0)
            edges = [(index[s.modifies_id], index[s.id], weight) for s in spans if s.modifies_id is not None]
            selected_idx = solve(a, b, edges, {index[i] for i in seeds}, self.options.get('propagation', 1.0), self.options.get('max_spans', 22))
            selected = {spans[i].id for i in selected_idx}
            fast_decisions = None
            fast_uncertain = False
            thinking = self._thinking_for(scores, selected)
            if (self.options.get('fast_scope_review', False) and not thinking and screened is None and forced_seeds is None
                    and len(spans) == len(selected) == len(seeds) == 1
                    and spans[0].kind == 'ASSERTION' and spans[0].modifies_id is None
                    and scores[spans[0].id] >= self.options.get('fast_scope_threshold', .95)
                    and callable(getattr(self.llm, 'review_fast', None))):
                try:
                    candidate = _require_complete(_validate(self.llm.review_fast(old, evidence, spans, selected), spans, selected, old))
                    if all(d.label == 'ATTR_CONFLICT' for d in candidate):
                        fast_decisions = candidate
                    fast_uncertain = any(d.label == 'UNCERTAIN' for d in candidate)
                except (ValueError, KeyError, TypeError):
                    pass
            if fast_decisions is not None:
                decisions = fast_decisions
            elif screened is not None and all(d.label != 'LOCKED_INVARIANT' for d in screened if d.span_id in selected):
                decisions = screened
            else:
                decisions = _require_complete(review(self.llm, old, evidence, spans, selected,
                                                     thinking=thinking or (fast_uncertain and self.review_mode == 'auto'),
                                                     escalate_uncertain=self.review_mode == 'auto'))
            decisions = resolve_independent_uncertainty(self.llm, old, evidence, spans, decisions, scores, thinking=self.review_mode != 'never')
            if any(d.label == 'UNCERTAIN' for d in decisions):
                raise GuardViolation('semantic scope uncertain')
            decisions = resolve_temporal_shifts(self.llm, old, evidence, spans, decisions, thinking=thinking or (fast_uncertain and self.review_mode == 'auto'))
            stage = 'patch_check'
            set_stage('casp_step3')
            stages.append(stage)
            patches = generate(self.llm, self.nli, old, evidence, spans, decisions, self.options)
            if forced_seeds is not None and any(p.operation != 'PRUNE_OR_ADAPT' or p.op_mode not in {'PRUNE', 'ADAPT'} for p in patches if p.span_id in forced_seeds):
                raise ValueError('partial delete requires a prune or adapt patch')
            locked = {d.span_id for d in decisions if d.label == 'LOCKED_INVARIANT'}
            if forced_seeds is not None and not locked:
                raise ValueError('partial delete has no confirmed retained span')
            candidate, locations = assemble(old, spans, patches, locked)
            # The ablation uses a whitespace-normalized merge, then resegments; it does not guarantee character fidelity.
            # Pruning must never normalize or alter a locked span at a seam.
            hard = self.options.get('hard_lock', True) or any(p.operation == 'PRUNE_OR_ADAPT' and p.op_mode == 'PRUNE' for p in patches)
            free_rewrite = self.options.get('free_rewrite', False)
            if free_rewrite:
                if forced_seeds is not None:
                    raise GuardViolation('partial delete requires hard locking')
                candidate = self.llm.rewrite_memory(old, evidence, candidate, spans, decisions)
                if not isinstance(candidate, str) or not candidate.strip():
                    raise GuardViolation('invalid whole memory rewrite')
                for patch in patches:
                    if patch.operation == 'SPLIT_CONDITION' and any(
                            part not in candidate for part in (patch.old_branch, patch.new_branch, *patch.anchors)):
                        raise GuardViolation('whole memory rewrite lost a protected condition branch or anchor')
                if self.options.get('patch_check', True) and self.options.get('local_audit', True):
                    for span in spans:
                        if span.id not in locked:
                            check_preservation(self.llm, self.nli, old[span.start:span.end], candidate, evidence, span.id)
                # Without exact offsets, audit the full candidate for each retained fact.
                locations = {s.id: (0, len(candidate)) for s in spans}
                hard = False
            elif not hard:
                pieces = []
                for s in spans:
                    a0,b0 = locations[s.id]
                    pieces.append(' '.join(candidate[a0:b0].split()))
                candidate = ' '.join(p for p in pieces if p)
                locations = {}
                cursor = 0
                for s, piece in zip(spans, pieces):
                    if piece:
                        start = candidate.find(piece, cursor)
                        locations[s.id] = (start, start + len(piece)); cursor = start + len(piece)
                    else: locations[s.id] = (cursor, cursor)
            stage = 'step4'
            set_stage('casp_step4')
            stages.append(stage)
            audit(self.nli, old, candidate, evidence, spans, locked, locations, threshold, hard_lock=hard, entailment_threshold=self.options.get('entailment_threshold', .5), local_audit=self.options.get('local_audit', True), llm=self.llm, patches=patches)
            if not candidate.strip():
                raise ValueError('empty candidate requires a confirmed full delete')
            new_cache = None
            if model:
                try:
                    new_cache = cache_record(candidate, annotate(self.llm, candidate, segment(candidate), enabled), annotation_config)
                except JSONRetriesExhausted:
                    raise
                except Exception:
                    new_cache = None
            return Result(candidate, patches, [a for p in patches for a in p.anchors] if self.options.get('multi_anchor', True) else [], new_cache, decisions, stages)
        except JSONRetriesExhausted:
            raise
        except Rejected as exc:
            if exc.stage is None: exc.stage = stage
            if not exc.stages: exc.stages = list(stages)
            raise
        except Exception as e:
            format_error = isinstance(e, (ValueError, KeyError, TypeError)) and not isinstance(e, GuardViolation)
            raise Rejected(str(e), fallback_safe=isinstance(e, GuardViolation) or format_error,
                           fallback_on_error=format_error, error_type=type(e).__name__, stage=stage, stages=stages) from e
