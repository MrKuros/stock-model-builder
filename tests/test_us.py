"""US companies (sec.py) on the SEC's own files kept as fixtures, trimmed to the concepts and periods read: Apple
(software and devices, a 52/53-week year ending late September), Microsoft (software, June year end), Walmart
(retailer, January year end), Caterpillar (industrial, current debt filed under its own tag) and Rivian (a loss-maker
with two share classes), plus JPMorgan's company file (a bank: refused). The rules, the endpoints with the network
refused, the User-Agent setting and the $ million labels. Run: .venv/bin/python -m tests.test_us"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

from backend import model, sec, server, sources, yahoo

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "us"
CIK = {"aapl": 320193, "msft": 789019, "wmt": 104169, "cat": 18230, "rivn": 1874178, "jpm": 19617}
REFUSED = sources.Offline("The SEC didn’t answer in time.")


def facts(n):
    return json.loads((FIX / f"{n}_facts.json").read_text())


def build(n):
    annual, quarter = sec.filings(facts(n))
    co, skipped = model.from_filings(n, annual, quarter + annual, {"price": 100.0, "shares": 1.0})
    return annual, co, skipped


def local_mode(test):
    """The local app, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def kept(root):
    """The SEC client of library `root`, its cache holding the fixtures."""
    c = server.sec_client(root)
    files = [(sec.TICKERS, "company_tickers.json")]
    for n, cik in CIK.items():
        files.append((sec.SUBMISSIONS.format(cik), f"{n}_submissions.json"))
        if n != "jpm":
            files.append((sec.FACTS.format(cik), f"{n}_facts.json"))
    for url, src in files:
        p = c.path(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((FIX / src).read_bytes())
    return c


class Rules(unittest.TestCase):
    def test_apple_years_quarters_and_lines(self):
        annual, co, _ = build("aapl")
        self.assertEqual(model.labels(co["dates"])[-3:], ["FY2024", "FY2025", "FY2026"])
        self.assertEqual(annual[0]["date"], "2026-09-26", "the 53-week year's own end is kept")
        self.assertEqual(annual[0]["period_end"], "2026-09-30", "dated at the nearest month end")
        h = co["hist"][-1]
        self.assertEqual((h["revenue"], h["pat"], h["pbt"], h["tax"]), (478834.0, 132175.0, 159237.0, 27062.0))
        self.assertEqual(h["cogs"], 245232.0, "cost of revenue is COGS")
        self.assertAlmostEqual(h["other_income"], 1174.0, msg="PBT less operating income (no interest line filed)")
        self.assertAlmostEqual(h["ebitda"], 158063.0 + 13423.0, msg="operating income + D&A")
        self.assertAlmostEqual(h["borrowings"], 68208 + 9906 + 1997 + 756 + 700,
                               msg="long-term + current part + commercial paper + finance leases")
        self.assertAlmostEqual(h["share_cap"] + h["reserves"], 112093.0, msg="owners' equity")
        self.assertAlmostEqual(h["investments"], 20417 + 80213.0, msg="marketable securities, current and not")
        self.assertEqual(co["hist"][0]["revenue"], 229234.0, "FY2017 from SalesRevenueNet (the concept changed in 2018)")
        q = co["quarters"]
        self.assertEqual(q["dates"][-1].date().isoformat(), "2026-09-30")
        self.assertAlmostEqual(q["rows"]["sales"][-1], 478834 - 143756 - 111184 - 109417,
                               msg="the fourth quarter is the year less the first three")
        self.assertTrue(all(v is not None for v in q["rows"]["op_profit"]), "interest not filed counts as 0, so EBITDA reads")
        self.assertAlmostEqual(q["rows"]["depreciation"][-2], 3320.0, msg="a quarter's D&A from year-to-date cash flows")

    def test_microsoft_june_year(self):
        annual, co, _ = build("msft")
        self.assertEqual(annual[0]["period_end"], "2026-06-30")
        h = co["hist"][-1]
        self.assertEqual((h["revenue"], h["interest"]), (331839.0, 3051.0), "InterestExpenseNonoperating after InterestExpense ended")
        self.assertAlmostEqual(h["investments"], 55908 + 36348.0, msg="equity-method stakes sit inside long-term investments")
        self.assertEqual(annual[0]["facts"]["purchase_ppe"], -115948.0)

    def test_walmart_january_year_and_minorities(self):
        annual, co, _ = build("wmt")
        self.assertEqual(model.labels(co["dates"])[-1], "FY2026", "the year to 31 Jan 2026 is Walmart's fiscal 2026")
        h = co["hist"][-1]
        self.assertEqual((h["revenue"], h["pat"]), (713163.0, 21893.0), "total revenues (membership income too); owners' profit")
        self.assertAlmostEqual(h["share_cap"] + h["reserves"], 99617.0, msg="owners' equity; minorities sit in other liabilities")
        self.assertAlmostEqual(h["borrowings"], 34624 + 3542 + 6596 + 5905 + 856)

    def test_caterpillar_current_debt_from_the_debt_note(self):
        annual, co, _ = build("cat")
        self.assertEqual(model.labels(co["dates"])[-1], "FY2025", "no FY2026 10-K filed yet")
        h = co["hist"][-1]
        self.assertAlmostEqual(h["borrowings"], 30696 + 7120 + 5514,
                               msg="its own tag for current long-term debt: the principal due in 12 months instead")
        self.assertEqual(h["pat"], 8884.0, "profit to common shareholders when NetIncomeLoss isn't filed")
        self.assertAlmostEqual(h["share_cap"] + h["reserves"], 21318.0, msg="total equity less minorities (none)")

    def test_rivian_loss_maker(self):
        annual, co, skipped = build("rivn")
        h = co["hist"][-1]
        self.assertEqual((h["revenue"], h["pat"]), (5387.0, -3646.0))
        self.assertLess(h["ebitda"], 0)
        self.assertAlmostEqual(h["share_cap"] + h["reserves"], 4594 - 28.0, msg="total equity less minorities")
        self.assertEqual(h["net_block"], 5119.0, "PP&E with finance-lease assets once the plain PP&E tag stops")
        self.assertEqual(skipped, [{"year": "FY2019", "why": "the filing has no balance sheet or profit lines"}])
        self.assertEqual([r["year"] for r in model.pl_only(annual, co["dates"])], ["FY2019"])
        n, _, how = sec.shares(facts("rivn"))
        self.assertEqual((round(n), how), (1341, "diluted weighted average of the latest period"),
                         "two share classes: no single cover-page count")

    def test_shares_from_the_cover_page(self):
        n, on, how = sec.shares(facts("aapl"))
        self.assertEqual((round(n, 3), on, how), (14532.182, "2026-10-23", "cover page of the latest report"))

    def test_bank_codes_and_tickers(self):
        self.assertTrue(sec.lender_sic("6021") and sec.lender_sic(6311) and not sec.lender_sic("7372"))
        self.assertEqual(sec.ticker(" brk-b "), "BRK-B")
        self.assertEqual(sec.ticker("320193"), "320193")
        for bad in ("", "AAPL/../x", "TOO-LONG-TICKER", "a b"):
            with self.assertRaises(ValueError):
                sec.ticker(bad)

    def test_labels(self):
        self.assertEqual(sec.usd_text("Rs 1,64,177 cr of revenue (Rs crore); CMP Rs 2,345.50"),
                         "$164,177 m of revenue ($ million); CMP $2,345.50")
        self.assertEqual(sec.usd_text("Net debt / EBITDA 2.1x; 12,345 shares"), "Net debt / EBITDA 2.1x; 12,345 shares")


class UserAgent(unittest.TestCase):
    def test_setting_or_plain_name_never_a_contact_of_ours(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {sec.UA_ENV: ""}):
            self.assertEqual(sec.Client(Path(t)).api["User-Agent"], sec.APP_UA)
            self.assertNotIn("@", sec.APP_UA)
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {sec.UA_ENV: "My Research me@example.com"}):
            self.assertEqual(sec.Client(Path(t)).api["User-Agent"], "My Research me@example.com")

    def test_refusal_says_how_to_set_it(self):
        with tempfile.TemporaryDirectory() as t:
            c = sec.Client(Path(t))
            why = c._why(urllib.error.HTTPError(sec.TICKERS, 403, "Forbidden", {}, None))
        self.assertIn("SEC_USER_AGENT", why)
        self.assertIn(".env", why)
        self.assertIn("Vercel", why)

    def test_hosts(self):
        self.assertTrue(sources.allowed(sec.FACTS.format(1), sec.HOSTS))
        self.assertFalse(sources.allowed("https://example.com/x.json", sec.HOSTS))


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for p in (patch.object(server, "MODELS", self.root), patch.object(sources.Client, "fetch", side_effect=REFUSED),
                  patch.object(yahoo, "quote", return_value={"price": 250.0, "as_of": "2026-12-04"}),
                  patch.dict("backend.pdf_ai._calls", clear=True)):
            p.start()
            self.addCleanup(p.stop)
        kept(self.root)
        self.client = TestClient(server.app)

    def tearDown(self):
        server._clients.pop((self.root, "sec"), None)
        self.temp.cleanup()

    def fetch(self, sym, app=None, **kw):
        r = (app or self.client).post("/api/us/fetch", json={"symbol": sym, **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(x) for x in r.text.splitlines() if x.strip()]

    def test_five_companies_build_and_project(self):
        for sym in ("AAPL", "MSFT", "WMT", "CAT", "RIVN"):
            ev = self.fetch(sym)
            self.assertFalse([e for e in ev if "error" in e], (sym, ev))
            p = next(e["company"] for e in ev if "company" in e)
            c = p["company"]
            self.assertEqual(c["currency"], "USD")
            self.assertEqual((c["source"]["exchange"], c["source"]["ticker"], c["source"]["symbol"]), ("SEC", sym, ""))
            self.assertEqual(c["market"]["price"], 250.0)
            self.assertTrue(c["source"]["documents"][0]["url"].startswith("https://www.sec.gov/Archives/edgar/data/"))
            self.assertTrue(all(f["kind"] == "annual" for f in p["fetched"]["filings"]))
            doc = {"company": c, "scenarios": {s: {k: {"start": v} for k, v in p["defaults"].items()} for s in model.SCENARIOS},
                   "n": 5, "filings": p["fetched"]["filings"]}
            r = self.client.post("/api/project", json=doc)
            self.assertEqual(r.status_code, 200, (sym, r.text[:300]))
            base = r.json()["valuation"]["scenarios"]["base"]
            if sym == "RIVN":  # still burning cash in the last forecast year: the engine says so instead of a value
                self.assertIn("negative", base["error"])
            else:
                self.assertGreater(base["per_share"], 0, sym)
        h = next(e["company"] for e in self.fetch("AAPL") if "company" in e)["hist"][-1]
        self.assertEqual(h["payables"], 82252.0, "the 10-K's trade payables split out of other liabilities")
        self.assertEqual(h["capex"], 9041.0, "capex from the cash flow")

    def test_cik_typed_needs_no_list(self):
        server.sec_client(self.root).path(sec.TICKERS).unlink()
        ev = self.fetch("320193")
        self.assertEqual(next(e["company"] for e in ev if "company" in e)["company"]["source"]["ticker"], "AAPL")

    def test_bank_refused_plainly(self):
        ev = self.fetch("JPM")
        self.assertIn("US banks, lenders and insurers aren’t supported", ev[-1]["error"])
        self.assertTrue(ev[-1]["final"])

    def test_unknown_ticker_and_refresh_needs_the_sec(self):
        self.assertIn("no listed company with the ticker ZZZZ", self.fetch("ZZZZ")[-1]["error"])
        ev = self.fetch("AAPL", fresh=True)
        self.assertIn("didn’t answer", ev[-1]["error"], "Refresh never passes off a kept copy as the SEC's answer")
        self.assertEqual(self.client.post("/api/us/fetch", json={"symbol": "../etc"}).status_code, 422)

    def test_export_reads_dollars(self):
        p = next(e["company"] for e in self.fetch("MSFT") if "company" in e)
        doc = {"company": p["company"], "scenarios": {s: {k: {"start": v} for k, v in p["defaults"].items()} for s in model.SCENARIOS},
               "n": 5, "filings": p["fetched"]["filings"]}
        r = self.client.post("/api/export", json=doc)
        self.assertEqual(r.status_code, 200, r.text[:300])
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        text = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
        self.assertFalse([t for t in text if "Rs" in t.split() or "crore" in t], "no rupee labels left")
        self.assertTrue(any("$" in t for t in text))

    def test_saved_doc_keeps_the_currency(self):
        p = next(e["company"] for e in self.fetch("WMT") if "company" in e)
        self.assertEqual(server.Company(**p["company"]).model_dump()["currency"], "USD")
        p2 = server._company_payload({**server.Company(**p["company"]).model_dump()})
        self.assertEqual(p2["company"]["currency"], "USD")
        india = server.Company(**{**p["company"], "currency": None}).model_dump()
        self.assertNotIn("currency", india, "an Indian company saves exactly as before")

    def test_hosted(self):
        demo = TestClient(demo_server.app)
        with patch.object(server, "CACHE_HOME", None):
            ev = self.fetch("AAPL", app=demo)
        self.assertTrue(any("company" in e for e in ev), ev[-1])
        self.assertEqual(demo.post("/api/us/price", json={"symbol": "AAPL"}).json()["price"], 250.0)


if __name__ == "__main__":
    unittest.main()
