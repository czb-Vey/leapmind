"""Bounded candidate ranking. Missing semantic evidence is never a zero similarity."""

from dataclasses import dataclass
import hashlib
import math
import re
import os
import numpy as np
import unicodedata
from typing import Mapping, Sequence

DIFFICULTIES = ("BASIC", "ADVANCED", "HARD")
ABILITIES = {"CONCEPT", "COMPUTATION", "REVERSE", "APPLICATION", "ERROR_ANALYSIS", "UNKNOWN"}


def normalize(text: str) -> str:
    # NFKC alone destroys mathematical superscripts (x² -> x2).
    text = ''.join(c if c in '¹²³' or '\u2070' <= c <= '\u209f' else unicodedata.normalize('NFKC', c) for c in text)
    text = re.sub(r'(?<=\d)\s+(?=\d)', '␠', text)
    return re.sub(r'\s+', '', text).translate(str.maketrans({'。': '.', '，': ',', '？': '?', '：': ':'}))


def exact_hash(question: Mapping) -> str:
    options = question.get('options', {})
    parts = [question.get('questionType', ''), question.get('content', '')]
    parts.extend(f'{key}:{value}' for key, value in sorted(options.items()))
    return hashlib.sha256('\x00'.join(normalize(str(p)) for p in parts).encode()).hexdigest()


def ability(question: Mapping) -> str:
    tag = question.get('abilityTag')
    if tag in ABILITIES:
        return tag
    text = normalize(question.get('content', ''))
    if re.search(r'反求|求系数|是否.*直角三角形', text):
        return 'REVERSE'
    if re.search(r'瞬时速度|实际距离', text):
        return 'APPLICATION'
    if re.search(r'称为|主要考查|定义是|时间复杂度是', text):
        return 'CONCEPT'
    if re.search(r'求.*的值|的值是|处的导数', text):
        return 'COMPUTATION'
    return 'UNKNOWN'


def structure_key(question: Mapping) -> str | None:
    """Recognize explicit right-triangle targets and bounded power derivatives.

    Unknown structures remain unknown; this is not a general symbolic parser.
    """
    text = normalize(question.get('content', ''))
    kind = question.get('questionType', '')
    if re.fullmatch(r'函数f\(x\)=ax\^[2-4],已知f′\([1-9]\d*\)=\d+,求系数a\.', text):
        return f'{kind}:derivative_reverse'
    if re.fullmatch(r'物体沿直线运动,位置s\(t\)=[1-9]\d*t\^[2-4]米,t的单位为秒.求t=[1-9]\d*秒时的瞬时速度\(米/秒\)\.', text):
        return f'{kind}:derivative_velocity'
    # Canonicalize equivalent limit notation without dropping the argument or denominator.
    limit = re.fullmatch(r'(?:极限)?lim\(?x(?:→|->)([+-]?\d+)\)?(sin\(x\)/x)的值是\?', text)
    if limit:
        return f'{question.get("questionType", "")}:limit:{limit[1]}:{limit[2]}'
    if ability(question) in {'UNKNOWN', 'COMPUTATION'}:
        patterns = (
            r'函数f\(x\)=(?:[1-9]\d*)?x\^(?P<n>[2-4]),求f[′\']\([1-9]\d*\)的值\.',
            r'函数f\(x\)=(?:[1-9]\d*)?x\^(?P<n>[2-4])在x=[1-9]\d*处的导数(?:是多少\?|是_+\.)',
        )
        for pattern in patterns:
            match = re.fullmatch(pattern, text)
            if match:
                return f'{question.get("questionType", "")}:derivative:power:n={match.group("n")}'
    if '直角三角形' not in text or ability(question) not in {'UNKNOWN', 'COMPUTATION', 'REVERSE'}:
        return None
    target = None
    if re.search(r'(求|计算).*斜边|斜边.*(多少|长度|为)', text):
        target = 'hypotenuse'
    if re.search(r'(求|计算).*直角边|另[一条]*直角边.*(多少|长度|为)', text):
        target = 'leg'
    if re.search(r'(是否|判断|能否).*直角三角形', text):
        target = 'converse'
    if target is None:
        return None
    # Retain wording and operators: conservative for unsupported paraphrases.
    skeleton = re.sub(r'\d+(?:\.\d+)?', '#', text)
    return f'{question.get("questionType", "")}:{target}:{skeleton}'


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    a, b = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
    if a.ndim != 1 or a.size == 0 or a.shape != b.shape:
        raise ValueError('Embedding dimensions must match and be nonempty')
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    if not np.isfinite(norm) or norm == 0:
        raise ValueError('Embedding must be finite and nonzero')
    return float(np.clip(np.dot(a, b) / norm, -1., 1.))


def semantic_threshold():
    try:
        value = float(os.getenv('M1_SEMANTIC_THRESHOLD', '.90'))
    except ValueError:
        return .90
    return value if 0 <= value <= 1 else .90


@dataclass(frozen=True)
class Comparison:
    classification: str
    reason: str
    semantic_score: float | None = None


def compare(left: Mapping, right: Mapping, vectors=None, threshold: float | None = None) -> Comparison:
    if threshold is None:
        threshold = semantic_threshold()
    if not 0 <= threshold <= 1:
        raise ValueError('Invalid semantic threshold')
    if exact_hash(left) == exact_hash(right):
        return Comparison('EXACT_DUPLICATE', 'EXACT_HASH')
    la, ra = ability(left), ability(right)
    distinct_ability = la != 'UNKNOWN' and ra != 'UNKNOWN' and la != ra
    lk, rk = structure_key(left), structure_key(right)
    if lk and lk == rk and not distinct_ability:
        return Comparison('NEAR_DUPLICATE', 'SAME_STRUCTURE_TARGET')
    score = cosine(*vectors) if vectors is not None else None
    if distinct_ability:
        return Comparison('DISTINCT', 'DIFFERENT_ABILITY', score)
    if lk and rk and lk.split(':')[1] != rk.split(':')[1]:
        return Comparison('DISTINCT', 'DIFFERENT_TARGET', score)
    if score is not None and score >= threshold:
        if la == 'UNKNOWN' or ra == 'UNKNOWN':
            return Comparison('UNCERTAIN', 'SEMANTIC_WITHOUT_TARGET', score)
        return Comparison('NEAR_DUPLICATE', 'SEMANTIC_SAME_ABILITY', score)
    if score is None:
        return Comparison('UNCERTAIN', 'LEXICAL_FALLBACK')
    return Comparison('DISTINCT', 'LOW_SEMANTIC_SIMILARITY', score)


def rank_candidates(candidates: Sequence[Mapping], history: Sequence[Mapping], goal: Mapping,
                    difficulty: str, vectors: Mapping | None = None) -> list[dict]:
    """Callers supply only authorized history and vectors from one model/version.

    Returns filtered candidates with factual reason codes; never relaxes a goal.
    """
    if len(candidates) > 100 or len(history) > 100:
        raise ValueError('Candidate/history budget exceeded')
    if difficulty not in DIFFICULTIES:
        raise ValueError('Invalid difficulty')
    vectors = vectors or {}
    ranked = []
    accepted = []
    candidates = sorted(candidates, key=lambda q: abs(DIFFICULTIES.index(q['difficulty']) - DIFFICULTIES.index(difficulty))
                        if q.get('difficulty') in DIFFICULTIES else 3)
    for q in candidates:
        if not q.get('content') or q.get('status') != 'ENABLED':
            continue
        if q.get('difficulty') not in DIFFICULTIES:
            continue
        if not (DIFFICULTIES.index(goal.get('minDifficulty', 'BASIC')) <= DIFFICULTIES.index(q['difficulty'])
                <= DIFFICULTIES.index(goal.get('maxDifficulty', 'HARD'))):
            continue
        if any(goal.get(k) is not None and q.get(k) != goal[k]
               for k in ('subject', 'gradeLevel', 'knowledgePoint', 'questionType', 'difficulty')):
            continue
        comparisons = []
        for other in [*history, *accepted]:
            a, b = vectors.get(q.get('id')), vectors.get(other.get('id'))
            comparisons.append(compare(q, other, (a, b) if a is not None and b is not None else None))
        if any(c.classification in {'EXACT_DUPLICATE', 'NEAR_DUPLICATE'} for c in comparisons):
            continue
        novelty = .5 if any(c.classification == 'UNCERTAIN' for c in comparisons) else 1.
        seen_abilities = {ability(other) for other in [*history, *accepted]}
        if ability(q) != 'UNKNOWN' and ability(q) not in seen_abilities:
            novelty = min(1., novelty + .2)
        match = 1 - abs(DIFFICULTIES.index(q['difficulty']) - DIFFICULTIES.index(difficulty)) / 2
        ranked.append({'question': q, 'priority': .5 + .3*match + .2*novelty,
                       'novelty': novelty, 'reasons': sorted({c.reason for c in comparisons}),
                       'semanticAvailable': bool(comparisons) and all(c.semantic_score is not None for c in comparisons)})
        accepted.append(q)
    return sorted(ranked, key=lambda item: -item['priority'])
