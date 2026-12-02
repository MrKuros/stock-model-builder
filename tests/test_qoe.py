"""Quality of earnings (qoe.py): hand-calculated cases. Run: .venv/bin/python -m tests.test_qoe"""
import unittest

from backend import qoe


def year(**kw):
    return {"revenue": 1000.0, "ebitda": 200.0, "receivables": 150.0, "inventory": 100.0, "other_ca": 30.0, "other_liab": 130.0,
            "payables": 0.0, "borrowings": 300.0, "cash": 50.0, "investments": 20.0, "cfo": 150.0, "capex": 60.0, **kw}


class Qoe(unittest.TestCase):
    def test_bridge_conversion_peg_and_debt_like(self):
        hist = [year(revenue=800.0, receivables=100.0), year(revenue=900.0), year()]
        r = qoe.run(hist, ["FY23", "FY24", "FY25"],
                    [{"label": "VRS cost (one-off)", "amount": 15.0, "source": "AR p.88"}, {"label": "Land sale gain", "amount": -5.0, "source": "AR p.90"}],
                    [{"label": "Unfunded gratuity", "amount": 12.0, "source": "note 34"}])
        self.assertAlmostEqual(r["normalised_ebitda"], 210)
        self.assertAlmostEqual(r["adjusted_margin"], 0.21)
        self.assertAlmostEqual(r["conversion"][-1]["cfo_ebitda"], 0.75)
        self.assertAlmostEqual(r["conversion"][-1]["fcf_ebitda"], 0.45)
        # NWC: FY23 100+100+30-130 = 100 on 800; FY24 150 on 900; FY25 150 on 1000
        pcts = [100 / 800, 150 / 900, 150 / 1000]
        self.assertAlmostEqual(r["peg_pct"], sum(pcts) / 3)
        self.assertAlmostEqual(r["peg"], sum(pcts) / 3 * 1000)
        self.assertAlmostEqual(r["nwc_vs_peg"], 150 - sum(pcts) / 3 * 1000)
        self.assertAlmostEqual(r["adjusted_net_debt"], 300 - 50 - 20 + 12)

    def test_moved_out_debt(self):
        # a business moved out of the base year leaves with its debt, as in the DCF's bridge (model.base_row)
        bs = {"net_block": 400.0, "reserves": 500.0, "total_assets": 1000.0, "total_liab": 1000.0}
        r = qoe.run([year(**bs), year(**bs, debt_out=100.0, revenue_out=50.0, ebitda_out=10.0)], ["FY24", "FY25"], [], [])
        self.assertAlmostEqual(r["net_debt"], 300 - 100 - 50 - 20)
        self.assertAlmostEqual(r["reported_ebitda"], 200)

    def test_missing_cash_flow(self):
        r = qoe.run([year(cfo=None)], ["FY25"], [], [])
        self.assertIsNone(r["conversion"][0]["cfo_ebitda"])
        self.assertAlmostEqual(r["normalised_ebitda"], 200)


if __name__ == "__main__":
    unittest.main()
