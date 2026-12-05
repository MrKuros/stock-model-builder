"""Insiders & deals (insiders.py): net promoter buying, the biggest insider trades, promoters buying while the price
fell, pledges, SAST crossings and bulk/block clients repeating across companies, on NSE's saved answers for Suprajit
Engineering and TCS (tests/fixtures/nse_events.json, as test_events uses them), NSE's bulk and block deal files
(fixtures/feeds) and NSE's and BSE's announcement feeds of 3 Dec 2026 trimmed to a few items (fixtures/insiders). The
refresh walk with a stubbed client (politeness, fresh lists skipped, stop), and the page on the local and hosted apps.
Run: .venv/bin/python -m tests.test_insiders"""
import copy
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import alerts, events, feeds, insiders, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FX = Path(__file__).parent / "fixtures"
EV = json.loads((FX / "nse_events.json").read_text())
PIT = events.insider(EV["SUPRAJIT"]["insider"]["data"])
SAST = {s: events.sast(EV[s]["sast"]["data"]) for s in ("TCS", "SUPRAJIT")}
TODAY = datetime(2026, 12, 3)
JUNE_25 = 258430977.0 + 4843726.0  # Suprajit's promoter group bought these in June 2025 (Rs)
FEED = {feeds.DEALS["bulk"]: FX / "feeds" / "bulk.csv", feeds.DEALS["block"]: FX / "feeds" / "block.csv",
        feeds.NSE_RSS: FX / "insiders" / "nse_announcements.xml", feeds.BSE_RSS: FX / "insiders" / "bse_announcements.xml",
        feeds.DISCLOSURES["pit"]: FX / "insiders" / "nse_pit.xml", feeds.DISCLOSURES["sast"]: FX / "insiders" / "nse_sast29.xml",
        feeds.DISCLOSURES["pledge"]: FX / "insiders" / "nse_sast31.xml"}


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Maths(unittest.TestCase):
    def test_shares_from_the_filings(self):
        n = insiders.shares_out(PIT, SAST["SUPRAJIT"])
        self.assertAlmostEqual(n / 1e6, 137.2, delta=0.1, msg="52,700,369 shares = 38.42% of about 137.2 million")
        self.assertAlmostEqual(insiders.shares_out([], SAST["TCS"]) / 1e9, 3.62, delta=0.01, msg="TCS: 3.62 billion, from LIC's 5.01% in 2025")
        self.assertAlmostEqual(insiders.shares_out(PIT[2:], []) / 1e6, 138.4, delta=0.1, msg="before the 2025 buys: from 2022's filings")
        self.assertIsNone(insiders.shares_out([], []))

    def test_net_promoter_buying_by_window(self):
        c = insiders.company(PIT, SAST["SUPRAJIT"], datetime(2025, 7, 1))
        for k in ("3m", "6m", "12m"):
            self.assertEqual((c["net"][k]["bought"], c["net"][k]["sold"], c["net"][k]["trades"]), (JUNE_25, 0.0, 2), k)
        self.assertAlmostEqual(c["net"]["12m"]["pct"], 571081 / c["shares"] * 100)
        self.assertAlmostEqual(c["net"]["12m"]["pct"], 0.416, delta=0.001, msg="560,000 + 11,081 shares of 137.2 million")
        later = insiders.company(PIT, SAST["SUPRAJIT"], datetime(2026, 3, 1))
        self.assertEqual((later["net"]["3m"]["trades"], later["net"]["6m"]["trades"], later["net"]["12m"]["trades"]), (0, 0, 2),
                         "June 2025 is 9 months before March 2026: in the 12-month window only")
        sold = insiders.company(PIT, [], datetime(2021, 12, 1))["net"]["12m"]
        self.assertLess(sold["net"], 0, "May 2021's promoter sales outweigh June's buys")
        self.assertLess(sold["pct"], 0)
        self.assertEqual(insiders.company(PIT, [], TODAY)["net"]["12m"]["trades"], 0, "nothing in the 12 months to Dec 2026")

    def test_biggest_trades_link_the_company_and_filing(self):
        v = insiders.view([{"symbol": "SUPRAJIT", "name": "Suprajit Engineering", "slug": "suprajit", "pit": PIT, "sast": [], "at": "x"}],
                          datetime(2026, 1, 1))
        self.assertEqual([t["value"] for t in v["buys"]], [258430977.0, 4843726.0], "biggest first, the 12 months to the day")
        self.assertEqual(v["sells"], [])
        b = v["buys"][0]
        self.assertEqual((b["slug"], b["person"], b["category"], b["to"]), ("suprajit", "Supriyajith Family Trust", "Promoter Group", "2025-06-09"))
        self.assertTrue(b["url"] is None or sources.allowed(b["url"]))
        self.assertAlmostEqual(b["pct"], 560000 / insiders.shares_out(PIT, []) * 100)
        row = v["companies"][0]
        self.assertEqual((row["read"], row["net_12m"], row["trades_12m"]), (True, JUNE_25, 2))
        directors = insiders.view([{"symbol": "S", "pit": PIT, "sast": [], "at": "x"}], datetime(2020, 6, 1))["buys"]
        self.assertEqual({t["category"] for t in directors}, {"Director"}, "every insider's trades, not only promoters'")

    def test_bought_while_the_price_fell(self):
        self.assertIsNone(insiders.fell(PIT, datetime(2025, 7, 1)), "June 2025: paid 437 then 461 a share, the price rose")
        series = {"dates": ["2025-02-01", "2025-03-03", "2025-06-05", "2025-06-09"], "close": [620.0, 600.0, 470.0, 450.0]}
        f = insiders.fell(PIT, datetime(2025, 7, 1), series)
        self.assertEqual((f["basis"], f["first"], f["last"], f["trades"], f["bought"]), ("prices", "2025-06-05", "2025-06-09", 2, JUNE_25))
        self.assertAlmostEqual(f["change"], 450 / 600 - 1, msg="the close on the last buy against 3 months before the first")
        cheaper = copy.deepcopy(PIT)
        cheaper[0]["value"] = 560000 * 400.0  # the later day bought at Rs 400, below the Rs 437 of the first
        f = insiders.fell(cheaper, datetime(2025, 7, 1))
        self.assertEqual(f["basis"], "paid")
        self.assertAlmostEqual(f["change"], 400 / (4843726 / 11081) - 1)
        one_day = [r for r in PIT if r["to"] == "2022-03-04"]
        self.assertIsNone(insiders.fell(one_day, datetime(2022, 4, 1)), "one buying day and no saved prices: no trend to read")
        self.assertIsNone(insiders.fell(PIT, datetime(2021, 6, 30)), "June 2021's buys were at rising prices")
        v = insiders.view([{"symbol": "SUPRAJIT", "slug": "s", "pit": cheaper, "sast": [], "at": "x"}], datetime(2025, 7, 1))
        self.assertEqual(len(v["fell"]), 1)
        self.assertAlmostEqual(v["fell"][0]["pct"], 0.416, delta=0.001)

    def test_pledges(self):
        raw = copy.deepcopy(EV["SUPRAJIT"]["insider"]["data"][:3])
        for x, t in zip(raw, ("Pledge Creation", "Pledge Revoke", "Invocation of pledge")):
            x["tdpTransactionType"], x["acqMode"], x["acqtoDt"] = t, "Pledge", "10-Jun-2025"
        rows = events.insider(raw)
        c = insiders.company(rows, [], datetime(2025, 7, 1))
        self.assertEqual(sorted(p["pledge"] for p in c["pledges"]), ["created", "invoked", "released"])
        self.assertEqual(c["net"]["12m"]["trades"], 0, "a pledge is not a purchase or a sale")
        self.assertEqual([insiders._pledge(t) for t in ("Revoke", "Buy", "Sell", None, "Pledge Release")],
                         ["released", None, None, None, "released"])
        self.assertEqual(insiders.company(rows, [], TODAY)["pledges"], [], "older than a year")

    def test_sast_crossings(self):
        x = insiders.crossings(SAST["TCS"], TODAY)
        self.assertEqual([(r["person"], r["level"], r["up"], r["to"]) for r in x],
                         [("Life Insurance Corporation of India", 5.0, True, "2025-08-29")],
                         "LIC went from 4.99% to 5.01%; Tata Sons' sales stayed above 70%")
        self.assertEqual(insiders.crossings(SAST["SUPRAJIT"], TODAY), [], "DSP 5.82 to 5.5, HDFC MF 7.03 to 9.26: no level crossed")
        self.assertEqual(insiders.crossings(SAST["TCS"], datetime(2028, 1, 1)), [], "two years back only")
        down = [{**SAST["TCS"][0], "before_pct": 26.0, "after_pct": 9.0}]
        self.assertEqual([(r["level"], r["up"]) for r in insiders.crossings(down, TODAY)], [(10.0, False), (25.0, False)])


class Today(unittest.TestCase):
    """Published files only: today's bulk and block deals and the announcement feeds."""

    class Feeds:
        def __init__(self):
            self.urls = []

        def get(self, url, *a, **k):
            self.urls.append(url)
            return FEED[url].read_bytes(), 60.0

    def test_deals_and_filings_in_the_library(self):
        c = self.Feeds()
        cos = [{"symbol": "MEESHO", "name": "Meesho Limited"}, {"symbol": "EMCURE", "name": "Emcure Pharmaceuticals Limited"},
               {"symbol": None, "name": "Paisalo Digital Limited", "code": "532900"}, {"symbol": "TCS", "name": "Tata Consultancy Services"},
               {"symbol": "EMAMILTD", "name": "Emami Ltd"}, {"symbol": "ORIENTBELL", "name": "Orient Bell Limited"}]
        deals, filings, problems = insiders.today(c, c, cos)
        self.assertEqual(problems, [])
        self.assertEqual(set(c.urls), set(FEED), "the two deal files, the two announcement feeds and NSE's three disclosure feeds, nothing else")
        self.assertEqual({d["symbol"] for d in deals}, {"MEESHO"})
        self.assertEqual(deals[0]["client"], "BNP PARIBAS FINANCIAL MARKETS", "largest first")
        got = [(a["exchange"], a["company"], a["kinds"]) for a in filings]
        self.assertIn(("NSE", "Emcure Pharmaceuticals Limited", ["sast"]), got)
        self.assertIn(("NSE", "Emcure Pharmaceuticals Limited", ["pit"]), got)
        self.assertIn(("BSE", "Emcure Pharmaceuticals Ltd", ["pit"]), got, "BSE's feed, by company name")
        self.assertIn(("BSE", "Paisalo Digital Ltd", ["pledge", "sast"]), got, "Regulation 31: an encumbrance (pledge) disclosure; by scrip code")
        self.assertIn(("NSE", "Emami Limited", ["pledge"]), got, "NSE's Regulation 31 (pledge) feed")
        self.assertEqual(sum(g == ("NSE", "Orient Bell Limited", ["sast"]) for g in got), 3, "NSE's Regulation 29 feed: each filing")
        emami = next(a for a in filings if a["company"] == "Emami Limited")
        self.assertEqual((emami["symbol"], emami["published"]), ("EMAMILTD", "2026-11-26T11:53:42"))
        self.assertIn("Diwakar Finvest", emami["text"], "who pledged, from the description")
        self.assertEqual(len(got), 9, "only the library's companies, only these disclosures")

    def test_filing_kinds(self):
        self.assertEqual(insiders.filing_kinds({"subject": "Trading Window", "text": "closure pursuant to SEBI (Prohibition of Insider Trading) Regulations"}), [],
                         "a trading-window closure reports no trade")
        self.assertEqual(insiders.filing_kinds({"text": "Disclosure under regulation 7(2) of SEBI (PIT) Regulations, 2015"}), ["pit"])
        self.assertEqual(insiders.filing_kinds({"subject": "Copy of Newspaper Publication"}), [])
        for lodr in ("Intimation of board meeting under Regulation 29 of SEBI (LODR) Regulations, 2015",
                     "Shareholding pattern under Regulation 31 of SEBI (Listing Obligations and Disclosure Requirements) Regulations"):
            self.assertEqual(insiders.filing_kinds({"text": lodr}), [], "the listing rules' Regulations 29 and 31 are not SAST")
        rows = feeds.nse_announcements(FEED[feeds.NSE_RSS].read_bytes()) + feeds.bse_announcements(FEED[feeds.BSE_RSS].read_bytes())
        self.assertEqual(sum(bool(insiders.filing_kinds(a)) for a in rows), 24, "every PIT, SAST and encumbrance item in the trimmed feeds")

    def test_repeat_clients(self):
        d = feeds.deals(FEED[feeds.DEALS["bulk"]].read_bytes(), "bulk") + feeds.deals(FEED[feeds.DEALS["block"]].read_bytes(), "block")
        self.assertEqual(insiders.repeats(d), [], "no client traded two companies on 2 Dec 2026")
        extra = {**next(x for x in d if x["client"] == "EDELWEISS MUTUAL FUND"), "symbol": "ANDHRSUGAR", "client": "Edelweiss Mutual Fund."}
        r = insiders.repeats(d + [extra])
        self.assertEqual([(x["client"], x["symbols"], len(x["deals"])) for x in r], [("EDELWEISS MUTUAL FUND", ["ANDHRSUGAR", "MEESHO"], 3)],
                         "the same client by name, whatever the case or punctuation")


class FakeNSE:
    """sources.Client's json() over the fixtures, `age` seconds old (0 = just asked of NSE); `refuse`: symbols NSE refuses."""

    def __init__(self, age=0.0, refuse=()):
        self.age, self.refuse, self.urls = age, set(refuse), []

    def json(self, url, *a, **k):
        assert k.get("stale") is False, "a refusal must not come back as an old copy"
        self.urls.append(url)
        sym = url.split("symbol=")[1].split("&")[0]
        if sym in self.refuse:
            raise sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")
        return EV[sym]["insider" if "corporates-pit" in url else "sast"], self.age


class Refresh(unittest.TestCase):
    def test_walk_asks_each_list_once(self):
        c = FakeNSE()
        out = list(insiders.refresh(c, ["TCS", "SUPRAJIT"], TODAY))
        self.assertEqual([e["step"][-9:] for e in out if "step" in e], ["(1 of 2)…", "(2 of 2)…"])
        self.assertEqual(out[-1], {"done": True, "checked": 2, "asked": 2, "missed": 0, "stopped": False, "left": 0})
        self.assertEqual(c.urls, [events.pit_url("TCS", TODAY), events.sast_url("TCS"), events.pit_url("SUPRAJIT", TODAY), events.sast_url("SUPRAJIT")],
                         "the Events page's own URLs: one cache entry for both")
        self.assertEqual(list(insiders.refresh(FakeNSE(age=600), ["TCS"], TODAY))[-1]["asked"], 0, "a list still fresh is not asked again")

    def test_stop_and_refusals(self):
        c = FakeNSE()
        walk = insiders.refresh(c, ["TCS", "SUPRAJIT", "TCS"], TODAY)
        next(walk)
        next(walk)  # the first step, then the second company's: the first company's two lists are asked
        walk.close()  # the page's Stop closes the request, which closes the walk
        self.assertEqual(len(c.urls), 2, "nothing more is asked after Stop")
        c = FakeNSE(refuse={"TCS", "SUPRAJIT"})
        out = list(insiders.refresh(c, ["TCS", "SUPRAJIT", "TCS", "SUPRAJIT", "TCS"], TODAY))
        self.assertEqual([e["failed"]["symbol"] for e in out if "failed" in e], ["TCS", "SUPRAJIT", "TCS"])
        self.assertEqual((out[-1]["stopped"], out[-1]["missed"], out[-1]["left"]), (True, 3, 2), f"{insiders.TRIES} refusals in a row stop it")

    def test_polite_through_the_real_client(self):
        """One request at a time, at least the client's gap apart; the second walk finds both lists fresh and asks nothing."""
        local_mode(self)
        times = []

        def raw(self, url, limit, kind, form=None, meta=None):
            wait = self.last.get("www.nseindia.in", 0.0) + self.gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last["www.nseindia.in"] = time.monotonic()
            times.append((time.monotonic(), url))
            if "/api/" not in url:
                return b"<html></html>"  # the home page, for its cookies
            sym = url.split("symbol=")[1].split("&")[0]
            return json.dumps(EV[sym]["insider" if "corporates-pit" in url else "sast"]).encode()
        with tempfile.TemporaryDirectory() as t, patch.object(sources.Client, "_raw", raw):
            c = sources.Client(Path(t), gap=0.2)
            list(insiders.refresh(c, ["TCS", "SUPRAJIT"], TODAY))
            asked = [x for x in times if "/api/" in x[1]]
            self.assertEqual(len(asked), 4)
            gaps = [b[0] - a[0] for a, b in zip(times, times[1:])]
            self.assertTrue(all(g >= 0.19 for g in gaps), gaps)
            self.assertEqual(list(insiders.refresh(c, ["TCS", "SUPRAJIT"], TODAY))[-1]["asked"], 0)
            self.assertEqual(len([x for x in times if "/api/" in x[1]]), 4, "fresh lists come from the cache")
            pit, sast, at = insiders.kept(c, "SUPRAJIT", TODAY + timedelta(days=3))
            self.assertEqual((len(pit), len(sast), bool(at)), (19, 4, True), "the newest kept list, days later, never online")
            self.assertEqual(insiders.kept(c, "INFY", TODAY), ([], [], None))


class Pages(unittest.TestCase):
    """The page and the library list on the local app (the kept lists), and on the hosted site (published files only)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.got, self.cached = [], []

        def get(client, url, max_age=sources.LIST_AGE, *a, cached=False, **k):
            self.got.append(url)
            self.cached.append((url, cached))
            if not sources.SITE_API and sources.site_api(url):
                raise sources.NotPublished("Not read on the online app.")
            if url in FEED:
                return FEED[url].read_bytes(), 60.0
            p = client.path(url)
            if p.is_file():
                return p.read_bytes(), 3600.0
            raise sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")
        self.patches = [patch.object(server, "MODELS", self.root), patch.object(sources.Client, "get", get),
                        patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def save(self, symbol, name):
        from backend import model  # noqa: PLC0415
        parsed = TestClient(server.app).get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        company = {**copy.deepcopy(parsed["company"]), "name": name, "source": {"symbol": symbol, "exchange": "NSE", "basis": "consolidated"}}
        doc = server.ModelDoc.model_validate({"version": 6, "company": company, "n": 5, "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}})
        server.save_model(doc, self.root)

    def keep(self, url, data):
        p = server.nse(self.root).path(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(json.dumps(data).encode())

    def test_local_reads_what_is_kept(self):
        local_mode(self)
        self.save("SUPRAJIT", "Suprajit Engineering Limited")
        self.save("TCS", "Tata Consultancy Services Limited")
        self.save("INFY", "Infosys Limited")
        now = datetime.now(events.IST).replace(tzinfo=None)
        self.keep(events.pit_url("SUPRAJIT", now - timedelta(days=2)), EV["SUPRAJIT"]["insider"])  # the Events page, two days ago
        self.keep(events.sast_url("SUPRAJIT"), EV["SUPRAJIT"]["sast"])
        self.keep(events.sast_url("TCS"), EV["TCS"]["sast"])
        r = TestClient(server.app).post("/api/insiders", json={})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        rows = {c["symbol"]: c for c in d["companies"]}
        self.assertEqual({k: v["read"] for k, v in rows.items()}, {"SUPRAJIT": True, "TCS": True, "INFY": False})
        self.assertEqual(rows["SUPRAJIT"]["slug"], "suprajit-engineering-limited")
        self.assertEqual(rows["INFY"]["net_12m"], 0.0)
        self.assertTrue(d["site_api"])
        asked = [(u, cached) for u, cached in self.cached if sources.site_api(u)]
        self.assertTrue(asked and all(cached for _, cached in asked), "NSE's lists are read from the cache only, never asked")
        self.assertEqual([u for u, _ in asked if "INFY" in u and "corporates-pit" in u][0], events.pit_url("INFY", now), "today's list looked for first")
        if now < datetime(2027, 8, 29):  # LIC's crossing is two years old after that
            self.assertEqual([x["symbol"] for x in d["crossings"]], ["TCS"])
        self.assertEqual({x["symbol"] for x in d["deals"]}, set(), "no library company in today's deal files")
        self.assertEqual(d["problems"], [])
        lst = {m["symbol"]: m.get("insider") for m in TestClient(server.app).get("/api/models").json()}
        self.assertIsNone(lst["INFY"], "not read yet: None, never zeros")
        self.assertEqual(set(lst["SUPRAJIT"]) >= {"net_6m", "pct_6m", "net_12m", "pct_12m", "buys", "at"}, True)

    def test_refresh_endpoint_streams_and_stops_on_refusals(self):
        local_mode(self)
        for s in ("AAA", "BBB", "CCC", "DDD"):
            self.save(s, f"Company {s}")
        r = TestClient(server.app).post("/api/insiders/refresh")
        self.assertEqual(r.status_code, 200)
        lines = [json.loads(x) for x in r.text.splitlines()]
        self.assertTrue(lines[0]["step"].startswith("Reading insider trades"))
        self.assertEqual((lines[-1]["done"], lines[-1]["stopped"], lines[-1]["missed"]), (True, True, insiders.TRIES))

    def test_hosted_reads_published_files_only(self):
        self.save("SUPRAJIT", "Suprajit Engineering Limited")  # a library on the server is never read by the hosted page
        c = TestClient(demo_server.app)
        with patch.object(sources, "SITE_API", False):
            r = c.post("/api/insiders", json={"companies": [{"symbol": "MEESHO", "name": "Meesho Limited", "slug": "meesho"},
                                                            {"symbol": "EMCURE", "name": "Emcure Pharmaceuticals Limited", "slug": "emcure"}]})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertFalse(d["site_api"])
        self.assertEqual(set(self.got), set(FEED), "the deal files and announcement feeds only; NSE's data service never asked")
        self.assertEqual([c["read"] for c in d["companies"]], [False, False])
        self.assertEqual({x["symbol"] for x in d["deals"]}, {"MEESHO"})
        self.assertEqual({a["company"] for a in d["filings"]}, {"Emcure Pharmaceuticals Limited", "Emcure Pharmaceuticals Ltd"})
        self.assertEqual(d["buys"] + d["crossings"], [])
        self.assertNotIn("/api/insiders/refresh", [getattr(x, "path", None) for x in demo_server.app.routes], "no walk on the hosted site")

    def test_hosted_limit(self):
        c = TestClient(demo_server.app, headers={"x-forwarded-for": "203.0.113.78"})
        with patch.object(sources, "SITE_API", False), patch.dict("os.environ", {"INSIDERS_LIMIT": "2"}):
            codes = [c.post("/api/insiders", json={}).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class Alert(unittest.TestCase):
    def test_promoter_bought_in_the_market(self):
        today = datetime(2025, 7, 1)
        brief = insiders.brief(PIT, SAST["SUPRAJIT"], today)
        self.assertEqual([b["to"] for b in brief["buys"]], ["2025-06-09", "2025-06-05"])
        self.assertEqual((brief["net_12m"], round(brief["pct_12m"], 3)), (JUNE_25, 0.416))
        row = {"id": "suprajit/2025-07-01", "symbol": "SUPRAJIT", "company": "Suprajit", "insider": brief}
        a = alerts.new({"key": "SUPRAJIT", "name": "Suprajit", "kind": "promoter_buy"}, "2025-06-01T00:00:00Z")
        fired = alerts.check([a], alerts.from_rows([row]), "2025-07-01T00:00:00Z")
        self.assertEqual(len(fired), 1)
        self.assertIn("Supriyajith Family Trust bought 560,000 shares in the market on 9 Jun 2025", a["reason"])
        self.assertIn("And 1 more.", a["reason"])
        self.assertEqual(alerts.check([a], alerts.from_rows([row]), "2025-07-02T00:00:00Z"), [], "once per trade")
        late = alerts.new({"key": "SUPRAJIT", "name": "Suprajit", "kind": "promoter_buy"}, "2025-06-20T00:00:00Z")
        self.assertEqual(alerts.check([late], alerts.from_rows([row]), "2025-07-01T00:00:00Z"), [], "only trades from the day it was set")


if __name__ == "__main__":
    unittest.main()
