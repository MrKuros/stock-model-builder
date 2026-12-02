"""Merger model (merger.py): hand-calculated cases. Run: .venv/bin/python -m tests.test_merger"""
import unittest

from backend import merger

ACQ = {"pat": [100.0, 110.0, 120.0], "ebitda": [200.0, 220.0, 240.0], "shares": 10.0, "price": 200.0, "cash": 50.0, "net_debt": 100.0}
TGT = merger.target_snapshot("Target", [{"pat": 20.0, "ebitda": 40.0}, {"pat": 22.0, "ebitda": 44.0}, {"pat": 24.0, "ebitda": 48.0}],
                             shares=5.0, price=40.0, book=120.0, net_debt=30.0, ebitda_last=38.0)
TERMS = {**merger.DEFAULTS, "premium": 0.25, "stake": 1.0, "stock": 0.5, "cash_used": 50.0, "debt_rate": 0.10, "cash_yield": 0.06,
         "synergies": 10.0, "phase": [0.5, 1.0, 1.0], "integration": 4.0, "fees": 0.01, "intangibles": 0.2, "amort_years": 10, "tax": 0.25}


class Deal(unittest.TestCase):
    def test_hand_calculated_year_one(self):
        r = merger.run(ACQ, TGT, TERMS)
        d = r["deal"]
        # offer 50/share x 5 = 250; half stock: 125 / 200 = 0.625 new shares; cash 125 + fees 2.5: 50 from cash, 77.5 new debt
        self.assertAlmostEqual(d["offer_price"], 50)
        self.assertAlmostEqual(d["value"], 250)
        self.assertAlmostEqual(d["new_shares"], 0.625)
        self.assertAlmostEqual(d["from_cash"], 50)
        self.assertAlmostEqual(d["new_debt"], 77.5)
        # premium over book 250 - 120 = 130: 20% intangibles 26 (amortised 2.6/yr), goodwill 104
        self.assertAlmostEqual((d["intangibles"], d["goodwill"], d["amortisation"]), (26, 104, 2.6))
        # year 1: synergies 5; adjustments (5 - 7.75 - 3 - 2.6 - 4) x 0.75 = -9.2625; PAT 100 + 20 - 9.2625 = 110.7375
        y = r["years"][0]
        self.assertAlmostEqual(y["adjustments"], (5 - 7.75 - 3 - 2.6 - 4) * 0.75)
        self.assertAlmostEqual(y["pat_pf"], 110.7375)
        self.assertAlmostEqual(y["eps_pf"], 110.7375 / 10.625)
        self.assertAlmostEqual(y["accretion"], (110.7375 / 10.625) / 10 - 1)
        # breakeven: synergies S with (110.7375 - 3.75 + 0.75 S) / 10.625 = 10
        s = y["breakeven_synergies"]
        self.assertAlmostEqual((110.7375 - 5 * 0.75 + s * 0.75) / 10.625, 10)
        self.assertAlmostEqual(r["ownership"]["target_holders"], 0.625 / 10.625)
        self.assertAlmostEqual(r["leverage"]["net_debt"], 100 + 30 + 77.5 + 50)
        # a minority stake isn't consolidated; typed cash is capped at what the acquirer has
        minority = merger.run(ACQ, TGT, {**TERMS, "stake": 0.2, "cash_used": 500.0})
        self.assertAlmostEqual(minority["leverage"]["net_debt"], 100 + minority["deal"]["new_debt"] + minority["deal"]["from_cash"])
        self.assertEqual(merger.run(ACQ, TGT, {**TERMS, "cash_used": 500.0})["deal"]["from_cash"], 50.0, "never more than the acquirer's cash")
        self.assertAlmostEqual(d["implied_ev_ebitda"], (250 + 30) / 38)
        self.assertTrue(any("open offer" in f for f in r["flags"]))

    def test_all_stock_and_grid(self):
        a = merger.analyse(ACQ, TGT, {**TERMS, "stock": 1.0, "synergies": 0.0, "integration": 0.0, "intangibles": 0.0})
        y = a["years"][1]
        # no debt or amortisation; the fee (1% of 250 = 2.5) is paid from cash, which loses 6% after tax
        self.assertAlmostEqual(y["pat_pf"], 110 + 22 - 2.5 * 0.06 * 0.75)
        g = a["grid"]["accretion"]
        self.assertEqual(len(g), 5)
        self.assertGreater(g[0][4], g[4][4], "a lower premium dilutes less")

    def test_errors(self):
        self.assertTrue(merger.run(ACQ, {**TGT, "price": None}, TERMS)["error"])
        self.assertIsNone(merger.analyse(ACQ, None, {}))
        snap = merger.target_snapshot("T", [{"pat": 1.0, "ebitda": 2.0}] * 3, -3.0, 0.0, 10.0, 0.0, 2.0)
        self.assertEqual((snap["shares"], snap["price"]), (None, None), "a non-positive count or price is a missing one")


if __name__ == "__main__":
    unittest.main()
