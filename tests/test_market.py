"""Market today: NSE's full bhavcopy and 52-week high/low files read by rules, the market-wide lists, the walk back over
a weekend or holiday, only the latest day kept, and the library's end-of-day figures from one file. Fixtures are two
trading days' real files (2 Dec and 27 Nov 2026) trimmed to about 40 rows each, with a BE-series share, an SME share,
a rights entitlement, ETFs and the 52-week file's disclaimer lines; NSE's Nifty Total Market list (symbol and sector)
trimmed to those days' companies and one that traded on neither (WIPRO). Run: .venv/bin/python -m tests.test_market"""
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import market, server, sources


def local_mode(test):
    """The local app (tests.test_shareholding's, not imported: that module imports the hosted server, which moves the
    library for the whole process)."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


FIX = Path(__file__).parent / "fixtures" / "market"
DAYS = ("02122026", "27112026")
text = lambda name: (FIX / name).read_text()  # noqa: E731
ETFS = market.parse_etfs(text("eq_etfseclist.csv"))
SECTORS = market.parse_sectors(text("ind_niftytotalmarket_list.csv"))


def published(asked=None):
    """Client.fetch over the fixtures: a dated file NSE hasn't published is NotFound; nothing else is ever asked."""
    def fetch(url, limit):
        if asked is not None:
            asked.append(url)
        p = FIX / url.rsplit("/", 1)[1]
        if "nsearchives.nseindia.in/" not in url or "/api/" in url:
            raise AssertionError(f"read something other than NSE's published files: {url}")
        if not p.is_file():
            raise sources.NotFound("no such file")
        return p.read_bytes()
    return fetch


class Parse(unittest.TestCase):
    def test_bhav(self):
        rows = market.parse_bhav(text("sec_bhavdata_full_02122026.csv"))
        tcs = next(r for r in rows if r["symbol"] == "TCS")
        self.assertEqual((tcs["series"], tcs["date"], tcs["prev_close"], tcs["close"], tcs["change_pct"], tcs["turnover"], tcs["delivery"]),
                         ("EQ", "2026-12-02", 2625.1, 2522.3, -0.03916, 894.9767, 0.4227), "turnover in crore, delivery a fraction")
        self.assertEqual(next(r for r in rows if r["symbol"] == "M&M")["delivery"], 0.5338, "a symbol with & read whole")
        be = next(r for r in rows if r["symbol"] == "21STCENMGM")
        self.assertEqual((be["series"], be["delivery"], be["close"]), ("BE", None, 48.99), "no delivery figure ('-') for a BE share")
        self.assertEqual({r["series"] for r in rows}, {"EQ", "BE"}, "EQ and BE by default")
        lib = market.parse_bhav(text("sec_bhavdata_full_02122026.csv"), market.LIBRARY_SERIES)
        self.assertIn(("AAKAAR", "SM"), {(r["symbol"], r["series"]) for r in lib}, "the SME board when asked")
        old = market.parse_bhav(text("sec_bhavdata_full_27112026.csv"))
        self.assertEqual(next(r for r in old if r["symbol"] == "TCS")["close"], 2572.5, "a second day's file")

    def test_split_day(self):
        """Two real rows of 10 Dec 2026: both shares split that day, and the file's previous close is the old,
        unsplit price, so the close looks like a 78% fall. The change is left out; an ordinary row keeps its own."""
        day = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, "
               "TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
               "20MICRONS, EQ, 10-Dec-2026, 173.02, 175.96, 175.96, 172.00, 174.70, 174.25, 173.88, 32423, 56.38, 1281, 21205, 65.40\n"
               "KAPSTON, EQ, 10-Dec-2026, 691.90, 138.05, 152.20, 138.05, 152.20, 152.15, 150.40, 1080763, 1625.52, 8748, 749135, 69.32\n"
               "SPAL, EQ, 10-Dec-2026, 984.00, 197.90, 233.95, 196.80, 220.00, 214.05, 220.32, 4253224, 9370.55, 103838, 636185, 14.96\n")
        rows = {r["symbol"]: r for r in market.parse_bhav(day)}
        self.assertEqual((rows["SPAL"]["change_pct"], rows["KAPSTON"]["change_pct"]), (None, None), "a split isn't a fall")
        self.assertEqual((rows["SPAL"]["close"], rows["SPAL"]["prev_close"]), (214.05, 984.0), "the prices themselves kept")
        self.assertEqual(rows["20MICRONS"]["change_pct"], 0.007109)
        out = market.lists(list(rows.values()))
        self.assertEqual(out["losers"], [], "not among the losers")
        self.assertEqual(out["breadth"]["total"], 1)

    def test_high_low(self):
        hl = market.parse_high_low(text("CM_52_wk_High_low_02122026.csv"))
        self.assertEqual(hl[("TCS", "EQ")], {"high": 3350.0, "high_on": "2026-02-03", "low": 1976.8, "low_on": "2026-07-01"})
        self.assertIn(("21STCENMGM", "BE"), hl, "BE rows kept")
        self.assertFalse(any("Disclaimer" in s or "Effective" in s for s, _ in hl), "the lines before the header skipped")
        self.assertEqual(len(market.parse_high_low(text("CM_52_wk_High_low_27112026.csv"))), 36)

    def test_lists_two_days(self):
        want = {"02122026": ("THOMASCOTT", "SHUKRAMED", "APLAPOLLO", "ARVINDFASN", 6, 5),
                "27112026": ("SOLARWORLD", "HMAAGRO", "HDFCBANK", "NIVABUPA", 6, 5)}
        for d in DAYS:
            rows = market.parse_bhav(text(f"sec_bhavdata_full_{d}.csv"))
            hl = market.parse_high_low(text(f"CM_52_wk_High_low_{d}.csv"))
            o = market.lists(rows, hl, ETFS)
            g, lo, t, dl, nh, nl = want[d]
            self.assertEqual((o["gainers"][0]["symbol"], o["losers"][0]["symbol"], o["turnover"][0]["symbol"], o["delivery"][0]["symbol"]),
                             (g, lo, t, dl), d)
            self.assertEqual((o["near_high"]["count"], o["near_low"]["count"]), (nh, nl), d)
            shown = {r["symbol"] for k in ("gainers", "losers", "turnover", "delivery") for r in o[k]}
            self.assertFalse(shown & ETFS, "ETFs left out")
            self.assertFalse([s for s in shown if s.endswith("-RE")], "rights entitlements left out")
            self.assertTrue(all(r["turnover"] >= market.MOVE_FLOOR for r in o["gainers"] + o["losers"]), "the turnover floor")
            self.assertTrue(all(r["change_pct"] > 0 for r in o["gainers"]) and all(r["change_pct"] < 0 for r in o["losers"]),
                            "a share that fell is never a gainer (fewer rose than the list holds on 2 Dec)")
            self.assertTrue(all(r["turnover"] >= market.DELIVERY_FLOOR for r in o["delivery"]))
            self.assertEqual([r["delivery"] for r in o["delivery"]], sorted((r["delivery"] for r in o["delivery"]), reverse=True))
            self.assertTrue(all(r["close"] >= r["high52"] * 0.98 for r in o["near_high"]["rows"]))
            self.assertTrue(all(r["close"] <= r["low52"] * 1.02 for r in o["near_low"]["rows"]))
            b = o["breadth"]
            self.assertEqual(b["advances"] + b["declines"] + b["unchanged"], b["total"])
        # without the ETF list, an ETF tops the delivery list: why it is read
        o = market.lists(market.parse_bhav(text("sec_bhavdata_full_02122026.csv")))
        self.assertIn(o["delivery"][0]["symbol"], ETFS)
        self.assertIsNone(o["near_high"], "no 52-week lists without the 52-week file")


    def test_sectors_two_days(self):
        self.assertEqual((len(SECTORS), SECTORS["TCS"], SECTORS["M&M"]), (38, "Information Technology", "Automobile and Auto Components"))
        for d, best, worst in (("02122026", "INFY", "TCS"), ("27112026", "TCS", "INFY")):
            rows = market.parse_bhav(text(f"sec_bhavdata_full_{d}.csv"))
            got = market.sectors(rows, SECTORS)
            it = next(x for x in got if x["sector"] == "Information Technology")
            mine = [r for r in rows if SECTORS.get(r["symbol"]) == "Information Technology"]
            self.assertEqual((it["listed"], it["count"], it["declines"]), (3, 2, 2), f"{d}: WIPRO didn't trade, so it isn't counted")
            self.assertEqual((it["best"]["symbol"], it["worst"]["symbol"]), (best, worst), d)
            self.assertAlmostEqual(it["average"], sum(r["change_pct"] for r in mine) / 2, places=5)
            self.assertAlmostEqual(it["weighted"], sum(r["change_pct"] * r["turnover"] for r in mine) / sum(r["turnover"] for r in mine), places=5)
            self.assertEqual([x["weighted"] for x in got], sorted((x["weighted"] for x in got), reverse=True), "the best day first")
            for x in got:
                self.assertEqual(x["advances"] + x["declines"] + x["unchanged"], x["count"])
                self.assertLessEqual(x["count"], x["listed"])
        self.assertEqual(got[0]["sector"], "Capital Goods")
        self.assertNotIn("NIFTYBEES", {x["best"]["symbol"] for x in got}, "only companies on NSE's list")


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.c = sources.Client(Path(self.tmp.name) / "nse")
        market._latest.clear()

    def test_walk_back_and_keep_only_the_latest(self):
        old = self.c.path(market.BHAV.format(date(2026, 11, 27)))
        old.parent.mkdir(parents=True)
        old.write_bytes((FIX / "sec_bhavdata_full_27112026.csv").read_bytes())
        asked = []
        with patch.object(sources.Client, "fetch", side_effect=published(asked)):
            s = market.snapshot(self.c, today=date(2026, 12, 6))  # a Sunday: Sat and Sun skipped, 4 and 3 Dec not out
            self.assertEqual(s["date"], "2026-12-02")
            self.assertTrue(s["source"].endswith("sec_bhavdata_full_02122026.csv"))
            self.assertIsNone(s["note"])
            self.assertEqual(s["gainers"][0]["symbol"], "THOMASCOTT")
            self.assertEqual(s["near_high"]["count"], 6)
            self.assertEqual(s["sectors"][0]["sector"], "Capital Goods")
            self.assertTrue(s["sector_source"].endswith("/content/indices/ind_niftytotalmarket_list.csv"))
            self.assertFalse(old.exists(), "an older day's copy is deleted: never an archive")
            self.assertFalse([u for u in asked if "05122026" in u or "06122026" in u], "no file asked for on a weekend")
            n = len(asked)
            market.snapshot(self.c, today=date(2026, 12, 6))
            self.assertEqual(len(asked), n, "the same day again: nothing fetched")
            e = market.eod(self.c, ["tcs", "AAKAAR", "21STCENMGM", "NOSUCH"], today=date(2026, 12, 6))
            self.assertEqual(len(asked), n, "the library's figures come from the same kept file")
        self.assertEqual(set(e["rows"]), {"TCS", "AAKAAR", "21STCENMGM"}, "a symbol not traded is left out")
        self.assertEqual((e["rows"]["TCS"]["close"], e["rows"]["TCS"]["delivery"]), (2522.3, 0.4227))
        self.assertEqual(e["rows"]["AAKAAR"]["series"], "SM")

    def test_no_high_low_file(self):
        def fetch(url, limit):
            if "CM_52_wk" in url:
                raise sources.NotFound("not out")
            return published()(url, limit)
        with patch.object(sources.Client, "fetch", side_effect=fetch):
            s = market.snapshot(self.c, today=date(2026, 12, 2))
        self.assertIsNone(s["near_high"])
        self.assertIn("isn't out yet", s["note"])

    def test_no_sector_list(self):
        def fetch(url, limit):
            if "ind_nifty" in url:
                return b"<html>Access denied</html>"
            return published()(url, limit)
        with patch.object(sources.Client, "fetch", side_effect=fetch):
            s = market.snapshot(self.c, today=date(2026, 12, 2))
        self.assertIsNone(s["sectors"])
        self.assertIn("no sector view", s["note"])
        self.assertEqual(s["gainers"][0]["symbol"], "THOMASCOTT", "the day's lists still show")
        self.assertFalse(self.c.path(market.SECTOR_LIST).exists(), "a block page is never kept")

    def test_refused(self):
        with patch.object(sources.Client, "fetch", side_effect=sources.Offline("refused")):
            with self.assertRaises(sources.Offline):
                market.latest(self.c, today=date(2026, 12, 2))


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(server, "MODELS", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        market._latest.clear()

    def test_local(self):
        with patch.object(sources.Client, "fetch", side_effect=published()), \
                patch.object(market, "datetime", wraps=market.datetime) as dt, TestClient(server.app) as client:
            dt.now.return_value = datetime(2026, 12, 2, 20, 0)
            t = client.post("/api/market/today").json()
            self.assertEqual((t["date"], t["losers"][0]["symbol"]), ("2026-12-02", "SHUKRAMED"))
            e = client.post("/api/market/eod", json={"symbols": ["TCS", "RELIANCE"]}).json()
            self.assertEqual((e["date"], e["rows"]["RELIANCE"]["close"]), ("2026-12-02", 1349.1))
        with patch.object(sources.Client, "fetch", side_effect=sources.Offline("refused")), \
                patch.object(server, "MODELS", Path(self.tmp.name) / "other"), TestClient(server.app) as client:  # nothing kept
            market._latest.clear()
            r = client.post("/api/market/eod", json={"symbols": ["TCS"]})
            self.assertEqual(r.status_code, 200, "the library shows without the figures")
            self.assertTrue(r.json()["error"])
            self.assertEqual(client.post("/api/market/today").status_code, 503)

    def test_hosted(self):
        from backend import demo_server  # sets sources.SITE_API False and server.CACHE_HOME for this process
        asked = []
        with patch.object(sources, "SITE_API", False), patch.object(server, "CACHE_HOME", Path(self.tmp.name) / "scratch"), \
                patch.dict("backend.pdf_ai._calls", clear=True), patch.object(sources.Client, "fetch", side_effect=published(asked)), \
                patch.object(market, "datetime", wraps=market.datetime) as dt, TestClient(demo_server.app) as client:
            dt.now.return_value = datetime(2026, 12, 2, 20, 0)
            server._clients.clear()
            t = client.post("/api/market/today").json()
            self.assertEqual(t["delivery"][0]["symbol"], "ARVINDFASN")
            self.assertTrue(asked and all(u.startswith("https://nsearchives.nseindia.in/") for u in asked), asked)
            self.assertEqual(client.post("/api/market/eod", json={"symbols": ["M&M"]}).json()["rows"]["M&M"]["delivery"], 0.5338)
        with patch.dict("backend.pdf_ai._calls", clear=True), patch.dict("os.environ", {"MARKET_LIMIT": "1"}), \
                patch.object(server, "market_eod", return_value={"error": None}), TestClient(demo_server.app) as client:
            self.assertEqual(client.post("/api/market/eod", json={"symbols": []}).status_code, 200)
            self.assertEqual(client.post("/api/market/eod", json={"symbols": []}).status_code, 429)


if __name__ == "__main__":
    unittest.main(verbosity=2)
