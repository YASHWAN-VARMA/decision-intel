"""The answer context must carry each bank's own best memory, not one merged score list.

Measured on a live stack (2026-12-17): the notes bank's single typed note scored 1.0995 for a
cordon-charge question while the lessons bank's verified Transport for London outcome scored 1.0340 for
the question it answers. Merging by score put the note first and dropped the outcome from the top eight,
and the room refused a question it held the material for.
"""
import unittest
from types import SimpleNamespace

from app.memory.answer_context import DEFAULT_SLOTS, excerpt_for_answer, pick_refs, rank_refs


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


    def test_the_question_re_ranks_a_bank_that_hands_back_noise_first(self):
        # measured: the cases bank returned thirteen memories packed between 1.09 and 1.01, with London's
        # congestion charge tenth, below participatory budgeting and Kerala's People's Plan
        question = "What happened when cities introduced congestion charges on vehicles entering the city centre?"
        by_bank = {"cases": [
            SimpleNamespace(memory_id="porto-alegre", score=1.0910,
                            text="Historical case br-porto-alegre-pb-1989: Participatory budgeting in Porto Alegre."),
            SimpleNamespace(memory_id="kerala", score=1.0825,
                            text="Historical case in-kerala-peoples-plan-1996: Kerala's People's Plan Campaign for "
                                 "decentralised planning."),
            SimpleNamespace(memory_id="london", score=1.0149,
                            text="Historical case uk-london-congestion-charge-2003: London's central congestion charge "
                                 "on vehicles entering the city centre at peak times."),
        ]}
        ranked = rank_refs(by_bank["cases"], question)
        self.assertEqual(ranked[0].memory_id, "london")
        picked = [r.memory_id for r in pick_refs(by_bank, query=question)]
        self.assertIn("london", picked)

    def test_a_bank_with_nothing_does_not_hold_a_slot(self):
        by_bank = {"lessons": [], "cases": [ref("case-a", 1.0), ref("case-b", 0.9)],
                   "scenarios": [ref("pred-a", 1.0)], "notes": []}
        picked = [r.memory_id for r in pick_refs(by_bank)]
        self.assertEqual(picked, ["case-a", "pred-a", "case-b"])


    def test_a_case_excerpt_carries_its_documented_outcomes(self):
        # measured: the London case states its outcomes around character 700, so a flat 500-character cut
        # handed the model a case with no result in it
        text = ("Historical case uk-london-congestion-charge-2003: London's central congestion charge. "
                + "Context: " + "x" * 620
                + " Documented outcomes: Traffic entering the charging zone fell by 18%, and congestion "
                  "improved by around 20% in the first year.")
        excerpt = excerpt_for_answer(text)
        self.assertIn("fell by 18%", excerpt)
        self.assertLess(len(excerpt), len(text))

    def test_a_short_memory_is_passed_through_unchanged(self):
        self.assertEqual(excerpt_for_answer("Kurzarbeit kept employment through 2008."),
                         "Kurzarbeit kept employment through 2008.")


if __name__ == "__main__":
    unittest.main()
