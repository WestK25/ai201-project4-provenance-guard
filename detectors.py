"""Three inspectable style heuristics; none proves authorship."""
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path
from groq import Groq, GroqError
from scoring import bounded_score

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
MARKERS = ('furthermore', 'moreover', 'in conclusion', 'it is important to note',
           'additionally', 'in summary', 'ultimately', 'in today', 'paradigm shift',
           'equally essential', 'transformative', 'stakeholders')


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def clip(value: float) -> float:
    return max(0.0, min(1.0, value))


def structural_signal(text: str) -> dict:
    sentences = [words(s) for s in re.split(r'[.!?]+(?:\s+|$)|[\r\n]+', text) if words(s)]
    lengths = [len(s) for s in sentences]
    mean = statistics.mean(lengths) if lengths else 0
    variance = statistics.pvariance(lengths) if lengths else 0
    cv = math.sqrt(variance) / mean if mean else 0
    count = len(lengths)
    punctuation = sum(not c.isalnum() and not c.isspace() for c in text)
    clauses = sum(text.count(c) for c in ',;:') / max(count, 1)
    uniformity = clip(1 - cv / .8)
    sustained_length = clip((mean - 6) / 20)
    clause_density = clip(clauses / 2)
    raw = .5 * uniformity + .3 * sustained_length + .2 * clause_density
    reliability = min(1., count / 3)
    score = .5 + reliability * (raw - .5)
    return {'score': clip(score), 'status': 'ok', 'metrics': {
        'sentence_count': count, 'mean_sentence_length': mean,
        'sentence_length_variance': variance, 'sentence_length_cv': cv,
        'punctuation_density': punctuation / max(len(text), 1), 'clauses_per_sentence': clauses,
        'uniformity': uniformity, 'sustained_length': sustained_length,
        'clause_density': clause_density, 'reliability': reliability, 'raw_score': raw}}


def lexical_signal(text: str) -> dict:
    tokens = words(text); n = len(tokens)
    ttr = len(set(tokens)) / n if n else 1
    trigrams = list(zip(tokens, tokens[1:], tokens[2:]))
    repeated = sum(count - 1 for count in Counter(trigrams).values()) / max(len(trigrams), 1)
    normalized = ' '.join(tokens)
    hits = sum(len(re.findall(r'\b' + re.escape(marker) + r'\b', normalized)) for marker in MARKERS)
    markers = clip(hits / max(n, 1) * 25)
    low_diversity = clip((.85 - ttr) / .5)
    repetition = clip(repeated / .3)
    raw = .4 * low_diversity + .3 * repetition + .3 * markers
    reliability = min(1., n / 40)
    score = .5 + reliability * (raw - .5)
    return {'score': clip(score), 'status': 'ok', 'metrics': {
        'token_count': n, 'type_token_ratio': ttr, 'repeated_trigram_fraction': repeated,
        'marker_count': hits, 'marker_density': hits / max(n, 1),
        'low_diversity': low_diversity, 'repetition': repetition,
        'normalized_marker_density': markers, 'reliability': reliability, 'raw_score': raw}}


def metadata_signals(metadata: dict) -> tuple[dict, dict]:
    """Retain field boundaries and use overlap/tag measurements unique to metadata."""
    fields = {name: metadata[name] for name in ('title', 'description', 'process_notes')}
    counts = {name: len(words(value)) for name, value in fields.items()}
    total = sum(counts.values())
    structural = {name: structural_signal(value) for name, value in fields.items()}
    lexical = {name: lexical_signal(value) for name, value in fields.items()}
    structural_score = sum(structural[k]['score'] * counts[k] for k in fields) / max(total, 1)
    prose_score = sum(lexical[k]['score'] * counts[k] for k in fields) / max(total, 1)
    a, b = set(words(fields['description'])), set(words(fields['process_notes']))
    overlap = len(a & b) / max(len(a | b), 1)
    tags = set(words(' '.join(metadata['tags'])))
    described = set(words(fields['title'] + ' ' + fields['description']))
    tag_redundancy = len(tags & described) / max(len(tags), 1)
    lexical_score = .7 * prose_score + .2 * overlap + .1 * tag_redundancy
    return ({'score': clip(structural_score), 'status': 'ok', 'metrics': {
                'mode': 'field_weighted_structure', 'field_token_counts': counts,
                'field_metrics': {k: v['metrics'] for k, v in structural.items()}}},
            {'score': clip(lexical_score), 'status': 'ok', 'metrics': {
                'mode': 'metadata_lexical_overlap', 'prose_score': prose_score,
                'description_process_jaccard': overlap, 'tag_redundancy': tag_redundancy,
                'tag_count': len(metadata['tags']), 'field_coverage': len(fields) + bool(metadata['tags']),
                'token_count': total, 'field_metrics': {k: v['metrics'] for k, v in lexical.items()}}})


def parse_llm(raw: str) -> dict:
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {'ai_likelihood', 'reason'}:
        raise ValueError('Unexpected semantic response schema.')
    score = bounded_score(data['ai_likelihood'])
    if not isinstance(data['reason'], str) or not data['reason'].strip() or len(data['reason']) > 2000:
        raise ValueError('A brief reason is required.')
    return {'score': score, 'status': 'ok', 'reason': data['reason'].strip()}


class GroqSignal:
    def __init__(self, api_key: str, model: str, client=None):
        self.model = model
        self.client = client or (Groq(api_key=api_key, timeout=30, max_retries=2) if api_key else None)
        self.prompt = (Path(__file__).parent / 'prompts/semantic.txt').read_text()

    def score(self, payload: dict, content_type: str) -> dict:
        if self.client is None:
            return self.failure('missing_key')
        schema = {'type': 'object', 'properties': {
            'ai_likelihood': {'type': 'number'}, 'reason': {'type': 'string'}},
            'required': ['ai_likelihood', 'reason'], 'additionalProperties': False}
        try:
            options = {'reasoning_effort': 'low'} if self.model.startswith('openai/') else {}
            response = self.client.chat.completions.create(
                model=self.model, temperature=0, max_completion_tokens=1000,
                response_format={'type': 'json_schema', 'json_schema': {
                    'name': 'authorship_signal', 'strict': True, 'schema': schema}},
                messages=[{'role': 'system', 'content': self.prompt},
                          {'role': 'user', 'content': json.dumps({'content_type': content_type, 'content': payload}, ensure_ascii=False)}],
                **options)
            result = parse_llm(response.choices[0].message.content or '')
            result.update(model=self.model, response_id=response.id)
            return result
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            return self.failure('invalid_output')
        except GroqError:
            return self.failure('api_unavailable')

    def failure(self, code: str) -> dict:
        return {'score': .5, 'status': 'failed', 'error_code': code,
                'reason': 'Semantic signal unavailable; neutral score used.', 'model': self.model}
