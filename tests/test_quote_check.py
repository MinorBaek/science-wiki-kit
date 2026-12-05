"""tools/quote_check.py: its self-test (ligatures, hyphens, page breaks, wrong page, control phrase)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import quote_check  # noqa: E402


class SelfTest(unittest.TestCase):
    def test_self_test_passes(self):
        self.assertEqual(quote_check.self_test(), 0)

    def test_control_phrase_stops_a_broken_matcher(self):
        with self.assertRaises(SystemExit) as cm:
            quote_check.check("| quote | page |\n|---|---|\n| x y z | 1 |", [[(1, quote_check.CONTROL)]])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
