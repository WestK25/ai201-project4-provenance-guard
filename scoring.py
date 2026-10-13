"""Transparent ensemble arithmetic, separate from detection and persistence."""
import math
from config import WEIGHTS, AI_THRESHOLD, HUMAN_THRESHOLD
from labels import LABELS


def bounded_score(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('A numeric score is required.')
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('Score must be finite and between 0 and 1.')
    return float(value)


def combine(llm: float, structural: float, lexical: float, reasons=()) -> dict:
    scores = {'llm': bounded_score(llm), 'structural': bounded_score(structural),
              'lexical': bounded_score(lexical)}
    likelihood = sum(WEIGHTS[name] * score for name, score in scores.items())
    attribution = ('likely_ai' if likelihood >= AI_THRESHOLD else
                   'likely_human' if likelihood <= HUMAN_THRESHOLD else 'uncertain')
    if reasons:
        attribution = 'uncertain'
    return {'ai_likelihood': likelihood, 'confidence': 2 * abs(likelihood - 0.5),
            'attribution': attribution, 'label': LABELS[attribution],
            'uncertainty_reasons': list(reasons), 'weights': dict(WEIGHTS),
            'llm_score': scores['llm'], 'structural_score': scores['structural'],
            'lexical_score': scores['lexical']}
