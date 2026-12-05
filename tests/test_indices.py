"""Indices (indices.py) on NSE's published daily indices files kept as fixtures, trimmed to a dozen indices: 2 Dec 2026
(the latest), 30 Oct 2026, 28 Nov 2025, 30 Jun 2022 and 31 Jan 2020. Reading, grouping, a company's index by rules,
the walk back over weekends and holidays, the month-end history with its time budget, and both endpoints (local
and hosted) with the network refused. Index members on three of NSE's published lists (Nifty 50, Nifty Bank, Nifty
Total Market), trimmed to a few companies each.
Run: .venv/bin/python -m tests.test_indices"""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import indices as ix, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "indices"
DAYS = [date(2026, 12, 2), date(2026, 10, 30), date(2025, 11, 28), date(2022, 6, 30), date(2020, 1, 31)]
TODAY = date(2026, 12, 3)  # a Thursday: its file isn't out yet
NO_FILE = sources.NotFound("NSE doesn’t have that page.")


def text(d):
    return (FIX / f"ind_close_all_{d:%d%m%Y}.csv").read_text()


def kept(cache):
    """A client whose cache holds the five files (as NSE's links name them); everything else is 'no file'."""
    c = sources.Client(cache)
    for d in DAYS:
        p = c.path(ix.URL.format(d))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text(d))
    return c


def local_mode(test):
    """The local app, whatever an imported hosted server set (as tests.test_shareholding)."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None),
              patch.dict(ix._latest, clear=True)):
        p.start()
        test.addCleanup(p.stop)


class Parse(unittest.TestCase):
    def test_reads_every_column(self):
        rows = ix.parse(text(DAYS[0]))
        n50 = rows[0]
        self.assertEqual({k: n50[k] for k in ("name", "group", "date", "close", "change", "change_pct", "pe", "pb", "dy")},
                         {"name": "Nifty 50", "group": "broad", "date": "2026-12-02", "close": 25670.0, "change": -223.25,
                          "change_pct": -0.0086, "pe": 20.91, "pb": 3.15, "dy": 0.0133}, "'-.86' and '1.33' as fractions")
        by = {r["name"]: r for r in rows}
        self.assertEqual((by["India VIX"]["pe"], by["India VIX"]["turnover"]), (None, None), "'-': no figure")
        self.assertEqual((by["Nifty Waves"]["pe"], by["Nifty Waves"]["pb"]), (None, 2.48), "no P/E (a loss): P/B still read")
        self.assertIsNone(by["Nifty Insurance"]["open"], "a new index's open: '-'")

    def test_older_file_and_name_case(self):
        rows = ix.parse(text(DAYS[-1]))
        self.assertEqual((rows[0]["date"], rows[0]["pe"]), ("2020-01-31", 26.41))
        mid = next(r for r in rows if ix.key(r["name"]) == "nifty midcap 100")
        self.assertEqual(mid["name"], "NIFTY Midcap 100", "names kept as NSE writes them, compared in lower case")

    def test_groups_by_rules(self):
        got = {r["name"]: r["group"] for r in ix.parse(text(DAYS[0]))}
        self.assertEqual(got, {"Nifty 50": "broad", "Nifty 500": "broad", "NIFTY Midcap 100": "broad", "Nifty Bank": "sectoral",
                               "Nifty Financial Services": "sectoral", "Nifty IT": "sectoral", "Nifty Insurance": "sectoral",
                               "Nifty MNC": "thematic", "Nifty Waves": "thematic", "Nifty Alpha 50": "strategy",
                               "India VIX": "other", "Nifty 10 yr Benchmark G-Sec": "other"})
        self.assertEqual([ix.group(n) for n in ("Nifty200 Momentum 30", "Nifty50 TR 2x Leverage", "Nifty India Defence")],
                         ["strategy", "other", "thematic"])

    def test_refuses_a_block_page(self):
        self.assertFalse(ix.is_file(b"<html>Access denied</html>"))
        self.assertTrue(ix.is_file(text(DAYS[0]).encode()))


class Match(unittest.TestCase):
    def test_industry_then_sector_then_nifty_500(self):
        new, old = ix.parse(text(DAYS[0])), ix.parse(text(DAYS[-1]))
        self.assertEqual(ix.match(new, "Banks")["name"], "Nifty Bank")
        self.assertEqual(ix.match(new, "IT - Software")["name"], "Nifty IT", "TCS, Infosys")
        self.assertEqual(ix.match(new, "Insurance")["name"], "Nifty Insurance")
        self.assertEqual(ix.match(old, "Insurance")["name"], "Nifty Financial Services", "no insurance index in 2020: the next one")
        self.assertEqual(ix.match(new, "Finance")["name"], "Nifty Financial Services",
                         "Ex-Bank isn't in the trimmed file: the next rule")
        self.assertEqual(ix.match(new, None, "Information Technology")["name"], "Nifty IT", "the sector when there's no industry")
        m = ix.match(new, "Diversified FMCG")
        self.assertEqual(m, {"name": "Nifty 500", "why": "The broad market: no sectoral index fits its NSE industry (Diversified FMCG)"},
                         "Nifty FMCG isn't in the trimmed file")
        self.assertEqual(ix.match(new)["why"], "The broad market: no NSE industry on record")


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = kept(Path(self.temp.name))
        self.asked = []

        def fetch(_, url, limit):
            self.asked.append(url)
            raise NO_FILE
        p = patch.object(sources.Client, "fetch", fetch)
        p.start()
        self.addCleanup(p.stop)

    def test_latest_walks_back_past_today(self):
        d, rows = ix.latest(self.c, TODAY)
        self.assertEqual((d, rows[0]["close"]), (DAYS[0], 25670.0))
        self.assertEqual(self.asked, [ix.URL.format(TODAY)], "today's file asked for once, then yesterday's from the cache")
        ix.latest(self.c, TODAY)
        self.assertEqual(len(self.asked), 1, "the latest day is remembered for a while")

    def test_snapshot_with_a_company(self):
        s = ix.snapshot(self.c, {"industry": "Banks"}, today=TODAY)
        self.assertEqual((s["date"], len(s["indices"]), s["match"]["name"], s["match"]["benchmark"]), ("2026-12-02", 12, "Nifty Bank", "Nifty 50"))
        self.assertTrue(s["source"].startswith("https://nsearchives.nseindia.in/content/indices/ind_close_all_02122026"))
        self.assertNotIn("match", ix.snapshot(self.c, today=TODAY))

    def test_month_ends(self):
        self.assertEqual(ix.month_ends(date(2026, 12, 2), 1)[:3], [date(2026, 11, 30), date(2026, 10, 31), date(2026, 9, 30)])
        self.assertEqual(len(ix.month_ends(date(2026, 12, 2), 10)), 120)
        self.assertEqual(ix.month_ends(date(2024, 3, 31), 1)[0], date(2024, 2, 29), "a leap year")

    def test_history(self):
        with patch.object(ix, "MIN_POINTS", 3):
            h = ix.history(self.c, "nifty 50", 10, today=TODAY)
        self.assertEqual(h["dates"], ["2020-01-31", "2022-06-30", "2025-11-28", "2026-10-30", "2026-12-02"],
                         "month ends on their last trading day (31 Oct 2026 a Saturday: the 30th), oldest first, then today")
        self.assertEqual(h["pe"], [26.41, 19.5, 22.81, 19.3, 20.91])
        self.assertTrue(h["complete"])
        self.assertEqual((h["read"], h["months"], len(h["missing"])), (5, 120, 116))
        pe = h["stats"]["pe"]
        self.assertEqual((pe["current"], pe["median"], pe["min"], pe["max"], pe["percentile"]), (20.91, 20.91, 19.3, 26.41, 0.6))
        self.assertFalse(any(u.endswith(("29112025.csv", "30112025.csv", "31102026.csv")) for u in self.asked),
                         "weekends are never asked for")

    def test_history_respects_the_window_and_too_few_points(self):
        h = ix.history(self.c, "Nifty IT", 1, today=TODAY)
        self.assertEqual(h["dates"], ["2026-10-30", "2026-12-02"], "one year: nothing older")
        self.assertIsNone(h["stats"]["pe"]["median"], "fewer than MIN_POINTS: no statistics")
        self.assertEqual(h["stats"]["pe"]["current"], 19.86)

    def test_budget_stops_and_the_next_call_goes_on(self):
        h = ix.history(self.c, "Nifty 50", 10, today=TODAY, budget=-1)
        self.assertFalse(h["complete"])
        self.assertEqual(h["read"], 1, "only today's")

    def test_unknown_index(self):
        with self.assertRaises(ValueError):
            ix.history(self.c, "Nifty Nothing", 5, today=TODAY)

    def test_refusal_mid_history_keeps_what_was_read(self):
        def refuse(_, url, limit):
            raise sources.Offline("NSE refused the request.")
        with patch.object(sources.Client, "fetch", refuse):
            h = ix.history(self.c, "Nifty 50", 1, today=TODAY)
        self.assertEqual((h["complete"], h["error"], h["read"]), (False, "NSE refused the request.", 1))


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch.object(server, "MODELS", root), patch.object(sources.Client, "fetch", side_effect=NO_FILE),
                        patch.dict("backend.pdf_ai._calls", clear=True),
                        patch.object(ix, "latest", lambda c, today=None, f=ix.latest: f(c, today or TODAY))]
        for p in self.patches:
            p.start()
        self.root = root

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_local_and_hosted(self):
        for app, cache in ((server.app, lambda: self.root / server.CACHE / "nse"), (demo_server.app, None)):
            server._clients.clear()
            ix._latest.clear()
            client = TestClient(app)
            if app is demo_server.app:  # the hosted site keeps its cache in its own temporary folder
                with patch.object(server, "CACHE_HOME", self.root / "hosted"):
                    kept(server._cache(self.root, "nse"))
                    self.check(client)
            else:
                kept(cache())
                self.check(client)

    def check(self, client):
        r = client.post("/api/indices", json={"company": {"industry": "IT - Software"}})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["date"], d["match"]["name"]), ("2026-12-02", "Nifty IT"))
        self.assertEqual([g["key"] for g in d["groups"]], ["broad", "sectoral", "thematic", "strategy", "other"])
        h = client.post("/api/indices/history", json={"name": "Nifty Bank", "years": 5}).json()
        self.assertEqual((h["dates"][-1], h["close"][-1], h["complete"]), ("2026-12-02", 63785.55, True))
        self.assertEqual(client.post("/api/indices/history", json={"name": "Nifty Bank", "years": 7}).status_code, 422)
        self.assertEqual(client.post("/api/indices/history", json={"name": "Nifty Nothing"}).status_code, 404)

    def test_nothing_kept_and_nse_refuses(self):
        with patch.object(sources.Client, "fetch", side_effect=sources.Offline("NSE refused the request.")):
            r = TestClient(server.app).post("/api/indices", json={})
        self.assertEqual(r.status_code, 503)

    def test_hosted_rate_limit(self):
        client = TestClient(demo_server.app)
        with patch.object(server, "CACHE_HOME", self.root / "hosted"):
            kept(server._cache(self.root, "nse"))
            with patch.dict("os.environ", {"INDICES_LIMIT": "2"}):
                for _ in range(2):
                    self.assertEqual(client.post("/api/indices", json={}).status_code, 200)
                self.assertEqual(client.post("/api/indices/history", json={"name": "Nifty 50"}).status_code, 429)


LISTS = ["ind_nifty50list.csv", "ind_niftybanklist.csv", "ind_niftytotalmarket_list.csv"]  # trimmed to a few companies


def kept_lists(c):
    """The Nifty 50, Nifty Bank and Total Market lists in the client's cache, as NSE's links name them."""
    for f in LISTS:
        p = c.path(ix.LIST_URL.format(f))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((FIX / f).read_bytes())
    return c


class Members(unittest.TestCase):
    """Index members from NSE's published lists (ind_<name>list.csv): the other lists are 'no file' or refused."""
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = kept_lists(sources.Client(Path(self.temp.name)))
        self.asked = []

        def refuse(_, url, limit):
            self.asked.append(url)
            raise sources.Offline("NSE refused the request.")
        p = patch.object(sources.Client, "fetch", refuse)
        p.start()
        self.addCleanup(p.stop)

    def test_parse_list(self):
        rows = ix.parse_list((FIX / "ind_niftybanklist.csv").read_text())
        self.assertEqual(rows[0], {"name": "AU Small Finance Bank Ltd.", "industry": "Financial Services", "symbol": "AUBANK",
                                   "series": "EQ", "isin": "INE949L01017"})
        self.assertEqual(len(ix.parse_list((FIX / "ind_nifty50list.csv").read_text())), 6)
        self.assertTrue(ix.is_list((FIX / "ind_nifty50list.csv").read_bytes()))
        self.assertFalse(ix.is_list(b"<!DOCTYPE html><html>Not found</html>"))

    def test_every_list_has_a_name_in_the_daily_file_style(self):
        self.assertEqual(len({ix.key(n) for n, _ in ix.LISTS}), len(ix.LISTS), "each index once")
        self.assertTrue(all(f.startswith("ind_") and f.endswith(".csv") for _, f in ix.LISTS))
        self.assertEqual(ix.list_file("NIFTY BANK"), ("Nifty Bank", "ind_niftybanklist.csv"), "names compared in lower case")
        self.assertEqual(ix.LIST_URL.format("ind_niftytotalmarket_list.csv"), sources.SECTOR_LIST, "the same file the peers list reads")

    def test_constituents(self):
        d = ix.constituents(self.c, "nifty bank")
        self.assertEqual((d["name"], d["group"], [r["symbol"] for r in d["rows"]]),
                         ("Nifty Bank", "sectoral", ["AUBANK", "AXISBANK", "HDFCBANK", "ICICIBANK", "SBIN"]))
        self.assertEqual(d["source"], "https://nsearchives.nseindia.in/content/indices/ind_niftybanklist.csv")
        with self.assertRaises(ValueError):
            ix.constituents(self.c, "Nifty Nothing")
        with self.assertRaises(sources.Offline):
            ix.constituents(self.c, "Nifty IT")  # not kept, NSE refuses

    def test_members_by_symbol_and_isin(self):
        d = ix.members(self.c, ["hdfcbank", "TCS", "INE949L01017", "ZAGGLE"])
        m = d["members"]
        self.assertEqual(m["HDFCBANK"], ["Nifty 50", "Nifty Total Market", "Nifty Bank"], "in the order of LISTS")
        self.assertEqual(m["TCS"], ["Nifty 50", "Nifty Total Market"])
        self.assertEqual(m["INE949L01017"], ["Nifty Total Market", "Nifty Bank"], "an ISIN matches too (AU Small Finance Bank)")
        self.assertEqual(m["ZAGGLE"], ["Nifty Total Market"])
        self.assertEqual((d["complete"], d["error"], d["read"], d["total"]), (False, "NSE refused the request.", 3, len(ix.LISTS)))
        self.assertEqual(len(self.asked), 1, "after NSE refuses once, only lists already kept are read")
        self.assertEqual(len(d["indices"]), len(ix.LISTS))

    def test_not_in_the_broad_market_reads_nothing_more(self):
        d = ix.members(self.c, ["NOTLISTED"])
        self.assertEqual((d["members"], d["read"], d["complete"], self.asked), ({"NOTLISTED": []}, 1, True, []),
                         "not in the Total Market: in no other list either")

    def test_budget(self):
        d = ix.members(self.c, ["TCS"], budget=-1)
        self.assertEqual((d["complete"], d["read"]), (False, 0))

    def test_endpoints_local_and_hosted(self):
        root = Path(self.temp.name)
        with patch.object(server, "MODELS", root), patch.dict("backend.pdf_ai._calls", clear=True):
            for app in (server.app, demo_server.app):
                server._clients.clear()
                with patch.object(server, "CACHE_HOME", root / "hosted" if app is demo_server.app else None):
                    kept_lists(server.nse())
                    client = TestClient(app)
                    r = client.post("/api/indices/constituents", json={"name": "Nifty 50"})
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertEqual(len(r.json()["rows"]), 6)
                    self.assertEqual(client.post("/api/indices/constituents", json={"name": "Nifty Nothing"}).status_code, 404)
                    self.assertEqual(client.post("/api/indices/constituents", json={"name": "Nifty IT"}).status_code, 503)
                    m = client.post("/api/indices/members", json={"companies": ["SBIN"]}).json()
                    self.assertEqual(m["members"]["SBIN"], ["Nifty Total Market", "Nifty Bank"])
                    self.assertEqual(client.post("/api/indices/members", json={"companies": ["bad symbol!"]}).status_code, 422)
            server._clients.clear()
            with patch.object(server, "CACHE_HOME", root / "hosted"), patch.dict("os.environ", {"INDICES_LIMIT": "1"}), \
                    patch.dict("backend.pdf_ai._calls", clear=True):
                client = TestClient(demo_server.app)
                self.assertEqual(client.post("/api/indices/members", json={"companies": ["SBIN"]}).status_code, 200)
                self.assertEqual(client.post("/api/indices/constituents", json={"name": "Nifty 50"}).status_code, 429)
            server._clients.clear()

    def test_published_lists_are_not_site_apis(self):
        for _, f in ix.LISTS:
            self.assertFalse(sources.site_api(ix.LIST_URL.format(f)), f)


class Hosted(unittest.TestCase):
    def test_hosted_keeps_files_a_day(self):
        with patch.object(sources, "SITE_API", False):
            self.assertEqual(ix._age(), ix.HOSTED_AGE)
        with patch.object(sources, "SITE_API", True):
            self.assertIsNone(ix._age(), "the app on your computer keeps a dated file for good")

    def test_published_file_is_not_a_site_api(self):
        self.assertFalse(sources.site_api(ix.URL.format(DAYS[0])), "the hosted site may read it")
        self.assertTrue(sources.allowed(ix.URL.format(DAYS[0])))


if __name__ == "__main__":
    unittest.main()
