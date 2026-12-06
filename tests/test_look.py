"""Quick look (look.py) offline: Yahoo's chart and annual statements for TCS (an IT company) and HDFC Bank (a bank,
whose accounts lack the lines yahoo.fundamentals needs), trimmed; NSE's size-index lists trimmed to a few real rows;
TCS's NSE quote, shareholding filings and announcements as saved. Every site refuses, so nothing goes online.
Run: .venv/bin/python -m tests.test_look"""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient

from backend import events, indices, look, server, shareholding, sources, yahoo
from tests.test_shareholding import kept, local_mode

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures"
LOOK = FIX / "look"
TODAY = datetime(2026, 12, 6, 12, 0)
REFUSED = sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")


def fake_yahoo(path, params):
    """Yahoo's answers from the fixtures, by ticker; anything else is an unknown ticker."""
    name = unquote(path).rsplit("/", 1)[-1].split(".")[0].lower()
    if "/chart/" in path:
        f = FIX / "yahoo_tcs_chart.json" if name == "tcs" else LOOK / f"{name}_chart.json"
    else:
        f = LOOK / f"{name}_timeseries.json"
    if not f.exists():
        raise yahoo.Unavailable("Yahoo doesn't know that ticker.")
    return json.loads(f.read_text())


def put(c, url, data):
    """url's answer kept in client c's cache, as if fetched just now."""
    c.path(url).parent.mkdir(parents=True, exist_ok=True)
    c.path(url).write_bytes(data)


def seed(c):
    """NSE's files and answers kept in client c's cache: the size lists, TCS's quote and announcements."""
    put(c, indices.LIST_URL.format("ind_nifty50list.csv"), (FIX / "indices" / "ind_nifty50list.csv").read_bytes())
    for name, _ in look.SIZES[1:]:
        f = indices.list_file(name)[1]
        put(c, indices.LIST_URL.format(f), (LOOK / f).read_bytes())
    put(c, f"{sources.NSE}/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=EQ&symbol=TCS",
        (FIX / "nse_quote_tcs.json").read_bytes())
    news = json.loads((FIX / "nse_events.json").read_text())["TCS"]["announcements"]
    put(c, f"{sources.NSE}/api/corporate-announcements?index=equities&symbol=TCS&from_date=06-12-2024&to_date=06-12-2026",
        json.dumps(news).encode())
    return c


class Parts(unittest.TestCase):
    def setUp(self):
        p = patch("backend.yahoo._get", side_effect=fake_yahoo)
        p.start()
        self.addCleanup(p.stop)

    def test_price_and_dividends_tcs(self):
        ch = yahoo.chart("TCS.NS")
        self.assertEqual((ch["as_of"], ch["price"], ch["low52"], ch["high52"]), ("2026-12-03", 2502.7, 1976.8, 3350.0))
        p = look.price(ch)
        self.assertEqual(p["prev_close"], ch["close"][-2], "the close of the trading day before today's")
        self.assertAlmostEqual(p["change"], 2502.7 - p["prev_close"])
        self.assertAlmostEqual(p["in_range"], (2502.7 - 1976.8) / (3350 - 1976.8))
        d = look.dividend(ch)
        self.assertEqual(d["last"], {"date": "2026-10-14", "amount": 12.0}, "the last ex-date and amount")
        self.assertEqual((d["count"], d["ttm"]), (4, 112.0), "57 + 31 + 12 + 12: ex-dates in the 12 months to 3 Dec 2026")
        self.assertAlmostEqual(d["yield"], 112 / 2502.7)
        self.assertNotIn("dividends", yahoo.history("TCS.NS", "5y"), "history() still has its own shape")

    def test_valuation_and_figures_tcs(self):
        ch, rows = yahoo.chart("TCS.NS"), yahoo.headline("TCS.NS")
        self.assertEqual([r["year_end"] for r in rows], ["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])
        v = look.valuation(ch, rows)
        self.assertIsNone(v["error"])
        eps = rows[-1]["pat"] / rows[-1]["shares"]
        self.assertAlmostEqual(v["pe"]["now"], ch["close"][-1] / eps, msg="today's close over FY2026's net profit a share")
        self.assertEqual(v["pe"]["year"], "FY2026")
        self.assertEqual(v["from"], "2023-05-30", "FY2023's figures count from 60 days after its year end")
        pe = v["pe"]
        self.assertTrue(pe["low"] <= pe["median"] <= pe["high"] and 0 <= pe["percentile"] <= 1, pe)
        self.assertAlmostEqual(v["pb"]["now"], ch["close"][-1] / (rows[-1]["equity"] / rows[-1]["shares"]))
        f = look.figures(rows)
        self.assertEqual([x["year"] for x in f], ["FY2023", "FY2024", "FY2025", "FY2026"])
        self.assertEqual((f[-1]["revenue"], f[-1]["pat"]), (rows[-1]["revenue"], rows[-1]["pat"]))
        json.dumps(v, allow_nan=False)

    def test_bank(self):
        with self.assertRaises(yahoo.Unavailable, msg="the model's reader needs operating lines a bank lacks"):
            yahoo.fundamentals("HDFCBANK.NS")
        rows = yahoo.headline("HDFCBANK.NS")
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["revenue"] and r["pat"] and r["equity"] and r["shares"] for r in rows))
        self.assertGreater(rows[-1]["shares"], 1500, "share counts as Yahoo restates them after the 2025 bonus")
        ch = yahoo.chart("HDFCBANK.NS")
        self.assertEqual(ch["dividends"][-1], ("2026-06-19", 13.0))
        v = look.valuation(ch, rows)
        self.assertTrue(10 < v["pe"]["now"] < 30 and 1 < v["pb"]["now"] < 4, (v["pe"]["now"], v["pb"]["now"]))

    def test_too_short_a_history(self):
        ch = yahoo.chart("TCS.NS")
        ch = {**ch, "dates": ch["dates"][:30], "close": ch["close"][:30]}  # Dec 2020: before any year in rows applied
        self.assertIn("Not enough", look.valuation(ch, yahoo.headline("TCS.NS"))["error"])


class Nse(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = seed(sources.Client(Path(self.temp.name)))
        p = patch.object(sources.Client, "fetch", side_effect=REFUSED)
        p.start()
        self.addCleanup(p.stop)

    def test_size_group(self):
        self.assertEqual(look.size(self.c, "TCS")["index"], "Nifty 50")
        g = look.size(self.c, "ZAGGLE")
        self.assertEqual((g["index"], g["industry"]), ("Nifty Microcap 250", "Information Technology"), "read down to the smallest")
        self.assertEqual(look.size(self.c, "PERSISTENT")["index"], "Nifty Midcap 150")
        self.assertIsNone(look.size(self.c, "NOSUCH")["index"], "in none of them: not in the Total Market")
        self.assertEqual(look.size(self.c, "X", isin="INE262H01021")["index"], "Nifty Midcap 150", "or by ISIN")

    def test_holding_local_and_hosted(self):
        c = kept(Path(self.temp.name) / "sh")
        h = look.holding(c, "TCS")
        self.assertEqual((h["date"], h["promoter"], h["pledge"]), ("2026-09-30", 71.77, 0))
        with patch.object(sources, "SITE_API", False):
            h = look.holding(c, "TCS")
        self.assertIn("app on your computer", h["note"])
        self.assertTrue(h["links"][0]["url"].startswith(sources.NSE))

    def test_filings_local(self):
        f = look.filings(self.c, "TCS", None, today=TODAY)
        self.assertEqual(len(f["rows"]), look.FILINGS)
        self.assertEqual(f["rows"][0]["date"], "2026-11-30T19:21")
        self.assertTrue(f["rows"][0]["url"].startswith("https://nsearchives.nseindia.in/corporate/TCS_"))


class Endpoint(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.yahoo = patch("backend.yahoo._get", side_effect=fake_yahoo)
        for p in (patch.object(server, "MODELS", root), patch.object(sources.Client, "fetch", side_effect=REFUSED),
                  patch.dict("backend.pdf_ai._calls", clear=True), patch.dict(look._kept, clear=True), self.yahoo):
            p.start()
            self.addCleanup(p.stop)
        seed(server.nse(root))
        kept(root / server.CACHE / "nse")
        self.addCleanup(server._clients.clear)
        self.addCleanup(self.temp.cleanup)

    def test_local(self):
        r = TestClient(server.app).post("/api/look", json={"symbol": "tcs"})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["name"], d["nse"], d["ticker"]), ("Tata Consultancy Services Limited", "TCS", "TCS.NS"))
        self.assertEqual((d["profile"]["sector"], d["profile"]["industry"], d["profile"]["listed"]),
                         ("Information Technology", "Computers - Software & Consulting", "2004-08-25"), "NSE's quote")
        self.assertAlmostEqual(d["market_cap"], 2502.7 * 361.8087518, places=0, msg="price x NSE's share count (crore)")
        self.assertEqual((d["holding"]["promoter"], d["index"]["index"]), (71.77, "Nifty 50"))
        self.assertEqual(len(d["figures"]["years"]), 4)
        self.assertIsNone(d["valuation"]["error"])
        json.dumps(d, allow_nan=False)
        with patch("backend.yahoo._get", side_effect=AssertionError("kept: not asked again")):
            self.assertEqual(TestClient(server.app).post("/api/look", json={"symbol": "TCS"}).json()["at"], d["at"])
        self.assertEqual(TestClient(server.app).post("/api/look", json={"symbol": "T C S"}).status_code, 422)

    def test_a_failing_source_leaves_the_rest(self):
        with patch("backend.yahoo._get", side_effect=yahoo.Unavailable("Yahoo Finance didn't answer.")):
            d = TestClient(server.app).post("/api/look", json={"symbol": "TCS"}).json()
        self.assertIn("didn't answer", d["price"]["error"])
        self.assertIn("didn't answer", d["figures"]["error"])
        self.assertEqual((d["holding"]["promoter"], d["index"]["index"], d["name"]), (71.77, "Nifty 50", "Tata Consultancy Services Limited"))
        self.assertEqual(look._kept, {}, "a failed price isn't kept")

    def test_hosted(self):
        server._clients.clear()
        with patch.object(sources, "SITE_API", False), patch.object(server, "CACHE_HOME", Path(self.temp.name) / "hosted"):
            seed(server.nse())  # the data-interface answers in it are never read: NotPublished comes first
            for c, url, f in ((server.nse(), events.NSE_RSS, "nse_announcements_rss.xml"), (server.bse(), events.BSE_NEWS, "bse_announcements.xml"),
                              (server.bse(), events.BSE_ACTIONS, "bse_corporate_actions.xml")):
                put(c, url, (FIX / f).read_bytes())
            client = TestClient(demo_server.app)
            d = client.post("/api/look", json={"symbol": "HDFCBANK"}).json()
            self.assertEqual((d["name"], d["site_api"], d["index"]["index"]), ("HDFC Bank Limited", False, "Nifty 50"))
            self.assertIn("app on your computer", d["holding"]["note"])
            self.assertEqual(d["filings"]["rows"], [], "nothing from HDFC Bank in the saved feeds")
            self.assertIn("feeds", d["filings"]["note"])
            self.assertEqual(d["profile"]["sector"], "Financial Services", "NSE's list gives the sector on the hosted site")
            self.assertIsNone(d["profile"]["industry"])
            self.assertTrue(d["market_cap"] > 1e6, "price x Yahoo's share count")
            with patch.dict("os.environ", {"LOOK_LIMIT": "1"}):
                self.assertEqual(client.post("/api/look", json={"symbol": "TCS"}).status_code, 429)


if __name__ == "__main__":
    unittest.main()
