"""Update a model from results just filed (NSE's integrated-filing feed, backend/feeds.py; server.feed_filing and
with_filing): the feed read like the other topic feeds, the strict check on the link a browser sends back, the XBRL file
read like an upload and its quarter or year added to the model, then the same /api/track/apply as Check for new
results. Offline: the feed of 5 Dec 2026 and three of its files, trimmed to the lines the reader uses (Prostarm Info
Systems, Ind AS, consolidated quarter; Hoac Foods, the older non-Ind AS format; Victory Electric Vehicles, a half year),
and two lenders' FY2026 standalone filings from NSE's archive, trimmed the same way (HDFC Bank, Bajaj Finance).
Run: uv run python -m tests.test_results_feed"""
import tempfile
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import feeds, model, server, sources
from tests.test_model import BANK_DATES, bank_company, bank_rows, bank_xml, filing_facts, filing_xml, _year_start

F = Path(__file__).parent / "fixtures"
FEED = (F / "feeds" / "nse_topic_Integrated_Filing_Financials.xml").read_bytes()
XBRL = "https://nsearchives.nseindia.com/corporate/xbrl/"
PROSTARM, HOAC, VICTORY = (XBRL + n for n in ("INTEGRATED_FILING_INDAS_1763058_03122026122814_WEB.xml",
                                              "INTEGRATED_FILING_NONINDAS_1762814_02122026120510_WEB.xml",
                                              "INTEGRATED_FILING_INDAS_1763519_04122026112110_WEB.xml"))


class Archive:
    """NSE's archive as saved: the feed and the files in fixtures/results_feed, refusing what sources.Client would.
    extra: url -> bytes for made-up files."""
    def __init__(self, extra=None):
        self.asked, self.extra = [], extra or {}

    def get(self, url, max_age=None, limit=None, **kw):
        if not sources.allowed(url):
            raise sources.Offline("not one of the sites this app reads")
        if not sources.SITE_API and sources.site_api(url):
            raise sources.NotPublished("website interface")
        self.asked.append(url)
        if url == feeds.TOPICS["integrated"]:
            return FEED, 0
        if url in self.extra:
            return self.extra[url], 0
        p = F / "results_feed" / url.rsplit("/", 1)[1]
        if not p.is_file():
            raise sources.NotFound("NSE doesn’t have that page.")
        return p.read_bytes(), 0

    def path(self, url):
        return Path(tempfile.gettempdir()) / "results-feed-test-never-written.bin"  # the cache copy a bad file drops


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def company(quarters_to=None, basis="consolidated"):
    """The sample company, with quarters running to `quarters_to` (two of them) and a basis."""
    co = TestClient(server.app).get("/api/sample").json()["company"]
    if quarters_to:
        d = [datetime(2026, 3, 31), quarters_to] if quarters_to.month == 6 else [quarters_to]
        co["quarters"] = {"dates": [x.isoformat() for x in d], "rows": {k: [10.0] * len(d) for k in model.QUARTERS.values()}}
    co["source"] = {**(co.get("source") or {}), "basis": basis}
    return co


class Feed(unittest.TestCase):
    def test_items(self):
        rows = feeds.nse_topic(FEED, "integrated")
        self.assertEqual(len(rows), 20)
        v = rows[0]
        self.assertEqual((v["topic"], v["company"], v["symbol"], v["text"], v["published"]),
                         ("integrated", "Victory Electric Vehicles International Limited", None, "Revision", "2026-12-04T23:21:28"))
        self.assertEqual(rows[1]["text"], "Original", "the original filing and its revision both kept, said apart")
        self.assertEqual(rows[4]["text"], "Revision · inadvertent omission of cash flow statement", "the reason a revision gives")
        self.assertTrue(all(feeds.results_xbrl(r["link"]) for r in rows), "every item links a file the app may read")

    def test_one_companys_items(self):
        items, why = feeds.results_of(Archive(), {"symbol": "PROSTARM", "name": "Prostarm Info Systems Ltd"})
        self.assertIsNone(why)
        self.assertEqual([i["link"].rsplit("_", 3)[1] for i in items], ["1763058", "1763057"], "by name, newest first")
        self.assertEqual(feeds.results_of(Archive(), {"name": "Tata Consultancy Services"})[0], [])

    def test_the_link_is_checked_before_anything_is_fetched(self):
        ok = XBRL + "INTEGRATED_FILING_INDAS_1763058_03122026122814_WEB.xml"
        self.assertEqual(feeds.results_xbrl(ok), ok)
        self.assertEqual(feeds.results_xbrl(ok.replace(".com/", ".in/")), ok.replace(".com/", ".in/"))
        for bad in ("http://nsearchives.nseindia.in/corporate/xbrl/A_1.xml",  # not https
                    "https://www.nseindia.in/corporate/xbrl/A_1.xml", "https://evil.example/corporate/xbrl/A_1.xml",
                    "https://nsearchives.nseindia.in.evil.example/corporate/xbrl/A_1.xml",
                    "https://nsearchives.nseindia.in@evil.example/corporate/xbrl/A_1.xml",  # a login before the host
                    "https://evil.example@nsearchives.nseindia.in/corporate/xbrl/A_1.xml",
                    "https://nsearchives.nseindia.in:8443/corporate/xbrl/A_1.xml", "https://nsearchives.nseindia.in:x/corporate/xbrl/A_1.xml",
                    "https://nsearchives.nseindia.in/content/RSS/Online_announcements.xml",  # outside /corporate/xbrl/
                    "https://nsearchives.nseindia.in/corporate/xbrl/../../content/x.xml",
                    "https://nsearchives.nseindia.in/corporate/xbrl/%2e%2e/x.xml",
                    "https://nsearchives.nseindia.in/corporate/xbrl/sub/A_1.xml",
                    "https://nsearchives.nseindia.in/corporate/xbrl/A_1.xml?x=1", "https://nsearchives.nseindia.in/corporate/xbrl/A_1.xml#x",
                    "https://nsearchives.nseindia.in/corporate/xbrl/A_1.pdf", "https://nsearchives.nseindia.in/corporate/xbrl/A_1.xml\\..",
                    "file:///etc/passwd", "", "javascript:alert(1)"):
            with self.assertRaises(ValueError, msg=bad):
                feeds.results_xbrl(bad)

    def test_a_redirect_off_nse_is_not_followed(self):
        """The polite client follows a redirect only to the sites it reads (sources._Stay), and checks where it ended."""
        stay = sources._Stay(sources.HOSTS)
        req = urllib.request.Request(PROSTARM)
        with self.assertRaises(urllib.error.HTTPError):
            stay.redirect_request(req, None, 302, "Found", {}, "https://evil.example/x.xml")
        with self.assertRaises(urllib.error.HTTPError):
            stay.redirect_request(req, None, 302, "Found", {}, "http://nsearchives.nseindia.in/corporate/xbrl/x.xml")


class Reading(unittest.TestCase):
    """The filing, read as an upload is, and its period added to the model by rules (with_filing)."""

    def test_two_formats_read(self):
        p = model.parse_xbrl((F / "results_feed" / PROSTARM.rsplit("/", 1)[1]).read_bytes())
        self.assertEqual((p["company"], p["kind"], p["period_end"], p["consolidated"]), ("PROSTARM INFO SYSTEMS LIMITED", "quarter", "2026-09-30", True))
        self.assertEqual((p["facts"]["revenue"], p["facts"]["pat"], p["facts"]["total_assets"]), (120.0079, 6.0736, 596.3857))
        self.assertAlmostEqual(p["facts"]["lease_noncurrent"] + p["facts"]["lease_current"], 8.385, 4, "leases as described lines")
        h = model.parse_xbrl((F / "results_feed" / HOAC.rsplit("/", 1)[1]).read_bytes())  # Schedule III lines (non-Ind AS)
        self.assertEqual((h["kind"], h["period_end"], h["facts"]["revenue"], h["facts"]["pat"], h["facts"]["minority"]),
                         ("quarter", "2026-09-30", 23.1404, 2.2728, -0.0178))
        self.assertTrue(all(c["pass"] is not False for c in p["checks"] + h["checks"]), "both tie: PBT less tax, the balance sheet")

    def test_a_quarter_joins_the_quarters(self):
        for url, sales, profit in ((PROSTARM, 120.0079, 6.0736), (HOAC, 23.1404, 2.2728)):
            f = model.parse_xbrl((F / "results_feed" / url.rsplit("/", 1)[1]).read_bytes())
            co = server.Company.model_validate(company(datetime(2026, 6, 30)))
            new, why = server.with_filing(co, f)
            self.assertIsNone(why)
            q = new["quarters"]
            self.assertEqual([d.date().isoformat() for d in q["dates"]], ["2026-03-31", "2026-06-30", "2026-09-30"])
            self.assertEqual((q["rows"]["sales"][-1], q["rows"]["net_profit"][-1]), (sales, profit))
            self.assertEqual(q["rows"]["sales"][:2], [10.0, 10.0], "the quarters before stay as they were")
            self.assertEqual(new["hist"], co.model_dump()["hist"], "the years don't change")

    def test_what_adds_nothing_says_why(self):
        f = model.parse_xbrl((F / "results_feed" / PROSTARM.rsplit("/", 1)[1]).read_bytes())
        why = lambda c: server.with_filing(server.Company.model_validate(c), f)[1]  # noqa: E731
        self.assertIn("standalone figures", why(company(datetime(2026, 6, 30), "standalone")))
        self.assertIn("already has the quarter to Sep 2026", why(company(datetime(2026, 9, 30))))
        self.assertIn("would leave a gap", why(company(datetime(2026, 3, 31))))
        half = model.parse_xbrl((F / "results_feed" / VICTORY.rsplit("/", 1)[1]).read_bytes())
        self.assertEqual((half["kind"], half["consolidated"]), ("half", False))
        self.assertIn("half year", server.with_filing(server.Company.model_validate(company(None, "standalone")), half)[1])

    def test_a_year_becomes_a_reported_year(self):
        full = server.Company.model_validate(company()).model_dump()
        end = full["dates"][-1]
        old = {**full, "dates": full["dates"][:-1], "hist": full["hist"][:-1], "quarters": None,
               "market": {**full["market"], "price_hist": full["market"]["price_hist"][:-1], "shares_hist": full["market"]["shares_hist"][:-1]}}
        f = model.parse_xbrl(filing_xml(filing_facts(full, -1), _year_start(end), end))
        new, why = server.with_filing(server.Company.model_validate(old), f)
        self.assertIsNone(why)
        self.assertEqual(new["dates"][-1], end)
        self.assertEqual(new["hist"][:-1], old["hist"], "the years before stay as they were")
        for k in ("revenue", "pat", "total_assets", "ebitda", "capex"):
            self.assertAlmostEqual(new["hist"][-1][k], full["hist"][-1][k], 6, k)
        self.assertEqual(new["source"]["years"][model.fy(end)], "NSE filing")
        self.assertEqual(len(new["market"]["price_hist"]), len(new["dates"]))
        self.assertIn("already has", server.with_filing(server.Company.model_validate(full), f)[1])
        self.assertIsNone(new["quarters"], "no quarters before: none made up")
        # the three quarters before the year end: the year less them is the fourth quarter
        three = [model._month_end(end, -9), model._month_end(end, -6), model._month_end(end, -3)]
        old["quarters"] = {"dates": three, "rows": {k: [10.0] * 3 for k in model.QUARTERS.values()}}
        q = server.with_filing(server.Company.model_validate(old), f)[0]["quarters"]
        self.assertEqual(q["dates"][-1], end)
        self.assertAlmostEqual(q["rows"]["sales"][-1], full["hist"][-1]["revenue"] - 30.0, 6)

    def test_a_lenders_year(self):
        full = server.Company.model_validate({**bank_company(), "source": {"basis": "standalone"}}).model_dump()
        old = {**full, "dates": full["dates"][:-1], "hist": full["hist"][:-1],
               "market": {**full["market"], "price_hist": [None] * 4, "shares_hist": [None] * 4}}
        f = model.parse_xbrl(bank_xml(bank_rows()[-1], BANK_DATES[-1]))
        new, why = server.with_filing(server.Company.model_validate(old), f)
        self.assertIsNone(why)
        for k in ("pat", "advances", "nii", "equity"):
            self.assertAlmostEqual(new["hist"][-1][k], full["hist"][-1][k], 6, k)
        self.assertIsNone(new["quarters"])


class Endpoint(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(server, "MODELS", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def post(self, app, archive, url, body):
        with patch.object(server, "nse", return_value=archive):
            return TestClient(app).post(url, json=body)

    def test_update_then_apply_local_and_hosted(self):
        """The filing from the feed, then the same /api/track/apply as Check for new results: the doc gets the quarter
        and the filing, and is back to draft; on the hosted site nothing is written and no saved mapping is read."""
        from backend import demo_server
        co = company(datetime(2026, 6, 30))
        doc = server.ModelDoc.model_validate({"company": co, "n": 5, "active": "base", "valuation": dict(model.VALUATION),
                                              "scenarios": {s: {} for s in model.SCENARIOS}, "version": 6,
                                              "reviewed_at": "2026-11-01T00:00:00"}).model_dump(mode="json")
        for app, keep in ((demo_server.app, False), (server.app, True)):  # the same file: hosted first, as it writes nothing
            with self.subTest(hosted=not keep), patch.object(sources, "SITE_API", keep):
                a = Archive()
                r = self.post(app, a, "/api/results/filing", {"url": PROSTARM, "company": co})
                self.assertEqual(r.status_code, 200, r.text)
                got = r.json()
                self.assertEqual(a.asked, [PROSTARM])
                f = got["filing"]
                self.assertEqual((f["file"], f["url"], f["kind"], len(f["id"])), (PROSTARM.rsplit("/", 1)[1], PROSTARM, "quarter", 12))
                self.assertIsNone(got["why"])
                self.assertEqual((Path(self.tmp.name) / server.FILINGS / f"{f['id']}.xml").is_file(), keep, "kept only on your computer")
                applied = TestClient(app).post("/api/track/apply", json={"doc": doc, "company": got["company"], "filings": [f]})
                self.assertEqual(applied.status_code, 200, applied.text)
                d = applied.json()
                self.assertEqual((d["quarter"], d["years"]), ("2026-09-30", []))
                self.assertEqual(d["doc"]["filings"][0]["id"], f["id"])
                self.assertEqual(d["doc"]["company"]["quarters"]["rows"]["sales"][-1], 120.0079)
                self.assertIsNone(d["doc"]["reviewed_at"], "new numbers: back to draft for review")
                latest = self.post(app, Archive(), "/api/results/latest", {"company": {"name": "Prostarm Info Systems Ltd"}})
                self.assertEqual(latest.status_code, 200, latest.text)
                self.assertEqual(len(latest.json()["items"]), 2)

    def test_a_link_off_the_archive_is_never_fetched(self):
        from backend import demo_server
        for app in (server.app, demo_server.app):
            for bad in ("https://evil.example/corporate/xbrl/A_1.xml", "http://nsearchives.nseindia.in/corporate/xbrl/A_1.xml",
                        "https://www.nseindia.in/api/integrated-filing-results", "https://nsearchives.nseindia.in/archives/x.xml"):
                a = Archive()
                r = self.post(app, a, "/api/results/filing", {"url": bad})
                self.assertEqual(r.status_code, 422, (app, bad, r.text))
                self.assertEqual(a.asked, [], bad)

    def test_a_bank_and_an_nbfc(self):
        """Real lender filings (NSE's integrated format, FY2026 standalone, trimmed): HDFC Bank (banking layout) and Bajaj
        Finance (NBFC layout). Each adds its year to a lender model whose last year is FY2025, on the lender lines
        (interest earned and paid, not revenue), in Rs crore, and is refused against a consolidated model."""
        full = server.Company.model_validate({**bank_company(), "source": {"basis": "standalone"}}).model_dump(mode="json")
        old = {**full, "dates": full["dates"][:-1], "hist": full["hist"][:-1],
               "market": {**full["market"], "price_hist": [None] * 4, "shares_hist": [None] * 4}}
        for name, want in (("HDFCBANK", {"pat": 74671.29, "advances": 2937166.26, "deposits": 3105250.48, "nii": 128686.04,
                                         "gnpa_pct": 0.0115, "cet1": 0.1971}),
                           ("BAJFINANCE", {"pat": 17803.87, "advances": 367225.96, "borrowings": 254332.84, "nii": 39940.13,
                                           "gnpa_pct": None})):
            with self.subTest(name):
                url = XBRL + f"{name}_FY2026_standalone.xml"
                arch = Archive({url: (F / "results_feed" / url.rsplit("/", 1)[1]).read_bytes()})
                got = self.post(server.app, arch, "/api/results/filing", {"url": url, "company": old}).json()
                f, new = got["filing"], got["company"]
                self.assertEqual((f["kind"], f["period_end"], f["consolidated"], got["why"]), ("annual", "2026-03-31", False, None))
                self.assertEqual(new["dates"][-1][:10], "2026-03-31")
                for k, v in want.items():
                    if v is None:
                        self.assertIsNone(new["hist"][-1][k], k)
                    else:
                        self.assertAlmostEqual(new["hist"][-1][k], v, 2, k)
                self.assertIsNone(new["quarters"])
                cons = {**old, "source": {"basis": "consolidated"}}
                why = self.post(server.app, arch, "/api/results/filing", {"url": url, "company": cons}).json()["why"]
                self.assertIn("standalone filing", why)

    def test_unreadable_or_missing_file(self):
        bad = XBRL + "INTEGRATED_FILING_INDAS_1_01012026000000_WEB.xml"
        r = self.post(server.app, Archive({bad: b"<html>blocked</html>"}), "/api/results/filing", {"url": bad})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("couldn’t be read as results", r.json()["detail"])
        r = self.post(server.app, Archive(), "/api/results/filing", {"url": XBRL + "MISSING_1.xml"})
        self.assertEqual(r.status_code, 503, r.text)

    def test_without_a_model_only_the_filing(self):
        r = self.post(server.app, Archive(), "/api/results/filing", {"url": HOAC}).json()
        self.assertEqual((r["company"], r["why"], r["filing"]["facts"]["revenue"]), (None, None, 23.1404))


if __name__ == "__main__":
    unittest.main()
