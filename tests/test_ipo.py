"""IPOs (ipo.py): SEBI's lists of offer documents read by rules from trimmed real pages (tests/fixtures/ipo: the DRHP,
RHP and prospectus lists of Dec 2026 and one document page), grouped by company; the endpoints on the local and hosted
apps with SEBI mocked; and the offer-document reader (web/src/offer-document.ts with the statement reader) on trimmed
text of three real offer documents (web/tests/test_ipo.mjs). Run: .venv/bin/python -m tests.test_ipo"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import ai, feeds, ipo, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "ipo"
ROOT = Path(__file__).parent.parent
DOC = "https://www.sebi.gov.in/filings/public-issues/nov-2026/crystal-crop-protection-limited-rhp_105734.html"
PDF = "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1794549558966.pdf"


def local_mode(test):
    """The local app: sites may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def page(n):
    return (FIX / f"sebi_list_{n}.html").read_bytes()


class FakeSEBI:
    """sources.Client's get() and fetch() over the fixtures; `refuse` lists the URLs SEBI refuses."""

    def __init__(self, refuse=()):
        self.refuse, self.urls = set(refuse), []

    def get(self, url, *a, check=None, **k):
        self.urls.append(url)
        if url in self.refuse:
            raise sources.Offline("SEBI and RBI didn’t answer in time. Try again in a minute.")
        data = (FIX / "sebi_document.html").read_bytes() if url == DOC else page(next(n for n in ipo.STAGES.values() if url == ipo.LISTING.format(n)))
        assert check is None or check(data)
        return data, 60.0

    def fetch(self, url, limit):
        self.urls.append(url)
        return b"%PDF-1.7 a stand-in"


def by_name(docs, start):
    return [d for d in docs if d["company"].startswith(start)]


class Listing(unittest.TestCase):
    def setUp(self):
        self.drhp, self.rhp, self.final = ipo.listing(page(10), "drhp"), ipo.listing(page(11), "rhp"), ipo.listing(page(12), "prospectus")

    def test_rows(self):
        self.assertEqual((len(self.drhp), len(self.rhp), len(self.final)), (8, 12, 7), "every row of each trimmed page")
        first = self.drhp[0]
        self.assertEqual((first["company"], first["document"], first["date"], first["stage"]),
                         ("Razorpay Software Limited", "UDRHP-I", "2026-12-03", "drhp"))
        self.assertTrue(first["link"].startswith("https://www.sebi.gov.in/filings/public-issues/dec-2026/"), first["link"])
        self.assertEqual([d["date"] for d in self.rhp], sorted((d["date"] for d in self.rhp), reverse=True), "newest first, as SEBI lists")

    def test_titles_split_whatever_the_separator(self):
        pairs = {(d["company"], d["document"]) for d in self.drhp + self.rhp + self.final}
        for want in [("Zetwerk Manufacturing Businesses Limited", "Addendum to RHP"),  # " : "
                     ("Chartered Speed Limited", "Addendum to the DRHP"),  # "_"
                     ("Sagar Defence Engineering Limited", "UDRHP- I"),  # " -UDRHP- I"
                     ("Crystal Crop Protection Limited", "RHP"),  # "Limited– RHP"
                     ("SFC Environmental Technologies Ltd.", "RHP"),  # "Ltd.- RHP"
                     ("TMC TRANSFORMERS (INDIA) LIMITED", "RHP"),
                     ("BLS Polymers Limited", "Addendum to RHP and Price Band"),
                     ("INTELLIUS RECODE LIMITED", "Notice to Investors")]:
            self.assertIn(want, pairs)
        self.assertEqual(ipo.split_title("Foodlink F&amp;B Holdings India Limited - RHP <br><a href='x.pdf'>Abridged</a>"),
                         ("Foodlink F&B Holdings India Limited", "RHP"), "entities and the abridged-prospectus link after <br>")

    def test_price_band_only_when_the_title_prints_one(self):
        self.assertTrue(all(d["band"] is None for d in self.rhp), "'Addendum to RHP and Price Band' names no numbers")
        rows = ipo.listing(b"<table id='sample_1'><tr><td>Oct 26, 2026</td><td><a href=\"https://www.sebi.gov.in/filings/public-issues/oct-2026/x-limited-addendum_1.html\" "
                           b"title=\"X Limited - Addendum to RHP and Price Band of Rs 100 to Rs 105\">X</a></td></tr></table>", "rhp")
        self.assertEqual(rows[0]["band"], [100.0, 105.0])

    def test_only_sebi_document_pages_are_linked(self):
        rows = ipo.listing(b"<table><tr><td>Oct 26, 2026</td><td><a href=\"https://evil.example/x.html\" title=\"Y Limited - RHP\">Y</a></td></tr></table>", "rhp")
        self.assertEqual(rows, [])

    def test_pipeline_groups_by_company(self):
        p = ipo.pipeline(self.drhp + self.rhp + self.final)
        self.assertEqual([c["latest"] for c in p], sorted((c["latest"] for c in p), reverse=True), "newest first")
        crystal = by_name(p, "Crystal")[0]
        self.assertEqual((crystal["stage"], [d["stage"] for d in crystal["documents"]]), ("prospectus", ["prospectus", "rhp"]))
        self.assertIn("prospectus_105852", crystal["model"], "the model is built from the furthest document: the prospectus prints the price")
        mahanadi = by_name(p, "Mahanadi")
        self.assertEqual(len(mahanadi), 1, "'Mahanadi Coalfields Ltd.' and '... Limited' are one company")
        integris = by_name(p, "Integris")[0]
        self.assertEqual(integris["stage"], "rhp")
        self.assertIn("integris-medtech-limited-rhp", integris["model"], "never an addendum")
        zetwerk = by_name(p, "Zetwerk")[0]
        self.assertEqual(len(zetwerk["documents"]), 3)
        self.assertNotIn("addendum", zetwerk["model"])
        notice = by_name(p, "INTELLIUS")[0]
        self.assertIsNone(notice["model"], "a notice to investors alone is nothing to model")

    def test_pdf_link(self):
        self.assertEqual(ipo.pdf_link((FIX / "sebi_document.html").read_bytes()), PDF, "the viewer frame's file, not the abridged prospectus")
        self.assertIsNone(ipo.pdf_link(b"<html>No document</html>"))


class Fetch(unittest.TestCase):
    def test_three_lists(self):
        c = FakeSEBI()
        r = ipo.fetch(c)
        self.assertEqual(len(c.urls), 3, "one request a list, first page only")
        self.assertEqual(r["problems"], [])
        self.assertEqual(set(r["links"]), {"drhp", "rhp", "prospectus"})
        self.assertGreater(len(r["companies"]), 15)

    def test_a_refused_list_leaves_the_others(self):
        r = ipo.fetch(FakeSEBI(refuse={ipo.LISTING.format(12)}))
        self.assertEqual(len(r["problems"]), 1)
        self.assertFalse(any(c["stage"] == "prospectus" for c in r["companies"]))
        self.assertTrue(any(c["stage"] == "rhp" for c in r["companies"]))

    def test_document(self):
        c = FakeSEBI()
        with patch.object(ai, "pdf_pages", return_value=[("raw", "Revenue from operations          100      90"), ("r2", "p2")]):
            r = ipo.document(c, DOC)
        self.assertEqual(c.urls, [DOC, PDF], "the document page, then its PDF")
        self.assertEqual(r["pages"], ["Revenue from operations   100   90", "p2"], "layout text, long gaps shortened")
        self.assertEqual(r["file"], "1794549558966.pdf")
        for bad in ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do", "https://evil.example/filings/public-issues/nov-2026/x_1.html", ""):
            with self.assertRaises(ValueError):
                ipo.document(c, bad)

    def test_sebi_is_allowed_and_not_an_exchange_interface(self):
        """The hosted guard: SEBI's listing pages are on the regulators' allow-list and aren't a data interface."""
        for n in ipo.STAGES.values():
            self.assertTrue(sources.allowed(ipo.LISTING.format(n), feeds.REG_HOSTS))
            self.assertFalse(sources.site_api(ipo.LISTING.format(n)))
        self.assertTrue(sources.allowed(PDF, feeds.REG_HOSTS))


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        server._clients.clear()
        self.addCleanup(server._clients.clear)

    def test_local(self):
        c = FakeSEBI()
        with patch.object(server, "regulators", return_value=c):
            api = TestClient(server.app)
            r = api.get("/api/ipos")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(any(x["company"].startswith("Crystal") for x in r.json()["companies"]))
            self.assertEqual(api.post("/api/ipos/document", json={"url": "https://example.com/x.pdf"}).status_code, 422)
            with patch.object(ai, "pdf_pages", return_value=[("a", "b")]):
                self.assertEqual(api.post("/api/ipos/document", json={"url": DOC}).json()["pages"], ["b"])
        with patch.object(server, "regulators", return_value=FakeSEBI(refuse={DOC})):
            self.assertEqual(TestClient(server.app).post("/api/ipos/document", json={"url": DOC}).status_code, 503)

    def test_local_import_of_reviewed_figures(self):
        """The local app builds a company from reviewed statement figures too (an offer document's three years)."""
        sample = TestClient(server.app).get("/api/sample").json()["company"]
        body = {"name": "Offer Document Fixture Limited", "basis": "consolidated", "unit": "crore",
                "dates": [d[:10] for d in sample["dates"][-3:]],
                "rows": [{k: v for k, v in row.items() if k in server.IMPORT_KEYS and k not in {"other_assets", "other_liab"}} for row in sample["hist"][-3:]],
                "market": {"price": 150, "shares": 6.2}}
        r = TestClient(server.app).post("/api/import/financials", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()["company"]["dates"]), 3)

    def test_hosted(self):
        api = TestClient(demo_server.app)
        with patch.object(server, "regulators", return_value=FakeSEBI()):
            r = api.get("/api/ipos")
        self.assertEqual(r.status_code, 200)
        self.assertGreater(len(r.json()["companies"]), 15)
        self.assertIn(api.post("/api/ipos/document", json={"url": DOC}).status_code, (404, 405),
                      "the hosted site never downloads an offer document: the visitor uploads it")


@unittest.skipUnless((ROOT / "web" / "node_modules" / "typescript").is_dir() and shutil.which("node"), "needs web/node_modules (npm ci)")
class OfferDocument(unittest.TestCase):
    def test_restated_finder_and_reader(self):
        """The restated-section finder, issue facts and the statement reader on three offer documents' text."""
        r = subprocess.run(["node", str(ROOT / "web" / "tests" / "test_ipo.mjs")], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
