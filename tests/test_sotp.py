"""Sum of the parts (sotp.py): hand-calculated cases. Run: .venv/bin/python -m tests.test_sotp"""
import unittest

from backend import sotp


class Parts(unittest.TestCase):
    def test_sum_and_bridge(self):
        r = sotp.run([{"name": "Cement", "kind": "segment", "ebitda": 100.0, "multiple": 10.0},
                      {"name": "Chemicals", "kind": "segment", "ebitda": 50.0, "multiple": 14.0},
                      {"name": "Listed sub", "kind": "listed", "value": 400.0},
                      {"name": "Loss-making unit", "kind": "segment", "ebitda": -5.0, "multiple": 8.0}],
                     0.2, {"net": -300.0, "nci": 0.1, "shares": 10.0}, group_ebitda=160.0)
        # 1000 + 700 + 400 x 0.8 = 2020; equity (2020 - 300) x 0.9 = 1548; / 10 = 154.8
        self.assertAlmostEqual(r["ev"], 2020)
        self.assertAlmostEqual(r["equity"], 1548)
        self.assertAlmostEqual(r["per_share"], 154.8)
        self.assertIsNone(r["parts"][3]["ev"], "a loss-making segment has no EBITDA value")
        self.assertIn("not valued", r["parts"][3]["note"], "and the build-up says why, instead of dropping it silently")
        self.assertEqual(r["parts"][0]["note"], "EBITDA x multiple")
        self.assertAlmostEqual(r["unallocated"], 160 - 145)

    def test_minority_floor(self):
        # net debt above the parts' value: minorities claim nothing of negative equity, as the DCF's bridge
        r = sotp.run([{"name": "Core", "kind": "segment", "ebitda": 10.0, "multiple": 5.0}], 0.0, {"net": -300.0, "nci": 0.2, "shares": 10.0})
        self.assertAlmostEqual(r["equity"], 50 - 300)
        self.assertIsNone(r["per_share"])

    def test_empty(self):
        r = sotp.run([], 0.0, {"net": 0.0, "nci": 0.0, "shares": 10.0})
        self.assertIsNone(r["ev"])
        self.assertIsNone(r["per_share"])


if __name__ == "__main__":
    unittest.main()
