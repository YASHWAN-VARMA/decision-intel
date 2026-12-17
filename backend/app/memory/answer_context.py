"""Which recalled memories reach the answer, and in what order.

Two things had to be fixed here, both measured on a live stack (2026-12-17).

First, the four banks are not on one score scale. The notes bank's single typed note about a state budget
ceiling scored 1.0995 for a cordon-charge question while the lessons bank's verified Transport for London
outcome scored 1.0340 for the question it answers. Merging the banks and keeping the top eight by that score
ranked noise above evidence.

Second, Hindsight's own order inside a bank is barely a ranking at all. For "What happened when cities
introduced congestion charges on vehicles entering the city centre?" the cases bank returned thirteen
memories with final scores packed between 1.09 and 1.01, and put London's congestion charge tenth, below
Porto Alegre's participatory budgeting and Kerala's People's Plan. Measured against the question itself,
London scores 0.352 on lexical overlap and the next case 0.041. So each bank's candidates are re-ranked
against the question with the same tf-idf the case retrieval uses, blended with Hindsight's own score so a
memory that is relevant without sharing words is not thrown away.

Each bank then gets its own slots, filled round-robin by that bank's own ranking: every bank's best memory
is in the context before any bank's second, and a bank with nothing to give does not waste its slots.
"""
from __future__ import annotations

from ..retrieval import _cosine, _tfidf_vectors, lexical_tokens

# (bank name, how many of its memories the answer may carry)
DEFAULT_SLOTS: tuple[tuple[str, int], ...] = (
    ("lessons", 3),
    ("cases", 2),
    ("scenarios", 2),
    ("notes", 1),
)

# how much of a memory's rank comes from matching the question's own words, rather than Hindsight's score
LOCAL_WEIGHT = 0.7


def _minmax(values: list[float]) -> list[float]:
    if not values:
        return []
    low, high = min(values), max(values)
    if high - low < 1e-9:
        return [0.0 for _ in values]
    return [(v - low) / (high - low) for v in values]


# the fields a case document leads with, and the one field that answers "what happened"
OUTCOME_MARKERS = ("Documented outcomes:", "What actually happened:", "Outcome:")


def excerpt_for_answer(text: str, head: int = 500, outcome: int = 400) -> str:
    """The part of a memory an answer needs: what it is, and what actually happened.

    A case document opens with its context, decision and objectives and only then states its documented
    outcomes; on the measured London case the outcomes begin around character 700. A flat character cut
    therefore handed the model a case with no result in it, which is why it answered a "what happened"
    question from whichever shorter case happened to fit.
    """
    body = str(text or "")
    if len(body) <= head:
        return body
    for marker in OUTCOME_MARKERS:
        index = body.find(marker)
        if index > head:
            return f"{body[:head]} … {body[index:index + outcome]}"
        if 0 <= index <= head:
            return body[:head + outcome]
    return body[:head]


def rank_refs(refs: list, query: str) -> list:
    """Order one bank's memories by how well they answer this question, and drop the unrelated ones.

    Hindsight's `final` score is compressed inside a bank, so it is one signal, not the signal: the
    question's own words carry most of the weight, and Hindsight breaks the tie. A memory that shares no
    word with the question is not passed on at all when another memory in the same bank does share one:
    that is how a note about a state budget ceiling, or a case about agricultural reform, stopped being
    offered to the model as an answer to a question about road pricing.
    """
    if not refs:
        return []
    texts = [str(getattr(r, "text", "") or "") for r in refs]
    vectors, _ = _tfidf_vectors([lexical_tokens(query)] + [lexical_tokens(t) for t in texts])
    question_vec = vectors[0]
    raw = [_cosine(question_vec, vectors[i + 1]) for i in range(len(refs))]
    local = _minmax(raw)
    hindsight = _minmax([float(getattr(r, "score", 0.0) or 0.0) for r in refs])
    blended = [LOCAL_WEIGHT * l + (1.0 - LOCAL_WEIGHT) * h for l, h in zip(local, hindsight)]
    order = sorted(range(len(refs)), key=lambda i: blended[i], reverse=True)
    if any(value > 0 for value in raw):
        order = [i for i in order if raw[i] > 0]
    return [refs[i] for i in order]


def pick_refs(by_bank: dict[str, list], slots: tuple[tuple[str, int], ...] = DEFAULT_SLOTS,
              limit: int | None = None, query: str | None = None) -> list:
    """Take each bank's own best memories, best-first across banks, never more than its slots.

    `query` re-ranks each bank's candidates against the question before the slots are filled. Without it
    the bank's given order is kept, which is what the tests pin.
    """
    ranked = {name: (rank_refs(refs, query) if query else list(refs)) for name, refs in by_bank.items()}
    picked: list = []
    seen: set[str] = set()
    depth = max((min(len(ranked.get(name, [])), cap) for name, cap in slots), default=0)
    for rank in range(depth):
        for name, cap in slots:
            if rank >= cap:
                continue
            bank_refs = ranked.get(name, [])
            if rank >= len(bank_refs):
                continue
            ref = bank_refs[rank]
            memory_id = str(getattr(ref, "memory_id", "") or id(ref))
            if memory_id in seen:
                continue
            seen.add(memory_id)
            picked.append(ref)
            if limit is not None and len(picked) >= limit:
                return picked
    return picked
