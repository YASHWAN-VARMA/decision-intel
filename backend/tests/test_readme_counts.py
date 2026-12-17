"""The README's case-base numbers must be the dataset's numbers.

They drifted once (59 and 45 both appeared), and the submission documents quote them. This test
fails the offline suite instead of letting a stale figure reach a reviewer.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "backend" / "app" / "dataset" / "cases.jsonl"
README = ROOT / "README.md"


def dataset_facts() -> dict[str, int]:
    rows = [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]
    entries = [source for row in rows for source in (row.get("sources") or [])]
    publishers = {source.get("publisher") for source in entries if source.get("publisher")}
    return {
        "cases": len(rows),
        # by location, not by id prefix: the Indian cases use both in- and ind- prefixes, and a prefix
        # count said 9 while the dataset holds 14 decisions located in India
        "indian": sum(1 for row in rows if "india" in str(row.get("location", "")).lower()),
        "source_entries": len(entries),
        "publishers": len(publishers),
        "with_link": sum(1 for source in entries if source.get("url")),
    }


class ReadmeCounts(unittest.TestCase):
    def setUp(self) -> None:
        self.facts = dataset_facts()
        self.text = README.read_text()

    def test_case_count_matches_the_dataset(self):
        found = re.search(r"\*\*Curated case base\*\* — (\d+) documented decisions", self.text)
        self.assertIsNotNone(found, "the case-base line changed shape; update this test with it")
        self.assertEqual(int(found.group(1)), self.facts["cases"])

    def test_indian_share_matches_the_dataset(self):
        found = re.search(r"(\d+) of (\d+) cases are Indian", self.text)
        self.assertIsNotNone(found, "the Indian-share sentence changed shape")
        self.assertEqual(int(found.group(1)), self.facts["indian"])
        self.assertEqual(int(found.group(2)), self.facts["cases"])

    def test_source_figures_match_the_dataset(self):
        found = re.search(
            r"holds (\d+) documented decisions drawing on (\d+) source entries from (\d+) distinct publishers, (\d+) of them with a link",
            self.text,
        )
        self.assertIsNotNone(found, "the source sentence changed shape")
        self.assertEqual(
            [int(value) for value in found.groups()],
            [self.facts["cases"], self.facts["source_entries"], self.facts["publishers"], self.facts["with_link"]],
        )

    def test_no_stale_case_count_is_left_behind(self):
        for stale in ("59 documented decisions", "45 cases", "11 of 59"):
            self.assertNotIn(stale, self.text)


if __name__ == "__main__":
    unittest.main()
