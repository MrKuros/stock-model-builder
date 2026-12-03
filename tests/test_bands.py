"""Price & market risk (bands.py, /api/market/bands, /api/market/delivery): constructed series with known answers, then
live samples saved under tests/fixtures (TCS and the Nifty from Yahoo, TCS's NSE quote). Offline.
Run: .venv/bin/python -m tests.test_bands"""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import bands, server, yahoo

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server  # imported once here: its import points server.MODELS at a scratch folder

FIX = Path(__file__).parent / "fixtures"


def days(start, n):
    """n weekdays from start, ISO."""
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def row(pat, book=500.0, ebitda=200.0, debt=100.0, cash=20.0):
    return {"pat": pat, "share_cap": 10.0, "reserves": book - 10.0, "ebitda": ebitda, "borrowings": debt, "lease": 0.0,
            "cash": cash, "investments": 0.0}


def fake_yahoo(path, params):
    name = "yahoo_nifty_chart.json" if "%5ENSEI" in path or "^NSEI" in path else "yahoo_tcs_chart.json"
    return json.loads((FIX / name).read_text())


class Maths(unittest.TestCase):
    def test_multiples_step_with_each_year_after_the_reporting_lag(self):
        ds = days("2023-01-02", 600)
        s = {"dates": ds, "close": [100.0] * len(ds), "index": [None] * len(ds)}
        hist = [row(50.0), row(100.0, book=1000.0)]
        out = bands.bands(s, hist, ["2023-03-31", "2024-03-31"], [10.0, None], shares_now=20.0)
        pe = out["multiples"]["pe"]
        # FY2023 from 30 May 2023: EPS 50/10 = 5 -> P/E 20; FY2024 from 30 May 2024 on today's 20 cr: EPS 5 -> 20 again,
        # P/B 100 / (1000/20) = 2 against 100 / (500/10) = 2: built so the levels and median are exact
        self.assertEqual([y["from"] for y in out["years"]], ["2023-05-30", "2024-05-30"])
        self.assertEqual(pe["current"], 20.0)
        self.assertEqual(pe["median"], 20.0)
        self.assertEqual(pe["percentile"], 1.0)
        self.assertIsNone(out["multiples"]["pe"]["values"][0], "no year's results were out on the first day")
        ev = out["multiples"]["ev_ebitda"]
        self.assertAlmostEqual(ev["current"], (100 * 20 + 80) / 200, "EV = market cap + debt - cash, over EBITDA")
        self.assertEqual(pe["steps"][1], {"year": "FY2024", "from": "2024-05-30", "a": 5.0, "b": 0.0})
        self.assertAlmostEqual(ev["steps"][1]["b"], 80 / 20, "EV/EBITDA bands: price = m x EBITDA/share - net debt/share")

    def test_loss_year_is_nm_and_lender_has_no_ev(self):
        ds = days("2024-06-03", 100)
        out = bands.bands({"dates": ds, "close": [50.0] * 100}, [row(-5.0)], ["2024-03-31"], None, 10.0, lender=True)
        self.assertEqual(set(out["multiples"]), {"pe", "pb"})
        self.assertIsNone(out["multiples"]["pe"]["current"], "a loss has no P/E")
        self.assertEqual(out["multiples"]["pe"]["days"], 0)
        self.assertTrue(bands.bands({"dates": ds, "close": [50.0] * 100}, [row(5.0)], ["2025-03-31"], None, 10.0)["error"],
                        "results published after the last price: nothing to band")

    def test_statistics_and_percentile(self):
        ds = days("2024-06-03", 200)
        close = [10.0 + i * 0.1 for i in range(200)]  # P/E = close (EPS 1): 10.0 .. 29.9
        out = bands.bands({"dates": ds, "close": close}, [row(10.0)], ["2024-03-31"], [10.0], None)["multiples"]["pe"]
        self.assertAlmostEqual(out["median"], 19.95)
        self.assertAlmostEqual(out["mean"], 19.95)
        self.assertEqual(out["percentile"], 1.0, "today's is the highest in its history")
        self.assertEqual(out["levels"], [15, 20, 25], "round levels inside the 5th-95th percentile (11.0 to 28.9)")
        self.assertEqual(bands.percentile_rank([1, 2, 3, 4], 2), 0.5)

    def test_levels(self):
        self.assertEqual(bands.levels(14, 34), [15, 20, 25, 30])
        self.assertEqual(bands.levels(1.2, 1.8), [1.2, 1.4, 1.6, 1.8])
        self.assertEqual(bands.levels(40, 160), [50, 75, 100, 125, 150])
        self.assertEqual(bands.levels(5, 5), [])

    def test_returns_and_52_week(self):
        ds = days("2020-01-01", 1700)
        close = [100.0 * 1.001 ** i for i in range(len(ds))]
        idx = [1000.0] * len(ds)
        rows = {r["period"]: r for r in bands.returns({"dates": ds, "close": close, "index": idx})}
        end = date.fromisoformat(ds[-1])
        self.assertEqual(rows["1Y"]["from"], max(d for d in ds if d <= end.replace(year=end.year - 1).isoformat()))
        self.assertEqual(rows["1Y"]["nifty"], 0.0)
        self.assertAlmostEqual(rows["1Y"]["relative"], rows["1Y"]["stock"])
        self.assertIsNone(rows["1Y"]["stock_cagr"])
        self.assertAlmostEqual((1 + rows["3Y"]["stock_cagr"]) ** 3, 1 + rows["3Y"]["stock"])
        self.assertEqual(bands._back(date(2024, 5, 31), 3), date(2024, 2, 29), "31 May less 3 months: the last day of February")
        short = bands.returns({"dates": ds[-300:], "close": close[-300:], "index": idx[-300:]})
        self.assertIsNone(short[-1]["stock"], "5Y needs five years of prices")
        hl = bands.high_low({"dates": ds, "close": close})
        self.assertEqual((hl["high"], hl["from_high"]), (close[-1], 0.0))
        self.assertGreater(hl["from_low"], 0.2)

    def test_delivery_from_the_nse_quote(self):
        d = bands.delivery(json.loads((FIX / "nse_quote_tcs.json").read_text()))
        self.assertEqual(d, {"quantity": 306990.0, "traded": 585320.0, "pct": 0.5245, "as_of": "03-Dec-2026 10:00:00"})
        self.assertIsNone(bands.delivery({"equityResponse": [{"tradeInfo": {}}]}))
        self.assertIsNone(bands.delivery({}))

    def test_delivery_from_the_published_bhavcopy(self):
        text = (FIX / "nse_bhavcopy_02122026.csv").read_text()
        self.assertEqual(bands.bhav_delivery(text, "TCS"),
                         {"quantity": 1492127.0, "traded": 3530115.0, "pct": 0.4227, "as_of": "02-Dec-2026 (end of day)"})
        self.assertEqual(bands.bhav_delivery(text, "M&M")["pct"], 0.5338, "a symbol with & read whole")
        self.assertIsNone(bands.bhav_delivery(text, "21STCENMGM"), "no delivery figure ('-') for a trade-for-trade share")
        self.assertIsNone(bands.bhav_delivery(text, "NOSUCH"))


class Fixtures(unittest.TestCase):
    def test_tcs_ten_year_closes_are_split_adjusted_not_dividend_adjusted(self):
        with patch("backend.yahoo._get", side_effect=fake_yahoo):
            raw, adj = yahoo.history("TCS.NS", "10y", raw=True), yahoo.history("TCS.NS", "5y")
        self.assertEqual(raw["dates"], adj["dates"])
        self.assertGreater(raw["close"][0], adj["close"][0], "dividends lower the adjusted close of earlier days")
        self.assertEqual(raw["close"][-1], adj["close"][-1])
        self.assertGreater(sum(x is not None for x in raw["index"]), 1400)


class Endpoint(unittest.TestCase):
    def company(self, client):
        return client.get("/api/sample").json()["company"]

    def check(self, app):
        with TestClient(app) as client, patch("backend.yahoo._get", side_effect=fake_yahoo):
            co = self.company(client)
            r = client.post("/api/market/bands", json={"company": co, "symbol": "TCS"})
            self.assertEqual(r.status_code, 200, r.text)
            b = r.json()
            self.assertIsNone(b["error"])
            self.assertIn("not dividends", b["source"])
            self.assertEqual(set(b["multiples"]), {"pe", "pb", "ev_ebitda"})
            pe = b["multiples"]["pe"]
            self.assertEqual(pe["years"][0], "FY2020", "the year in force when the prices start (Dec 2020): FY2020, out by May 2020")
            self.assertEqual(len(pe["values"]), len(b["dates"]))
            self.assertLess(len(b["dates"]), 320, "weekly points for the charts")
            self.assertEqual([x["period"] for x in b["returns"]], ["1M", "3M", "6M", "1Y", "3Y", "5Y"])
            self.assertIsNotNone(b["returns"][3]["nifty"])
            self.assertLessEqual(b["high_low"]["low"], b["high_low"]["price"])
            # no ticker: the stored (uploaded) prices are used
            s = yahoo.history("TCS.NS", "5y", raw=True)
            r = client.post("/api/market/bands", json={"company": co, "prices": {k: s[k] for k in ("dates", "close", "index")}}).json()
            self.assertIsNone(r["error"])
            self.assertIn("stored with this model", r["source"])
            self.assertTrue(client.post("/api/market/bands", json={"company": co}).json()["error"])
        with TestClient(app) as client, patch("backend.yahoo._get", side_effect=yahoo.Unavailable("Yahoo Finance didn't answer.")):
            self.assertIn("didn't answer", client.post("/api/market/bands", json={"company": co, "symbol": "TCS"}).json()["error"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.models = patch.object(server, "MODELS", Path(self.tmp.name))  # NSE's cache goes here, not the library
        self.models.start()

    def tearDown(self):
        self.models.stop()
        self.tmp.cleanup()

    def test_local(self):
        """Where NSE's site data may be read: delivery from the quote, the same cached answer as the price."""
        self.check(server.app)
        quote = json.loads((FIX / "nse_quote_tcs.json").read_text())
        # the local app reads NSE's site (the hosted server, once imported, turns that off for this process)
        with TestClient(server.app) as client, patch.object(server.sources, "SITE_API", True), \
                patch.object(server.sources.Client, "json", return_value=(quote, 0.0)) as get:
            d = client.post("/api/market/delivery", json={"symbol": "TCS.NS"}).json()
            self.assertEqual((d["symbol"], d["pct"], d["source"], d["error"]), ("TCS", 0.5245, "NSE quote", None))
            self.assertIn("symbol=TCS", get.call_args.args[0])
            self.assertTrue(client.post("/api/market/delivery", json={"symbol": "500325.BO"}).json()["error"])

    def test_hosted(self):
        with patch.dict("backend.pdf_ai._calls", clear=True):
            self.check(demo_server.app)
        bhav = (FIX / "nse_bhavcopy_02122026.csv").read_bytes()
        asked = []

        def published_only(url, limit):  # Client.fetch, i.e. the network: the hosted site never asks NSE's /api/
            asked.append(url)
            if "/api/" in url:
                raise AssertionError(f"the hosted site read NSE's site data: {url}")
            if "/products/content/sec_bhavdata_full_" not in url:
                raise server.sources.NotFound("no such page")
            return bhav

        # sources.SITE_API is False on the hosted site (demo_server sets it): only NSE's published files are read
        with patch.object(server.sources, "SITE_API", False, create=True), patch.dict("backend.pdf_ai._calls", clear=True):
            with patch.object(server.sources.Client, "fetch", side_effect=published_only), TestClient(demo_server.app) as client:
                d = client.post("/api/market/delivery", json={"symbol": "TCS"}).json()
                self.assertEqual((d["quantity"], d["traded"], d["pct"], d["source"], d["error"]),
                                 (1492127.0, 3530115.0, 0.4227, "NSE bhavcopy", None))
                self.assertEqual(d["as_of"], "02-Dec-2026 (end of day)")
                self.assertTrue(asked and all("nsearchives.nseindia.in/products/content/" in u for u in asked), asked)
                n = len(asked)
                self.assertEqual(client.post("/api/market/delivery", json={"symbol": "M&M"}).json()["pct"], 0.5338)
                self.assertEqual(len(asked), n, "one dated file serves every symbol: kept, not fetched again")
            with patch.object(server.sources.Client, "fetch", side_effect=server.sources.Offline("refused")), \
                    patch.object(server, "_bhav_delivery", return_value=None), TestClient(demo_server.app) as client:
                r = client.post("/api/market/delivery", json={"symbol": "TCS"})
                self.assertEqual(r.status_code, 200)
                d = r.json()
                self.assertIsNone(d["error"], "never an error on the hosted site")
                self.assertIn("app on your computer", d["note"])
                self.assertTrue(d["link"].endswith("/get-quotes/equity?symbol=TCS"), d["link"])
        with patch.dict("backend.pdf_ai._calls", clear=True), patch.dict("os.environ", {"DELIVERY_LIMIT": "1"}), \
                patch.object(server.sources.Client, "json", return_value=({}, 0.0)), \
                patch.object(server, "_bhav_delivery", return_value=None), TestClient(demo_server.app) as client:
            self.assertEqual(client.post("/api/market/delivery", json={"symbol": "TCS"}).status_code, 200)
            self.assertEqual(client.post("/api/market/delivery", json={"symbol": "TCS"}).status_code, 429)


if __name__ == "__main__":
    unittest.main(verbosity=2)
