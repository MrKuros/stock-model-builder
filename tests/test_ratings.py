"""Credit ratings (ratings.py): the rating scale's order, real rating letters read by rules, the risk rule, and the
endpoint on the local and hosted apps with the exchange mocked. Fixtures (tests/fixtures/ratings/): the company letters
of JSW Steel, Salasar Techno, Titan, Asian Paints, L&T, Natural Capsules, STL Networks, Reliance, Canara HSBC Life, TCS
and Bajaj Finance (pdftotext -layout pages, trimmed to the lines the rules read); NSE's announcement lists of JSW Steel
and Salasar Techno; NSE's and BSE's published feeds of 3 Dec 2026, trimmed. Agencies: CARE, CRISIL, ICRA, India
Ratings, Infomerics. browser_pages.json: four of the same letters (Salasar, JSW Steel's ICRA and CARE, Canara HSBC) as
the shared site's browser lays them out (web/src/letter-text.ts on pdf.js), first pages up to the signature.
Run: .venv/bin/python -m tests.test_ratings"""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from backend import feeds, ratings as R, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "ratings"
LETTERS = json.loads((FIX / "letters.json").read_text())
TODAY = datetime(2026, 12, 3, 18, 0)


def read(key):
    return R.read_letter(LETTERS[key]["pages"], "", LETTERS[key]["name"])


def short(rows):
    """{(agency, instrument): (grade, outlook, watch, action, previous, page)}"""
    return {(r["agency"], r["instrument"]): (r["grade"], r["outlook"], r["watch"], r["action"], r["previous"], r["page"]) for r in rows}


def by_file(url):
    """The letter kept for a filing's link, whichever NSE domain it names."""
    name = (url or "").rsplit("/", 1)[-1]
    return next((v["pages"] for v in LETTERS.values() if v["url"] and v["url"].rsplit("/", 1)[-1] == name), None)


def fake_letter(c, url):
    pages = by_file(url)
    return (pages, None) if pages is not None else ([], "Not kept for the tests.")


def local_mode():
    """The app on your computer: the exchange's data interface is read (importing demo_server turned it off)."""
    return patch.multiple(sources, SITE_API=True)


class Scale(unittest.TestCase):
    def test_order_and_moves(self):
        self.assertEqual(R.LONG[:4], ["AAA", "AA+", "AA", "AA-"])
        self.assertEqual(R.compare("AA+", "AA"), "upgraded")
        self.assertEqual(R.compare("BBB-", "BBB"), "downgraded")
        self.assertEqual(R.compare("A1", "A1+"), "downgraded", "short-term: A1+ is above A1")
        self.assertEqual(R.compare("A2+", "A2"), "upgraded")
        self.assertIsNone(R.compare("AA", "A1+"), "a long-term and a short-term rating are on different scales")
        self.assertIsNone(R.compare("AA", "AA"))

    def test_investment_grade(self):
        self.assertTrue(R.investment_grade("BBB-") and R.investment_grade("A3"))
        self.assertFalse(R.investment_grade("BB+") or R.investment_grade("A4+") or R.investment_grade("D"))

    def test_which_filings(self):
        self.assertTrue(R.is_rating("Credit Rating- Revision", "Salasar Techno Engineering Limited has informed the Exchange about Credit Rating"))
        self.assertTrue(R.is_rating("Announcement", "Intimation for Credit Ratings received from CRISIL Ratings Limited."), "BSE's feed: by the words")
        self.assertFalse(R.is_rating("Credit Rating- New", "ITC Limited has informed the Exchange about Intimation of ESG rating assigned by "
                                                          "Crisil ESG Ratings & Analytics Limited"), "an ESG rating filed under the category")
        self.assertFalse(R.is_rating("Monitoring Agency Report", "Please find enclosed herewith Monitoring Agency Report"))
        self.assertFalse(R.is_rating("Press Release", "Lupin Secures CDP s Highest A Ratings for Climate Change"))


class Letters(unittest.TestCase):
    def test_tables_care_crisil(self):
        self.assertEqual(short(read("titan")), {
            ("CARE", "Long-term bank facilities"): ("AAA", "Stable", None, "reaffirmed", None, 1),
            ("CARE", "Commercial paper"): ("A1+", None, None, "reaffirmed", None, 1),
            ("CARE", "Short-term bank facilities"): ("A1+", None, None, "reaffirmed", None, 1)},
            "'Long Term / Short Term Bank Facilities' over two lines; 'CARE AAA; Stable / CARE A1+' is one of each scale")
        got = short(read("asian_paints"))
        self.assertEqual(got[("CRISIL", "Non-convertible debentures")], ("AAA", "Stable", None, "reaffirmed", None, 1))
        self.assertEqual(got[("CRISIL", "Short-term debt")], ("A1+", None, None, "reaffirmed", None, 1))
        self.assertEqual(len(got), 4)

    def test_prose(self):
        self.assertEqual(short(read("lt_crisil")), {
            ("CRISIL", "Non-convertible debentures"): ("AAA", "Stable", None, "reaffirmed", None, 1),
            ("CRISIL", "Fixed deposits"): ("AAA", "Stable", None, "reaffirmed", None, 1),
            ("CRISIL", "Commercial paper"): ("A1+", None, None, "reaffirmed", None, 1)}, "'... of ‘CRISIL AAA’ with a Stable Outlook'")
        self.assertEqual(short(read("lt_india_ratings"))[("India Ratings", "Non-convertible debentures")], ("AAA", "Stable", None, "reaffirmed", None, 1))
        got = short(read("canara_hsbc"))
        self.assertEqual(got[("CRISIL", "Bonds")][:2], ("AA+", "Stable"), "'Crisil AA+/ Stable for the existing subordinate debt'")

    def test_upgrades_existing_and_revised_columns(self):
        got = short(read("jsw_icra"))
        self.assertEqual(got[("ICRA", "Non-convertible debentures")], ("AA+", "Stable", None, "upgraded", "AA", 1),
                         "'Existing Rating [ICRA] ‘AA’' left of 'Upgraded to [ICRA] ‘AA+’ Stable'")
        self.assertEqual(got[("ICRA", "Long-term bank facilities")][:5], ("AA+", "Stable", None, "upgraded", "AA"),
                         "the new rating split over two lines ('Upgraded to [ICRA]' / '‘AA+’ Stable')")
        self.assertEqual(got[("ICRA", "Commercial paper")][3], "reaffirmed")
        care = short(read("jsw_care"))
        self.assertEqual({k[1]: v[:5] for k, v in care.items() if v[3] == "upgraded"},
                         {i: ("AA+", "Stable", None, "upgraded", "AA") for i in ("Issuer rating", "Long-term bank facilities", "Non-convertible debentures")})
        self.assertEqual(short(read("jsw_up"))[("India Ratings", "Issuer rating")][:5], ("AA+", "Stable", None, "upgraded", "AA"))

    def test_downgrades_and_watch(self):
        got = short(read("salasar_nov"))
        self.assertEqual(got, {("Infomerics", "Long-term bank facilities"): ("A-", None, "negative", "downgraded", "A", 1),
                               ("Infomerics", "Short-term bank facilities"): ("A2+", None, "negative", "downgraded", "A1", 1)},
                         "'IVR A/RWNI' → 'IVR A-/RWNI': RWNI is a rating watch with negative implications")
        self.assertEqual(short(read("stl"))[("India Ratings", "Long-term bank facilities")][:5], ("BBB+", "Stable", None, "downgraded", "A-"),
                         "'IND A-/Stable/ IND' over 'BBB+/Stable': a grade on the line under its agency's name")
        self.assertEqual(short(read("salasar_sep"))[("Infomerics", "Long-term bank facilities")][:4], ("A", None, "negative", "placed on watch"))
        self.assertEqual(short(read("jsw_ind_watch"))[("India Ratings", "Issuer rating")][2:4], ("positive", "placed on watch"),
                         "'Rating Watch / with Positive / Implications' down the revised column")

    def test_column_order_from_the_header(self):
        """Infomerics' own letter puts 'Current Rating' left of 'Previous Rating': the header decides, so the watch the
        rating was removed from is not read as today's."""
        got = short(read("salasar_oct25"))
        self.assertEqual(got[("Infomerics", "Long-term bank facilities")][:3], ("A", "Stable", None))
        self.assertIsNone(got[("Infomerics", "Short-term bank facilities")][2])

    def test_agency_document_summary_only(self):
        """Reliance's letter attaches ICRA's rationale: its summary table is read (cited on its page); the ratings of the
        subsidiaries its text names ("SDIL, rated [ICRA]AAA (Stable)") are not Reliance's."""
        got = short(read("reliance_icra"))
        self.assertEqual(set(got), {("ICRA", "Long-term bank facilities"), ("ICRA", "Non-convertible debentures"), ("ICRA", "Commercial paper")})
        self.assertEqual(got[("ICRA", "Long-term bank facilities")], ("AAA", "Stable", None, "assigned", None, 2))
        nc = short(read("natural_capsules"))
        self.assertEqual(nc[("ICRA", "Long-term bank facilities")], ("BB+", "Negative", None, "reaffirmed", None, 2), "ICRA's letter on page 2")

    def test_not_read(self):
        self.assertEqual(read("tcs_esg"), [], "an ESG rating has no credit grade")
        self.assertEqual(read("bajaj_sp"), [], "S&P's scale (BBB/Stable/A-2) is international, not read here")
        self.assertEqual(read("jsw_moodys"), [])
        self.assertEqual(R.read_page("Ind AS 116 applies. CARE Ratings Limited has reviewed the ratings.", 1), [],
                         "'Ind AS' and 'CARE Ratings' are not ratings")


class Risk(unittest.TestCase):
    def filings(self, *keys):
        return [{"date": d, "url": LETTERS[k]["url"] or k, "source": "NSE", "ratings": read(k)} for k, d in keys]

    def test_downgrade_and_watch_light_the_check(self):
        s = R.summarize(self.filings(("salasar_sep", "2026-09-23T11:26"), ("salasar_nov", "2026-11-27T17:18")), TODAY)
        kinds = {(x["kind"], x["instrument"]) for x in s["signals"]}
        self.assertEqual(kinds, {(k, i) for k in ("downgrade", "watch") for i in ("Long-term bank facilities", "Short-term bank facilities")})
        down = next(x for x in s["signals"] if x["kind"] == "downgrade")
        self.assertEqual((down["page"], down["date"]), (1, "2026-11-27"), "the filing and the letter's page are cited")
        self.assertTrue(down["url"].endswith("_Intimation_Revision_CreditRating.pdf"))
        self.assertEqual(len(s["history"]), 4, "every rating read, newest first")
        later = R.summarize(self.filings(("salasar_nov", "2026-11-27T17:18")), datetime(2028, 1, 1))
        self.assertNotIn("downgrade", {x["kind"] for x in later["signals"]}, "a downgrade over a year old is history")

    def test_negative_outlook_and_below_investment_grade(self):
        s = R.summarize(self.filings(("natural_capsules", "2026-11-26T13:19")), TODAY)
        self.assertEqual({(x["kind"], x["grade"]) for x in s["signals"]},
                         {("negative outlook", "BB+"), ("below investment grade", "BB+"), ("below investment grade", "A4+")})

    def test_upgrades_stay_quiet_and_moves_across_filings(self):
        s = R.summarize(self.filings(("jsw_ind_watch", "2025-12-16T14:08"), ("jsw_care", "2026-07-08T14:22"),
                                     ("jsw_icra", "2026-07-30T19:23"), ("jsw_up", "2026-09-03T09:17")), TODAY)
        self.assertEqual(s["signals"], [])
        cur = {(r["agency"], r["instrument"]): r for r in s["current"]}
        self.assertEqual((cur[("India Ratings", "Issuer rating")]["grade"], cur[("India Ratings", "Issuer rating")]["date"]), ("AA+", "2026-09-03"))
        self.assertIsNone(cur[("India Ratings", "Issuer rating")]["watch"], "the latest filing replaces the watch")
        # a later filing that states only the new grade: the move is read against the same agency's earlier filing
        quiet = [{**r, "previous": None, "action": "revised"} for r in read("salasar_nov")]
        s = R.summarize(self.filings(("salasar_sep", "2026-09-23T11:26")) + [{"date": "2026-11-27T17:18", "url": "u", "source": "NSE", "ratings": quiet}], TODAY)
        self.assertEqual({r["action"] for r in s["current"]}, {"downgraded"})


class FakeNSE:
    """sources.Client over the fixtures: NSE's announcement list by symbol, the published feeds by URL."""
    LISTS = {"JSWSTEEL": "nse_jswsteel.json", "SALASAR": "nse_salasar.json"}
    FEEDS = {R.events.NSE_RSS: "nse_rss.xml", R.events.BSE_NEWS: "bse_announcements.xml"}

    def __init__(self):
        self.urls = []

    def json(self, url, *a, **k):
        self.urls.append(url)
        sym = dict(x.split("=") for x in urlsplit(url).query.split("&"))["symbol"]
        return json.loads((FIX / self.LISTS[sym]).read_text()), 60.0

    def get(self, url, *a, check=None, **k):
        self.urls.append(url)
        data = (FIX / self.FEEDS[url]).read_bytes()
        assert check is None or check(data)
        return data, 30.0


class Hosted(FakeNSE):
    def json(self, url, *a, **k):
        raise AssertionError(f"the shared site asked NSE's data interface: {url}")


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.real = server.nse, server.bse

    def tearDown(self):
        server.nse, server.bse = self.real

    def post(self, app, fake, **body):
        server.nse = server.bse = lambda root=None: fake
        with patch.object(R, "letter", fake_letter):
            return TestClient(app).post("/api/company/ratings", json=body)

    def test_local_app_reads_two_years_of_filings(self):
        for app in (server.app, demo_server.app):
            fake = FakeNSE()
            with local_mode(), patch.object(server, "CACHE_HOME", None):
                r = self.post(app, fake, symbol="salasar", name="Salasar Techno Engineering Limited")
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual((d["symbol"], d["site_api"], d["error"], d["note"]), ("SALASAR", True, None, None))
            self.assertEqual([f["date"][:10] for f in d["filings"]], ["2026-12-01", "2026-11-27", "2026-09-23", "2025-10-08"],
                             "the rating filings only, newest first: no monitoring agency report")
            self.assertEqual({(s["kind"], s["instrument"]) for s in d["signals"] if s["kind"] == "watch"},
                             {("watch", "Long-term bank facilities"), ("watch", "Short-term bank facilities")})
            self.assertTrue(all(s["url"].startswith("https://nsearchives.nseindia.in/corporate/SALASAR_") and s["page"] == 1 for s in d["signals"]))
            self.assertEqual(fake.urls[0].split("?")[0], f"{sources.NSE}/api/corporate-announcements")

    def test_international_and_kept_out(self):
        fake = FakeNSE()
        with local_mode():
            d = self.post(server.app, fake, symbol="JSWSTEEL", name="JSW Steel Limited").json()
        notes = {f["url"].rsplit("/", 1)[-1]: f["note"] for f in d["filings"]}
        self.assertIn("international", notes["DivyaMascarenhas_27072026195955_SEIntimationMoodysJuly2026.pdf"])
        self.assertFalse(any("Press_release-Rating" in u for u in notes), "a press release about a Moody's rating isn't a rating filing")
        self.assertEqual(d["signals"], [])
        self.assertEqual({r["grade"] for r in d["current"] if r["scale"] == "long"}, {"AA+"})

    def test_hosted_reads_published_feeds_only(self):
        fake = Hosted()
        with patch.object(sources, "SITE_API", False):
            for app in (server.app, demo_server.app):
                r = self.post(app, fake, symbol="CANHLIFE", name="Canara HSBC Life Insurance Company Limited")
                self.assertEqual(r.status_code, 200, r.text)
                d = r.json()
                self.assertFalse(d["site_api"])
                self.assertIn("published feeds", d["note"])
                self.assertEqual({f["source"] for f in d["filings"]}, {"NSE", "BSE"}, "both exchanges' feeds, each filing linked")
                self.assertTrue(all(f["url"].startswith(("https://nsearchives.nseindia.com/", "https://www.bseindia.com/")) for f in d["filings"]))
                crisil = [r for f in d["filings"] for r in f["ratings"]]
                self.assertEqual({(r["agency"], r["grade"]) for r in crisil}, {("CRISIL", "AA+")}, "the NSE letter read")
        self.assertEqual(set(fake.urls), set(FakeNSE.FEEDS), "only the two published feeds")

    def test_bad_symbol_and_hosted_limit(self):
        self.assertEqual(self.post(server.app, Hosted(), symbol="TCS/../x").status_code, 422)
        os.environ["RATINGS_LIMIT"] = "2"
        try:
            c = TestClient(demo_server.app, headers={"x-forwarded-for": "203.0.113.78"})
            server.nse = server.bse = lambda root=None: Hosted()
            with patch.object(sources, "SITE_API", False), patch.object(R, "letter", fake_letter):
                codes = [c.post("/api/company/ratings", json={"symbol": "CANHLIFE", "name": "Canara HSBC Life Insurance Company Limited"}).status_code
                         for _ in range(3)]
        finally:
            del os.environ["RATINGS_LIMIT"]
        self.assertEqual(codes, [200, 200, 429])


BROWSER = json.loads((FIX / "browser_pages.json").read_text())
CANARA = "https://nsearchives.nseindia.com/corporate/CANARAHSBCLIFE_03122026123346_Credit_Rating_intimation_-_3rd_Dec_2026_F.pdf"


class PassThrough:
    """sources.Client's fetch for the letter pass-through: records what was asked, answers with `body`."""
    def __init__(self, body=b"%PDF-1.7 letter"):
        self.body, self.asked = body, []

    def fetch(self, url, limit):
        self.asked.append((url, limit))
        return self.body


class BrowserLetters(unittest.TestCase):
    """The shared site has no pdftotext: the visitor's browser reads the letter (pdf.js) and sends its pages' text."""

    def setUp(self):
        self.real = server.nse, server.bse

    def tearDown(self):
        server.nse, server.bse = self.real

    def test_browser_pages_read_like_pdftotext(self):
        for key, pages in BROWSER.items():
            want = R.read_letter(LETTERS[key]["pages"], "", LETTERS[key]["name"])
            body = {"name": LETTERS[key]["name"], "filings": [{"date": "2026-11-27T17:18", "source": "NSE", "url": LETTERS[key]["url"], "pages": pages}]}
            for app in (server.app, demo_server.app):
                r = TestClient(app, headers={"x-forwarded-for": "203.0.113.90"}).post("/api/company/ratings/read", json=body)
                self.assertEqual(r.status_code, 200, r.text)
                d = r.json()
                self.assertEqual(d["filings"][0]["ratings"], want, f"{key}: the same reading as pdftotext's pages")
                self.assertEqual(d["filings"][0]["read"], "browser")
                self.assertEqual(d["signals"], R.summarize([{"date": "2026-11-27T17:18", "url": LETTERS[key]["url"], "source": "NSE",
                                                             "ratings": want, "read": "browser"}], datetime.now())["signals"])
        d = TestClient(server.app).post("/api/company/ratings/read", json={"name": LETTERS["salasar_sep"]["name"], "filings": [
            {"date": "2026-09-23", "source": "File", "pages": BROWSER["salasar_sep"], "read": "upload"},
            {"date": "2026-12-01", "source": "NSE", "subject": "Intimation of credit rating"}]}).json()
        self.assertEqual([f["read"] for f in d["filings"]], ["upload", "title"], "where each reading came from")
        self.assertEqual({(s["kind"], s["read"]) for s in d["signals"]}, {("watch", "upload")}, "the same risk rule: a watch, negative")

    def test_hosted_feed_letter_read_in_the_browser(self):
        fake = Hosted()
        server.nse = server.bse = lambda root=None: fake
        with patch.object(sources, "SITE_API", False), patch.object(R.ai, "pdf_available", lambda: False):
            d = TestClient(demo_server.app).post("/api/company/ratings", json={"symbol": "CANHLIFE", "name": "Canara HSBC Life Insurance Company Limited"}).json()
        nse = next(f for f in d["filings"] if f["url"] == CANARA)
        self.assertEqual((nse["browser"], nse["read"], nse["note"]), (True, "title", R.NO_READER), "the browser is asked to open it")
        self.assertTrue(all(f["browser"] for f in d["filings"]), "BSE's attachment too")
        filings = [{**{k: f[k] for k in ("date", "category", "subject", "url", "source")}, "pages": BROWSER["canara_hsbc"] if f["url"] == CANARA else None}
                   for f in d["filings"]]
        got = TestClient(demo_server.app, headers={"x-forwarded-for": "203.0.113.91"}).post(
            "/api/company/ratings/read", json={"name": "Canara HSBC Life Insurance Company Limited", "filings": filings}).json()
        self.assertEqual({(r["agency"], r["grade"], r["instrument"], r["read"]) for r in got["current"]},
                         {("CRISIL", "AA+", i, "browser") for i in ("Bonds", "Non-convertible debentures")},
                         "the letter's instruments, read in the browser")

    def test_which_links_are_opened(self):
        for url in (CANARA, "https://nsearchives.nseindia.in/corporate/SALASAR_27112026171830_Intimation_Revision_CreditRating.pdf",
                    "https://www.bseindia.com/xml-data/corpfiling/AttachLive/72425bdb-1631-40de-8c2b-9167b81f8ede.pdf",
                    "https://www.bseindia.com/xml-data/corpfiling/AttachHis/72425bdb-1631-40de-8c2b-9167b81f8ede.pdf"):
            self.assertTrue(R.letter_link(url), url)
            self.assertFalse(sources.site_api(url), "a published archive file, not a website's data interface: NotPublished doesn't apply")
        for url in ("https://www.nseindia.in/api/corporate-announcements?symbol=TCS", "https://api.bseindia.com/BseIndiaAPI/api/x.pdf",
                    "http://nsearchives.nseindia.in/corporate/a.pdf", "https://nsearchives.nseindia.in/corporate/a.xml",
                    "https://www.bseindia.com/corporates/ann.html", "https://www.bseindia.com/xml-data/corpfiling/../../api/a.pdf",
                    "https://nsearchives.nseindia.in/a.pdf?x=1", "https://nsearchives.nseindia.in:8443/a.pdf", "https://example.com/a.pdf",
                    "https://www.nseindia.in/corporate/a.pdf", "javascript:alert(1)//.pdf", None):
            self.assertFalse(R.letter_link(url), url)
        self.assertEqual(TestClient(demo_server.app).post("/api/company/ratings/pdf", json={"url": "https://example.com/a.pdf"}).status_code, 422)
        self.assertEqual(TestClient(server.app).post("/api/company/ratings/read", json={"filings": [
            {"date": "2026-12-01", "source": "NSE", "url": "javascript:alert(1)"}]}).status_code, 422, "a link shown on the page")

    def test_pass_through_size_cap_and_limit(self):
        fake = PassThrough()
        server.nse = server.bse = lambda root=None: fake
        os.environ["RATINGS_PDF_LIMIT"] = "1"
        try:
            c = TestClient(demo_server.app, headers={"x-forwarded-for": "203.0.113.92"})
            r = c.post("/api/company/ratings/pdf", json={"url": CANARA})
            codes = [c.post("/api/company/ratings/pdf", json={"url": u}).status_code for u in ("https://example.com/a.pdf", CANARA)]
        finally:
            del os.environ["RATINGS_PDF_LIMIT"]
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "application/pdf", b"%PDF-1.7 letter"))
        self.assertEqual(fake.asked, [(CANARA, R.PASS_MAX)], "fetched with the size cap")
        self.assertEqual(codes, [422, 429], "a refused link doesn't count; the second letter is over the limit")
        server.nse = server.bse = lambda root=None: PassThrough(b"<html>blocked</html>")
        self.assertEqual(TestClient(server.app).post("/api/company/ratings/pdf", json={"url": CANARA}).status_code, 502)

    def test_real_client_caps_and_never_keeps(self):
        class Answer:
            headers = {}

            def __init__(self, size):
                self.size = size

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return (b"%PDF-" + b"x" * self.size)[:n]

            def geturl(self):
                return CANARA
        with tempfile.TemporaryDirectory() as d:
            c = sources.Client(Path(d), gap=0)
            c.warm = True
            c.opener = type("Opener", (), {"open": lambda self, req, timeout=None: Answer(size)})()
            size = 100
            self.assertTrue(R.letter_file(c, CANARA, limit=1000).startswith(b"%PDF-"))
            size = 2000
            with self.assertRaises(sources.Offline) as e:
                R.letter_file(c, CANARA, limit=1000)
            self.assertIn("wasn't downloaded", str(e.exception))
            self.assertEqual(list(Path(d).iterdir()), [], "nothing kept")


class Today(unittest.TestCase):
    def test_rating_filings_tagged_and_first(self):
        class Feeds:
            def get(self, url, *a, **k):
                if url not in FakeNSE.FEEDS:
                    raise sources.Offline("Not in the test.")
                return (FIX / FakeNSE.FEEDS[url]).read_bytes(), 0.0
        t = feeds.today(Feeds(), Feeds(), Feeds(), [{"name": "Lupin Limited"}, {"name": "Canara HSBC Life Insurance Company Limited"}])
        ann = t["announcements"]
        self.assertEqual([a["rating"] for a in ann], sorted((a["rating"] for a in ann), reverse=True), "rating filings first")
        self.assertTrue(ann[0]["rating"] and "Canara" in ann[0]["company"])
        self.assertFalse(next(a for a in ann if "Lupin" in a["company"])["rating"], "CDP's climate 'A' rating is not a credit rating")


if __name__ == "__main__":
    unittest.main()
