"""Events & disclosures (events.py): NSE's corporate actions, board meetings, announcements, insider trades and SAST
disclosures read by rules from saved samples (tests/fixtures/nse_events.json, trimmed live answers for TCS and Suprajit
Engineering), and the endpoint on the local and hosted apps with NSE mocked. Run: .venv/bin/python -m tests.test_events"""
import contextlib
import json
import os
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend import demo_server, events, server, sources

FIX = json.loads((Path(__file__).parent / "fixtures" / "nse_events.json").read_text())
TODAY = datetime(2026, 12, 3)
PATHS = {"/api/corporates-corporateActions": "actions", "/api/corporate-board-meetings": "meetings",
         "/api/corporate-announcements": "announcements", "/api/corporates-pit": "insider", "/api/corporate-sast-reg29": "sast"}


class FakeNSE:
    """sources.Client's json() over the fixtures; `refuse` lists the lists NSE refuses (as the Client says it)."""

    def __init__(self, sym="TCS", refuse=()):
        self.sym, self.refuse, self.urls = sym, set(refuse), []

    def json(self, url, *a, **k):
        self.urls.append(url)
        key = PATHS[urlsplit(url).path]
        if key in self.refuse:
            raise sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")
        return FIX[self.sym][key], 120.0


class ReadAction(unittest.TestCase):
    def test_nse_wording(self):
        cases = {
            "Interim Dividend - Rs 12 Per Share": [("dividend", "Interim dividend", 12.0)],
            "Bonus 1:1": [("bonus", "Bonus", "1:1")],
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 1/- Per Share": [("split", 10.0, 1.0)],
            "Intdiv-Rs 3persh/Bonus1:1": [("dividend", "Interim dividend", 3.0), ("bonus", "Bonus", "1:1")],
            "Annual General Meeting / Final Dividend - Rs.8/- / Special Dividend - Rs.8/-":
                [("dividend", "Final dividend", 8.0), ("dividend", "Special dividend", 8.0)],
            "Interim Dividend - Rs 10 Per Share Special Dividend - Rs 66 Per Share":
                [("dividend", "Interim dividend", 10.0), ("dividend", "Special dividend", 66.0)],
            "Div- Int Re.1+Spl Rs.1.25": [("dividend", "Dividend", 1.0), ("dividend", "Special dividend", 1.25)],
            "3rd Int Div-Rs.2/- Pr Shr": [("dividend", "Third interim dividend", 2.0)],
            "Interim Dividend 3 Per Share": [("dividend", "Interim dividend", 3.0)],
            "Bon 1:1/Fv Spl Rs.5tore.1": [("bonus", "Bonus", "1:1"), ("split", 5.0, 1.0)],
            "Rights 3:10 @ Premium Rs 290/-": [("rights", "3:10", 290.0, True)],
            "Buy Back": [("buyback", None)],
            "Annual General Meeting": [("meeting", "AGM")],
        }
        for text, want in cases.items():
            got = events.read_action(text)
            short = [(i["type"], i["label"], i.get("amount") if i["type"] == "dividend" else i["ratio"])
                     if i["type"] in ("dividend", "bonus") else (i["type"], i["from_fv"], i["to_fv"]) if i["type"] == "split"
                     else (i["type"], i["ratio"], i["price"], i["premium"]) if i["type"] == "rights"
                     else (i["type"], i["price"]) if i["type"] == "buyback" else (i["type"], i["label"]) for i in got]
            self.assertEqual(short, want, text)

    def test_percent_stays_a_percent_and_unknown_text_is_kept(self):
        d = events.read_action("Agm/Dividend-500%")
        self.assertEqual((d[0]["amount"], d[0]["pct"]), (None, 500.0),
                         "a % of face value is not turned into rupees: NSE's row has today's face value, not the one paid on")
        self.assertEqual(events.read_action("Capital Reduction"), [])
        rows = events.actions([{"exDate": "01-Feb-2026", "recDate": "-", "subject": "Capital Reduction"}], TODAY)
        self.assertEqual((rows[0]["text"], rows[0]["items"], rows[0]["record_date"]), ("Capital Reduction", [], None),
                         "unread text stays in the list with its text")


class Lists(unittest.TestCase):
    def test_actions_history_upcoming_first(self):
        rows = events.actions(FIX["TCS"]["actions"], TODAY)
        self.assertEqual(len(rows), len(FIX["TCS"]["actions"]), "nothing dropped")
        self.assertEqual(rows[-1]["ex_date"], "2005-07-06", "history back to 2005")
        self.assertTrue(all(r["items"] for r in rows), "every TCS subject since 2005 is read")
        self.assertFalse(any(r["upcoming"] for r in rows))
        early = events.actions(FIX["TCS"]["actions"], datetime(2026, 7, 1))
        self.assertEqual([r["ex_date"] for r in early[:3]], ["2026-07-15", "2026-10-14", "2026-05-25"],
                         "upcoming first, soonest first, then the latest past")
        self.assertEqual(early[0]["record_date"], "2026-07-15")
        old = next(r for r in rows if r["ex_date"] == "2005-07-06")
        self.assertEqual((old["record_date"], old["book_closure"]), (None, ["2005-07-08", "2005-07-19"]))
        split = next(r for r in events.actions(FIX["SUPRAJIT"]["actions"], TODAY) if r["ex_date"] == "2010-03-18")
        self.assertEqual([i["type"] for i in split["items"]], ["bonus", "split"])

    def test_meetings_one_row_per_date(self):
        rows = events.meetings(FIX["TCS"]["meetings"], datetime(2026, 10, 1))
        self.assertEqual([r["date"] for r in rows], ["2026-10-08", "2026-07-09", "2026-04-09"], "the XBRL copy is not a second meeting")
        self.assertTrue(rows[0]["upcoming"] and not rows[1]["upcoming"])
        self.assertEqual(rows[0]["purpose"], "Financial Results/Dividend")
        self.assertTrue(rows[0]["url"].endswith(".pdf"), "the signed intimation, not its XBRL copy")

    def test_announcements_new_since_review(self):
        rows = events.announcements(FIX["TCS"]["announcements"], since=datetime(2026, 11, 15))
        self.assertEqual(rows[0]["subject"], "Schedule of meet", "NSE's 'X has informed the Exchange about' is dropped")
        self.assertEqual(sum(r["new"] for r in rows), sum(r["date"] > "2026-11-15" for r in rows))
        self.assertTrue(any(r["new"] for r in rows) and not all(r["new"] for r in rows))
        self.assertFalse(any(r["new"] for r in events.announcements(FIX["TCS"]["announcements"])), "no review: nothing is new")

    def test_insider_and_promoter_summary(self):
        rows = events.insider(FIX["SUPRAJIT"]["insider"]["data"])
        self.assertEqual(len(rows), len(FIX["SUPRAJIT"]["insider"]["data"]) - 1, "NSE's exact repeat dropped")
        r = rows[0]
        self.assertEqual((r["person"], r["category"], r["type"], r["quantity"], r["before"], r["after"], r["to"]),
                         ("Supriyajith Family Trust", "Promoter Group", "Buy", 560000.0, 52140369.0, 52700369.0, "2025-06-09"))
        s = events.promoter_summary(rows, datetime(2026, 1, 1))
        self.assertEqual((s["trades"], s["bought"], s["sold"]), (2, 258430977.0 + 4843726.0, 0.0))
        self.assertEqual(events.promoter_summary(rows, TODAY)["trades"], 0, "nothing in the last 12 months")
        sold = events.promoter_summary(rows, datetime(2021, 12, 1))
        self.assertLess(sold["net"], 0, "May 2021's promoter sales count as selling")

    def test_sast(self):
        rows = events.sast(FIX["TCS"]["sast"]["data"])
        lic = rows[0]
        self.assertEqual((lic["person"], lic["type"], lic["promoter"], lic["quantity"], lic["after_pct"], lic["before_pct"]),
                         ("Life Insurance Corporation of India", "Acquisition", False, 566000.0, 5.01, 4.99))
        sale = rows[1]
        self.assertEqual((sale["type"], sale["promoter"], sale["before"] - sale["after"]), ("Sale", True, 23400000.0))
        other = next(r for r in rows if r["type"] == "Others")
        self.assertEqual((other["quantity"], other["before"]), (None, None), "no change filed: no holding before is made up")


FEED = {events.NSE_RSS: "nse_announcements_rss.xml", events.BSE_NEWS: "bse_announcements.xml",
        events.BSE_ACTIONS: "bse_corporate_actions.xml"}  # saved samples of the published feeds (3 Dec 2026)
IOC = "Indian Oil Corporation Limited"
EQUITY_ITEM = (b'<item><title>Indian Oil Corporation Ltd (530965) - EX Date : 15 Dec, 2026</title>'
               b'<link>https://www.bseindia.com/corporates/corporates_act.html</link><description>SEGMENT : Equity | PURPOSE : '
               b'Interim Dividend - Rs. - 5.0000 | RD Date : 15 Dec, 2026 | BC START DATE : - | BC END DATE : - </description></item>')


def feed(url):
    return (Path(__file__).parent / "fixtures" / FEED[url]).read_bytes()


class FeedClient(FakeNSE):
    """A client on the shared site: the data interface must never be asked; the published feeds answer."""

    def json(self, url, *a, **k):
        raise AssertionError(f"the shared site asked NSE's data interface: {url}")

    def get(self, url, *a, check=None, **k):
        self.urls.append(url)
        data = feed(url)
        assert check is None or check(data)
        return data, 30.0


class Feeds(unittest.TestCase):
    def test_nse_rss(self):
        rows = events.nse_feed(feed(events.NSE_RSS), "IOC", since=datetime(2026, 12, 3, 9, 51))
        self.assertEqual(len(rows), 1, "matched by the symbol at the start of the filing's file name")
        self.assertEqual(rows[0]["category"], "Change in Director(s)")
        self.assertTrue(rows[0]["url"].startswith("https://nsearchives.nseindia.com/corporate/IOC_"))
        self.assertTrue(rows[0]["new"] and rows[0]["source"] == "NSE")
        self.assertEqual(len(events.nse_feed(feed(events.NSE_RSS), "NOSUCH", IOC)), 2, "or by the company's name (its XBRL copy too)")
        self.assertEqual(events.nse_feed(feed(events.NSE_RSS), "NOSUCH"), [])

    def test_bse_feeds(self):
        rows = events.bse_feed(feed(events.BSE_NEWS), IOC)
        self.assertEqual(len(rows), 1, "one filing repeated under each scrip code (bonds too) is one row")
        self.assertIn("Sujata Sharma", rows[0]["subject"])
        self.assertTrue(rows[0]["url"].startswith("https://www.bseindia.com/xml-data/corpfiling/AttachLive/"))
        self.assertEqual(events.bse_actions(feed(events.BSE_ACTIONS), "360 ONE Prime Ltd", TODAY), [],
                         "debt segment actions (interest, redemptions) are not the shares'")
        data = feed(events.BSE_ACTIONS).replace(b"<item>", EQUITY_ITEM + b"<item>", 1)
        a = events.bse_actions(data, IOC, TODAY)
        self.assertEqual((a[0]["ex_date"], a[0]["record_date"], a[0]["upcoming"], a[0]["source"]), ("2026-12-15", "2026-12-15", True, "BSE"))
        self.assertEqual((a[0]["items"][0]["label"], a[0]["items"][0]["amount"]), ("Interim dividend", 5.0), "BSE's 'Rs. - 5.0000'")
        self.assertEqual(events._items(b'<!DOCTYPE x [<!ENTITY a "b">]><rss><item><title>&a;</title></item></rss>'), [],
                         "no DTDs or entities")


@contextlib.contextmanager
def site_api(on):
    """sources.SITE_API as the local app (True) or the shared site (False) sets it; put back after."""
    had, old = hasattr(sources, "SITE_API"), getattr(sources, "SITE_API", None)
    sources.SITE_API = on
    try:
        yield
    finally:
        if had:
            sources.SITE_API = old
        else:
            del sources.SITE_API


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.real, self.real_bse = server.nse, server.bse

    def tearDown(self):
        server.nse, server.bse = self.real, self.real_bse

    def run_on(self, app, fake):
        server.nse = lambda root=None: fake
        return TestClient(app).post("/api/company/events", json={"symbol": "tcs", "since": "2026-11-15T04:30:00Z"})

    def test_data_interface_on_both_apps(self):
        for app in (server.app, demo_server.app):
            fake = FakeNSE(refuse={"sast"})
            with site_api(True):
                r = self.run_on(app, fake)
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual(d["symbol"], "TCS")
            self.assertEqual(len(d["actions"]["rows"]), len(FIX["TCS"]["actions"]))
            self.assertIsNone(d["actions"]["error"])
            self.assertIn("refused", d["sast"]["error"], "a refused list says so; the rest still come back")
            self.assertEqual(d["sast"]["rows"], [])
            self.assertTrue(any(x["new"] for x in d["announcements"]["rows"]), "since: 15 Nov 10:00 IST")
            self.assertEqual(d["insider"]["summary"]["trades"], 0)
            q = {urlsplit(u).path: parse_qs(urlsplit(u).query) for u in fake.urls}
            self.assertEqual(q["/api/corporates-corporateActions"]["from_date"], ["01-01-2005"], "history back to 2005")
            self.assertIn("to_date", q["/api/corporates-pit"])
            self.assertTrue(all(sources.allowed(u) for u in fake.urls))

    def check_hosted(self, d):
        for k in ("actions", "meetings", "announcements", "insider", "sast"):
            self.assertIsNone(d[k]["error"], k)
            self.assertTrue(d[k]["note"] and d[k]["links"], f"{k}: said plainly, with where to read it")
            self.assertTrue(all(x["url"].startswith(("https://www.nseindia.in/", "https://www.bseindia.com/")) for x in d[k]["links"]))
        self.assertIn("symbol=IOC", d["insider"]["links"][0]["url"])
        self.assertEqual({r["source"] for r in d["announcements"]["rows"]}, {"NSE", "BSE"}, "both exchanges' published feeds")
        self.assertEqual(len(d["announcements"]["rows"]), 3)
        self.assertEqual(d["insider"]["rows"], [])

    def test_shared_site_reads_published_feeds_only(self):
        """sources.SITE_API off (the hosted site): no request to NSE's data interface; feeds and links instead."""
        with site_api(False):
            for app in (server.app, demo_server.app):
                fake = FeedClient()
                server.nse = server.bse = lambda root=None, fake=fake: fake
                r = TestClient(app).post("/api/company/events", json={"symbol": "IOC", "name": IOC})
                self.assertEqual(r.status_code, 200, r.text)
                self.check_hosted(r.json())
                self.assertEqual(set(fake.urls), set(FEED), "only the three published feeds")

    def test_not_published_refusal_gives_links(self):
        """The client's own refusal of a data-interface URL (sources.NotPublished) reads the same way, never an error."""
        class NotPublished(sources.Offline):
            pass

        class Refusing(FeedClient):
            def json(self, url, *a, **k):
                self.urls.append(url)
                raise NotPublished("not on the shared site")
        old = events.NOT_PUBLISHED
        events.NOT_PUBLISHED = NotPublished
        try:
            d = events.fetch(Refusing(), "IOC", bse=Refusing(), name=IOC, site_api=True)
        finally:
            events.NOT_PUBLISHED = old
        self.check_hosted(d)

    def test_bad_symbol_and_hosted_limit(self):
        server.nse = server.bse = lambda root=None: FeedClient()
        self.assertEqual(TestClient(server.app).post("/api/company/events", json={"symbol": "TCS/../x"}).status_code, 422)
        os.environ["EVENTS_LIMIT"] = "2"
        try:
            c = TestClient(demo_server.app, headers={"x-forwarded-for": "203.0.113.77"})
            with site_api(False):
                codes = [c.post("/api/company/events", json={"symbol": "IOC", "name": IOC}).status_code for _ in range(3)]
        finally:
            del os.environ["EVENTS_LIMIT"]
        self.assertEqual(codes, [200, 200, 429], "a per-visitor limit on the hosted site")


if __name__ == "__main__":
    unittest.main()
