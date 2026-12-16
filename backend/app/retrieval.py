"""Deterministic case retrieval.

Mechanism-first: cases are matched on the causal mechanisms they share with the proposed
decision, not on keyword overlap alone. Keyword similarity, dimension overlap and evidence
quality break ties. Everything here is inspectable arithmetic, so the UI can explain a match.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .schemas import Case, CaseMatch, Mechanism, Situation, Transferability

STOPWORDS = set(
    """a an the and or but if then than that this these those of in on at to for from with without by as is are was were be been being
    it its their they them we our you your he she his her not no more most less least can could would should may might will shall do
    does did done have has had into over under about across between within during before after above below up down out off again
    further once here there when where why how all any both each few other some such only own same so too very s t just now
    also which who whom whose what while because per via among toward towards upon within""".split()
)

WORD = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOPWORDS and len(w) > 2]


def _case_text(case: Case) -> str:
    parts = [
        case.title,
        case.domain,
        case.context,
        case.decision,
        " ".join(case.objectives),
        " ".join(case.transferable_mechanisms),
        " ".join(case.mechanisms),
        " ".join(case.tags),
        " ".join(case.circumstances.values()),
    ]
    return " ".join(parts)


def _tfidf_vectors(docs: list[list[str]]) -> tuple[list[dict[str, float]], dict[str, float]]:
    n = len(docs)
    df: Counter[str] = Counter()
    for doc in docs:
        for term in set(doc):
            df[term] += 1
    idf = {term: math.log((1 + n) / (1 + count)) + 1.0 for term, count in df.items()}
    vectors = []
    for doc in docs:
        counts = Counter(doc)
        total = sum(counts.values()) or 1
        vec = {term: (count / total) * idf.get(term, 1.0) for term, count in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors.append({term: v / norm for term, v in vec.items()})
    return vectors, idf


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(term, 0.0) for term, v in a.items())


def mechanism_keys(mechanisms: list[Mechanism]) -> set[str]:
    keys: set[str] = set()
    for mech in mechanisms:
        keys.add(mech.name.lower().strip())
        keys.add(mech.domain.lower().strip())
    return {k for k in keys if k}


def retrieve(
    cases: list[Case],
    *,
    decision_text: str,
    situation: Situation,
    mechanisms: list[Mechanism],
    limit: int = 6,
    min_score: float = 0.05,
) -> list[CaseMatch]:
    query = tokens(decision_text + " " + situation.summary + " " + " ".join(m.name + " " + m.description for m in mechanisms))
    corpus = [tokens(_case_text(c)) for c in cases]
    vectors, _ = _tfidf_vectors([query] + corpus)
    query_vec, case_vecs = vectors[0], vectors[1:]

    wanted_keys = mechanism_keys(mechanisms)
    query_dimensions = {c.dimension.value for c in situation.circumstances}
    mechanism_vocab = {m for c in cases for m in c.mechanisms}

    matches: list[CaseMatch] = []
    for case, vec in zip(cases, case_vecs):
        keyword = _cosine(query_vec, vec)
        shared = sorted(set(case.mechanisms) & wanted_keys)
        mech_score = min(1.0, len(shared) / 2.0) if shared else 0.0
        dim_overlap = len(query_dimensions & set(case.circumstances.keys())) / max(1, len(query_dimensions))
        quality = {"high": 1.0, "medium": 0.6, "low": 0.3}[case.evidence_quality]
        score = 0.42 * mech_score + 0.33 * keyword + 0.15 * dim_overlap + 0.10 * quality
        if score < min_score:
            continue
        reasons: list[str] = []
        if shared:
            reasons.append(f"Shares the mechanism{'s' if len(shared) > 1 else ''}: {', '.join(shared)}")
        if keyword > 0.12:
            reasons.append(f"High lexical overlap with the proposal ({keyword:.2f} cosine)")
        if dim_overlap:
            overlap = sorted(query_dimensions & set(case.circumstances.keys()))
            reasons.append(f"Describes the same circumstances: {', '.join(overlap)}")
        if not reasons:
            reasons.append("Weak but non-zero overlap; kept as a distant analogy")
        transferability = _transferability(case, shared, dim_overlap)
        matches.append(
            CaseMatch(
                case_id=case.case_id,
                title=case.title,
                domain=case.domain,
                score=round(score, 4),
                score_breakdown={
                    "mechanism": round(mech_score, 3),
                    "keyword": round(keyword, 3),
                    "dimensions": round(dim_overlap, 3),
                    "evidence_quality": round(quality, 3),
                },
                retrieval_reasons=reasons,
                shared_mechanisms=shared,
                transferability=transferability,
                transferability_note=_transferability_note(case, shared, dim_overlap),
                evidence_quality=case.evidence_quality,
            )
        )

    matches.sort(key=lambda m: m.score, reverse=True)
    return _diversify(matches, limit)


def _diversify(matches: list[CaseMatch], limit: int) -> list[CaseMatch]:
    """Keep the top matches but avoid six cases from one domain crowding out transfer."""
    chosen: list[CaseMatch] = []
    per_domain: Counter[str] = Counter()
    for match in matches:
        cap = 3 if len(matches) > 8 else 99
        if per_domain[match.domain] >= cap:
            continue
        chosen.append(match)
        per_domain[match.domain] += 1
        if len(chosen) >= limit:
            break
    if len(chosen) < min(limit, len(matches)):
        for match in matches:
            if match not in chosen:
                chosen.append(match)
            if len(chosen) >= limit:
                break
    return chosen


def _transferability(case: Case, shared: list[str], dim_overlap: float) -> Transferability:
    if case.evidence_quality == "high" and shared and dim_overlap >= 0.5:
        return Transferability.HIGH
    if shared or dim_overlap >= 0.4:
        return Transferability.MEDIUM
    return Transferability.LOW


def _transferability_note(case: Case, shared: list[str], dim_overlap: float) -> str:
    if not shared:
        return "No shared mechanism was detected; treat this as a structural analogy only."
    limits = "; ".join(case.contextual_limitations[:2])
    return f"Mechanism overlap is real but conditions differ: {limits}" if limits else "Mechanism overlap detected."
