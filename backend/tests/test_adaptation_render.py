"""The suggested-adaptation card must never open with a label and no text.

A live run came back with an empty `change` on three adaptations and only a rationale, and the card
printed "Why: ..." with nothing before it. The rule now lives in frontend/src/adaptation.mjs, which
is plain JavaScript so it can be exercised without a bundler; this test runs that suite from the
offline Python suite so CI covers it.
"""
import shutil
import subprocess
import unittest
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
SUITE = FRONTEND / "test" / "adaptation.test.mjs"


class AdaptationRenderTest(unittest.TestCase):
    def test_the_card_suite_is_present(self):
        self.assertTrue(SUITE.is_file(), f"missing {SUITE}")

    def test_empty_change_does_not_produce_a_bare_label(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        proc = subprocess.run([node, "--test", str(SUITE)], cwd=str(FRONTEND),
                              capture_output=True, text=True, timeout=120)
        version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        detail = (f"node {version}\n" + (proc.stdout or "")[-3000:] + (proc.stderr or "")[-2000:])
        # node exits non-zero when a test fails. Its reporter output is not asserted on: the default
        # reporter differs between node versions, and a CI runner is not the machine this was written on.
        self.assertEqual(proc.returncode, 0, detail)
