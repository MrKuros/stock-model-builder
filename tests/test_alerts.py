"""Alerts (alerts.py): each kind of rule, firing once per crossing and re-arming, events dated before the alert stay
quiet, facts built from real files other suites already keep (NSE's and BSE's feeds, bulk and block deals, the
bhavcopy, shareholding XBRL for TCS, GMR Airports and Vedanta, rating letters for Salasar and Natural Capsules,
Yahoo closes for TCS and Asian Paints), the damaged-file safety of alerts.json, the endpoints on the local app, the
hosted app's pure /api/alerts/apply and the scheduled checks. Offline.
Run: .venv/bin/python -m tests.test_alerts"""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import alerts as A, feeds, market, ratings, server, shareholding, sources, technicals

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures"
T0 = "2026-12-01T09:00:00Z"
LATER = "2026-12-03T09:00:00Z"


def alert(kind, key="TCS", **kw):
    return A.new({"key": key, "name": key, "kind": kind, **kw}, T0)


def fired(al, facts, now=LATER):
    return [a["id"] for a in A.check(al, facts, now)]


def holding(name):
    r = shareholding.parse((FIX / "shareholding" / f"{name}.xml").read_bytes())
    return {"date": r["as_of"], "promoter": r["shares"]["promoter"], "pledge": r["pledge"]}


class Levels(unittest.TestCase):
    def test_price_fires_once_per_crossing_and_rearms(self):
        al = [alert("price_below", level=3000)]
        self.assertEqual(fired(al, {"TCS": {"price": 3100}}), [], "not below yet")
        self.assertEqual(fired(al, {"TCS": {"price": 2990}}), [al[0]["id"]], "crosses below: fires")
        self.assertEqual(al[0]["reason"], "TCS is at Rs 2,990, below your level of Rs 3,000.")
        self.assertEqual(fired(al, {"TCS": {"price": 2900}}), [], "still below: no repeat")
        self.assertEqual(fired(al, {"INFY": {"price": 1}}), [], "another company's facts leave it alone")
        self.assertTrue(al[0]["state"]["on"], "missing facts never re-arm it")
        self.assertEqual(fired(al, {"TCS": {"price": 3050}}), [], "back above: re-armed, quiet")
        self.assertEqual(fired(al, {"TCS": {"price": 2950}}), [al[0]["id"]], "the next crossing fires again")
        self.assertEqual(al[0]["count"], 2)

    def test_fair_values_and_upside(self):
        f = {"TCS": {"price": 100.0, "values": {"bear": 80.0, "base": 130.0, "bull": 160.0}}}
        al = [alert("fv_above", scenario="bear"), alert("fv_below", scenario="bull"), alert("fv_above", scenario="base"),
              alert("upside_above", level=25), alert("upside_above", level=40)]
        self.assertEqual(fired(al, f), [al[0]["id"], al[1]["id"], al[3]["id"]])
        self.assertIn("30% upside to its base fair value of Rs 130", al[3]["reason"])
        self.assertEqual(al[0]["link"], "valuation", "the evidence: the Valuation page")
        self.assertEqual(fired(al, {"TCS": {"price": 100.0, "values": {"base": None}}}), [], "no fair value: unknown, not false")
        self.assertEqual(fired([alert("fv_above", scenario="base")], {"TCS": {"price": 0}}), [], "no price: unknown")

    def test_rsi_and_crosses_on_real_closes(self):
        for name in ("tcs", "asianpaint"):
            s = technicals.summary(json.loads((FIX / "technicals" / f"{name}.json").read_text()))
            row = {"id": f"{name}/2026-12-01", "symbol": name.upper(), "price": s["price"], "technicals": s}
            f = A.from_rows([row])
            rsi = s["rsi"]
            al = [alert("rsi_above", key=name.upper(), level=rsi - 1), alert("rsi_below", key=name.upper(), level=rsi - 1)]
            self.assertEqual(fired(al, f), [al[0]["id"]], name)
            cross = s["cross"]
            if cross is None:  # TCS: the 50-day and 200-day averages never crossed in these closes
                self.assertEqual(fired([alert("golden_cross", key="TCS"), alert("death_cross", key="TCS")], f), [], name)
                continue
            kind = f"{cross['kind']}_cross"
            old = [alert(kind, key=name.upper())]
            self.assertEqual(fired(old, f), [] if cross["on"] < T0[:10] else [old[0]["id"]],
                             f"{name}: a cross before the alert was set is history")
            fresh = [A.new({"key": name.upper(), "name": name, "kind": kind}, cross["on"] + "T00:00:00Z")]
            self.assertEqual(fired(fresh, f), [fresh[0]["id"]], f"{name}: a {kind} on or after the day it was set fires")
            self.assertEqual(fired(fresh, f), [], "once")


class Changes(unittest.TestCase):
    def test_results_and_red_flags_note_first_then_fire(self):
        al = [alert("results"), alert("red_flag")]
        self.assertEqual(fired(al, {"TCS": {"results_to": "2026-06-30", "flags": 2}}), [], "the first look only notes")
        self.assertEqual(fired(al, {"TCS": {"results_to": "2026-06-30", "flags": 1}}), [], "fewer flags: quiet")
        self.assertEqual(fired(al, {"TCS": {"results_to": "2026-09-30", "flags": 2}}), [al[0]["id"], al[1]["id"]])
        self.assertEqual(al[0]["reason"], "TCS filed new results: they now run to 30 Sep 2026.")
        self.assertEqual(al[1]["link"], "risks")
        self.assertEqual(fired(al, {"TCS": {"results_to": "2026-09-30", "flags": 2}}), [], "no change, no alert")

    def test_promoter_stake_and_pledge_from_shareholding_filings(self):
        # TCS: two quarters a year apart; GMR Airports pledges 16.47% of the promoter holding; Vedanta encumbers, not pledges
        tcs = [holding("tcs_2025_09"), holding("tcs_2026_06"), holding("tcs_2026_09")]
        al = [alert("promoter_down"), alert("pledge_up")]
        self.assertEqual(fired(al, {"TCS": {"holding": [tcs[1], tcs[0]]}}), [], "baseline")
        lower = {**tcs[2], "promoter": tcs[1]["promoter"] - 0.5}
        self.assertEqual(fired(al, {"TCS": {"holding": [lower, tcs[1]]}}), [al[0]["id"]], "a newer filing with a lower stake")
        self.assertIn("promoter stake fell from 71.77% to 71.27% in the Sep 2026 shareholding filing", al[0]["reason"])
        self.assertEqual(fired(al, {"TCS": {"holding": [lower, tcs[1]]}}), [], "the same filing again: quiet")
        gmr, vedl = holding("gmr_2026_09"), holding("vedl_2026_09")
        g = [alert("pledge_up", key="GMRAIRPORT")]
        before = {**gmr, "date": "2026-06-30", "pledge": {**gmr["pledge"], "pledged_pct_promoter": 12.0}}
        fired(g, {"GMRAIRPORT": {"holding": [before]}})
        self.assertEqual(fired(g, {"GMRAIRPORT": {"holding": [gmr, before]}}), [g[0]["id"]])
        self.assertIn("pledged 16.47% of their shares, up from 12.00%", g[0]["reason"])
        v = [alert("pledge_up", key="VEDL")]
        fired(v, {"VEDL": {"holding": [{**vedl, "date": "2026-06-30"}]}})
        self.assertEqual(fired(v, {"VEDL": {"holding": [vedl, {**vedl, "date": "2026-06-30"}]}}), [], "encumbered, not pledged: the pledge rule stays quiet")


class Events(unittest.TestCase):
    def today(self):
        f = FIX / "feeds"
        return {"announcements": feeds.nse_announcements((f / "nse_announcements.xml").read_bytes())
                + feeds.bse_announcements((f / "bse_announcements.xml").read_bytes()),
                "deals": feeds.deals((f / "bulk.csv").read_bytes(), "bulk") + feeds.deals((f / "block.csv").read_bytes(), "block")}

    def test_filings_and_deals_from_the_feeds(self):
        rows = [{"id": "redtape/2026-12-01", "symbol": "REDTAPE", "company": "Redtape Ltd"},
                {"id": "swaraj-suiting/2026-12-01", "symbol": None, "company": "Swaraj Suiting Limited"},
                {"id": "meesho/2026-12-01", "symbol": "MEESHO", "company": "Meesho Limited"},
                {"id": "andhra/2026-12-01", "symbol": "ANDHRSUGAR", "company": "The Andhra Sugars Ltd"}]
        f = A.from_today(self.today(), rows)
        self.assertTrue(f["REDTAPE"]["filings"] and f["swaraj-suiting"]["filings"], "by NSE symbol, and a BSE filing by name")
        al = [alert("filing", key="REDTAPE", category="any"), alert("filing", key="swaraj-suiting", category="board"),
              alert("filing", key="REDTAPE", category="results"), alert("deal", key="MEESHO"), alert("deal", key="ANDHRSUGAR")]
        self.assertEqual(fired(al, f), [al[0]["id"], al[1]["id"], al[3]["id"], al[4]["id"]], "a volume spurt is no results filing")
        self.assertRegex(al[0]["link"], r"^https://nsearchives\.nseindia\.(com|in)/corporate/REDTAPE_", "the evidence: NSE's filing")
        self.assertRegex(al[3]["reason"], r"^MEESHO: block deal on 2 Dec 2026, .+ bought [\d,]+ shares at Rs 256\. And \d+ more\.$")
        self.assertEqual(fired(al, f), [], "each filing and deal once")
        late = [A.new({"key": "MEESHO", "name": "Meesho", "kind": "deal"}, "2026-12-05T09:00:00Z")]
        self.assertEqual(fired(late, f), [], "a deal from before the alert was set stays quiet")

    def test_results_and_annual_reports_from_nse_topic_feeds(self):
        f = FIX / "feeds"
        tops = feeds.nse_topic((f / "nse_topic_Financial_Results.xml").read_bytes(), "results") \
            + feeds.nse_topic((f / "nse_topic_Annual_Reports.xml").read_bytes(), "annual_report")
        rows = [{"id": "gammon/2026-11-01", "symbol": "GAMMONIND", "company": "Gammon India Ltd"},
                {"id": "vikas/2026-11-01", "symbol": "VIKASECO", "company": "Vikas EcoTech Limited"}]
        fx = A.from_today({"filings": [{**x, "of": "Gammon India Ltd"} if x["topic"] == "results" else x for x in tops]}, rows)
        self.assertEqual(len(fx["GAMMONIND"]["topics"]), 3, "by the covered company's name")
        self.assertEqual(len(fx["VIKASECO"]["topics"]), 1, "by the symbol in the annual report's file name")
        old = A.new({"key": "GAMMONIND", "name": "Gammon India", "kind": "results_filed"}, "2026-11-01T00:00:00Z")
        ar = A.new({"key": "VIKASECO", "name": "Vikas EcoTech", "kind": "annual_report"}, "2026-12-01T00:00:00Z")
        wrong = A.new({"key": "VIKASECO", "name": "Vikas EcoTech", "kind": "results_filed"}, "2026-11-01T00:00:00Z")
        self.assertEqual(fired([old, ar, wrong], fx, "2026-12-05T09:00:00Z"), [old["id"], ar["id"]])
        self.assertEqual(old["reason"], "Gammon India filed financial results on NSE: First Quarter · Unaudited · Non-Consolidated · "
                                        "Period ended 30-Jun-2024. And 2 more.")
        self.assertRegex(ar["link"], r"/annual_reports/AR_\d+_VIKASECO_", "the evidence: the annual report itself")
        self.assertEqual(fired([old, ar], fx, "2026-12-06T09:00:00Z"), [], "each filing once")
        self.assertNotIn("topics", A.from_today({"announcements": []}, rows)["GAMMONIND"], "an older page sends no topic filings: left alone")

    def test_ratings_downgrade_watch_and_negative_outlook(self):
        letters = json.loads((FIX / "ratings" / "letters.json").read_text())
        read = lambda k: ratings.read_letter(letters[k]["pages"], "", letters[k]["name"])  # noqa: E731
        when = datetime(2026, 12, 3, 18)
        salasar = ratings.summarize([{"date": d, "url": letters[k]["url"] or k, "source": "NSE", "ratings": read(k)}
                                     for k, d in (("salasar_sep", "2026-09-23T11:26"), ("salasar_nov", "2026-11-27T17:18"))], when)
        natural = ratings.summarize([{"date": "2026-11-26T13:19", "url": "u", "source": "NSE", "ratings": read("natural_capsules")}], when)
        al = [A.new({"key": "SALASAR", "name": "Salasar", "kind": "rating"}, "2026-11-01T00:00:00Z"),
              A.new({"key": "NATCAPSUQ", "name": "Natural Capsules", "kind": "rating"}, "2026-11-01T00:00:00Z")]
        got = fired(al, {"SALASAR": {"ratings": salasar["signals"]}, "NATCAPSUQ": {"ratings": natural["signals"]}})
        self.assertEqual(got, [al[0]["id"], al[1]["id"]])
        self.assertEqual(al[0]["reason"], "Salasar's credit rating: Infomerics long-term bank facilities Infomerics A-: downgraded from A. And 3 more.")
        self.assertEqual(al[1]["reason"], "Natural Capsules's credit rating: ICRA long-term bank facilities ICRA BB+/Negative: negative outlook.")
        self.assertIn("negative outlook", al[1]["reason"])
        self.assertNotIn("below investment grade", al[1]["reason"], "a low grade alone is not news")
        self.assertTrue(al[0]["link"].endswith(".pdf"), "the evidence: the rating letter")

    def test_day_move_from_the_bhavcopy(self):
        rows = market.parse_bhav((FIX / "market" / "sec_bhavdata_full_02122026.csv").read_text(), market.LIBRARY_SERIES)
        big = max((r for r in rows if r["change_pct"] is not None), key=lambda r: abs(r["change_pct"]))
        calm = next(r for r in rows if r["change_pct"] is not None and abs(r["change_pct"]) < 0.005)
        lib = [{"id": f"{r['symbol'].lower()}/2026-12-01", "symbol": r["symbol"], "eod": r} for r in (big, calm)]
        al = [alert("day_move", key=big["symbol"], level=5), alert("day_move", key=calm["symbol"], level=5)]
        f = A.from_rows(lib)
        self.assertEqual(fired(al, f), [al[0]["id"]])
        self.assertIn("on 2 Dec 2026 to close at Rs", al[0]["reason"])
        self.assertEqual(fired(al, f), [], "once a day")


class List(unittest.TestCase):
    def test_add_dismiss_snooze_delete(self):
        al, _ = A.apply([], {"add": {"key": "TCS", "name": "TCS", "kind": "price_above", "level": 1}}, T0)
        a = al[0]
        al, f = A.apply(al, {"check": {"TCS": {"price": 2}}}, LATER)
        self.assertEqual(len(f), 1)
        self.assertTrue(A.triggered(al[0], LATER))
        al, _ = A.apply(al, {"snooze": a["id"], "days": 1}, LATER)
        self.assertEqual(al[0]["snoozed_until"], "2026-12-04T09:00:00Z")
        self.assertFalse(A.triggered(al[0], LATER), "hidden while snoozed")
        self.assertTrue(A.triggered(al[0], "2026-12-04T09:00:01Z"), "back when the snooze ends")
        al, _ = A.apply(al, {"dismiss": a["id"]}, LATER)
        self.assertFalse(A.triggered(al[0], "2026-12-09T00:00:00Z"), "dismissed")
        for bad in ({"add": {"key": "TCS", "name": "TCS", "kind": "price_above"}}, {"add": {"key": "T", "name": "T", "kind": "fv_above"}}, {}):
            self.assertRaises(ValueError, A.apply, al, bad, LATER)
        self.assertRaises(LookupError, A.apply, al, {"delete": "nope"}, LATER)
        self.assertEqual(A.apply(al, {"delete": a["id"]}, LATER)[0], [])


def local_mode(test):
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = patch.object(server, "MODELS", Path(self.dir.name))
        p.start()
        self.addCleanup(p.stop)
        self.c = TestClient(server.app)

    def test_local_list_kept_in_the_library(self):
        c = self.c
        self.assertEqual(c.get("/api/alerts").json(), {"alerts": [], "damaged": False})
        self.assertEqual(c.post("/api/alerts", json={"check": {"rows": [{"id": "tcs/2026-12-01", "symbol": "TCS", "price": 5}]}}).json()["fired"], [])
        self.assertFalse((Path(self.dir.name) / "alerts.json").exists(), "no alerts: a check writes nothing")
        r = c.post("/api/alerts", json={"add": {"key": "TCS", "name": "Tata Consultancy Services", "slug": "tcs", "kind": "upside_above", "level": 20}})
        self.assertEqual(r.status_code, 200, r.text)
        a = r.json()["alerts"][0]
        rows = [{"id": "tcs/2026-12-01", "symbol": "TCS", "company": "Tata Consultancy Services", "price": 100, "values": {"base": 125}}]
        r = c.post("/api/alerts", json={"check": {"rows": rows}}).json()
        self.assertEqual([x["id"] for x in r["fired"]], [a["id"]])
        self.assertEqual(c.post("/api/alerts", json={"check": {"rows": rows}}).json()["fired"], [], "kept in alerts.json: once")
        self.assertEqual(c.post("/api/alerts", json={"dismiss": a["id"]}).json()["alerts"][0]["dismissed_at"][:2], "20")
        self.assertEqual(c.post("/api/alerts", json={"snooze": "nope"}).status_code, 404)
        self.assertEqual(c.post("/api/alerts", json={"add": {"key": "TCS", "name": "x", "kind": "made_up"}}).status_code, 422)
        self.assertEqual(c.post("/api/alerts", json={"add": {"key": "TCS", "name": "x", "kind": "rsi_above"}}).status_code, 422)
        self.assertEqual(c.post("/api/alerts", json={"delete": a["id"]}).json()["alerts"], [])

    def test_damaged_file_is_never_replaced(self):
        p = Path(self.dir.name) / "alerts.json"
        p.write_text('{"alerts": [{"oops": 1}]}')
        self.assertEqual(self.c.get("/api/alerts").json(), {"alerts": [], "damaged": True})
        r = self.c.post("/api/alerts", json={"add": {"key": "TCS", "name": "TCS", "kind": "results"}})
        self.assertEqual(r.status_code, 409)
        self.assertIn("damaged", r.json()["detail"])
        self.assertEqual(p.read_text(), '{"alerts": [{"oops": 1}]}', "left for you to fix")
        self.assertEqual(server.alerts_scheduled(Path(self.dir.name)), 0)

    def test_scheduled_check_reads_the_library(self):
        root = Path(self.dir.name)
        self.c.post("/api/alerts", json={"add": {"key": "TCS", "name": "TCS", "kind": "price_above", "level": 10}})
        rows = [{"id": "tcs/2026-12-01", "symbol": "TCS", "price": 50.0, "values": {"base": 60.0}}]

        def refused(*a, **k):
            raise sources.Offline("NSE didn't answer.")
        with patch.object(server, "latest_models", lambda root=None: rows), patch.object(market, "eod", refused):
            self.assertEqual(server.alerts_scheduled(root), 1, "fires on the library's price, NSE's file or not")
            self.assertEqual(server.alerts_scheduled(root), 0)
        self.assertTrue(server._alerts(root)[0][0]["fired_at"])

    def test_hosted_apply_keeps_nothing(self):
        c = TestClient(demo_server.app)
        add = c.post("/api/alerts/apply", json={"alerts": [], "add": {"key": "MEESHO", "name": "Meesho", "kind": "deal"}})
        self.assertEqual(add.status_code, 200, add.text)
        lst = add.json()["alerts"]
        f = FIX / "feeds"
        today = {"announcements": [], "deals": feeds.deals((f / "block.csv").read_bytes(), "block")}
        lst[0]["created_at"] = "2026-12-01T00:00:00Z"
        r = c.post("/api/alerts/apply", json={"alerts": lst, "check": {"rows": [{"id": "meesho/2026-12-01", "symbol": "MEESHO", "company": "Meesho Limited"}], "today": today}})
        self.assertEqual(len(r.json()["fired"]), 1, r.text)
        self.assertFalse(list(Path(server.MODELS).glob("alerts.json")) if server.MODELS.exists() else [], "nothing written")
        self.assertEqual(c.post("/api/alerts/apply", json={"alerts": [{"bad": 1}], "check": {}}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
