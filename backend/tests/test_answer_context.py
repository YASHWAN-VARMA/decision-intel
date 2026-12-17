"""The answer context must carry each bank's own best memory, not one merged score list.

Measured on a live stack (2026-12-17): the notes bank's single typed note scored 1.0995 for a
cordon-charge question while the lessons bank's verified Transport for London outcome scored 1.0340 for
the question it answers. Merging by score put the note first and dropped the outcome from the top eight,
and the room refused a question it held the material for.
"""
import unittest
from types import SimpleNamespace

from app.memory.answer_context import DEFAULT_SLOTS, pick_refs


def ref(memory_id: str, score: float):
    return SimpleNamespace(memory_id=memory_id, score=score, text=f"text of {memory_id}")


class AnswerContextTest(unittest.TestCase):
    def test_a_high_scoring_note_cannot_crowd_out_the_lesson(self):
        by_bank = {
            "notes": [ref("note-budget", 1.0995)],
            "lessons": [ref("london-outcome", 1.0340), ref("second-lesson", 0.9680)],
            "cases": [ref("basic-income", 1.0910), ref("diamond-terms", 1.0825)],
            "scenarios": [ref("prediction-a", 1.0992), ref("prediction-b", 1.0936)],
        }
        picked = [r.memory_id for r in pick_refs(by_bank)]
        self.assertIn("london-outcome", picked)
        # the lesson leads, because each bank's best comes before any bank's second
        self.assertEqual(picked[0], "london-outcome")
        # and no bank exceeds its slots
        self.assertLessEqual(picked.count("prediction-a"), 1)

    def test_each_bank_contributes_no_more_than_its_slots(self):
        by_bank = {name: [ref(f"{name}-{i}", 1.0 - i / 100) for i in range(10)] for name, _ in DEFAULT_SLOTS}
        picked = pick_refs(by_bank)
        for name, cap in DEFAULT_SLOTS:
            self.assertEqual(sum(1 for r in picked if r.memory_id.startswith(name)), cap, name)
        self.assertEqual(len(picked), sum(cap for _, cap in DEFAULT_SLOTS))

    def test_a_missing_bank_does_not_break_the_pick(self):
        picked = pick_refs({"cases": [ref("only-case", 1.0)]})
        self.assertEqual([r.memory_id for r in picked], ["only-case"])

    def test_an_empty_recall_picks_nothing(self):
        self.assertEqual(pick_refs({}), [])

    def test_a_duplicate_id_is_carried_once(self):
        by_bank = {"lessons": [ref("same", 1.0)], "cases": [ref("same", 0.9)], "scenarios": [], "notes": []}
        self.assertEqual([r.memory_id for r in pick_refs(by_bank)], ["same"])


if __name__ == "__main__":
    unittest.main()
