"""Other intrinsic methods (model.intrinsic): the dividend discount model, residual income with a fading excess return,
and the cross-checks on the multiples. Numbers worked out by hand on a two-year forecast, then on the sample company
and the test bank, through the football field and /api/project. Offline. The Excel 'DDM & RI' sheet is checked
against these numbers after a LibreOffice recalculation in tests/test_model.py (_same_intrinsic).
Run: .venv/bin/python -m tests.test_intrinsic"""
import statistics
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import deals, demo_server, lender, model
from tests.test_demo import request_for
from tests.test_model import bank_company, bank_scenarios, fake_export

# Two forecast years from an opening book of Rs 1,000 cr (share capital 10): profit 100 then 127.2, 40% paid out.
# Closing books 1,000 + 100 - 40 = 1,060 and 1,060 + 127.2 - 50.88 = 1,136.32. Ke 10%, terminal growth 0, 10 crore shares.
ROWS = [{"pat": 100.0, "dividend": 40.0, "share_cap": 10.0, "reserves": 1050.0},
        {"pat": 127.2, "dividend": 50.88, "share_cap": 10.0, "reserves": 1126.32}]


def near(a, b, tol=1e-4):
    return a is not None and abs(a - b) <= tol * max(1, abs(b))


class ByHand(unittest.TestCase):
    def test_dividend_discount(self):
        x = model.intrinsic({"base": ROWS}, 1000.0, 0.10, 0.0, 10.0, 50.0)["scenarios"]["base"]["ddm"]
        # DPS 4.00 and 5.088; PV 4 / 1.1 = 3.6364 and 5.088 / 1.21 = 4.2050; terminal 5.088 x 1.00 / 0.10 = 50.88,
        # PV 50.88 / 1.21 = 42.0496; value 3.6364 + 4.2050 + 42.0496 = 49.8909 a share
        self.assertEqual(x["dps"], [4.0, 5.088])
        for got, want in ((x["pv_sum"], 7.8413), (x["tv"], 50.88), (x["pv_tv"], 42.0496), (x["per_share"], 49.8909),
                          (x["payout"], 0.4), (x["upside"], 49.8909 / 50 - 1)):
            self.assertTrue(near(got, want), (got, want))
        self.assertIsNone(x["error"])
        self.assertIsNone(x["warning"])  # 12% return on book x 60% kept = 7.2% can fund 0% growth

    def test_residual_income_fades(self):
        i = model.intrinsic({"base": ROWS}, 1000.0, 0.10, 0.0, 10.0, 50.0)
        x = i["scenarios"]["base"]["ri"]
        # RI 100 - 10% x 1,000 = 0 and 127.2 - 10% x 1,060 = 21.2 (PV 17.5207). Steady RoE 127.2 / 1,060 = 12%, so
        # 2% x 1,136.32 = 22.7264 a year above Ke, falling by a tenth each year: 22.7264 x sum((10-k)/10 / 1.1^(k+1),
        # k = 0..9) = 22.7264 x 3.85543 = 87.6201 at the year-2 end, PV 72.4133. Value 1,000 + 17.5207 + 72.4133.
        self.assertEqual(x["ri"][0], 0.0)
        for got, want in ((x["ri"][1], 21.2), (x["pv_sum"], 17.5207), (x["roe"], 0.12), (x["tv"], 87.6201),
                          (x["pv_tv"], 72.4133), (x["value"], 1089.9340), (x["per_share"], 108.9934)):
            self.assertTrue(near(got, want), (got, want))
        self.assertEqual(x["books"], [1000.0, 1060.0, 1136.32])
        self.assertEqual(i["bvps"], 100.0)
        self.assertEqual(i["fade_years"], 10)
        # held forever (the lender's headline) instead of fading: 22.7264 / (10% - 0%) = 227.264 at the year-2 end
        held = model.residual_income([r["pat"] for r in ROWS], x["books"], 0.10, 0.0)
        self.assertTrue(near(held["tv"], 227.264) and near(held["value"], 1000 + 17.5207 + 227.264 / 1.21), held)

    def test_refusals(self):
        no_div = [dict(r, dividend=0.0) for r in ROWS]
        d = model.intrinsic({"base": no_div}, 1000.0, 0.10, 0.0, 10.0, 50.0)["scenarios"]["base"]["ddm"]
        self.assertIn("almost no dividend", d["error"])
        self.assertIsNone(d["per_share"])
        close = model.intrinsic({"base": ROWS}, 1000.0, 0.10, 0.096, 10.0, 50.0)["scenarios"]["base"]
        self.assertIn("0.5 pp above terminal growth", close["ddm"]["error"])
        self.assertIsNotNone(close["ri"]["per_share"], "the fade has an end, so residual income needs no Gordon value")
        no_book = model.intrinsic({"base": ROWS}, -5.0, 0.10, 0.0, 10.0, 50.0)["scenarios"]["base"]["ri"]
        self.assertIn("Book equity is zero or negative", no_book["error"])
        no_shares = model.intrinsic({"base": ROWS}, 1000.0, 0.10, 0.0, None, 50.0)["scenarios"]["base"]
        self.assertIn("No share count", no_shares["ddm"]["error"])
        self.assertIn("No share count", no_shares["ri"]["error"])
        # growth the kept profit can't pay for: 12% x 60% = 7.2% < 8%
        warn = model.intrinsic({"base": ROWS}, 1000.0, 0.10, 0.08, 10.0, 50.0)["scenarios"]["base"]["ddm"]
        self.assertIn("more than the profit kept back can pay for", warn["warning"])


class SampleCompany(unittest.TestCase):
    """The sample company (backend.sample.fake_export) at its defaults: Ke 13.5% (6.5% + 1.0 x 7%), terminal growth 5%."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as t:
            fake_export(Path(t) / "e.xlsx")
            cls.co = model.parse_export(Path(t) / "e.xlsx")
        a = model.default_assumptions(cls.co["hist"])
        ex = {s: model.expand({k: {"start": v, "end": None} for k, v in a.items()}, 5) for s in model.SCENARIOS}
        cls.projs = {s: model.project(cls.co["hist"], ex[s], 5) for s in model.SCENARIOS}
        cls.v = model.valuation(cls.projs, cls.co["hist"], None, ex["base"], cls.co["market"])

    def test_values(self):
        i, rows, last = self.v["intrinsic"], self.projs["base"], self.co["hist"][-1]
        x = i["scenarios"]["base"]
        ke, g, sh = 0.135, 0.05, 5.0
        self.assertTrue(near(i["ke"], ke) and i["book"] == last["share_cap"] + last["reserves"] == 1170.0)
        dps = [r["dividend"] / sh for r in rows]
        ddm = sum(d / (1 + ke) ** (t + 1) for t, d in enumerate(dps)) + dps[-1] * (1 + g) / (ke - g) / (1 + ke) ** 5
        self.assertTrue(near(x["ddm"]["per_share"], ddm, 1e-9) and near(ddm, 400.6107), ddm)
        books = [1170.0] + [r["share_cap"] + r["reserves"] for r in rows]
        roe = rows[-1]["pat"] / books[-2]
        fade = sum((roe - ke) * (10 - k) / 10 * books[-1] * (1 + g) ** k / (1 + ke) ** (k + 1) for k in range(10))
        ri = 1170.0 + sum((r["pat"] - ke * b) / (1 + ke) ** (t + 1) for t, (r, b) in enumerate(zip(rows, books))) + fade / (1 + ke) ** 5
        self.assertTrue(near(x["ri"]["per_share"], ri / sh, 1e-9) and near(ri / sh, 632.2608), ri)

    def test_cross_checks(self):
        c, rows, last = self.v["intrinsic"]["scenarios"]["base"]["cross"], self.projs["base"], self.co["hist"][-1]
        mcap = 1600.0 * 5.0
        growth = (rows[-1]["pat"] / last["pat"]) ** (1 / 5) - 1
        self.assertTrue(near(c["pe_next"], mcap / rows[0]["pat"], 1e-9) and near(c["eps_growth"], growth, 1e-9))
        self.assertTrue(near(c["peg"], mcap / rows[0]["pat"] / (growth * 100), 1e-9) and near(c["peg"], 1.3843), c["peg"])
        ev = mcap + model._debt(last) - last["cash"] - last["investments"]  # no minorities in the sample
        self.assertTrue(near(c["ev_sales_last"], ev / last["revenue"], 1e-9) and near(c["ev_sales_next"], ev / rows[0]["revenue"], 1e-9))
        m = self.co["market"]
        pes = [p * s / h["pat"] for p, s, h in zip(m["price_hist"], m["shares_hist"], self.co["hist"]) if p and h["pat"] > 0]
        self.assertTrue(near(c["pe_median"], statistics.median(pes), 1e-9))
        self.assertTrue(near(c["at_median_pe"], statistics.median(pes) * rows[0]["pat"] / 5.0, 1e-9))

    def test_football_and_api(self):
        ff = deals.football(self.v["scenarios"], [], None, None, None, self.v["price"], self.v["intrinsic"])
        groups = {b["group"]: b for b in ff["bars"]}
        self.assertEqual(set(groups), {"DCF", "Dividend discount", "Residual income"})
        self.assertTrue(near(groups["Dividend discount"]["mid"], self.v["intrinsic"]["scenarios"]["base"]["ddm"]["per_share"], 1e-12))
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        body["valuation"] = {**body["valuation"], "price": 1600, "shares": 5}
        d = c.post("/api/project", json=body).json()
        i = d["valuation"]["intrinsic"]["scenarios"]["base"]
        self.assertIsNotNone(i["ri"]["per_share"])
        self.assertIn("Residual income", {b["group"] for b in d["deals"]["football"]["bars"]})


class Bank(unittest.TestCase):
    """The test bank (tests.test_model.bank_company): the faded residual income sits beside the lender's own (held
    forever), both from the same function, and the dividend discount runs on its 20% payout."""

    def test_lender(self):
        co = bank_company()
        sc = bank_scenarios(lender, co)
        ex = {s: model.expand(sc[s], 5) for s in model.SCENARIOS}
        projs = {s: lender.project(co["hist"], ex[s], 5) for s in model.SCENARIOS}
        v = lender.valuation(projs, co["hist"], None, co["market"])
        rows, b0, ke, g = projs["base"], co["hist"][-1]["equity"], 0.135, 0.05
        x = v["intrinsic"]["scenarios"]["base"]
        self.assertIsNone(x["cross"], "a lender's multiples are on its own valuation page")
        books = [b0] + [r["equity"] for r in rows]
        pv = sum((r["pat"] - ke * b) / (1 + ke) ** (t + 1) for t, (r, b) in enumerate(zip(rows, books)))
        roe = rows[-1]["pat"] / books[-2]
        held = b0 + pv + (roe - ke) * books[-1] / (ke - g) / (1 + ke) ** 5
        self.assertTrue(near(v["scenarios"]["base"]["equity"], held, 1e-9), "the lender's headline residual income is unchanged")
        fade = sum((roe - ke) * (10 - k) / 10 * books[-1] * (1 + g) ** k / (1 + ke) ** (k + 1) for k in range(10))
        self.assertTrue(near(x["ri"]["value"], b0 + pv + fade / (1 + ke) ** 5, 1e-9))
        self.assertLess(x["ri"]["per_share"], v["scenarios"]["base"]["per_share"], "RoE above Ke: fading it is worth less")
        dps = [r["dividend"] / 10.0 for r in rows]
        ddm = sum(d / (1 + ke) ** (t + 1) for t, d in enumerate(dps)) + dps[-1] * (1 + g) / (ke - g) / (1 + ke) ** 5
        self.assertTrue(near(x["ddm"]["per_share"], ddm, 1e-9) and near(x["ddm"]["payout"], 0.2), x["ddm"])


if __name__ == "__main__":
    unittest.main()
