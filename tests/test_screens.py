"""Screens and the sector scorecard, server side: the library rows carry the reported lines and NSE industry, saved
screens round-trip through models/screens.json (a damaged file is never overwritten), and an NSE sector's companies
come from the Nifty Total Market list. Run: .venv/bin/python -m tests.test_screens"""
import copy
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import model
from backend import server
from backend import sources
from tests.test_model import bank_company


class Screens(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root, self.models = Path(self.tmp.name), server.MODELS
        server.MODELS = self.root  # never the real library
        self.client = TestClient(server.app)

    def tearDown(self):
        server.MODELS = self.models
        self.tmp.cleanup()

    def test_history_lines(self):
        hist = [{"revenue": 100.0, "pat": float("nan"), "roce": 0.2}, {"revenue": 120.0, "pat": 12.0, "roce": None}]
        h = server.screen_history(hist, ["FY2024", "FY2025"])
        self.assertEqual(h["years"], ["FY2024", "FY2025"])
        self.assertEqual(set(h["lines"]), set(server.SCREEN_LINES))
        self.assertEqual(h["lines"]["revenue"], [100.0, 120.0])
        self.assertEqual(h["lines"]["pat"], [None, 12.0], "a non-finite value is no value")
        self.assertEqual(h["lines"]["ebitda"], [None, None])
        bank = server.screen_history([{"total_income": 50.0, "pat": 5.0}], ["FY2025"])
        self.assertEqual(bank["lines"]["revenue"], [50.0], "a lender's revenue is its total income")

    def test_library_rows(self):
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        company = copy.deepcopy(parsed["company"])
        company["source"] = {"symbol": "TESTIND", "exchange": "NSE", "basis": "consolidated", "industry": "Capital Goods"}
        doc = server.ModelDoc.model_validate({"version": 6, "company": company, "n": 5,
                                              "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}})
        server.save_model(doc, self.root)
        b = bank_company()
        bdoc = server.ModelDoc.model_validate({"version": 6, "company": b, "n": 5, "scenarios": {
            s: {k: {"start": v, "end": None} for k, v in server.lender.defaults(b["hist"]).items()} for s in model.SCENARIOS}})
        server.save_model(bdoc, self.root)
        rows = {r["company"]: r for r in self.client.get("/api/models").json()}
        row = rows[company["name"]]
        self.assertEqual(row["industry"], "Capital Goods")
        h = row["history"]
        self.assertEqual(h["years"], parsed["years"])
        self.assertEqual(h["lines"]["revenue"], [x["revenue"] for x in parsed["company"]["hist"]])
        self.assertTrue(all(v is None or math.isfinite(v) for vs in h["lines"].values() for v in vs))
        self.assertIsNotNone(h["lines"]["roce"][-1], "ROCE as the model computes it")
        self.assertEqual(set(row["multiples"]), {"pe", "ev_ebitda", "pb"})
        lrow = rows[b["name"]]
        self.assertTrue(lrow["lender"])
        self.assertEqual(lrow["history"]["lines"]["revenue"], [x["total_income"] for x in b["hist"]])
        self.assertIsNone(lrow["industry"])

    def test_library_shareholding(self):
        """Screens and Compare: a row carries the shareholding kept with its model (`holding`, with the change over a
        year), or None when it was never read: never zeros. Keeping it writes no new version and moves no saved_at."""
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        doc = server.ModelDoc.model_validate({"version": 6, "company": copy.deepcopy(parsed["company"]), "n": 5,
                                              "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}})
        mid, at = server.save_model(doc, self.root)
        self.assertNotIn("holding", (self.root / f"{mid}.json").read_text(), "saved as before until it is read")
        row = self.client.get("/api/models").json()[0]
        self.assertIsNone(row["holding"], "not read yet")
        q = lambda d, p, f, pl: {"date": d, "promoter": p, "fpi": f, "dii": 12.0, "mf": 5.0, "retail": 6.0, "pledge": pl}  # noqa: E731
        snap = {"latest": q("2026-09-30", 60.0, 20.0, 5.0), "previous": q("2026-06-30", 61.0, 19.0, 5.0),
                "year_ago": q("2025-09-30", 62.5, 18.0, 9.0), "source": "https://nsearchives.nseindia.in/x.xml", "read_at": "2026-11-01T10:00:00"}
        r = self.client.post("/api/models/holding", json={"slug": mid.split("/")[0], "holding": snap})
        self.assertEqual(r.json(), {"kept": True})
        rows = self.client.get("/api/models").json()
        self.assertEqual((len(rows), rows[0]["saved_at"]), (1, at), "in place: no new version, saved_at unchanged")
        h = rows[0]["holding"]
        self.assertEqual(h["change"], {"promoter": -2.5, "fpi": 2.0, "dii": 0.0, "mf": 0.0, "retail": 0.0, "pledge": -4.0}, "worked out here, in pp")
        self.assertEqual(h["latest"]["promoter"], 60.0)

    def test_compare_fields(self):
        """Compare companies: the rows carry the lines for interest cover, working-capital days, dividend yield and a
        lender's NIM, RoA, GNPA % and capital ratio; market cap; and the Credit & scores page's Piotroski F and Altman Z."""
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        doc = {"version": 6, "company": copy.deepcopy(parsed["company"]), "n": 5, "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}}
        server.save_model(server.ModelDoc.model_validate(doc), self.root)
        b = bank_company()
        server.save_model(server.ModelDoc.model_validate({"version": 6, "company": b, "n": 5, "scenarios": {
            s: {k: {"start": v, "end": None} for k, v in server.lender.defaults(b["hist"]).items()} for s in model.SCENARIOS}}), self.root)
        rows = {r["company"]: r for r in self.client.get("/api/models").json()}
        row, lrow = rows[parsed["company"]["name"]], rows[b["name"]]
        hist = parsed["company"]["hist"]
        for k in ("pbt", "interest", "receivables", "inventory", "dividend", "total_assets"):
            self.assertEqual(row["history"]["lines"][k], [h[k] for h in hist], k)
        self.assertEqual(len(row["history"]["lines"]["payables"]), len(hist), "payables: the upgraded history's (split from other liabilities)")
        # the same scores the Credit & scores page shows for this model
        proj = self.client.post("/api/project", json=doc).json()
        q = proj["quality"]
        self.assertEqual(row["quality"], {"piotroski": {"score": q["piotroski"]["score"], "tested": q["piotroski"]["tested"]},
                                          "altman": {k: q["altman"][k] for k in ("z", "zone", "model")}})
        v = proj["valuation"]
        self.assertAlmostEqual(row["mcap"], v["price"] * v["shares"])
        # a lender: NII, total assets, GNPA % and the capital ratio as reported; no Piotroski or Altman
        lh = server.lender.derive(b["hist"]) if "nii" not in b["hist"][-1] else b["hist"]
        self.assertEqual(lrow["history"]["lines"]["nii"][-1], lh[-1]["nii"])
        self.assertEqual(lrow["history"]["lines"]["total_assets"][-1], lh[-1]["total_assets"])
        self.assertIsNone(lrow["quality"])
        self.assertIn("mcap", lrow)

    def test_library_delivery(self):
        """The High delivery % screen: the library rows' NSE symbols get delivery %, turnover and NSE's official close
        from one published bhavcopy (POST /api/market/eod, merged in the browser by Market.tsx withEod)."""
        from datetime import datetime
        from backend import market
        from tests.test_market import local_mode, published
        local_mode(self)
        market._latest.clear()
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        for sym, name in (("TCS", "Tata Consultancy Services Ltd"), ("M&M", "Mahindra & Mahindra Ltd"), ("NOTRADED", "Quiet Ltd")):
            company = {**copy.deepcopy(parsed["company"]), "name": name, "source": {"symbol": sym, "exchange": "NSE"}}
            server.save_model(server.ModelDoc.model_validate({"version": 6, "company": company, "n": 5,
                                                              "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}}), self.root)
        syms = sorted(r["symbol"] for r in self.client.get("/api/models").json())
        asked = []
        with patch.object(sources.Client, "fetch", side_effect=published(asked)), \
                patch.object(market, "datetime", wraps=datetime) as dt:
            dt.now.return_value = datetime(2026, 12, 2, 20, 0)
            e = self.client.post("/api/market/eod", json={"symbols": syms}).json()
        self.assertEqual(e["date"], "2026-12-02")
        self.assertEqual({s: (r["delivery"], r["turnover"], r["close"]) for s, r in e["rows"].items()},
                         {"TCS": (0.4227, 894.9767, 2522.3), "M&M": (0.5338, 623.8359, 3428.2)}, "a symbol not traded is left out")
        self.assertEqual(len(asked), 1, "one file serves the whole library")

    def test_library_technicals(self):
        """Each library row carries technicals.summary of the prices saved with that model (None without prices), quickly."""
        import json
        import time
        from backend import technicals
        series = json.loads((Path(__file__).parent / "fixtures" / "technicals" / "asianpaint.json").read_text())
        prices = {k: series[k] for k in ("dates", "close", "index", "volume")}
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        doc = {"version": 6, "company": copy.deepcopy(parsed["company"]), "n": 5, "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}}
        server.save_model(server.ModelDoc.model_validate({**doc, "deals": {"prices": prices}}), self.root)
        server.save_model(server.ModelDoc.model_validate({**doc, "company": {**doc["company"], "name": "No Prices Ltd"}}), self.root)
        start = time.perf_counter()
        rows = {r["company"]: r for r in self.client.get("/api/models").json()}
        self.assertLess(time.perf_counter() - start, 1.0)
        got = rows[parsed["company"]["name"]]["technicals"]
        self.assertEqual(got, json.loads(json.dumps(technicals.summary(prices))))
        self.assertEqual(got["cross"], {"kind": "death", "on": "2026-10-12"}, "Asian Paints: the 50-day fell below the 200-day")
        self.assertEqual(got["death_days"], 52)
        self.assertIsNone(got["golden_days"])
        self.assertIsNone(rows["No Prices Ltd"]["technicals"])

    def test_saved_screens(self):
        self.assertEqual(self.client.get("/api/screens").json(), {"screens": [], "damaged": False})
        s = {"id": "compounders-1", "name": "Compounders", "join": "or", "year": None, "groups": [
            {"join": "and", "conditions": [{"metric": "rev_cagr", "op": ">", "value": 15, "years": 5}, {"metric": "roce", "op": ">=", "value": 15, "years": None}]}]}
        got = self.client.post("/api/screens", json={"screens": [s]}).json()
        self.assertEqual(got["screens"], [s])
        self.assertEqual(self.client.get("/api/screens").json()["screens"], [s])
        self.assertTrue((self.root / server.SCREENS).is_file())
        self.assertEqual(server.list_models(self.root), [], "screens.json isn't a model")
        for bad in ({**s, "name": ""}, {**s, "id": "../x"}, {**s, "groups": [{"conditions": [{"metric": "roce", "op": "!=", "value": 1}]}]},
                    {**s, "groups": [{"conditions": [{"metric": "roce", "op": ">", "value": "NaN"}]}]}):
            self.assertEqual(self.client.post("/api/screens", json={"screens": [bad]}).status_code, 422, bad)
        self.assertEqual(self.client.get("/api/screens").json()["screens"], [s], "a refused save changes nothing")
        (self.root / server.SCREENS).write_text("{broken")
        self.assertEqual(self.client.get("/api/screens").json(), {"screens": [], "damaged": True})
        self.assertEqual(self.client.post("/api/screens", json={"screens": []}).status_code, 409)
        self.assertEqual((self.root / server.SCREENS).read_text(), "{broken", "a damaged file is never overwritten")

    def test_nse_sector(self):
        u = {"A": {"symbol": "A", "name": "Alpha", "sector": "Capital Goods", "ffmc": 10.0},
             "B": {"symbol": "B", "name": "Beta", "sector": "Capital Goods", "ffmc": 500.0},
             "C": {"symbol": "C", "name": "Gamma", "sector": "Chemicals", "ffmc": 50.0},
             "D": {"symbol": "D", "name": "Delta", "sector": "Capital Goods", "ffmc": None}}
        with patch.object(sources, "universe", return_value=u):
            got = self.client.post("/api/nse/sector", json={"sector": "Capital Goods"}).json()
        self.assertEqual([m["symbol"] for m in got["members"]], ["B", "A", "D"], "largest first, unsized last")
        with patch.object(sources, "universe", side_effect=sources.Offline("NSE is not answering.")):
            r = self.client.post("/api/nse/sector", json={"sector": "Capital Goods"})
        self.assertEqual((r.status_code, r.json()["detail"]), (503, "NSE is not answering."))
        self.assertEqual(self.client.post("/api/nse/sector", json={"sector": ""}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
