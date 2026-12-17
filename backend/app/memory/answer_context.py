"""Which recalled memories reach the answer, and in what order.

Hindsight scores each bank on its own scale, and the four banks are not comparable. Measured on a live
stack (2026-12-17): the notes bank's one typed note about a state budget ceiling scored 1.0995 for a
cordon-charge question, while the lessons bank's verified Transport for London outcome scored 1.0340 for
the question it actually answers. Merging the banks and keeping the top eight by that score therefore
ranked noise above evidence: the London outcome was recalled first inside its own bank and then dropped
from the merged list, so the room refused a question it held the material for.

So each bank gets its own slots, filled round-robin by that bank's own ranking: every bank's best
memory is in the context before any bank's second. Order within a bank is Hindsight's own relevance
order, which is the one signal that is comparable.
"""

# (bank name, how many of its memories the answer may carry)
DEFAULT_SLOTS: tuple[tuple[str, int], ...] = (
    ("lessons", 3),
    ("cases", 2),
    ("scenarios", 2),
    ("notes", 1),
)


def pick_refs(by_bank: dict[str, list], slots: tuple[tuple[str, int], ...] = DEFAULT_SLOTS,
              limit: int | None = None) -> list:
    """Take each bank's own best memories, best-first across banks, never more than its slots."""
    picked: list = []
    seen: set[str] = set()
    depth = max((min(len(by_bank.get(name, [])), cap) for name, cap in slots), default=0)
    for rank in range(depth):
        for name, cap in slots:
            if rank >= cap:
                continue
            bank_refs = by_bank.get(name, [])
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
