"""Mutual fund NAVs (mfnav.py) on AMFI's files kept as fixtures: today's NAVAll.txt and NAV history reports for every
fund house and for two of them (Franklin Templeton, HDFC) on the days the returns read, plus NSE's daily index
closes on the same days, all trimmed to the Flexi Cap schemes' Direct Growth rows and the schemes the tests open.
The parsers, search, the benchmark rule, the maths, returns and the NAV series with the network refused, and the
endpoints on the local and hosted app. Run: .venv/bin/python -m tests.test_mfnav"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import funds, mfnav, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "mfnav"
AMFI = json.loads((FIX / "amfi.json").read_text())
INDICES = json.loads((FIX / "nse_indices.json").read_text())
PPFAS, HDFC, FRANKLIN_MULTI = "122639", "118955", "152739"  # Direct Growth: Parag Parikh Flexi Cap, HDFC Flexi Cap, Franklin India Multi Cap


def local_mode(test):
    """The local app: AMFI's files may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def refuse(url, limit):
    """The network, refused: NSE has no index file on a holiday (404); anything else not kept fails."""
    if "ind_close_all" in url:
        raise sources.NotFound("NSE doesn’t have that page.")
    raise sources.Offline("AMFI didn’t answer in time. Try again in a minute.")


def keep(c, files):
    for url, text in files.items():
        p = c.path(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode())
    return c


def rows():
    return mfnav.parse(AMFI[mfnav.NAV_ALL].encode())


class Parse(unittest.TestCase):
    def test_nav_all(self):
        rs = rows()
        by = {r["code"]: r for r in rs}
        self.assertEqual(by[PPFAS], {"code": PPFAS, "name": "Parag Parikh Flexi Cap Fund", "house": "PPFAS Mutual Fund",
                                     "type": "Open Ended", "category": "Equity Scheme - Flexi Cap Fund", "plan": "Direct",
                                     "option": "Growth", "option_text": "Growth", "isin": "INF879O01027", "isin_reinvest": None,
                                     "nav": 96.5098, "date": "2026-12-02"})
        self.assertEqual((by[HDFC]["option"], by[HDFC]["option_text"], by[HDFC]["house"]), ("Growth", "Growth Option", "HDFC Mutual Fund"))
        liquid = by["100537"]
        self.assertEqual((liquid["category"], liquid["plan"], liquid["option"], liquid["isin_reinvest"]),
                         ("Debt Scheme - Liquid Fund", "Regular", "IDCW", "INF090I01BI6"), "Weekly IDCW; both ISINs read")
        self.assertIsNone(by["102441"]["nav"], "a NAV of 0 (a wound-up plan) is no NAV")
        old = by["100498"]
        self.assertEqual((old["plan"], old["option"], old["date"]), (None, None, "2022-08-07"),
                         "an old row with no plan or option columns filled and none in its name")
        self.assertEqual(len({r["category"] for r in rs if "Flexi Cap" in (r["category"] or "")}), 1,
                         "'Equity Schemes - Flexi Cap Fund' and 'Equity Scheme - ...' are one category")
        self.assertEqual(len({r["house"] for r in rs if r["category"] == "Equity Scheme - Flexi Cap Fund"}), 46)

    def test_history_two_fund_houses(self):
        hdfc = mfnav.parse(AMFI[mfnav.HISTORY.format(mf="mf=9&", tp=1, day="02-Dec-2025")].encode())
        self.assertEqual({(r["code"], r["plan"], r["option"], r["nav"], r["date"], r["house"]) for r in hdfc if r["code"] == HDFC},
                         {(HDFC, "Direct", "Growth", 2273.45, "2025-12-02", "HDFC Mutual Fund")})
        self.assertEqual(hdfc[0]["category"], "Equity Scheme - Flexi Cap Fund")
        franklin = mfnav._navs(AMFI[mfnav.HISTORY.format(mf="mf=27&", tp=1, day="29-Jul-2024")].encode())
        self.assertEqual(franklin[FRANKLIN_MULTI], 10.0, "the Franklin multi cap fund's first NAV, at launch")
        self.assertNotIn(FRANKLIN_MULTI, mfnav._navs(AMFI[mfnav.HISTORY.format(mf="mf=27&", tp=1, day="26-Jul-2024")].encode()))
        holiday = mfnav._navs(AMFI[mfnav.HISTORY.format(mf="mf=9&", tp=1, day="01-May-2026")].encode())
        self.assertEqual(holiday, {}, "1 May 2026, a market holiday: no equity NAVs")

    def test_older_six_column_layout_and_refusals(self):
        old = (b"Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date\r\n\r\n"
               b"Open Ended Schemes(Equity Scheme - Large Cap Fund)\r\n\r\nExample Mutual Fund\r\n\r\n"
               b"100001;INF000A01AA1;-;Example Bluechip Fund - Direct Plan - Growth Option;45.67;01-Apr-2024\r\n"
               b"100002;-;INF000A01AB9;Example Bluechip Fund - Regular Plan - IDCW Payout;N.A.;01-Apr-2024\r\n")
        a, b = mfnav.parse(old)
        self.assertEqual((a["plan"], a["option"], a["nav"], a["house"], a["category"]),
                         ("Direct", "Growth", 45.67, "Example Mutual Fund", "Equity Scheme - Large Cap Fund"))
        self.assertEqual((b["plan"], b["option"], b["nav"], b["isin"], b["isin_reinvest"]), ("Regular", "IDCW", None, None, "INF000A01AB9"))
        with self.assertRaisesRegex(ValueError, "isn't an AMFI NAV file"):
            mfnav.parse(b"<html>View/Download NAV History</html>")

    def test_fund_house_ids(self):
        h = mfnav.houses(AMFI[mfnav.HOUSES].encode())
        self.assertEqual((h["franklintempleton"], h["hdfc"], h[mfnav._house("IL&FS Mutual Fund")]), ("27", "9", "11"))
        self.assertEqual(h[mfnav._house("IL&FS Mutual Fund (IDF)")], "65", "an escaped & in the page is read as &")
        self.assertEqual(h[mfnav._house("PPFAS Mutual Fund")], "64")

    def test_search(self):
        rs = rows()
        hits = mfnav.search(rs, "parag flexi")
        self.assertEqual([h["code"] for h in hits[:2]], [PPFAS, "153964"], "Direct before Regular, Growth before IDCW")
        self.assertEqual([h["code"] for h in mfnav.search(rs, "INF179K01UT0")], [HDFC])
        self.assertEqual([h["code"] for h in mfnav.search(rs, FRANKLIN_MULTI)], [FRANKLIN_MULTI])
        self.assertEqual(mfnav.search(rs, "  "), [])
        self.assertTrue(all("franklin" in h["name"].lower() for h in mfnav.search(rs, "frank liq")), "word starts match")

    def test_benchmark_rule(self):
        names = {"nifty 50", "nifty next 50", "nifty 100", "nifty 500", "nifty midcap 150", "nifty smallcap 250",
                 "nifty largemidcap 250", "nifty50 equal weight"}
        s = lambda name, cat: {"name": name, "category": cat}  # noqa: E731
        self.assertEqual(mfnav.benchmark(s("ICICI Prudential Nifty Next 50 Index Fund", "Other Scheme - Index Funds"), names), "nifty next 50")
        self.assertEqual(mfnav.benchmark(s("Example Nifty 50 Equal Weight Index Fund", "Other Scheme - Index Funds"), names), "nifty50 equal weight")
        self.assertEqual(mfnav.benchmark(s("Example Nifty 500 Index Fund", "Other Scheme - Index Funds"), names), "nifty 500",
                         "Nifty 50 isn't read inside Nifty 500")
        self.assertEqual(mfnav.benchmark(s("Example Bluechip Fund", "Equity Scheme - Large Cap Fund"), names), "nifty 100")
        self.assertEqual(mfnav.benchmark(s("Example Emerging", "Equity Scheme - Large & Mid Cap Fund"), names), "nifty largemidcap 250")
        self.assertEqual(mfnav.benchmark(s("Example Tax Saver", "Equity Scheme - ELSS"), names), "nifty 500")
        self.assertIsNone(mfnav.benchmark(s("Example Liquid Fund", "Debt Scheme - Liquid Fund"), names))


class Maths(unittest.TestCase):
    def test_change(self):
        self.assertEqual(mfnav.change(100, 110, 180), (0.10000000000000009, False), "under a year: the simple return")
        r, ann = mfnav.change(100, 121, 730)
        self.assertTrue(ann)
        self.assertAlmostEqual(r, 0.10, 9, "two years 100 -> 121 is 10% a year")
        self.assertEqual(mfnav.change(None, 5, 30), (None, False))

    def test_risk(self):
        navs = [100, 110, 99, 120, 108, 130, 125, 140, 150, 145, 160, 170, 165, 180]
        dates = [f"2025-{m:02d}-02" for m in range(1, 13)] + ["2026-01-02", "2026-02-02"]
        months = list(range(13, -1, -1))
        r = mfnav.risk(dates, navs, months)
        self.assertEqual(r["drawdown"], {"depth": 99 / 110 - 1, "peak": "2025-02-02", "trough": "2025-03-02"})
        self.assertEqual([(x["date"], round(x["ret"], 6)) for x in r["rolling"]],
                         [("2026-01-02", round(165 / 100 - 1, 6)), ("2026-02-02", round(180 / 110 - 1, 6))])
        self.assertGreater(r["volatility"], 0.3)
        self.assertEqual(mfnav.risk(["2026-01-01"], [10], [0]), {"volatility": None, "drawdown": None, "rolling": []})


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for p in (patch.object(server, "MODELS", root), patch.object(sources.Client, "fetch", side_effect=refuse),
                  patch.dict(server._clients, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.c, self.nse = keep(server.amfi(root), AMFI), keep(server.nse(root), INDICES)

    def test_returns_with_benchmark_and_category_median(self):
        rs, _ = mfnav.today_rows(self.c)
        r = mfnav.returns(self.c, rs, PPFAS, self.nse)
        self.assertIsNone(r["error"])
        self.assertEqual(r["benchmark"], "Nifty 500")
        by = {x["period"]: x for x in r["returns"]}
        self.assertEqual([x["from"] for x in r["returns"]],
                         ["2026-11-02", "2026-09-02", "2026-06-02", "2025-12-02", "2023-12-01", "2021-12-02"],
                         "the same day 1-60 months back; 2 Dec 2023 was a Saturday, so the Friday")
        self.assertAlmostEqual(by["1Y"]["ret"], 96.5098 / 94.7524 - 1, 9)
        self.assertAlmostEqual(by["1M"]["ret"], 96.5098 / 89.7397 - 1, 9)
        self.assertFalse(by["6M"]["annualised"])
        self.assertAlmostEqual(by["5Y"]["ret"], (96.5098 / 53.462) ** (365 / 1826) - 1, 9, "CAGR from 1 year")
        self.assertAlmostEqual(by["1Y"]["index_ret"], 24054.3 / 23822.25 - 1, 9, "Nifty 500, 2 Dec 2025 to 2 Dec 2026")
        self.assertEqual((by["1Y"]["peers"], by["1Y"]["rank"]), (41, 33), "Direct Growth Flexi Cap schemes with a NAV a year back")
        self.assertGreater(by["1Y"]["median"], by["1Y"]["ret"])
        self.assertIsNone(r["since_launch"], "older than five years: since launch isn't read")

    def test_since_launch_by_halving(self):
        rs, _ = mfnav.today_rows(self.c)
        r = mfnav.returns(self.c, rs, FRANKLIN_MULTI, self.nse)
        self.assertEqual([x["ret"] is None for x in r["returns"]], [False, False, False, False, True, True])
        self.assertEqual(r["since_launch"]["date"], "2024-07-29")
        self.assertEqual(r["since_launch"]["nav"], 10.0)
        self.assertTrue(r["since_launch"]["annualised"])

    def test_series_and_risk(self):
        rs, _ = mfnav.today_rows(self.c)
        s = mfnav.series(self.c, rs, HDFC, 1, self.nse)
        self.assertIsNone(s["error"])
        self.assertEqual(len(s["dates"]), 13)
        self.assertIn("2026-04-30", s["dates"], "2 May was a Saturday and 1 May a holiday: Thursday 30 April")
        self.assertIn("2026-10-01", s["dates"], "2 October, a holiday: the day before")
        self.assertEqual((s["dates"][-1], s["nav"][-1]), ("2026-12-02", 2425.877))
        self.assertEqual(s["benchmark"], "Nifty 500")
        self.assertTrue(all(v is not None for v in s["index"]), s["index"])
        self.assertEqual(len(s["rolling"]), 1)
        self.assertLess(s["drawdown"]["depth"], 0)
        self.assertIsNotNone(s["volatility"])

    def test_prune_keeps_a_few_days(self):
        p = self.c.path(mfnav.HISTORY.format(mf="mf=9&", tp=1, day="02-Dec-2025"))
        old = time.time() - mfnav.KEEP - 60
        os.utime(p, (old, old))
        mfnav.prune(self.c)
        self.assertFalse(p.exists())
        self.assertTrue(self.c.path(mfnav.NAV_ALL).exists())

    def test_endpoints(self):
        api = TestClient(server.app)
        hits = api.post("/api/mf/search", json={"q": "hdfc flexi"}).json()
        self.assertEqual((hits["results"][0]["code"], hits["as_of"], hits["source"]), (HDFC, "2026-12-02", mfnav.HOME))
        got = api.post("/api/mf/returns", json={"codes": [PPFAS, HDFC, "9999999"]}).json()["schemes"]
        self.assertEqual([g["code"] for g in got], [PPFAS, HDFC, "9999999"])
        self.assertIn("no scheme with code", got[2]["error"])
        self.assertEqual(api.post("/api/mf/returns", json={"codes": ["1", "2", "3", "4", "5"]}).status_code, 422, "four at most")
        s = api.post("/api/mf/series", json={"code": HDFC, "years": 1})
        self.assertEqual((s.status_code, len(s.json()["dates"])), (200, 13))
        self.assertEqual(api.post("/api/mf/series", json={"code": HDFC, "years": 2}).status_code, 422)


class Hosted(unittest.TestCase):
    def test_hosted_never_reads_amfi(self):
        with patch.object(sources, "SITE_API", False), patch.object(sources.Client, "fetch", side_effect=AssertionError("went online")):
            with tempfile.TemporaryDirectory() as t:
                with self.assertRaisesRegex(sources.NotPublished, "personal use only"):
                    mfnav.today_rows(mfnav.client(Path(t)))
        self.assertEqual(TestClient(demo_server.app).post("/api/mf/search", json={"q": "hdfc"}).status_code, 404)


class Holdings(unittest.TestCase):
    def test_top_holdings_per_scheme(self):
        p = {"schemes": [{"scheme": "Example Flexi Cap Fund", "holdings": [
            {"isin": f"INE00000{i}A01", "name": f"Co {i}", "industry": "Banks", "quantity": 1, "value_cr": 1, "pct_nav": i / 100} for i in range(12)]}]}
        t = funds.tops(p, 3)
        self.assertEqual([h["name"] for h in t[0]["holdings"]], ["Co 11", "Co 10", "Co 9"])
        self.assertEqual(set(t[0]["holdings"][0]), {"name", "isin", "industry", "pct_nav"})


if __name__ == "__main__":
    unittest.main()
