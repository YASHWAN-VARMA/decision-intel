"""Deterministic hybrid case retrieval.

Three channels, fused with reciprocal rank fusion:
  1. mechanism  - shared causal mechanisms, weighted by how rare each is in the case base
  2. lexical    - TF-IDF cosine over stemmed, synonym-expanded text (title, tags, decision, outcomes)
  3. embedding  - multilingual-e5-small cosine over the same text, via ONNX Runtime (optional)

The channels are fused by rank, but relevance is gated on absolute signals: a case enters only if
it shares two mechanisms, or one specific mechanism plus some lexical support, or enough lexical
overlap, or a strong embedding match. A query with no relevant precedent therefore returns nothing
rather than the least-bad case. A title/tag overlap bonus is the tie-breaker, because a case whose
title uses the decision's own words is usually the comparison an analyst wants.

Everything here is inspectable arithmetic, so the UI can explain a match.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .embedder import Embedder
from .schemas import Case, CaseMatch, Mechanism, Situation, Transferability

STOPWORDS = set(
    """a an the and or but if then than that this these those of in on at to for from with without by as is are was were be been being
    it its their they them we our you your he she his her not no more most less least can could would should may might will shall do
    does did done have has had into over under about across between within during before after above below up down out off again
    further once here there when where why how all any both each few other some such only own same so too very s t just now
    also which who whom whose what while because per via among toward towards upon within""".split()
)

WORD = re.compile(r"[a-z0-9]+")

# Light suffix stripping: enough to make "employment/employ", "pricing/price" and
# "guarantee/guaranteed" meet without pulling in a stemmer dependency.
SUFFIXES = ("ational", "ization", "fulness", "iveness", "ousness", "ement", "ments", "ingly",
            "edly", "ations", "ation", "ings", "ies", "ing", "ers", "er", "ed", "es", "ly", "s")

SYNONYM_GROUPS = [
    {"wage", "pay", "salary", "earning", "income"},
    {"guarantee", "entitlement", "right", "assurance", "assured"},
    {"employment", "job", "work", "labour", "labor"},
    {"levy", "tax", "charge", "fee", "tariff", "pricing", "price"},
    {"cordon", "zone", "area", "boundary", "ring", "central"},
    {"congestion", "traffic", "crowding", "jam", "road"},
    {"fertiliser", "fertilizer", "nutrient", "input", "chemical"},
    {"school", "schooling", "education", "classroom", "pupil", "learning"},
    {"nurse", "nursing", "care", "carer", "patient"},
    {"bag", "carrier", "plastic", "litter"},
    {"homeless", "homelessness", "shelter", "rough", "housing"},
    {"polio", "immunisation", "immunization", "vaccination", "vaccine", "immunize"},
    {"land", "tenure", "record", "title", "plot", "cadastre"},
    {"dairy", "milk", "cattle", "cooperative", "coop"},
    {"mobile", "phone", "telecom", "money", "remittance", "payment"},
    {"saving", "retirement", "pension", "enrolment", "enrollment", "401k"},
    {"smog", "pollution", "air", "emission", "quality"},
    {"plate", "licence", "license", "number", "registration"},
    {"corruption", "bribe", "graft", "integrity", "anticorruption"},
    {"school", "enrolment", "attendance", "teacher"},
    {"price", "tariff", "subsidy", "subsidise", "subsidize"},
    {"diamond", "mineral", "resource", "royalty", "extraction"},
    {"flat", "uniform", "rate", "single"},
    {"air", "smoke", "emission", "coal", "clean"},
    {"drive", "driving", "car", "vehicle", "motorist"},
]

# the share of the best domain score a runner-up domain needs to stay in the query's domain set
DOMAIN_GATE_SHARE = 0.55

SYNONYMS: dict[str, set[str]] = {}
for group in SYNONYM_GROUPS:
    for word in group:
        SYNONYMS.setdefault(word, set()).update(group - {word})


def stem(word: str) -> str:
    for suffix in SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def tokens(text: str) -> list[str]:
    return [w for w in WORD.findall((text or "").lower()) if w not in STOPWORDS and len(w) > 2]


def expand(words: list[str]) -> list[str]:
    out: list[str] = []
    for word in words:
        root = stem(word)
        out.append(root)
        for synonym in SYNONYMS.get(word, set()) | SYNONYMS.get(root, set()):
            out.append(stem(synonym))
    return out


def lexical_tokens(text: str) -> list[str]:
    return expand(tokens(text))


def _case_text(case: Case) -> str:
    parts = [
        case.title,
        case.domain,
        case.context,
        case.decision,
        " ".join(case.objectives),
        " ".join(case.documented_outcomes),
        " ".join(case.transferable_mechanisms),
        " ".join(case.mechanisms),
        " ".join(case.tags),
        " ".join(case.circumstances.values()),
    ]
    return " ".join(parts)


def _case_lexical_text(case: Case) -> str:
    """The fields an analyst would recognise the case by."""
    return " ".join([case.title, " ".join(case.tags), case.decision,
                     " ".join(case.documented_outcomes), case.context])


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
    "time-price": "time-price-substitution", "fixed-cost": "fixed-cost-labour", "fixed-costs": "fixed-cost-labour",
    "compliance-cost": "enforcement-capacity", "administrative-capacity": "enforcement-capacity",
}


def mechanism_keys(mechanisms: list[Mechanism]) -> set[str]:
    keys: set[str] = set()
    for mech in mechanisms:
        key = _norm_key(mech.name)
        if key:
            keys.add(MECH_SYNONYMS.get(key, key))
    return keys


def _rank(scores: dict[str, float]) -> dict[str, int]:
    ordered = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    return {case_id: position + 1 for position, (case_id, _) in enumerate(ordered)}


def _rrf(rank_lists: list[dict[str, int]], k: int = 60) -> dict[str, float]:
    fused: Counter[str] = Counter()
    for ranks in rank_lists:
        for case_id, position in ranks.items():
            fused[case_id] += 1.0 / (k + position)
    return dict(fused)


def _query_domains(cases: list[Case], query_lex: list[str]) -> set[str]:
    """Which domains the proposal's own wording points at.

    The dimension a circumstance belongs to says nothing about the domain of the decision: every case
    in the bank shares the demo's dimensions, so a shared dimension admits a sugar tax to a
    road-charging question. The domain is taken from the corpus instead. Each domain's vocabulary is
    the recognisable wording of the cases filed under it, and the proposal is matched against that
    vocabulary with the same idf weighting the lexical channel uses.
    """
    wanted = set(query_lex)
    if not wanted:
        return set()
    by_domain: dict[str, set[str]] = {}
    for case in cases:
        by_domain.setdefault(case.domain, set()).update(lexical_tokens(_case_lexical_text(case)))
    df: Counter[str] = Counter()
    for vocab in by_domain.values():
        for token in vocab:
            df[token] += 1
    total = max(1, len(by_domain))
    scores = {domain: sum(math.log(1.0 + total / max(1, df[token])) for token in wanted & vocab)
              for domain, vocab in by_domain.items()}
    best = max(scores.values()) if scores else 0.0
    if best <= 0:
        return set()
    # the runner-up domains that come close are kept: a decision can sit between two of them
    return {domain for domain, score in scores.items() if score >= DOMAIN_GATE_SHARE * best}


def retrieve(
    cases: list[Case],
    *,
    decision_text: str,
    situation: Situation,
    mechanisms: list[Mechanism],
    limit: int = 6,
    min_score: float | None = None,
) -> list[CaseMatch]:
    query_text = " ".join([decision_text, situation.summary] + [f"{m.name} {m.description}" for m in mechanisms])
    query_tokens = tokens(query_text)

    # --- channel 1: mechanisms, rarity weighted -------------------------------------------
    wanted_keys = mechanism_keys(mechanisms)
    df: Counter[str] = Counter()
    for case in cases:
        for name in set(case.mechanisms):
            df[name] += 1
    total = max(1, len(cases))

    def rarity(name: str) -> float:
        return math.log(1.0 + total / max(1, df.get(name, 1)))

    # --- channel 2: lexical over the recognisable fields ----------------------------------
    corpus = [lexical_tokens(_case_lexical_text(c)) for c in cases]
    query_lex = lexical_tokens(query_text)
    vectors, _ = _tfidf_vectors([query_lex] + corpus)
    query_vec, case_vecs = vectors[0], vectors[1:]

    # --- channel 3: embeddings ------------------------------------------------------------
    embedder = Embedder.get()
    case_vectors = None
    if embedder.available:
        passages = [_case_lexical_text(c)[:2000] for c in cases]
        case_vectors = embedder.encode(passages)
    query_vector = embedder.encode([query_text[:2000]], query=True) if embedder.available else None

    query_dimensions = {c.dimension.value for c in situation.circumstances}
    query_domains = _query_domains(cases, query_lex)
    query_terms = set(query_tokens)

    rows: dict[str, dict] = {}
    mech_scores: dict[str, float] = {}
    lex_scores: dict[str, float] = {}
    emb_scores: dict[str, float] = {}
    if len(case_vecs) != len(cases):
        # zip() would silently stop at the shorter side and drop cases out of the ranking entirely.
        # The vectoriser returns one row per case, so a mismatch means a defect upstream; say so and
        # score the cases that do have a vector rather than pretending the others do not exist.
        logger.warning("retrieval: %d case vectors for %d cases; scoring what is aligned",
                       len(case_vecs), len(cases))

    for index, case in enumerate(cases):
        vec = case_vecs[index] if index < len(case_vecs) else None
        shared = sorted(set(case.mechanisms) & wanted_keys)
        if shared:
            weights = sorted((rarity(name) for name in shared), reverse=True)
            mech_score = min(1.0, weights[0] / 2.4 + 0.15 * (len(weights) - 1))
        else:
            mech_score = 0.0
        lex_score = _cosine(query_vec, vec) if vec is not None else 0.0
        emb_score = 0.0
        if case_vectors is not None and query_vector is not None and index < len(case_vectors):
            emb_score = float((case_vectors[index] @ query_vector[0]))
        title_terms = set(tokens(case.title + " " + " ".join(case.tags)))
        title_hit = min(1.0, len(query_terms & title_terms) / 3.0)
        dim_overlap = len(query_dimensions & set(case.circumstances.keys())) / max(1, len(query_dimensions))

        # --- relevance gate: absolute signals, not ranks ---
        # A mechanism shared once is a hypothesis, not a precedent: it has to be backed by real
        # wording overlap or most of the case's own title, or an off-domain case rides in on one
        # rare mechanism (a bank's measurement-gaming mechanism on a road-charging question).
        # Dimensions alone are not enough: every case shares the demo's dimensions, so a shared
        # dimension admits everything, and one title word in three is a coincidence.
        mech_ok = (len(shared) >= 2 and mech_score >= 0.45) or (
            len(shared) == 1 and mech_score >= 0.60
            and (lex_score >= 0.18 or (title_hit >= 0.33 and lex_score >= 0.10)))
        # Wording alone is the weakest signal there is, and the synonym map deliberately makes
        # "charge", "tax", "levy" and "fee" one group, which is how a sugar tax reached a
        # cordon-charge query. Require a stronger overlap and a shared domain, not merely a shared
        # dimension: the dimension says what kind of circumstance the case has, the domain says what
        # the decision is about.
        lex_ok = lex_score >= 0.18 and (case.domain in query_domains if query_domains else dim_overlap > 0)
        emb_ok = emb_score >= 0.80
        if not (mech_ok or lex_ok or emb_ok):
            continue

        mech_scores[case.case_id] = mech_score
        lex_scores[case.case_id] = lex_score
        emb_scores[case.case_id] = emb_score
        rows[case.case_id] = {"case": case, "shared": shared, "title_hit": title_hit, "dim_overlap": dim_overlap}

    if not rows:
        return []

    rank_lists = [_rank(mech_scores), _rank(lex_scores)]
    if any(score > 0 for score in emb_scores.values()):
        rank_lists.append(_rank(emb_scores))
    fused = _rrf(rank_lists)

    # Rank fusion alone throws away how far ahead a match is, which lets three weak-but-listed
    # cases tie at the top. Keep the fusion for ordering and blend in the channel magnitudes.
    best_fused = max(fused.values()) or 1.0
    matches: list[CaseMatch] = []
    for case_id, row in rows.items():
        case = row["case"]
        shared = row["shared"]
        title_hit = row["title_hit"]
        dim_overlap = row["dim_overlap"]
        rrf_norm = fused[case_id] / best_fused
        lexical_scaled = min(1.0, lex_scores.get(case_id, 0.0) / 0.45)
        embedding_scaled = min(1.0, max(0.0, (emb_scores.get(case_id, 0.0) - 0.72) / 0.20))
        score = (0.40 * rrf_norm + 0.26 * lexical_scaled + 0.22 * embedding_scaled + 0.12 * title_hit)
        if min_score is not None and score < min_score:
            continue
        reasons: list[str] = []
        if shared:
            reasons.append(f"Shares the mechanism{'s' if len(shared) > 1 else ''}: {', '.join(shared)}")
        if lex_scores[case_id] >= 0.12:
            reasons.append(f"Overlapping wording with the proposal ({lex_scores[case_id]:.2f} cosine)")
        if emb_scores.get(case_id, 0) >= 0.80:
            reasons.append(f"Close in meaning to the proposal ({emb_scores[case_id]:.2f} cosine)")
        if title_hit >= 0.33:
            reasons.append(f"Title or tags use the decision's own words "
                           f"({', '.join(sorted(query_terms & set(tokens(case.title + ' ' + ' '.join(case.tags)))))[:60]})")
        if not reasons:
            reasons.append("Weak but non-zero overlap; kept as a distant analogy")
        matches.append(
            CaseMatch(
                case_id=case.case_id,
                title=case.title,
                domain=case.domain,
                score=round(score, 4),
                score_breakdown={
                    "mechanism": round(mech_scores.get(case_id, 0.0), 3),
                    "lexical": round(lex_scores.get(case_id, 0.0), 3),
                    "embedding": (round(emb_scores.get(case_id, 0.0), 3) if embedder.available else "unavailable"),
                    "fused": round(fused[case_id], 4),
                    "title": round(title_hit, 3),
                    "dimensions": round(dim_overlap, 3),
                },
                retrieval_reasons=reasons,
                shared_mechanisms=shared,
                transferability=_transferability(case, shared, dim_overlap),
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
