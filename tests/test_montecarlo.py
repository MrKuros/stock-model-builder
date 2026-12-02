"""Monte Carlo (montecarlo.py). Run: .venv/bin/python -m tests.test_montecarlo"""
import unittest

from fastapi.testclient import TestClient

from backend import demo_server
from backend import lbo
from backend import model
from backend import montecarlo
from backend import server
from tests.test_demo import request_for


class MonteCarlo(unittest.TestCase):
    def setUp(self):
        c = TestClient(demo_server.app)
        b = request_for(c.get("/api/sample").json())
        self.req = server.ModelRequest(**{**b, "valuation": {**b["valuation"], "price": 1600, "shares": 5}})
        self.co, sc, self.n, self.out = self.req.projection()
        self.base = model.expand(sc["base"], self.n)
        self.v = self.req.dcf(self.co, sc, self.n, self.out)
        self.bridge = {"net": self.v["cash"] + self.v["investments"] - self.v["borrowings"], "nci": self.v["nci"], "shares": 5.0}

    def test_zero_spread_reproduces_the_dcf(self):
        r = montecarlo.dcf(self.co["hist"], self.base, self.v["period"], self.v["wacc"], self.v["g"], self.bridge, 1600,
                           {"paths": 50, "growth_sd": 0, "margin_sd": 0, "wacc_sd": 0, "g_sd": 0})
        self.assertAlmostEqual(r["values"]["p50"], self.v["scenarios"]["base"]["per_share"], places=6)
        self.assertAlmostEqual(r["values"]["p5"], r["values"]["p95"], places=9)

    def test_spread_is_seeded_and_centred(self):
        a = montecarlo.dcf(self.co["hist"], self.base, self.v["period"], self.v["wacc"], self.v["g"], self.bridge, 1600, {"paths": 800})
        b = montecarlo.dcf(self.co["hist"], self.base, self.v["period"], self.v["wacc"], self.v["g"], self.bridge, 1600, {"paths": 800})
        self.assertEqual(a["values"]["p50"], b["values"]["p50"], "seeded: the same answer each time")
        s = a["values"]
        self.assertLess(s["p5"], s["p50"])
        self.assertLess(s["p50"], s["p95"])
        self.assertLess(abs(s["p50"] / self.v["scenarios"]["base"]["per_share"] - 1), 0.25)
        self.assertEqual(sum(s["hist"]["counts"]), s["n"])

    def test_lbo(self):
        ops = lbo.operating_case(self.out["base"], self.base["tax_rate"])
        a = lbo.analyse(self.co["hist"][-1]["ebitda"], ops, {}, 12.0)
        r = montecarlo.lbo_irr(self.co["hist"][-1]["ebitda"], ops, a["inputs"], {"paths": 400})
        self.assertLess(r["irr"]["p5"], a["returns"]["irr"])
        self.assertGreater(r["irr"]["p95"], a["returns"]["irr"])
        flat = montecarlo.lbo_irr(self.co["hist"][-1]["ebitda"], ops, a["inputs"], {"paths": 20, "exit_sd": 0, "ebitda_sd": 0})
        self.assertAlmostEqual(flat["irr"]["p50"], a["returns"]["irr"], places=9)
        # heavy debt and a falling exit multiple wipe some draws out: they count at -100%, not dropped
        risky = lbo.analyse(self.co["hist"][-1]["ebitda"], ops, {"tranches": [{"name": "Debt", "multiple": 9.0, "rate": 0.14, "amort": 0.0, "sweep": True, "pik": True}]}, 12.0)
        w = montecarlo.lbo_irr(self.co["hist"][-1]["ebitda"], ops, risky["inputs"], {"paths": 400, "exit_sd": 4.0, "ebitda_sd": 0.3})
        self.assertGreater(w["wipeouts"], 0)
        self.assertEqual(w["irr"]["n"], 400 - w["unbuilt"])
        self.assertAlmostEqual(min(w["irr"]["p5"], -1.0), -1.0)


if __name__ == "__main__":
    unittest.main()
