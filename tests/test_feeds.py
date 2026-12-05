"""Today in your companies (backend/feeds.py): the exchanges' announcement feeds, NSE's eleven per-topic feeds, NSE's daily bulk and block deal
files and SEBI's and RBI's press releases, read from saved copies; matched to covered companies by NSE symbol, BSE
scrip code or name; the endpoint on the local and the hosted app. Run: uv run python -m tests.test_feeds"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import feeds, sources

F = Path(__file__).parent / "fixtures" / "feeds"
FILES = {feeds.NSE_RSS: "nse_announcements.xml", feeds.BSE_RSS: "bse_announcements.xml", feeds.DEALS["bulk"]: "bulk.csv",
         feeds.DEALS["block"]: "block.csv", feeds.REGULATORS["SEBI"]: "sebi.xml", feeds.REGULATORS["RBI"]: "rbi.xml",
         **{u: "nse_topic_" + u.rsplit("/", 1)[1] for u in feeds.TOPICS.values()}}  # NSE's per-topic feeds of 5 Dec 2026, trimmed


class Saved:
    """A client that serves the saved copies, refusing what sources.Client would refuse."""
    def __init__(self, missing=()):
        self.missing, self.asked = set(missing), []

    def get(self, url, **kw):
        self.asked.append(url)
        if not sources.SITE_API and sources.site_api(url):
            raise sources.NotPublished("website interface")
        if url in self.missing:
            raise sources.Offline("The site didn't answer.")
        return (F / FILES[url]).read_bytes(), 0


COVER = [{"symbol": "REDTAPE", "name": "Redtape Ltd"}, {"name": "Azad Engineering Ltd"},
         {"symbol": "ANDHRSUGAR", "name": "The Andhra Sugars Limited"}, {"name": "V B Industries Ltd", "code": "539123"}]


class Feeds(unittest.TestCase):
    def test_parsers(self):
        nse = feeds.nse_announcements((F / "nse_announcements.xml").read_bytes())
        self.assertEqual((nse[1]["company"], nse[1]["symbol"], nse[1]["subject"]), ("Redtape Limited", "REDTAPE", "Spurt in Volume"))
        self.assertEqual(nse[1]["published"], "2026-12-03T10:56:30")
        bse = feeds.bse_announcements((F / "bse_announcements.xml").read_bytes())
        self.assertEqual((bse[0]["company"], bse[0]["code"]), ("V B Industries Ltd", "539123"))
        self.assertTrue(all(b["published"] for b in bse))
        bulk = feeds.deals((F / "bulk.csv").read_bytes(), "bulk")
        self.assertEqual((bulk[0]["symbol"], bulk[0]["side"], bulk[0]["quantity"], bulk[0]["price"], bulk[0]["value_cr"]),
                         ("ANDHRSUGAR", "Buy", 1951450.0, 86.77, 16.93))
        sebi = feeds.regulator_news((F / "sebi.xml").read_bytes(), "SEBI")
        rbi = feeds.regulator_news((F / "rbi.xml").read_bytes(), "RBI")
        self.assertTrue(sebi[0]["link"].startswith("https://www.sebi.gov.in/") and sebi[0]["published"])
        self.assertTrue(rbi[0]["title"].startswith("Result of the Overnight") and rbi[0]["published"])

    def test_matched_to_covered_companies(self):
        out = feeds.today(Saved(), Saved(), Saved(), COVER)
        who = {(a["exchange"], a["company"]) for a in out["announcements"]}
        self.assertIn(("NSE", "Redtape Limited"), who)  # by symbol
        self.assertIn(("NSE", "Azad Engineering Limited"), who)  # by name, without "Limited"
        self.assertIn(("BSE", "V B Industries Ltd"), who)  # by scrip code
        self.assertFalse(any("Augmont" in c for _, c in who))  # not covered
        self.assertEqual({d["symbol"] for d in out["deals"]}, {"ANDHRSUGAR"})
        self.assertEqual(out["deals"], sorted(out["deals"], key=lambda d: -d["value_cr"]))
        self.assertEqual({n["source"] for n in out["regulators"]}, {"SEBI", "RBI"})
        self.assertEqual(out["problems"], [])

    def test_a_feed_that_fails_is_said_and_the_rest_shown(self):
        out = feeds.today(Saved(missing={feeds.BSE_RSS}), Saved(missing={feeds.BSE_RSS}), Saved(), COVER)
        self.assertEqual(out["problems"], ["The site didn't answer."])
        self.assertTrue(out["deals"] and any(a["exchange"] == "NSE" for a in out["announcements"]))

    def test_the_endpoint_local_and_hosted(self):
        from backend import demo_server, server
        body = {"companies": [{"symbol": "REDTAPE", "name": "Redtape Ltd"}, {"symbol": "ANDHRSUGAR", "name": "Andhra Sugars"}]}
        with patch.object(server, "nse", return_value=Saved()), patch.object(server, "bse", return_value=Saved()), \
                patch.object(server, "regulators", return_value=Saved()):
            for app in (server.app, demo_server.app):
                r = TestClient(app).post("/api/feeds/today", json=body)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertTrue(r.json()["deals"] and r.json()["announcements"], app)
        # an uploaded company has no symbol ("" or None) and a stray one is ignored: matched by name, never a 422
        odd = {"companies": [{"symbol": "", "name": "Redtape Ltd"}, {"symbol": "../etc", "name": "x"}, {"symbol": None, "name": "y"}]}
        with patch.object(server, "nse", return_value=Saved()), patch.object(server, "bse", return_value=Saved()), \
                patch.object(server, "regulators", return_value=Saved()):
            r = TestClient(server.app).post("/api/feeds/today", json=odd)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(any(a["company"] == "Redtape Limited" for a in r.json()["announcements"]))
        self.assertEqual(TestClient(server.app).post("/api/feeds/today", json={"companies": [{"name": "x" * 500}]}).status_code, 422)

    def test_topic_feeds_parsed(self):
        """NSE's per-topic feeds: one parser for all eleven, whatever each feed leaves out."""
        def rows(topic):
            return feeds.nse_topic((F / FILES[feeds.TOPICS[topic]]).read_bytes(), topic)
        res = rows("results")[0]
        self.assertEqual((res["topic"], res["company"], res["published"]), ("results", "Gammon India Limited", "2026-11-03T10:29:23"))
        self.assertEqual(res["text"], "First Quarter · Unaudited · Non-Consolidated · Period ended 30-Jun-2024", "codes dropped, the rest in short words")
        ar = rows("annual_report")[0]  # no pubDate: the date and time in the file name
        self.assertEqual((ar["company"], ar["symbol"], ar["published"]), ("Vikas EcoTech Limited", "VIKASECO", "2026-12-04T19:25:42"))
        ca = next(x for x in rows("corporate_action") if "Patanjali" in x["company"])  # "Company - Ex-Date: ..." in the title
        self.assertEqual(ca["company"], "Patanjali Foods Limited")
        self.assertTrue(ca["text"].startswith("Ex-date 11-Dec-2026 · INTERIM DIVIDEND - RS 1.25 PER SHARE"), ca["text"])
        bb = rows("buyback")[0]  # pubDate as 2026-12-04 18:29:34
        self.assertEqual((bb["symbol"], bb["published"], bb["text"]), ("GESHIP", "2026-12-04T18:29:34", "Daily Buy-Back of equity shares"))
        rpt = rows("related_party")
        self.assertTrue(all(x["symbol"] is None for x in rpt), "RPT_1723713_... names the kind of file, not a company")
        self.assertEqual(rpt[-1]["published"], "2025-02-21T15:12:56", "21-FEB-2025 15:12.56")
        pl = rows("pledge_reason")[0]  # no link and no date: the feed's own page, undated
        self.assertEqual((pl["text"], pl["link"], pl["published"]), ("Promoter: 1. M/s Dream Home Developers Pvt. Ltd.",
                                                                     "https://www.nseindia.com/companies-listing/corporate-filings-encumbrance", None))
        self.assertEqual(rows("board_meeting"), [], "an empty feed (a Saturday morning) is no error")
        for t in feeds.TOPICS:
            self.assertTrue(all(x["topic"] == t and x["company"] and x["link"] for x in rows(t)), t)

    def test_topic_filings_of_covered_companies(self):
        cover = [{"symbol": "GESHIP", "name": "GE Shipping"}, {"symbol": "VIKASECO", "name": "Vikas Eco"},
                 {"name": "Patanjali Foods Ltd"}, {"name": "Gammon India Ltd"}, {"name": "Vedanta Ltd"},
                 {"name": "Aakaar Medical Technologies Ltd"}, {"name": "Reliance Infrastructure Ltd"}]
        out = feeds.today(Saved(), Saved(), Saved(), cover, now=datetime(2026, 11, 20))
        got = {(f["topic"], f["of"]) for f in out["filings"]}
        self.assertEqual(got, {("buyback", "GE Shipping"), ("annual_report", "Vikas Eco"), ("corporate_action", "Patanjali Foods Ltd"),
                               ("results", "Gammon India Ltd"), ("pledge_reason", "Vedanta Ltd"), ("voting", "Aakaar Medical Technologies Ltd")},
                         "by symbol (GESHIP, VIKASECO) or name; Reliance Infrastructure's deviation statement is from 2025: not news")
        self.assertEqual(len([f for f in out["filings"] if f["topic"] == "voting"]), 1, "the feed lists Aakaar's result twice: shown once")
        self.assertEqual(len([f for f in out["filings"] if f["topic"] == "pledge_reason"]), 1, "Vedanta's repeated items once")
        dated = [f["published"] for f in out["filings"] if f["published"]]
        self.assertEqual(dated, sorted(dated, reverse=True), "newest first")
        self.assertEqual(len([f for f in out["filings"] if f["topic"] == "buyback"]), 4, "every day's buyback report")
        self.assertEqual(out["problems"], [])
        self.assertEqual(feeds.today(Saved(), Saved(), Saved(), cover, now=datetime(2027, 3, 1))["filings"][0]["topic"], "pledge_reason",
                         "months later only the undated items are left")

    def test_a_topic_feed_that_fails_is_said(self):
        out = feeds.today(Saved(missing={feeds.TOPICS["annual_report"]}), Saved(), Saved(), [{"name": "Vikas EcoTech"}, {"name": "Gammon India"}],
                          now=datetime(2026, 11, 20))
        self.assertEqual(out["problems"], ["The site didn't answer."])
        self.assertEqual({f["topic"] for f in out["filings"]}, {"results"}, "the other feeds still read")
        asked = Saved()
        feeds.today(asked, asked, asked, [])
        self.assertEqual(len([u for u in asked.asked if u in feeds.TOPICS.values()]), 11, "each topic feed once")

    def test_only_published_files_are_read(self):
        """Every source here is a published file or feed: the hosted site's rule allows all of them."""
        for url in FILES:
            self.assertFalse(sources.site_api(url), url)


if __name__ == "__main__":
    unittest.main()
