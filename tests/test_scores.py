"""Credit statistics and quality scores (scores.py): hand-calculated cases. Run: .venv/bin/python -m tests.test_scores"""
import unittest

from backend import scores


def year(**kw):
    base = {"revenue": 1000.0, "cogs": 600.0, "ebitda": 200.0, "other_income": 10.0, "interest": 20.0, "pbt": 150.0, "tax": 37.5,
            "pat": 112.5, "share_cap": 50.0, "reserves": 450.0, "borrowings": 300.0, "other_liab": 150.0, "total_assets": 950.0,
            "receivables": 150.0, "inventory": 120.0, "other_ca": 30.0, "cash": 50.0, "investments": 40.0, "cfo": 160.0}
    return {**base, **kw}


class Credit(unittest.TestCase):
    def test_ratios(self):
        c = scores.credit([year()], ["FY25"])[0]
        self.assertAlmostEqual(c["debt_ebitda"], 1.5)
        self.assertAlmostEqual(c["nd_ebitda"], (300 - 50 - 40) / 200)
        self.assertAlmostEqual(c["ebitda_cover"], 10)
        self.assertAlmostEqual(c["ebit_cover"], 170 / 20)
        self.assertAlmostEqual(c["debt_equity"], 0.6)
        self.assertAlmostEqual(c["cfo_debt"], 160 / 300)
        self.assertIsNone(scores.credit([year(interest=0.0)], ["FY25"])[0]["ebitda_cover"])
        # debt under 1% of total assets: debt-free in substance, CFO / debt is NM, not 1600%
        self.assertIsNone(scores.credit([year(borrowings=9.0)], ["FY25"])[0]["cfo_debt"])
        self.assertAlmostEqual(scores.credit([year(borrowings=10.0)], ["FY25"])[0]["cfo_debt"], 16.0)

    def test_moved_out_base_year(self):
        # the last year is the DCF's base: without the moved-out business's debt, net assets and EBITDA; earlier years as reported
        bs = {"net_block": 500.0, "total_liab": 950.0}
        moved = year(**bs, debt_out=100.0, assets_out=150.0, revenue_out=100.0, ebitda_out=40.0)
        prev, last = scores.credit([year(**bs), moved], ["FY24", "FY25"])
        self.assertAlmostEqual(prev["nd_ebitda"], (300 - 50 - 40) / 200)
        self.assertAlmostEqual(last["net_debt"], 200 - 50 - 40)
        self.assertAlmostEqual(last["debt_ebitda"], 200 / 160)
        self.assertAlmostEqual(last["nd_ebitda"], (200 - 50 - 40) / 160)
        self.assertAlmostEqual(last["debt_equity"], 200 / (500 - 50))
        self.assertAlmostEqual(last["ebitda_cover"], 160 / 20)


class Altman(unittest.TestCase):
    def test_z_and_z_double_prime(self):
        h = year()
        wc, ta, liab = 150 + 120 + 30 + 50 - 150, 950.0, 950.0 - 500
        z = scores.altman(h, mcap=1800.0, manufacturer=True)
        want = 1.2 * wc / ta + 1.4 * 450 / ta + 3.3 * 170 / ta + 0.6 * 1800 / liab + 1.0 * 1000 / ta
        self.assertAlmostEqual(z["z"], want)
        self.assertEqual(z["zone"], "safe" if want > 2.99 else "distress" if want < 1.81 else "grey")
        zz = scores.altman(h)
        self.assertAlmostEqual(zz["z"], 3.25 + 6.56 * wc / ta + 3.26 * 450 / ta + 6.72 * 170 / ta + 1.05 * 500 / liab)
        self.assertIn("Z''", zz["model"])


class Piotroski(unittest.TestCase):
    def test_signals(self):
        p = year()
        h = year(pat=140.0, cfo=180.0, borrowings=250.0, cogs=580.0, revenue=1100.0, total_assets=1000.0)
        f = scores.piotroski(h, p, year())
        got = {s["label"]: s["pass"] for s in f["signals"]}
        self.assertEqual(got["Profitable (ROA > 0)"], 1)
        self.assertEqual(got["ROA rose"], 1)  # 140/950 vs 112.5/950
        self.assertEqual(got["Cash from operations above profit (quality of earnings)"], 1)
        self.assertEqual(got["Debt / assets fell"], 1)
        self.assertIsNone(got["Current ratio rose"])
        self.assertEqual(got["Gross margin rose"], 1)  # 520/1100 vs 400/1000
        self.assertEqual((f["score"], f["tested"]), (8, 8))
        # equity up by more than retained profit: new shares sold; a bonus issue (reserves into capital) is not
        f2 = scores.piotroski(year(share_cap=60.0, reserves=600.0, pat=50.0, cogs=None), p)
        g2 = {s["label"]: s["pass"] for s in f2["signals"]}
        self.assertEqual(g2["No new shares issued"], 0)
        self.assertIsNone(g2["Gross margin rose"])
        self.assertIsNone(g2["ROA rose"], "without the year before, last year's ROA has no opening assets")
        bonus = scores.piotroski(year(share_cap=100.0, reserves=400.0), p)
        self.assertEqual({s["label"]: s["pass"] for s in bonus["signals"]}["No new shares issued"], 1)


class DuPontRoic(unittest.TestCase):
    def test_dupont_multiplies_to_roe_and_roic(self):
        rows = [year(), year(pat=130.0, total_assets=1050.0, reserves=520.0)]
        d = scores.dupont(rows, ["FY24", "FY25"])[1]
        avg_ta, avg_eq = (950 + 1050) / 2, (500 + 570) / 2
        self.assertAlmostEqual(d["roe"], 130 / avg_eq)
        self.assertAlmostEqual(d["net_margin"] * d["asset_turnover"] * d["equity_multiplier"], d["roe"])
        r = scores.roic([year()], ["FY25"], 0.12)[0]
        ic = 500 + 300 - 50 - 40
        nopat = (150 + 20 - 10) * (1 - 0.25)
        self.assertAlmostEqual(r["roic"], nopat / ic)
        self.assertAlmostEqual(r["economic_profit"], (nopat / ic - 0.12) * ic)


if __name__ == "__main__":
    unittest.main()
