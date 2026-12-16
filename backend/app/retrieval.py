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


def _norm_key(text: str) -> str:
    """'Price elasticity' / 'price_elasticity' / 'price-elasticity' all become the case-base slug."""
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


MECH_SYNONYMS = {
    "price-elasticity-of-demand": "price-elasticity", "demand-elasticity": "price-elasticity",
    "pricing-signal": "price-elasticity", "price-signal": "price-elasticity",
    "enforcement": "enforcement-capacity", "regulatory-enforcement": "enforcement-capacity",
    "substitution": "substitute-capacity", "capacity-substitution": "substitute-capacity",
    "coordination-cost": "coordination-overhead", "bureaucratic-overhead": "coordination-overhead",
    "incentive-design": "incentive-misalignment", "perverse-incentives": "incentive-misalignment",
    "measurement": "measurement-gaming", "gaming-metrics": "measurement-gaming",
    "norms": "norm-enforcement", "social-norms": "norm-enforcement",
    "legitimacy": "trial-and-legitimacy", "pilot-and-legitimacy": "trial-and-legitimacy",
    "collective-bargaining": "union-voice", "labour-voice": "union-voice", "labor-voice": "union-voice",
    "autonomy": "worker-autonomy", "job-control": "worker-autonomy",
    "skills-retention": "skill-retention", "cost-shift": "cost-shifting", "cost-transfer": "cost-shifting",
    "time-price": "time-price-substitution", "default-effects": "default-effects",
    "fixed-cost": "fixed-cost-labour", "fixed-costs": "fixed-cost-labour",
    "work-intensification": "work-intensification", "informal-negotiation": "informal-negotiation",
}


def mechanism_keys(mechanisms: list[Mechanism]) -> set[str]:
    keys: set[str] = set()
    for mech in mechanisms:
        key = _norm_key(mech.name)
        if key:
            keys.add(MECH_SYNONYMS.get(key, key))
    return keys


def retrieve(
    cases: list[Case],
    *,
    decision_text: str,
    situation: Situation,
    mechanisms: list[Mechanism],
    limit: int = 6,
    min_score: float = 0.30,
) -> list[CaseMatch]:
    query = tokens(decision_text + " " + situation.summary + " " + " ".join(m.name + " " + m.description for m in mechanisms))
    corpus = [tokens(_case_text(c)) for c in cases]
    vectors, _ = _tfidf_vectors([query] + corpus)
    query_vec, case_vecs = vectors[0], vectors[1:]

    wanted_keys = mechanism_keys(mechanisms)
    query_dimensions = {c.dimension.value for c in situation.circumstances}

    # A mechanism shared by half the case base is not evidence of similarity. Weight each
    # shared mechanism by how rare it is across the case base, so one specific match beats
    # two generic ones.
    df: Counter[str] = Counter()
    for c in cases:
        for m in set(c.mechanisms):
            df[m] += 1
    total = max(1, len(cases))

    def rarity(m: str) -> float:
        return math.log(1.0 + total / max(1, df.get(m, 1)))

    matches: list[CaseMatch] = []
    for case, vec in zip(cases, case_vecs):
        keyword = _cosine(query_vec, vec)
        shared = sorted(set(case.mechanisms) & wanted_keys)
        if shared:
            weights = sorted((rarity(m) for m in shared), reverse=True)
            mech_score = min(1.0, weights[0] / 2.4 + 0.15 * (len(weights) - 1))
        else:
            mech_score = 0.0
        # No shared mechanism and no lexical hook: this case is not evidence, it is noise.
        # One shared mechanism on its own is how an unrelated case gets in (Wells Fargo for a cordon
        # charge via "measurement-gaming"): require a second mechanism or real lexical support.
        if len(shared) < 2 and keyword < 0.10:
            continue
        dim_overlap = len(query_dimensions & set(case.circumstances.keys())) / max(1, len(query_dimensions))
        quality = {"high": 1.0, "medium": 0.6, "low": 0.3}[case.evidence_quality]
        # A case whose title or tags use the decision's own distinctive words is more likely to be the
        # comparison the analyst wants, and it stops a case with two generic mechanisms outranking it.
        query_terms = set(query)
        title_terms = set(tokens(case.title + " " + " ".join(case.tags)))
        title_hit = min(1.0, len(query_terms & title_terms) / 3.0)
        score = 0.38 * mech_score + 0.28 * keyword + 0.12 * title_hit + 0.12 * dim_overlap + 0.10 * quality
        if score < min_score:
            continue
        reasons: list[str] = []
        if title_hit >= 0.33:
            reasons.append(f"Title or tags use the decision's own words ({', '.join(sorted(query_terms & title_terms))[:60]})")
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
