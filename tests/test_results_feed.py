"""Update a model from results just filed (NSE's integrated-filing feed, backend/feeds.py; server.feed_filing and
with_filing): the feed read like the other topic feeds, the strict check on the link a browser sends back, the XBRL file
read like an upload and its quarter or year added to the model, then the same /api/track/apply as Check for new
results. Offline: the feed of 5 Dec 2026 and three of its files, trimmed to the lines the reader uses (Prostarm Info
Systems, Ind AS, consolidated quarter; Hoac Foods, the older non-Ind AS format; Victory Electric Vehicles, a half year),
and two lenders' FY2026 standalone filings from NSE's archive, trimmed the same way (HDFC Bank, Bajaj Finance). A lender's
quarters: NSE's integrated-format quarter filings, trimmed to the lines read plus two segment facts (HDFC Bank Jun, Sep
and Dec 2025 standalone and Dec 2025 consolidated; ICICI Bank Sep and Dec 2025; Bajaj Finance Jun, Sep and Dec 2025;
Kotak Mahindra Bank Jun 2026), each holding the quarter and the year to date.
Run: uv run python -m tests.test_results_feed"""
import re
import shutil
import tempfile
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import feeds, lender, model, server, sources
from tests.test_model import BANK_DATES, BANK_QUARTERS, bank_company, bank_quarter, bank_rows, bank_xml, filing_facts, filing_xml, _year_start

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

    def fetch(self, url, limit, headers=None, meta=None):
        """A ranged request, answered as the .in archive host does (206 and Content-Range); whole=True: as the .com
        host does (the whole file, no Content-Range)."""
        self.ranges = getattr(self, "ranges", []) + [(url, headers["Range"])]
        data, _ = self.get(url.replace(".nseindia.in/", ".nseindia.com/"))
        if getattr(self, "whole", False):
            return data
        a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"]).groups())
        meta["range"] = f"bytes {a}-{min(b, len(data) - 1)}/{len(data)}"
        return data[a:b + 1]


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

    def test_group_or_company_only(self):
        """Each item says whether it is the group's (consolidated) or the company's own (standalone) results, read from
        the start of its file in parts (here 2 KB, so the fact is a few parts in), on the .in host that answers ranges.
        Real files: Prostarm (consolidated), Victory (standalone), Hoac (the older non-Ind AS format, consolidated), and
        HDFC Bank's two Dec 2025 filings, one of each."""
        patch.object(feeds, "_BASIS", {}).start()
        self.addCleanup(patch.stopall)
        patch.object(feeds, "BASIS_PART", 2048).start()
        for name, want in ((PROSTARM, True), (VICTORY, False), (HOAC, True), (XBRL + "HDFCBANK_Dec2025_consolidated.xml", True),
                           (XBRL + "HDFCBANK_Dec2025_standalone.xml", False)):
            a = Archive()
            self.assertEqual(feeds.basis(a, name), want, name)
            self.assertTrue(all(u.startswith("https://nsearchives.nseindia.in/corporate/xbrl/") for u, _ in a.ranges))
            self.assertEqual([r for _, r in a.ranges][:2], ["bytes=0-2047", "bytes=2048-4095"][:len(a.ranges)])
            self.assertLessEqual(len(a.ranges), feeds.BASIS_PARTS)
            a.ranges = []
            self.assertEqual(feeds.basis(a, name), want)
            self.assertEqual(a.ranges, [], "remembered: never asked again")
        feeds._BASIS.clear()
        whole = Archive()
        whole.whole = True  # a host that ignores the Range and sends the whole file
        self.assertIs(feeds.basis(whole, PROSTARM), True)
        self.assertEqual(len(whole.ranges), 1)
        gone = XBRL + "INTEGRATED_FILING_INDAS_1763057_03122026122808_WEB.xml"  # not saved here: NSE "doesn't have it"
        self.assertIsNone(feeds.basis(Archive(), gone))
        self.assertNotIn(gone, feeds._BASIS, "a failed read is tried again next time")
        self.assertIsNone(feeds.basis(Archive(), "https://evil.example/corporate/xbrl/A_1.xml"))
        items, _ = feeds.results_of(Archive(), {"symbol": "PROSTARM", "name": "Prostarm Info Systems Ltd"})
        self.assertEqual([i["consolidated"] for i in items], [True, None])
        a = Archive()  # Today in your companies: the other feeds aren't saved here, so only these two come
        filed = feeds.today(a, a, a, [{"name": "Prostarm Info Systems Ltd"}], now=datetime(2026, 12, 5))["filings"]
        self.assertEqual([(f["topic"], f.get("consolidated")) for f in filed], [("integrated", True), ("integrated", None)])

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


def lender_filing(name):
    """A trimmed real lender filing in fixtures/results_feed, read like an upload."""
    return model.parse_xbrl((F / "results_feed" / f"{name}.xml").read_bytes())


def lender_model():
    """The synthetic bank (lender, standalone) with FY2025 its last year and no quarters, as JSON."""
    full = server.Company.model_validate({**bank_company(), "source": {"basis": "standalone"}}).model_dump(mode="json")
    return {**full, "dates": full["dates"][:-1], "hist": full["hist"][:-1],
            "market": {**full["market"], "price_hist": [None] * 4, "shares_hist": [None] * 4}}


class LenderQuarters(unittest.TestCase):
    """A bank's or NBFC's quarter read from its own results filing: the quarter's context (not the year to date), the
    lender lines (NII, provisions, not revenue), asset quality and capital at the quarter end where filed."""
    WANT = {  # filing: (period start, end, lender lines as read). Q1 and Q3 file no balance sheet; Q2 does
        "HDFCBANK_Dec2025_standalone": ("2025-10-01", "2025-12-31", {
            "int_earned": 76751.16, "nii": 32615.0, "provisions": 2837.86, "ppop": 27097.8, "pat": 18653.75,
            "gnpa_pct": 0.0124, "nnpa_pct": 0.0042, "cet1": 0.1987, "advances": None}),
        "HDFCBANK_Sep2025_standalone": ("2025-07-01", "2025-09-30", {
            "pat": 18641.28, "advances": 2746359.78, "deposits": 2801788.77, "total_assets": 4003008.37}),
        "ICICIBANK_Sep2025_standalone": ("2025-07-01", "2025-09-30", {
            "nii": 21529.46, "provisions": 914.11, "pat": 12358.89, "advances": 1408456.43, "total_assets": 2136270.54,
            "gnpa_pct": 0.0158, "cet1": 0.1511}),
        "ICICIBANK_Dec2025_standalone": ("2025-10-01", "2025-12-31", {"pat": 11317.86, "gnpa_pct": 0.0153}),
        # an NBFC: finance costs as interest expended, fee income inside revenue, no asset quality or capital filed
        "BAJFINANCE_Dec2025_standalone": ("2025-10-01", "2025-12-31", {
            "int_earned": 15694.74, "int_expended": 5464.19, "nii": 10230.55, "other_income": 3539.93, "provisions": 3568.92,
            "pat": 4580.52, "gnpa_pct": None, "cet1": None}),
        "KOTAKBANK_Jun2026_standalone": ("2026-04-01", "2026-06-30", {"nii": 7928.43, "pat": 4122.96, "gnpa_pct": 0.0118}),
    }

    def test_each_quarter_on_its_own_context(self):
        for name, (start, end, want) in self.WANT.items():
            with self.subTest(name):
                f = lender_filing(name)
                self.assertEqual((f["kind"], f["period_start"], f["period_end"], f["consolidated"]), ("quarter", start, end, False))
                r = lender.quarter_row(f["facts"])
                for k, v in want.items():
                    if v is None:
                        self.assertIsNone(r[k], k)
                    else:
                        self.assertAlmostEqual(r[k], v, 2, k)
                self.assertAlmostEqual(r["pbt"] - r["tax"], r["pat"], 2, "PBT less tax is the quarter's profit")
                self.assertAlmostEqual(r["nii"] + r["other_income"] - r["opex"] - r["provisions"], r["pbt"], 6)

    def test_segment_notes_and_units(self):
        """A bank's segment note (a breakdown context) is never read as a line, and a filing in Rs lakh reads the same
        crore as one in rupees."""
        data = (F / "results_feed" / "HDFCBANK_Dec2025_standalone.xml").read_bytes()
        self.assertIn(b"SegmentRevenue", data)
        f = model.parse_xbrl(data)
        self.assertFalse([u for u in f["unmapped"] if u["tag"].startswith("Segment")])
        lakh = re.sub(rb'(unitRef="INR"[^>]*>)(-?[\d.]+)<', lambda m: m[1] + repr(float(m[2]) / 1e5).encode() + b"<", data)
        lakh = lakh.replace(b"<xbrli:measure>iso4217:INR</xbrli:measure>", b"<xbrli:measure>iso4217:INRLakh</xbrli:measure>", 1)
        self.assertNotEqual(lakh, data)
        for k, v in model.parse_xbrl(lakh)["facts"].items():
            self.assertAlmostEqual(v, f["facts"][k], 4, k)

    def test_fourth_quarter_from_the_year(self):
        """Q4 = the year less its first three quarters (as for any company); balances and ratios are the year end's.
        Each matches the quarter column of the same Q4 filing (HDFC Bank, Bajaj Finance FY2026)."""
        for bank, q4 in (("HDFCBANK", {"int_earned": 76610.02, "provisions": 2609.57, "pat": 19221.05, "gnpa_pct": 0.0115,
                                       "cet1": 0.1971, "advances": 2937166.26}),
                         ("BAJFINANCE", {"int_earned": 16203.13, "pat": 4839.50, "advances": 367225.96, "gnpa_pct": None})):
            with self.subTest(bank):
                fs = [lender_filing(f"{bank}_{n}_standalone") for n in ("Jun2025", "Sep2025", "Dec2025", "FY2026")]
                q = lender.filing_quarters(fs)
                self.assertEqual([d.date().isoformat() for d in q["dates"]], ["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"])
                for k, v in q4.items():
                    if v is None:
                        self.assertIsNone(q["rows"][k][-1], k)
                    else:
                        self.assertAlmostEqual(q["rows"][k][-1], v, 2, k)
                self.assertEqual(lender.filing_quarters(fs[1:])["dates"][-1].month, 12, "Q1 missing: no Q4 from the year")
                self.assertEqual(len(lender.filing_quarters([fs[0], fs[2], fs[3]])["dates"]), 1, "a gap ends the run")

    def test_annualised_ratios(self):
        """NIM and credit cost: the quarter x 4 over the average of the last two balance sheets (the year end, the half
        year); none without two."""
        co = server.Company.model_validate(lender_model()).model_dump()
        co["quarters"] = lender.filing_quarters([lender_filing("ICICIBANK_Sep2025_standalone"), lender_filing("ICICIBANK_Dec2025_standalone")])
        r, rows, last = lender.quarter_ratios(co), co["quarters"]["rows"], co["hist"][-1]
        avg = (last["total_assets"] + rows["total_assets"][0]) / 2
        self.assertAlmostEqual(r["nim"][1], 4 * rows["nii"][1] / avg, 12)
        self.assertAlmostEqual(r["credit_cost"][1], 4 * rows["provisions"][1] / ((last["advances"] + rows["advances"][0]) / 2), 12)
        self.assertAlmostEqual(r["cost_income"][0], rows["opex"][0] / rows["total_income"][0], 12)
        self.assertIsNone(lender.quarter_ratios({**co, "dates": [], "hist": [], "quarters": {**co["quarters"]}})["nim"][0],
                          "one balance sheet is no average")

    @unittest.skipUnless(shutil.which("soffice"), "needs LibreOffice")
    def test_excel_quarters_sheet(self):
        """The workbook's Quarters sheet on real filings: HDFC Bank's FY2026 quarters (Q4 from the year) and Bajaj
        Finance's (no asset quality filed: blank), recalculated by LibreOffice, equal Python."""
        from tests.test_model import _same_lender_quarters, recalc  # noqa: PLC0415
        base = server.Company.model_validate(lender_model()).model_dump()
        sc = {s: {k: {"start": v, "end": None} for k, v in lender.defaults(base["hist"]).items()} for s in model.SCENARIOS}
        with tempfile.TemporaryDirectory() as tmp:
            for bank in ("HDFCBANK", "BAJFINANCE"):
                with self.subTest(bank):
                    co = {**base, "quarters": lender.filing_quarters(
                        [lender_filing(f"{bank}_{n}_standalone") for n in ("Jun2025", "Sep2025", "Dec2025", "FY2026")])}
                    p = Path(tmp) / bank / "model.xlsx"
                    p.parent.mkdir()
                    p.write_bytes(lender.to_excel(co, sc, 3))
                    _same_lender_quarters(recalc(p, p.parent / "calc").parent["Quarters"], co)

    def test_scored_against_the_forecast(self):
        """The quarters of FY2026 so far against the base case's FY2026E: flows summed against FY E x quarters / 4 (no
        FY2025 quarters to make it seasonal), ratios the latest quarter's against FY E, GNPA against FY2025's year end.
        Higher provisions or credit cost read behind. Through /api/project too."""
        co = server.Company.model_validate(lender_model()).model_dump()
        fy26 = bank_rows()[-1]  # each quarter a quarter of the year the synthetic bank goes on to report
        qs = [model.parse_xbrl(bank_xml(bank_quarter(fy26), d, True, datetime(d.year, d.month - 2, 1))) for d in BANK_QUARTERS]
        co["quarters"] = lender.filing_quarters(qs)
        d = lender.defaults(co["hist"])
        proj = lender.project(co["hist"], d, 3)
        t = lender.quarter_track(co, proj)
        self.assertEqual((t["year"], t["quarter"], t["period"], t["quarters"], t["basis"]), ("FY2026", "Q3 FY2026", "9M", 3, "straight"))
        ln = {x["key"]: x for x in t["lines"]}
        for k in ("nii", "ppop", "provisions", "pat"):
            want = 0.75 * proj[0][k]
            self.assertAlmostEqual(ln[k]["need"], want, 6, k)
            self.assertAlmostEqual(ln[k]["ytd"], sum(co["quarters"]["rows"][k]), 6, k)
            self.assertAlmostEqual(ln[k]["gap"], ln[k]["ytd"] / want - 1, 12, k)
        r = lender.quarter_ratios(co)
        for k in ("nim", "credit_cost", "cost_income"):
            self.assertAlmostEqual(ln[k]["ytd"], r[k][-1], 12, k)
            self.assertAlmostEqual(ln[k]["need"], d[k], 12, k)
        self.assertEqual((ln["gnpa_pct"]["ytd"], ln["gnpa_pct"]["need"], ln["gnpa_pct"]["vs"]), (0.03, co["hist"][-1]["gnpa_pct"], "FY2025"))
        # the synthetic bank grows as the defaults say: NII and PAT on track
        self.assertEqual((ln["nii"]["status"], ln["pat"]["status"], t["status"]), ("in_line", "in_line", "in_line"))
        # a hot forecast: NII and PAT behind; double provisions in the quarters: provisions and credit cost behind
        hot = lender.quarter_track(co, lender.project(co["hist"], {**d, "nim": d["nim"] * 1.3}, 3))
        self.assertEqual(({x["key"]: x for x in hot["lines"]}["nii"]["status"], hot["status"]), ("behind", "behind"))
        bad = [model.parse_xbrl(bank_xml({**bank_quarter(fy26), "provisions": fy26["provisions"] / 2, "pbt": fy26["pbt"] / 4 - fy26["provisions"] / 4},
                                         e, True, datetime(e.year, e.month - 2, 1))) for e in BANK_QUARTERS]
        b = {x["key"]: x for x in lender.quarter_track({**co, "quarters": lender.filing_quarters(bad)}, proj)["lines"]}
        self.assertEqual((b["provisions"]["status"], b["credit_cost"]["status"]), ("behind", "behind"))
        self.assertGreater(b["provisions"]["gap"], 0.9)
        # before a quarter of the year is filed: nothing to score
        self.assertIsNone(lender.quarter_track({**co, "quarters": None}, proj))
        # /api/project answers it for a lender as for any company
        sc = {s: {k: {"start": v, "end": None} for k, v in d.items()} for s in model.SCENARIOS}
        body = {"company": server.Company.model_validate(co).model_dump(mode="json"), "scenarios": sc, "n": 3}
        got = TestClient(server.app).post("/api/project", json=body)
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.json()["quarter"]["lines"][0]["key"], "nii")
        self.assertEqual(got.json()["quarter"]["status"], "in_line")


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

    def test_a_lenders_quarters(self):
        """Two banks and an NBFC, quarter by quarter through the one-click update, then /api/track/apply as Check for
        new results does: each quarter joins the lender's quarters on the lender lines; a quarter already there, a gap,
        the consolidated filing and a non-lender's filing add nothing and say why; the year adds the fourth quarter."""
        start = lender_model()

        def update(name, co):
            url = XBRL + f"{name}.xml"
            arch = Archive({url: (F / "results_feed" / f"{name}.xml").read_bytes()})
            r = self.post(server.app, arch, "/api/results/filing", {"url": url, "company": co})
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()

        for bank, names in (("HDFCBANK", ("Jun2025", "Sep2025", "Dec2025")), ("ICICIBANK", ("Sep2025", "Dec2025")),
                            ("BAJFINANCE", ("Jun2025", "Sep2025", "Dec2025"))):
            with self.subTest(bank):
                co, before = start, None
                for n in names:
                    got = update(f"{bank}_{n}_standalone", co)
                    self.assertIsNone(got["why"], n)
                    before, co = co, got["company"]
                q = co["quarters"]
                self.assertEqual(len(q["dates"]), len(names))
                self.assertEqual(set(q["rows"]), set(lender.Q_KEYS), "the lender's own lines")
                self.assertEqual(co["hist"], start["hist"], "a quarter never changes the years")
                why = update(f"{bank}_Dec2025_standalone", co)["why"]
                self.assertIn("already has the quarter to Dec 2025", why)
                doc = server.ModelDoc.model_validate({"company": before, "n": 5, "active": "base", "version": 6,
                                                      "scenarios": {s: {} for s in model.SCENARIOS}}).model_dump(mode="json")
                d = TestClient(server.app).post("/api/track/apply", json={"doc": doc, "company": co}).json()
                self.assertEqual((d["quarter"], d["years"]), ("2025-12-31", []))
                self.assertEqual(d["doc"]["company"]["quarters"]["rows"]["pat"], q["rows"]["pat"])
                self.assertEqual(d["doc"]["company"]["source"]["quarter_added"]["end"], "2025-12-31")
                if bank != "ICICIBANK":  # the year: its row and the fourth quarter
                    y = update(f"{bank}_FY2026_standalone", co)
                    self.assertIsNone(y["why"])
                    self.assertEqual((y["company"]["dates"][-1][:10], y["company"]["quarters"]["dates"][-1][:10]), ("2026-03-31", "2026-03-31"))
                    self.assertAlmostEqual(y["company"]["quarters"]["rows"]["pat"][-1],
                                           y["company"]["hist"][-1]["pat"] - sum(q["rows"]["pat"]), 4)
                    p = TestClient(server.app).post("/api/company", json={"company": y["company"]})
                    self.assertEqual(p.status_code, 200, p.text)
                    pq = p.json()  # the dashboard shows the quarters, with the annualised NIM where two balance sheets are known
                    self.assertEqual(pq["company"]["quarters"], y["company"]["quarters"])
                    self.assertTrue(all(x is not None for x in pq["q_ratios"]["nim"][1:]), pq["q_ratios"])
        hdfc = update("HDFCBANK_Jun2025_standalone", start)["company"]
        self.assertIn("would leave a gap", update("HDFCBANK_Dec2025_standalone", hdfc)["why"])
        why = update("HDFCBANK_Dec2025_consolidated", hdfc)["why"]
        self.assertIn("consolidated filing and the model uses standalone", why)
        a = Archive()
        r = self.post(server.app, a, "/api/results/filing", {"url": PROSTARM, "company": {**start, "source": None}}).json()
        self.assertIn("no interest earned", r["why"])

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
