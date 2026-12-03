"""Dividends (dividends.py): DPS in today's shares, adjusted for bonus issues and splits read from NSE's corporate
actions (tests/fixtures/nse_events.json: TCS, three 1:1 bonuses in 2006, 2009 and 2018; Suprajit Engineering, a 1:1
bonus with a Rs 5 to Re 1 split in 2010 and dividends given as a % of face value before it), payout, yield, CAGR and
cover on TCS's reported years, the endpoint on the local and hosted apps, Coverage's calendar and the ex-date alert.
Run: .venv/bin/python -m tests.test_dividends"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import alerts, demo_server, dividends, events, server, sources

FIX = json.loads((Path(__file__).parent / "fixtures" / "nse_events.json").read_text())
TODAY = datetime(2026, 12, 3)
TCS = events.actions(FIX["TCS"]["actions"], TODAY)
SUPRAJIT = events.actions(FIX["SUPRAJIT"]["actions"], TODAY)
# TCS's reported years as the app read them from its NSE filings: dividends paid (cash flow), PAT, share capital (Rs
# crore, face value Re 1) and free cash flow
DATES = [f"{y}-03-31" for y in range(2015, 2027)]
LABELS = [f"FY{y}" for y in range(2015, 2027)]
HIST = [{"dividend": d, "pat": p, "share_cap": c, "fcf": f} for d, p, c, f in [
    (15646.8, 20060.0, 196.0, None), (8518.3, 24338.0, 197.0, 18181.0), (9224.95, 26357.0, 197.0, 23438.0),
    (9575.6, 25880.0, 191.0, 23044.0), (11362.32, 31562.0, 375.0, 26535.0), (27579.95, 32447.0, 375.0, 20259.0),
    (14001.66, 32562.0, 370.0, 34624.0), (15764.09, 38449.0, 366.0, 34789.0), (41410.0, 42147.0, 366.0, 37697.0),
    (25218.0, 45908.0, 362.0, 39934.0), (44962.0, 48553.0, 362.0, 40235.0), (39571.0, 49210.0, 362.0, 37125.0)]]
MARKET = {"price": 2506.9, "shares": 361.8087518, "face_value": 1.0, "price_hist": [None] * 12, "shares_hist": [None] * 12}


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Adjust(unittest.TestCase):
    def test_bonus_and_split_factors(self):
        self.assertEqual(dividends.factors(TCS), [("2006-07-28", 2.0, "bonus"), ("2009-06-16", 2.0, "bonus"), ("2018-05-31", 2.0, "bonus")])
        self.assertEqual(dividends.factors(SUPRAJIT), [("2010-03-18", 2.0, "bonus"), ("2010-03-18", 5.0, "split")],
                         "'Bon 1:1/Fv Spl Rs.5tore.1': both on one day")

    def test_shares_in_todays_shares(self):
        n = dividends.shares(HIST, DATES, MARKET, TCS)
        self.assertEqual(n[3], 382.0, "FY2018: 191 crore shares before the 1:1 bonus of 31 May 2018 = 382 today")
        self.assertEqual(n[4], 375.0, "FY2019's share capital is already after the bonus")
        self.assertEqual(dividends.shares(HIST, DATES, MARKET, [])[3], 191.0, "without NSE's list nothing is adjusted")
        # the export's adjusted share count is used as it is: a bonus isn't applied twice
        adj = {**MARKET, "shares_hist": [400.0] * 12}
        self.assertEqual(dividends.shares(HIST, DATES, adj, TCS)[3], 400.0)
        # a split is already in share capital / today's face value: Suprajit's Rs 5 share capital of 12 crore in FY2009
        # is 12 crore shares at today's Re 1, times 2 for the bonus
        self.assertEqual(dividends.shares([{"share_cap": 12.0}], ["2009-03-31"], {"face_value": 1.0}, SUPRAJIT), [24.0])

    def test_declared_in_todays_shares(self):
        d = {x["ex_date"]: x for x in dividends.declared(TCS, 1.0)}
        self.assertEqual((d["2018-05-31"]["amount"], d["2018-05-31"]["adjusted"]), (29.0, 14.5),
                         "the final dividend going ex with the bonus is paid on the shares before it")
        self.assertEqual(d["2018-07-17"]["adjusted"], 4.0, "after the bonus: as declared")
        self.assertEqual((d["2005-07-06"]["amount"], d["2005-07-06"]["adjusted"]), (5.0, 0.625),
                         "500% of a Re 1 face value = Rs 5, before three 1:1 bonuses")
        s = [x for x in dividends.declared(SUPRAJIT, 1.0) if x["ex_date"] == "2009-02-18"][0]
        self.assertEqual((s["pct"], s["amount"], round(s["adjusted"], 4)), (20.0, 1.0, 0.1),
                         "20% of the Rs 5 face value before the split = Re 1; a tenth of that in today's shares")
        self.assertEqual(len([x for x in dividends.declared(SUPRAJIT, 1.0) if x["ex_date"] == "2010-02-09"]), 2,
                         "'Div- Int Re.1+Spl Rs.1.25': two dividends")


class Analyse(unittest.TestCase):
    def setUp(self):
        prices = {"dates": ["2025-03-28", "2026-03-31"], "close": [3600.0, 2400.0]}
        self.out = dividends.analyse(HIST, DATES, LABELS, MARKET, TCS, price=2506.9, prices=prices)
        self.y = {y["year"]: y for y in self.out["years"]}

    def test_dps_payout_cover(self):
        y = self.y["FY2018"]
        self.assertAlmostEqual(y["dps"], 9575.6 / 382)
        self.assertAlmostEqual(y["declared"], 24.25, msg="27.50 + 7 + 7 + 7 by ex-date in FY2018, halved for the bonus")
        self.assertAlmostEqual(y["payout"], 9575.6 / 25880)
        self.assertAlmostEqual(y["cover"], 23044 / 9575.6)
        self.assertAlmostEqual(self.y["FY2023"]["declared"], 113.0, msg="special dividend of Rs 67 included")
        self.assertIsNone(self.y["FY2015"]["cover"], "no free cash flow that year")

    def test_yield_and_summary(self):
        self.assertAlmostEqual(self.y["FY2025"]["yield"], 44962 / 362 / 3600, msg="the last close within ten days of the year end")
        self.assertIsNone(self.y["FY2024"]["yield"], "no price near that year end")
        s = self.out["summary"]
        self.assertAlmostEqual(s["yield_now"], 39571 / 362 / 2506.9)
        self.assertEqual((s["yield_low"], s["yield_years"]), (self.y["FY2025"]["yield"], 2))
        dps = [y["dps"] for y in self.out["years"]]
        self.assertAlmostEqual(s["cagr5"], (dps[-1] / dps[-6]) ** (1 / 5) - 1)
        self.assertAlmostEqual(s["cagr10"], (dps[-1] / dps[-11]) ** (1 / 10) - 1)
        self.assertAlmostEqual(s["payout"], sorted(y["payout"] for y in self.out["years"][-5:])[2], msg="median of five")
        self.assertEqual(s["streak"], 12)
        self.assertAlmostEqual(s["cover5"], sum(h["fcf"] for h in HIST[-5:]) / sum(h["dividend"] for h in HIST[-5:]))
        self.assertEqual(dividends.streak([5, 0, 3, 4]), 2)
        self.assertIsNone(dividends.cagr(0, 5, 5))

    def test_suprajit_split_and_bonus(self):
        """A second company: 2010's 1:1 bonus with a five-for-one split puts a 2009 dividend at a tenth."""
        out = dividends.analyse([{"dividend": 3.0, "pat": 20.0, "share_cap": 6.0}], ["2009-03-31"], ["FY2009"], {"face_value": 1.0}, SUPRAJIT)
        y = out["years"][0]
        self.assertEqual(y["shares"], 12.0, "6 crore of share capital at today's Re 1 face value, times 2 for the bonus")
        self.assertAlmostEqual(y["declared"], 0.2, msg="20% in Sep 2008 and Feb 2009, each Re 1: a tenth in today's shares")

    def test_coming(self):
        got = dividends.coming(TCS, events.meetings(FIX["TCS"]["meetings"], datetime(2026, 7, 1)), datetime(2026, 7, 1), 60,
                               {"symbol": "TCS", "name": "Tata Consultancy Services"})
        ex = [x for x in got if x["kind"] == "ex"]
        self.assertEqual([(x["date"], x["days"], x["what"]) for x in ex], [("2026-07-15", 14, "Interim dividend Rs 12 a share")])
        self.assertEqual(ex[0]["record_date"], "2026-07-15")


class Alert(unittest.TestCase):
    def test_ex_date_alert(self):
        a = [alerts.new({"key": "TCS", "name": "TCS", "kind": "ex_date", "level": 7}, "2026-12-01T10:00:00Z")]
        far = {"TCS": {"exdates": [{"ex_date": "2026-12-20", "days": 17, "what": "Interim dividend Rs 12 a share"}]}}
        self.assertEqual(alerts.check(a, far, "2026-12-03T10:00:00Z"), [], "17 days away: not yet")
        near = {"TCS": {"exdates": [{"ex_date": "2026-12-20", "days": 5, "what": "Interim dividend Rs 12 a share"}]}}
        self.assertEqual(len(alerts.check(a, near, "2026-12-15T10:00:00Z")), 1)
        self.assertIn("goes ex on 20 Dec 2026", a[0]["reason"])
        self.assertEqual(a[0]["link"], "dividends")
        self.assertEqual(alerts.check(a, near, "2026-12-16T10:00:00Z"), [], "once per ex-date")


class FakeNSE:
    def __init__(self):
        self.urls = []

    def json(self, url, *a, **k):
        self.urls.append(url)
        return FIX["TCS"]["actions"], 60.0


# the endpoint takes a whole company: the lines the page doesn't read are zero here
REST = ("revenue other_income dep interest pbt tax reserves borrowings other_liab total_liab net_block cwip investments "
        "other_assets total_assets receivables inventory cash ebitda other_ca").split()
BODY = {"company": {"name": "Tata Consultancy Services", "dates": DATES, "hist": [{**dict.fromkeys(REST, 0.0), **h} for h in HIST],
                    "market": MARKET}, "symbol": "tcs", "price": 2506.9}


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.real, self.real_bse = server.nse, server.bse
        self.addCleanup(lambda: setattr(server, "nse", self.real) or setattr(server, "bse", self.real_bse))

    def test_local_reads_nse_corporate_actions(self):
        local_mode(self)
        fake = FakeNSE()
        server.nse = lambda root=None: fake
        d = TestClient(server.app).post("/api/company/dividends", json=BODY).json()
        self.assertEqual(d["symbol"], "TCS")
        self.assertEqual(len(fake.urls), 1)
        self.assertIn("/api/corporates-corporateActions?", fake.urls[0], "the same cached list as Events & disclosures")
        self.assertEqual(d["years"][3]["shares"], 382.0)
        self.assertIsNone(d["actions"]["note"])
        self.assertTrue(d["declared"])

    def test_hosted_reads_no_exchange_data(self):
        """The shared site: NSE's list is refused before any request; DPS from the statements, a note with links."""
        with tempfile.TemporaryDirectory() as t, patch.object(sources, "SITE_API", False):
            c = sources.Client(Path(t))
            server.nse = lambda root=None: c
            with patch.object(c, "fetch", side_effect=AssertionError("no request may be made")):
                r = TestClient(demo_server.app).post("/api/company/dividends", json=BODY)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["actions"]["note"] and d["actions"]["links"])
        self.assertEqual((d["declared"], d["years"][3]["shares"]), ([], 191.0), "no bonus read: not adjusted")

    def test_calendar_local_from_the_cache_only(self):
        local_mode(self)
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            c = sources.Client(root / "nse")
            server.nse = lambda r=None: c
            today = datetime.now(events.IST).replace(tzinfo=None)
            soon = (today + timedelta(days=10)).strftime("%d-%b-%Y")
            row = {"exDate": soon, "recDate": soon, "subject": "Interim Dividend - Rs 12 Per Share", "faceVal": "1"}
            p = c.path(events.actions_url("TCS", today - timedelta(days=3)))  # read three days ago by the Events page
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps([row]))
            with patch.object(c, "fetch", side_effect=AssertionError("the calendar never goes online")):
                d = server.library_calendar(server.CalendarRequest(companies=[{"symbol": "TCS", "name": "TCS"}, {"symbol": "INFY", "name": "Infosys"}]))
        self.assertEqual([(x["symbol"], x["days"], x["what"]) for x in d["items"]], [("TCS", 10, "Interim dividend Rs 12 a share")])
        self.assertEqual(d["unread"], ["INFY"])

    def test_calendar_hosted_reads_bses_published_feed(self):
        item = (b'<item><title>Indian Oil Corporation Ltd (530965) - EX Date : ' + datetime.now(events.IST).strftime("%d %b, %Y").encode()
                + b'</title><link>https://www.bseindia.com/corporates/corporates_act.html</link><description>SEGMENT : Equity | PURPOSE : '
                  b'Interim Dividend - Rs. - 5.0000 | RD Date : 15 Dec, 2026 | BC START DATE : - | BC END DATE : - </description></item>')
        data = (Path(__file__).parent / "fixtures" / "bse_corporate_actions.xml").read_bytes().replace(b"<item>", item + b"<item>", 1)

        class Feed:
            urls = []

            def get(self, url, *a, **k):
                self.urls.append(url)
                return data, 30.0
        f = Feed()
        server.bse = lambda root=None: f
        with patch.object(sources, "SITE_API", False):
            r = TestClient(demo_server.app).post("/api/calendar", json={"companies": [{"symbol": "IOC", "name": "Indian Oil Corporation Limited"}]})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(f.urls, [events.BSE_ACTIONS], "one published feed, nothing else")
        self.assertEqual([(x["kind"], x["days"], x["what"]) for x in d["items"]], [("ex", 0, "Interim dividend Rs 5 a share")])


if __name__ == "__main__":
    unittest.main()
