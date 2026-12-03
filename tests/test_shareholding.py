"""Shareholding (shareholding.py) on NSE filings kept as fixtures: TCS in the 2025, 2022 and 2019 XBRL formats, GMR
Airports (promoter shares pledged) and Vedanta (encumbered under non-disposal undertakings and other encumbrances),
trimmed to the elements read. The rules, the list of filings, and both endpoints with the network refused.
Run: .venv/bin/python -m tests.test_shareholding"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import server, shareholding as sh, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "shareholding"
XBRL = "https://nsearchives.nseindia.in/corporate/xbrl/"
FILES = {"tcs_2026_09": "SHP_1741905_19102026063741_WEB.xml", "tcs_2026_06": "SHP_1698205_21072026034350_WEB.xml",
         "tcs_2025_09": "SHP_1554491_20102025054919_WEB.xml", "tcs_2024_12": "SHP_195204_1350102_17012025065221_WEB.xml"}


def read(name):
    return sh.parse((FIX / f"{name}.xml").read_bytes())


def kept(cache):
    """A client whose cache holds the TCS list and four quarters' XBRL, and whose site always refuses."""
    c = sources.Client(cache)
    for url, src in [(sh.LIST.format("TCS"), "tcs_list.json"), *((XBRL + f, f"{k}.xml") for k, f in FILES.items())]:
        p = c.path(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((FIX / src).read_bytes())
    return c


REFUSED = sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")


class Parse(unittest.TestCase):
    def check_total(self, r):
        self.assertAlmostEqual(sum(r["shares"].values()), 100, delta=0.05, msg="the categories cover every share (each rounded to 0.01)")
        self.assertAlmostEqual(r["shares"]["promoter"] + r["public"] + r["non_public"], 100, delta=0.02,
                               msg="promoter + public + non-promoter non-public = all shares, as filed")
        self.assertTrue(all(v >= 0 for v in r["shares"].values()), r["shares"])
        self.assertTrue(all(h["pct"] >= 1 for h in r["holders"]), "only holders of 1% or more")

    def test_2025_format_tcs(self):
        r = read("tcs_2026_09")
        self.check_total(r)
        self.assertEqual(r["total_shares"], 3618087518)
        s = r["shares"]
        self.assertEqual((s["promoter"], s["fpi"], s["mf"], s["insurance"], s["banks"]), (71.77, 9.01, 5.65, 6.8, 0.01),
                         "FPI = category I + II; fractions in the 2025 file read as %")
        self.assertEqual((s["other_dii"], s["retail"], s["corporate"]), (1.12, 4.89, 0.26), "AIF + PF + NBFC; both retail bands")
        self.assertEqual([(h["name"], h["category"], h["promoter"], h["pct"]) for h in r["holders"]],
                         [("Tata Sons Private Limited", "Promoter group", True, 71.74), ("LIC of India", "Insurance companies", False, 5.65),
                          ("Sbi Nifty 50 Etf", "Mutual funds", False, 1.29)],
                         "named holders of 1% or more, largest first; category rows ('Trusts', 'HUF') are not holders")
        self.assertEqual((r["pledge"]["pledged_shares"], r["pledge"]["encumbered_shares"], r["pledge"]["combined"]), (0, 0, False),
                         "'No' to every encumbrance question reads as none, not as not given")

    def test_2022_format_percentages_and_typos(self):
        r = read("tcs_2024_12")
        self.check_total(r)
        self.assertEqual((r["shares"]["fpi"], r["shares"]["mf"], r["shares"]["insurance"]), (12.68, 4.32, 5.83),
                         "'Catergory' and 'MutualFundsOrUti' members, percentages of 100")
        self.assertTrue(r["pledge"]["combined"], "pledged or otherwise encumbered, one number before 2025")

    def test_2019_format_corporate_from_any_other_and_combined_pledge(self):
        r = read("tcs_2020_03")
        self.check_total(r)
        self.assertEqual((r["shares"]["fpi"], r["shares"]["corporate"], r["shares"]["retail"]), (15.74, 0.14, 3.5),
                         "bodies corporate is an 'any other' row in this format")
        p = r["pledge"]
        self.assertEqual((p["pledged_shares"], p["pledged_pct_promoter"], p["pledged_pct_total"]), (79604930, 2.94, 2.12))

    def test_pledge(self):
        r = read("gmr_2026_09")
        self.check_total(r)
        p = r["pledge"]
        self.assertEqual((p["pledged_shares"], p["pledged_pct_promoter"], p["pledged_pct_total"], p["combined"]), (1185000000, 16.47, 11.12, False))
        named = {h["name"]: h for h in r["holders"]}
        self.assertEqual(named["Aeroports de Paris S.A."]["category"], "Promoter group")
        self.assertEqual(named["GQG PARTNERS EMERGING MARKETS EQUITY FUND"]["category"], "FPIs")
        self.assertEqual(named["GRAM LIMITED"]["category"], "Foreign companies", "an axis without a label reads as words")

    def test_encumbrance_without_pledge(self):
        r = read("vedl_2026_09")
        self.check_total(r)
        self.assertEqual(r["non_public"], 0.16, "employee trusts: neither promoter nor public")
        p = r["pledge"]
        self.assertEqual((p["pledged_shares"], p["encumbered_pct_promoter"], p["ndu_pct_promoter"], p["other_pct_promoter"]), (0, 100.0, 5.02, 94.98))

    def test_refuses_non_xbrl(self):
        for bad in (b"<html/>", b"not xml", b'<!DOCTYPE x [<!ENTITY a "b">]><xbrl/>', b"<xbrl/>"):
            with self.assertRaises(ValueError):
                sh.parse(bad)


class Rules(unittest.TestCase):
    def rows(self, promoter=(70.0, 70.0), inst=((10, 5), (10, 5)), pledged=(0.0, 0.0)):
        """Latest, previous, then two more quarters, then the year before; synthetic."""
        dates = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
        out = []
        for i, d in enumerate(dates):
            j = 0 if i == 0 else 1
            out.append({"date": d, "promoter": promoter[0] if i == 0 else promoter[1], "read": True, "xbrl": "x",
                        "shares": {**dict.fromkeys(sh.KEYS, 0.0), "fpi": inst[j][0], "mf": inst[j][1]}, "holders": [],
                        "pledge": {"combined": False, "pledged_shares": int(pledged[j] * 10), "encumbered_shares": int(pledged[j] * 10),
                                   "pledged_pct_promoter": pledged[j], "encumbered_pct_promoter": pledged[j]}})
        return out

    def status(self, rows):
        return {r["key"]: r["status"] for r in sh.rules(rows)}

    def test_thresholds(self):
        self.assertEqual(self.status(self.rows()), {"promoter": "clear", "pledge": "clear", "institutions": "clear"})
        self.assertEqual(self.status(self.rows(promoter=(67.9, 70.0)))["promoter"], "flagged", "down 2.1 pp")
        self.assertEqual(self.status(self.rows(promoter=(68.0, 70.0)))["promoter"], "clear", "down exactly 2 pp is not more than 2")
        self.assertEqual(self.status(self.rows(inst=((8, 3.9), (10, 5))))["institutions"], "flagged", "down 3.1 pp")
        self.assertEqual(self.status(self.rows(inst=((8, 4), (10, 5))))["institutions"], "clear", "down exactly 3 pp")
        self.assertEqual(self.status(self.rows(pledged=(1.0, 1.0)))["pledge"], "flagged", "any pledge")
        r = self.rows(pledged=(0.0, 0.0))
        r[0]["pledge"]["pledged_pct_promoter"], r[1]["pledge"]["pledged_pct_promoter"] = 0.5, 0.2  # rising
        self.assertEqual(self.status(r)["pledge"], "flagged")
        detail = {x["key"]: x for x in sh.rules(self.rows(promoter=(67.9, 70.0)))}["promoter"]
        self.assertEqual(detail["detail"], "70.00% at Sep 2025, 67.90% at Sep 2026: −2.10 pp.")
        self.assertIn("2 percentage points", detail["rule"])

    def test_not_tested_without_a_year_ago(self):
        rows = self.rows()[:4]
        self.assertEqual(self.status(rows), {"promoter": "not_tested", "pledge": "clear", "institutions": "not_tested"})
        self.assertEqual(self.status([]), {"promoter": "not_tested", "pledge": "not_tested", "institutions": "not_tested"})

    def test_holders_against_previous_filing(self):
        rows = [{"date": "2026-09-30", "read": True, **read("tcs_2026_09")}, {"date": "2026-06-30", "read": True, **read("tcs_2026_06")}]
        h = {r["name"]: r for r in sh.holders(rows)["rows"]}
        self.assertEqual((h["LIC of India"]["pct"], h["LIC of India"]["previous"], h["LIC of India"]["change"]), (5.65, 5.52, 0.13))
        gone = h["ICICI Prudential Value Fund"]
        self.assertEqual((gone["pct"], gone["previous"], gone["change"]), (None, 1.06, None), "named before, below 1% now")


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Filings(unittest.TestCase):
    def setUp(self):
        local_mode(self)

    def test_list(self):
        with tempfile.TemporaryDirectory() as t:
            rows = sh.filings(kept(Path(t)), "TCS")
        self.assertEqual(len(rows), 44, "the off-cycle 3 June 2018 filing is left out")
        self.assertEqual(rows[0], {"date": "2026-09-30", "filed": "2026-10-19", "promoter": 71.77, "public": 28.23,
                                   "xbrl": XBRL + FILES["tcs_2026_09"], "revised": False})
        self.assertTrue(next(r for r in rows if r["date"] == "2026-03-31")["revised"])
        self.assertEqual(rows[-1]["date"], "2015-12-31")
        self.assertIsNone(rows[-1]["xbrl"], "no XBRL before 2018: promoter and public % only")

    def test_history_keeps_what_is_cached_when_nse_refuses(self):
        with tempfile.TemporaryDirectory() as t:
            c = kept(Path(t))
            with patch.object(c, "fetch", side_effect=REFUSED) as fetch:
                d = sh.history(c, "TCS")
            self.assertEqual(fetch.call_count, 1, "after one refusal nothing more is asked for")
        self.assertEqual(d["read"], 4)
        self.assertIn("refused", d["error"])
        self.assertEqual((d["quarters"][0]["date"], d["year_ago"]), ("2026-09-30", "2025-09-30"))
        self.assertEqual(d["change"]["fpi"], -1.32, "FPI 9.01% against 10.33% a year before")
        self.assertEqual({r["key"]: r["status"] for r in d["rules"]}, {"promoter": "clear", "pledge": "clear", "institutions": "clear"})
        self.assertEqual(d["holders"]["previous"], "2026-06-30")
        self.assertTrue(all("holders" not in q for q in d["quarters"]))
        self.assertEqual(d["quarters"][0]["xbrl"], XBRL + FILES["tcs_2026_09"], "each figure links its filing")
        json.dumps(d, allow_nan=False)

    def test_time_budget_stops_downloading(self):
        ticks = iter(range(0, 1000, 30))
        with tempfile.TemporaryDirectory() as t:
            c = kept(Path(t))
            with patch.object(c, "fetch", side_effect=AssertionError("no download after the budget")):
                d = sh.history(c, "TCS", quarters=200, budget=40, clock=lambda: next(ticks))
        self.assertTrue(d["cut"])
        self.assertEqual(d["read"], 4, "what was kept is still read")
        self.assertIsNone(d["error"])


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch.object(server, "MODELS", root), patch.object(sources.Client, "fetch", side_effect=REFUSED),
                        patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()
        kept(root / server.CACHE / "nse")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_local_and_hosted(self):
        for app in (server.app, demo_server.app):
            client = TestClient(app)
            r = client.post("/api/company/shareholding", json={"symbol": "tcs"})
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual((d["symbol"], d["read"], d["quarters"][0]["shares"]["promoter"]), ("TCS", 4, 71.77))
            self.assertEqual([c["key"] for c in d["categories"]], sh.KEYS)
            self.assertEqual(client.post("/api/company/shareholding", json={"symbol": "TC S"}).status_code, 422)
            self.assertEqual(client.post("/api/company/shareholding", json={"symbol": "TCS", "quarters": 0}).status_code, 422)
            self.assertEqual(client.post("/api/company/shareholding", json={"symbol": "INFY"}).status_code, 503,
                             "nothing kept and NSE refuses: a plain message")

    def test_hosted_rate_limit(self):
        client = TestClient(demo_server.app)
        with patch.dict("os.environ", {"SHAREHOLDING_LIMIT": "2"}):
            for _ in range(2):
                self.assertEqual(client.post("/api/company/shareholding", json={"symbol": "TCS"}).status_code, 200)
            self.assertEqual(client.post("/api/company/shareholding", json={"symbol": "TC S"}).status_code, 422, "not counted")
            r = client.post("/api/company/shareholding", json={"symbol": "TCS"})
        self.assertEqual(r.status_code, 429)


class NotPublished(sources.Offline):
    """As sources.NotPublished: the hosted site never calls an exchange's /api/ (sources.SITE_API False)."""


class Hosted(unittest.TestCase):
    """The online app reads no exchange data interface: the page gets links to the filings, and reads XBRL files the
    visitor downloaded, in memory."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()

        def get(client, url, *a, **k):
            if "/api/" in url:
                raise NotPublished("Not read on the online app.")
            raise AssertionError(f"nothing else is fetched: {url}")
        self.patches = [patch.object(server, "MODELS", Path(self.temp.name)), patch.object(sources, "NotPublished", NotPublished, create=True),
                        patch.object(sources.Client, "get", get), patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()
        self.client = TestClient(demo_server.app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_not_published_gives_links(self):
        r = self.client.post("/api/company/shareholding", json={"symbol": "TCS"})
        self.assertEqual(r.status_code, 200, "never an error page")
        d = r.json()
        self.assertEqual((d["published"], d["quarters"], d["holders"]), (False, [], None))
        self.assertIn("app on your computer", d["notice"])
        self.assertEqual([x["url"] for x in d["links"]],
                         ["https://www.nseindia.in/companies-listing/corporate-filings-shareholding-pattern?symbol=TCS",
                          "https://www.bseindia.com/corporates/Sharehold_Searchnew.aspx"])
        self.assertEqual({x["status"] for x in d["rules"]}, {"not_tested"})
        self.assertEqual(list(Path(self.temp.name).rglob("*.bin")), [], "nothing from the exchange is stored")

    def test_uploaded_xbrl_is_read(self):
        files = [("files", (f"{k}.xml", (FIX / f"{k}.xml").read_bytes(), "text/xml")) for k in ("tcs_2025_09", "tcs_2026_09")]
        r = self.client.post("/api/company/shareholding/files", files=files)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["symbol"], [q["date"] for q in d["quarters"]]), ("TCS", ["2026-09-30", "2025-09-30"]), "newest first; symbol from the file")
        self.assertEqual((d["quarters"][0]["file"], d["quarters"][0]["xbrl"]), ("tcs_2026_09.xml", None), "each figure names its file")
        self.assertEqual(d["change"]["fpi"], -1.32)
        self.assertEqual({x["key"]: x["status"] for x in d["rules"]}, {"promoter": "clear", "pledge": "clear", "institutions": "clear"})
        self.assertEqual(d["holders"]["rows"][1]["name"], "LIC of India")
        bad = self.client.post("/api/company/shareholding/files", files=[("files", ("x.xml", b"<html/>", "text/xml"))])
        self.assertEqual(bad.status_code, 422)
        self.assertIn("x.xml", bad.json()["detail"])
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [], "uploads are read in memory, never kept")


if __name__ == "__main__":
    unittest.main(verbosity=2)
