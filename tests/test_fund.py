"""Fund returns (fund.py). Run: .venv/bin/python -m tests.test_fund"""
import unittest

from backend import fund


class Fund(unittest.TestCase):
    def test_xirr_one_year_doubling(self):
        self.assertAlmostEqual(fund.xirr([("2024-01-01", -100.0), ("2025-01-01", 200.0)]), 2 ** (365 / 366) - 1, places=6)

    def test_multiples_and_pme(self):
        flows = [{"date": "2020-01-01", "amount": -100.0, "index": 100.0}, {"date": "2021-01-01", "amount": -50.0, "index": 110.0},
                 {"date": "2023-01-01", "amount": 80.0, "index": 130.0}]
        r = fund.run(flows, 150.0, "2024-01-01", index=140.0)
        self.assertAlmostEqual(r["tvpi"], (80 + 150) / 150)
        self.assertAlmostEqual(r["dpi"], 80 / 150)
        self.assertAlmostEqual(r["rvpi"], 1.0)
        calls = 100 * 140 / 100 + 50 * 140 / 110
        self.assertAlmostEqual(r["pme"], (80 * 140 / 130 + 150) / calls)
        npv = sum(a / (1 + r["irr"]) ** ((fund._d(d) - fund._d("2020-01-01")).days / 365) for d, a in
                  [("2020-01-01", -100), ("2021-01-01", -50), ("2023-01-01", 80), ("2024-01-01", 150)])
        self.assertAlmostEqual(npv, 0, places=6)

    def test_long_span_and_undated_nav(self):
        self.assertAlmostEqual(fund.xirr([("1900-01-01", -1.0), ("2025-01-01", 2.0)]), 2 ** (365 / 45656) - 1, places=6)
        self.assertTrue(fund.run([{"date": "2020-01-01", "amount": -100.0}], 150.0, None)["error"], "a NAV needs its date")
        self.assertIn("before the last cash flow", fund.run([{"date": "2020-01-01", "amount": -100.0}], 150.0, "2019-12-31")["error"])

    def test_errors(self):
        self.assertTrue(fund.run([{"date": "2024-01-01", "amount": 50.0}], 0, None)["error"])
        self.assertIsNone(fund.xirr([("2024-01-01", -1.0)]))
        self.assertIsNone(fund.xirr([("2024-01-01", -100.0), ("2240-01-01", 500.0)]), "a mistyped year: no IRR, not an overflow")


if __name__ == "__main__":
    unittest.main()
