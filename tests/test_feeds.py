"""Today in your companies (backend/feeds.py): the exchanges' announcement feeds, NSE's daily bulk and block deal
files and SEBI's and RBI's press releases, read from saved copies; matched to covered companies by NSE symbol, BSE
scrip code or name; the endpoint on the local and the hosted app. Run: uv run python -m tests.test_feeds"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import feeds, sources

F = Path(__file__).parent / "fixtures" / "feeds"
FILES = {feeds.NSE_RSS: "nse_announcements.xml", feeds.BSE_RSS: "bse_announcements.xml", feeds.DEALS["bulk"]: "bulk.csv",
         feeds.DEALS["block"]: "block.csv", feeds.REGULATORS["SEBI"]: "sebi.xml", feeds.REGULATORS["RBI"]: "rbi.xml"}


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

    def test_only_published_files_are_read(self):
        """Every source here is a published file or feed: the hosted site's rule allows all of them."""
        for url in FILES:
            self.assertFalse(sources.site_api(url), url)


if __name__ == "__main__":
    unittest.main()
