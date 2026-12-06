"""Add company by name on the shared site (backend/listed.py, yahoo.statements), offline:
.venv/bin/python -u -m tests.test_listed

Fixtures (tests/fixtures/listed): NSE's list of listed shares, trimmed to a few rows, and Yahoo Finance's annual
statements for TCS, Maruti Suzuki and HDFC Bank, trimmed to the lines read. The expected figures are the filed (XBRL)
consolidated results the local app built from NSE for FY2026."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server
from backend import listed, pdf_ai, server, sources, yahoo

FIX = Path(__file__).parent / "fixtures"
LIST = (FIX / "listed/EQUITY_L.csv").read_bytes()


def fake_yahoo(path, params):
    """Yahoo's answers from the fixtures for the tickers it has statements for (one chart stands in for every price);
    a 404 for anything else."""
    f = FIX / f"listed/yahoo_{path.rsplit('/', 1)[-1].removesuffix('.NS')}.json"
    if not f.is_file():
        raise yahoo.Unavailable("Yahoo doesn't know that ticker.")
    return json.loads((FIX / "yahoo_tcs_chart.json" if path.startswith("/v8/finance/chart/") else f).read_text())


class FakeNse:
    """The polite client's get, for NSE's list only: anything else (an exchange website API above all) fails the test."""
    def __init__(self):
        self.urls = []

    def get(self, url, max_age=None, *a, check=None, **kw):
        assert url == listed.EQUITY_LIST and not sources.site_api(url), url
        assert check(LIST)
        self.urls.append(url)
        return LIST, 0.0


def near(a, b, tol):
    return abs(a - b) <= tol * abs(b)


class Rules(unittest.TestCase):
    def test_list_and_find(self):
        rows = listed.equities(LIST)
        self.assertEqual(rows["M&M"], {"symbol": "M&M", "name": "Mahindra & Mahindra Limited", "series": "EQ",
                                       "listed": "1996-01-03", "face_value": 5.0})
        self.assertEqual([x["symbol"] for x in listed.find(rows, "maruti")], ["MARUTI", "JAYBARMARU"])
        self.assertEqual(listed.find(rows, "m&m")[0]["symbol"], "M&M", "the exact symbol first")
        self.assertEqual(listed.find(rows, "Tata Consultancy")[0]["symbol"], "TCS")
        self.assertEqual(listed.find(rows, "hdfc bank ltd")[0]["symbol"], "HDFCBANK", "Ltd and Limited match")
        self.assertEqual(listed.find(rows, " "), [])

    def test_statements_read_like_the_filings(self):
        """Two companies' FY2026 lines against their filed results: the P&L and equity exactly, EBITDA within 1%, the
        lines Yahoo splits differently (cash, investments, work in progress) within a few per cent."""
        for name, filed, tol in (
                ("TCS", {"revenue": 267021, "pat": 49210, "reserves": 106878, "borrowings": 11283, "total_assets": 182372,
                         "cfo": 52094, "ebitda": 72398, "dividend": 39571, "net_block": 31343}, {"dividend": .01, "net_block": .02}),
                ("MARUTI", {"revenue": 183316, "pat": 14680, "reserves": 106999, "total_assets": 148881, "cfo": 19100,
                            "ebitda": 21456, "investments": 76838, "dep": 6742}, {"revenue": .04, "investments": .03})):
            with patch.object(yahoo, "_get", fake_yahoo):
                st = yahoo.statements(name + ".NS")
            self.assertEqual(st["dates"], ["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])
            self.assertEqual(st["zero"], [])
            r = st["rows"][-1]
            got = {**r, "ebitda": r["pbt"] + r["interest"] + r["dep"] - r["other_income"]}
            for k, v in filed.items():
                self.assertTrue(near(got[k], v, tol.get(k, .01 if k == "ebitda" else .001)), (name, k, got[k], v))
            self.assertLessEqual(set(r), server.IMPORT_KEYS)

    def test_bank_has_no_full_statements(self):
        with patch.object(yahoo, "_get", fake_yahoo), self.assertRaises(yahoo.Unavailable):
            yahoo.statements("HDFCBANK.NS")

    def test_missing_lines_read_as_zero_and_said(self):
        d = json.loads((FIX / "listed/yahoo_TCS.json").read_text())
        d["timeseries"]["result"] = [r for r in d["timeseries"]["result"] if r["meta"]["type"][0] != "annualInventory"]
        with patch.object(yahoo, "_get", lambda p, q: d):
            st = yahoo.statements("TCS.NS")
        self.assertEqual(st["zero"], ["inventory"])
        self.assertTrue(all(r["inventory"] == 0 for r in st["rows"]))


class Hosted(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.nse = FakeNse()
        for p in (patch.object(server, "MODELS", Path(self.temp.name)), patch.object(server, "nse", lambda *a: self.nse),
                  patch.object(server, "_write", side_effect=AssertionError("Nothing is kept on the server")),
                  patch.object(yahoo, "_get", fake_yahoo), patch.dict(pdf_ai._calls, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.temp.cleanup)
        self.client = TestClient(demo_server.app)

    def lines(self, symbol):
        r = self.client.post("/api/listed/fetch", json={"symbol": symbol})
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(x) for x in r.text.splitlines()]

    def test_build_by_symbol(self):
        ev = self.lines("TCS")
        steps = [e["step"] for e in ev if "step" in e]
        self.assertEqual(steps[0], "Finding TCS in NSE’s list of listed companies…")
        self.assertIn("Reading Tata Consultancy Services Limited’s annual statements from Yahoo Finance…", steps)
        self.assertIn({"note": "FY2023 to FY2026 came from Yahoo Finance. Older years: upload an annual report PDF or an Excel export below."}, ev)
        self.assertEqual(ev[-1], {"done": True})
        p = next(e["company"] for e in ev if "company" in e)
        co, s = p["company"], p["company"]["source"]
        self.assertEqual((s["symbol"], s["exchange"], s["basis"]), ("TCS", "NSE", "consolidated"))
        self.assertEqual(s["years"], {f"FY{y}": "Yahoo Finance" for y in range(2023, 2027)})
        self.assertTrue(s["missing"][0].startswith("Before FY2023:"))
        self.assertEqual(co["market"]["face_value"], 1.0, "face value from NSE's list")
        self.assertGreater(co["market"]["price"], 0)
        self.assertAlmostEqual(co["market"]["shares"], 361.8, 1)
        self.assertNotIn("import_review", p)
        self.assertEqual(self.nse.urls, [listed.EQUITY_LIST])
        req = {"company": co, "n": 5, "active": "base", "valuation": p["valuation"],
               "scenarios": {k: {d: {"start": v, "end": p["default_ends"].get(d)} for d, v in p["defaults"].items()} for k in ("base", "bear", "bull")}}
        self.assertEqual(self.client.post("/api/project", json=req).status_code, 200)

    def test_falls_back_to_upload(self):
        for sym, want in (("HDFCBANK", "Banks, NBFCs and insurers"), ("NOSUCH", "isn’t in NSE’s list"),
                          ("500325", "not a BSE scrip code")):
            ev = self.lines(sym)
            err = ev[-1]
            self.assertIn(want, err.get("error", ""), sym)
            self.assertTrue(err["final"], sym)
            self.assertFalse(any("company" in e for e in ev))
        self.assertIn("Upload its annual report PDF or an Excel export below instead.", self.lines("HDFCBANK")[-1]["error"])

    def test_too_few_years(self):
        d = json.loads((FIX / "listed/yahoo_TCS.json").read_text())
        for r in d["timeseries"]["result"]:
            t = r["meta"]["type"][0]
            r[t] = [x for x in r[t] if x["asOfDate"] >= "2026"]
        with patch.object(yahoo, "_get", lambda p, q: json.loads((FIX / "yahoo_tcs_chart.json").read_text()) if "chart" in p else d):
            err = self.lines("TCS")[-1]
        self.assertIn("only FY2026", err["error"])
        self.assertIn("Upload its annual report", err["error"])

    def test_search_and_limits(self):
        r = self.client.post("/api/nse/search", json={"q": "maruti"}).json()
        self.assertEqual(r, {"results": [{"symbol": "MARUTI", "name": "Maruti Suzuki India Limited"},
                                         {"symbol": "JAYBARMARU", "name": "Jay Bharat Maruti Limited"}], "error": None})
        self.assertEqual(self.client.post("/api/listed/fetch", json={"symbol": "bad symbol!"}).status_code, 422)
        with patch.dict("os.environ", {"LISTED_LIMIT": "1"}):
            self.assertEqual(self.client.post("/api/listed/fetch", json={"symbol": "TCS"}).status_code, 200)
            self.assertEqual(self.client.post("/api/listed/fetch", json={"symbol": "TCS"}).status_code, 429)
        self.assertEqual(self.client.post("/api/nse/fetch", json={"symbol": "TCS"}).status_code, 404, "the NSE-API build stays local")

    def test_list_unreadable(self):
        def down(*a, **kw):
            raise sources.Offline("NSE didn’t answer in time.")
        self.nse.get = down
        self.assertEqual(self.client.post("/api/nse/search", json={"q": "tcs"}).json()["results"], [])
        p = next(e["company"] for e in self.lines("TCS") if "company" in e)  # the list only adds the name and face value
        self.assertIsNone(p["company"]["market"].get("face_value"))


if __name__ == "__main__":
    unittest.main()
