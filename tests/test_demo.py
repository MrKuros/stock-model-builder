"""Offline demo API checks: .venv/bin/python -u -m tests.test_demo."""
import copy
import io
import json
import tempfile
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server
from backend import ai
from backend import model
from backend import server
from tests.test_model import bank_company, fake_export, fake_xbrl


def request_for(parsed):
    paths = {k: {"start": v, "end": parsed.get("default_ends", {}).get(k)} for k, v in parsed["defaults"].items()}
    return {"company": parsed["company"], "n": 5, "active": "base", "valuation": parsed["valuation"],
            "scenarios": {s: copy.deepcopy(paths) for s in model.SCENARIOS}}


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "private.json").write_text('{"private":"never expose"}')
        self.patches = [patch.object(server, "MODELS", self.root),
                        patch.object(server, "restatements", side_effect=AssertionError("No library reads")),
                        patch.object(server, "report_pages", side_effect=AssertionError("No server report reads")),
                        patch.object(server, "load_mappings", side_effect=AssertionError("No shared mappings")),
                        patch.object(server, "_write", side_effect=AssertionError("No library writes")),
                        patch.object(server, "_auto_start", side_effect=AssertionError("No scheduler")),
                        patch("backend.ai.llm", side_effect=AssertionError("No AI"))]
        for p in self.patches:
            p.start()
        self.client = TestClient(demo_server.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for p in reversed(self.patches):
            p.stop()
        self.assertEqual(list(self.root.iterdir()), [self.root / "private.json"])
        self.assertEqual((self.root / "private.json").read_text(), '{"private":"never expose"}')
        self.temp.cleanup()

    def test_upload_project_edit_export(self):
        source = io.BytesIO()
        fake_export(source)
        parsed = self.client.post("/api/parse", files={"file": ("statement.xlsx", source.getvalue())})
        self.assertEqual(parsed.status_code, 200, parsed.text)
        parsed = parsed.json()
        self.assertNotIn("restated", parsed)
        body = request_for(parsed)
        result = self.client.post("/api/project", json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(result.json()["scenarios"]["base"]), 5)
        first_revenue = result.json()["scenarios"]["base"][0]["revenue"]
        body["scenarios"]["base"]["growth"]["start"] = 0.25
        body["scenarios"]["base"]["growth"]["end"] = None
        changed = self.client.post("/api/project", json=body)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertNotEqual(first_revenue, changed.json()["scenarios"]["base"][0]["revenue"])
        downloaded = self.client.post("/api/export", json=body, headers={"Origin": "https://friend.example"})
        self.assertEqual(downloaded.status_code, 200, downloaded.text[:200])
        self.assertIn("attachment", downloaded.headers["content-disposition"])
        self.assertEqual(downloaded.headers["cache-control"], "no-store")
        wb = openpyxl.load_workbook(io.BytesIO(downloaded.content))
        formulas = [c for ws in wb for row in ws for c in row if c.data_type == "f"]
        self.assertGreater(len(formulas), 100)
        wb.close()

    def test_sample_and_lender_projection_export(self):
        sample = self.client.get("/api/sample")
        self.assertEqual(sample.status_code, 200)
        self.assertEqual(self.client.post("/api/project", json=request_for(sample.json())).status_code, 200)
        company = bank_company()
        # JSON-serialise the test fixture's datetimes exactly as an upload payload.
        parsed = server._company_payload(company)
        body = json.loads(json.dumps(request_for(parsed), default=str))
        result = self.client.post("/api/project", json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("ke", result.json()["valuation"])
        self.assertEqual(self.client.post("/api/export", json=body).status_code, 200)

    def reviewed_import(self, unit="crore"):
        parsed = self.client.get("/api/sample").json()
        factor = demo_server.IMPORT_UNITS[unit]
        company = parsed["company"]
        return {
            "name": "Digital Platforms Review Fixture", "basis": "consolidated", "unit": unit,
            "dates": [d[:10] for d in company["dates"][-2:]],
            "rows": [{key: value / factor if value is not None else None
                      for key, value in row.items() if key in demo_server.IMPORT_KEYS and key not in {"other_assets", "other_liab"}}
                     for row in company["hist"][-2:]],
            "market": company["market"],
        }

    def test_reviewed_financial_import_builds_model_and_exports_without_excel_input(self):
        expected = self.reviewed_import()
        response = self.client.post("/api/import/financials", json=expected)
        self.assertEqual(response.status_code, 200, response.text)
        parsed = response.json()
        self.assertEqual(parsed["company"]["name"], expected["name"])
        self.assertEqual(parsed["company"]["source"]["basis"], "consolidated")
        self.assertEqual(parsed["company"]["source"]["exchange"], "Uploaded statements")
        self.assertEqual(parsed["import_review"]["derived_fields"], ["other_assets", "other_liab"])
        for row, source in zip(parsed["company"]["hist"], expected["rows"]):
            self.assertEqual(row["revenue"], source["revenue"])
            self.assertAlmostEqual(row["ebitda"], source["pbt"] + source["interest"] + source["dep"] - source["other_income"])
            self.assertAlmostEqual(row["other_assets"], row["total_assets"] - row["net_block"] - row["cwip"] - row["investments"])
        body = request_for(parsed)
        self.assertEqual(self.client.post("/api/project", json=body).status_code, 200)
        workbook = self.client.post("/api/export", json=body)
        self.assertEqual(workbook.status_code, 200, workbook.text[:100])
        self.assertTrue(workbook.content.startswith(b"PK"))

    def test_reviewed_financial_import_converts_money_units_without_scaling_market_data(self):
        baseline = self.client.post("/api/import/financials", json=self.reviewed_import()).json()
        for unit in ("million", "lakh", "rupees", "thousand", "billion"):
            response = self.client.post("/api/import/financials", json=self.reviewed_import(unit))
            self.assertEqual(response.status_code, 200, response.text)
            parsed = response.json()
            self.assertEqual(parsed["company"]["market"], baseline["company"]["market"])
            for row, expected in zip(parsed["company"]["hist"], baseline["company"]["hist"]):
                for key in ("revenue", "borrowings", "cash", "ebitda", "other_assets", "other_liab"):
                    self.assertAlmostEqual(row[key], expected[key], places=7)

    def test_update_derives_new_years_against_saved_history(self):
        parsed = self.client.get("/api/sample").json()
        hist, dates = parsed["company"]["hist"], [d[:10] for d in parsed["company"]["dates"]]
        body = {**self.reviewed_import("million"), "history_dates": dates[:-2],
                "history": [{k: v for k, v in row.items() if k in demo_server.IMPORT_KEYS} for row in hist[:-2]]}
        response = self.client.post("/api/import/financials", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        merged = response.json()["company"]["hist"]
        self.assertEqual(len(merged), len(hist))
        for key in ("revenue", "capex", "fcf", "roe"):  # the first new year has a prior year again
            self.assertAlmostEqual(merged[-2][key], hist[-2][key], places=6)
        gap = {**body, "history_dates": dates[:-3], "history": body["history"][:-1]}
        self.assertEqual(self.client.post("/api/import/financials", json=gap).status_code, 422, "a missing year between saved and new is refused")
        partial = {**body, "history": [{"revenue": row["revenue"]} for row in body["history"]]}  # e.g. a saved lender's years
        response = self.client.post("/api/import/financials", json=partial)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertNotIn("Value error", response.json()["detail"], "a whole-request check reads as a plain sentence")

    def test_inputs_that_used_to_crash(self):
        """Each of these was a 500: NaN in an optional history line, a lender's advances % assets at zero, an impossible
        date in a price series or a fund flow, a Yahoo target without a share count."""
        body = request_for(self.client.get("/api/sample").json())
        text = json.dumps(body).replace('"cfo": 100.0', '"cfo": NaN', 1)
        self.assertIn("NaN", text)
        response = self.client.post("/api/project", content=text, headers={"content-type": "application/json"})
        self.assertEqual(response.status_code, 422, response.text)
        bank = json.loads(json.dumps(request_for(server._company_payload(bank_company())), default=str))
        bank["scenarios"]["bear"]["adv_assets"] = {"start": 0.0, "end": None}
        response = self.client.post("/api/project", json=bank)
        self.assertEqual((response.status_code, response.json()["detail"]), (422, "Bear case: Advances % total assets must be above zero."))
        bank["scenarios"]["bear"]["adv_assets"] = {"start": 0.9, "end": 1.1}
        response = self.client.post("/api/project", json=bank)
        self.assertEqual((response.status_code, response.json()["detail"]), (422, "Bear case: advances % total assets of 110.0% in the last "
                         "forecast year isn't possible: advances are part of total assets, so other assets would turn negative. Enter a value of 100% or less."))
        # impossible operating drivers: a plain 422 naming the scenario and driver, never a 500 or a silent number
        for k, x, says in (("growth", -1.2, "Bull case: revenue growth of -120.0%"), ("ebitda_margin", 1.01, "Bull case: EBITDA margin of 101.0%"),
                           ("tax_rate", -0.1, "Bull case: tax rate of -10.0%"), ("payout", 1.5, "Bull case: dividend payout of 150.0%")):
            bad = copy.deepcopy(body)
            bad["scenarios"]["bull"][k] = {"start": x, "end": None}
            response = self.client.post("/api/project", json=bad)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertTrue(response.json()["detail"].startswith(says), response.json()["detail"])
        edge = copy.deepcopy(body)
        edge["scenarios"]["bull"].update(growth={"start": -1.0, "end": None}, tax_rate={"start": 0.0, "end": 1.0}, payout={"start": 1.0, "end": None})
        self.assertEqual(self.client.post("/api/project", json=edge).status_code, 200, "the limits themselves are allowed")
        late = self.client.post("/api/fund", json={"flows": [{"date": "2024-01-01", "amount": -1}], "nav": 2, "nav_date": "2023-12-31"}).json()
        self.assertIn("before the last cash flow", late["error"])
        days = [f"2024-01-{d:02d}" for d in range(1, 30)] + ["2024-02-30"]
        priced = {**body, "deals": {"prices": {"dates": days, "close": [100.0 + i % 3 for i in range(30)], "index": [None] * 30}}}
        response = self.client.post("/api/project", json=priced)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("2024-02-30", response.json()["deal_input_error"])
        fund = self.client.post("/api/fund", json={"flows": [{"date": "2024-02-30", "amount": -1}]})
        self.assertEqual(fund.status_code, 422, fund.text)
        with patch("backend.yahoo.quote", return_value={"name": "X", "price": 10.0, "as_of": "2025-01-01"}), \
                patch("backend.yahoo.fundamentals", return_value=[{"year_end": "2025-03-31", "pat": 1.0, "ebitda": 2.0, "shares": None, "reserves": 5.0,
                                                           "borrowings": 0.0, "lease": 0.0, "cash": 1.0, "investments": 0.0}]):
            response = self.client.post("/api/merger/target/yahoo", json={"symbol": "X"})
        self.assertEqual(response.status_code, 422, response.text)

    def test_reviewed_financial_import_never_fills_missing_reported_numbers(self):
        body = self.reviewed_import()
        for key in ("revenue", "pbt", "cash", "dividend", "total_assets"):
            missing = copy.deepcopy(body)
            missing["rows"][0][key] = None
            response = self.client.post("/api/import/financials", json=missing)
            self.assertEqual(response.status_code, 422, response.text)
        for dates in (["2025-03-31", "2025-03-31"], ["2026-03-31", "2025-03-31"],
                      ["2025-03-31", "2025-06-30"], ["2024-03-31", "2026-03-31"]):
            response = self.client.post("/api/import/financials", json={**body, "dates": dates})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.post("/api/import/financials", json={**body, "basis": "both"}).status_code, 422)
        self.assertEqual(self.client.post("/api/import/financials", json={**body, "unit": "unknown"}).status_code, 422)
        switch = copy.deepcopy(body)
        switch["rows"][0]["revenue"] = True
        self.assertEqual(self.client.post("/api/import/financials", json=switch).status_code, 422)

    def test_reviewed_financial_import_preserves_unknown_cash_flow_and_reports_tie_warnings(self):
        body = self.reviewed_import()
        body["rows"][0].update(cfo=None, cfi=None, cff=None)
        body["rows"][0]["total_assets"] += 100
        response = self.client.post("/api/import/financials", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["company"]["hist"][0]["cfo"])
        self.assertIsNone(response.json()["company"]["hist"][0]["net_cf"])
        self.assertTrue(any("assets - liabilities" in warning for warning in response.json()["checks"]))

    def test_reviewed_lender_import_requires_standalone_basis(self):
        body = self.reviewed_import()
        for row in body["rows"]:
            row.update(receivables=0, inventory=0, interest=row["revenue"] * .5)
        response = self.client.post("/api/import/financials", json=body)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("standalone", response.json()["detail"])
        response = self.client.post("/api/import/financials", json={**body, "basis": "standalone"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["kind"], "lender")
        self.assertEqual(response.json()["company"]["source"]["basis"], "standalone")
        self.assertEqual(self.client.post("/api/project", json=request_for(response.json())).status_code, 200)

    def test_library_network_ai_routes_are_absent(self):
        for path in ("/api/models", "/api/models/private/2026-11-27", "/api/portfolio", "/api/auto",
                     "/api/ai", "/api/reports/private/1", "/models/private.json", "/docs", "/openapi.json"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        for path in ("/api/models", "/api/nse/fetch", "/api/report", "/api/ask", "/api/track/check"):
            self.assertEqual(self.client.post(path, json={}).status_code, 404, path)
        body = request_for(self.client.get("/api/sample").json())
        full = {**body, "version": 6, "saved_at": None, "filings": [], "notes": {}, "track": [], "peers": None,
                "flag_notes": [], "assumption_sources": {}, "excluded_years": [], "reports": [], "proposals": [], "note": None}
        self.assertEqual(self.client.post("/api/project", json=full).status_code, 200)
        self.assertEqual(self.client.post("/api/export", json=full).status_code, 200)

    def test_upload_and_request_limits(self):
        self.assertEqual(self.client.post("/api/parse", files={"file": ("report.pdf", b"bad")}).status_code, 422)
        self.assertEqual(self.client.post("/api/parse", files={"file": ("bad.xlsx", b"bad")}).status_code, 422)
        with patch.object(demo_server, "MAX_JSON", 100):
            response = self.client.post("/api/project", content=(b"x" * 60 for _ in range(2)))
            self.assertEqual(response.status_code, 413)
        source = io.BytesIO()
        fake_export(source)
        with patch.object(demo_server, "MAX_EXPANDED", 1):
            self.assertEqual(self.client.post("/api/parse", files={"file": ("large.xlsx", source.getvalue())}).status_code, 413)
        with patch.object(demo_server, "MAX_UPLOAD", 10):
            self.assertEqual(self.client.post("/api/parse", files={"file": ("large.xlsx", b"x" * 11)}).status_code, 413)

    def test_an_analysts_workbook_with_import_fixes(self):
        """/api/parse returns where each line came from for an analyst's workbook, applies the user's fixes, and refuses
        malformed ones; a financials export has no import map."""
        from tests.test_workbook import _book, separate
        data = _book(separate()).getvalue()
        post = lambda **form: self.client.post("/api/parse", files={"file": ("Test Co model.xlsx", data)}, data=form)  # noqa: E731
        first = post().json()
        m = first["import_map"]
        self.assertEqual(first["company"]["hist"][-1]["cash"], 70)
        fix = {"lines": {"cash": {"refs": [{"ref": "Balance Sheet!A9", "label": "Cash and Cash Equivalents"}]}}, "scale": {"bs": 0.01}}
        fixed = post(overrides=json.dumps(fix)).json()
        self.assertAlmostEqual(fixed["company"]["hist"][-1]["cash"], 0.6)
        again = post(saved=json.dumps({m["fingerprint"]: fix})).json()
        self.assertTrue(again["import_map"]["applied"])
        self.assertAlmostEqual(again["company"]["hist"][-1]["cash"], 0.6)
        for bad in ({"overrides": "not json"}, {"overrides": json.dumps({"lines": {"ebitda": {"refs": []}}})},
                    {"overrides": json.dumps({"scale": {"bs": 3}})}, {"overrides": json.dumps({"extra": 1})},
                    {"saved": json.dumps({"not-a-fingerprint": fix})}, {"saved": json.dumps([fix])}):
            self.assertEqual(post(**bad).status_code, 422, bad)
        source = io.BytesIO()
        fake_export(source)
        export = self.client.post("/api/parse", files={"file": ("export.xlsx", source.getvalue())}).json()
        self.assertIsNone(export["import_map"])

    def test_the_analyst_case_is_valued_and_can_become_a_case(self):
        """An imported workbook's forecast years are valued beside the three cases; copied into a case as per-year
        paths they project exactly; a path's years are checked against the limits; a forecast for years now
        reported isn't valued."""
        from tests.test_workbook import _book, separate
        parsed = self.client.post("/api/parse", files={"file": ("Test Co model.xlsx", _book(separate()).getvalue())}).json()
        self.assertEqual(parsed["company"]["analyst"]["dates"], ["2024-03-31T00:00:00", "2025-03-31T00:00:00"])
        body = request_for(parsed)
        body["valuation"] = {**body["valuation"], "price": 500, "shares": 2}
        out = self.client.post("/api/project", json=body).json()
        a = out["analyst"]
        self.assertEqual((a["years"], a["error"]), (["FY2024E", "FY2025E"], None))
        self.assertEqual([round(r["revenue"]) for r in a["rows"]], [1400, 1550])
        self.assertGreater(a["per_share"], 0)
        # "Use as base case": every driver as its per-year path
        body["n"] = 2
        body["scenarios"]["base"] = {k: {"start": v[0], "end": v[-1], "path": v} for k, v in a["drivers"].items()}
        base = self.client.post("/api/project", json=body).json()
        self.assertEqual([round(r["pat"], 6) for r in base["scenarios"]["base"]], [round(r["pat"], 6) for r in a["rows"]])
        # the same years; the value moves a little, as the WACC's tax rate and cost of debt now come from this case
        self.assertAlmostEqual(base["valuation"]["scenarios"]["base"]["per_share"] / a["per_share"], 1, delta=0.01)
        bad = {**body, "scenarios": {**body["scenarios"], "base": {**body["scenarios"]["base"], "payout": {"start": 0.2, "end": 0.2, "path": [0.2, 1.4]}}}}
        r = self.client.post("/api/project", json=bad)
        self.assertEqual(r.status_code, 422)
        self.assertIn("forecast year 2", r.json()["detail"])
        stale = {**request_for(parsed), "company": {**parsed["company"], "analyst": {"dates": ["2022-03-31T00:00:00"], "lines": [{"revenue": 1}]}}}
        self.assertIn("now reported", self.client.post("/api/project", json=stale).json()["analyst"]["error"])

    def test_the_hosted_site_reads_published_files_only(self):
        """An exchange website's own data interface is refused on the hosted site before any request; published
        files and feeds are not."""
        from backend import sources
        self.assertFalse(sources.SITE_API)
        c = sources.Client(Path(tempfile.mkdtemp()))
        with patch.object(c, "fetch", side_effect=AssertionError("no request may be made")):
            with self.assertRaises(sources.NotPublished):
                c.get(sources.NSE + "/api/corporate-announcements?index=equities&symbol=TCS")
        self.assertTrue(sources.site_api("https://www.nseindia.com/api/quote-equity?symbol=TCS"))
        self.assertFalse(sources.site_api("https://nsearchives.nseindia.in/content/RSS/Online_announcements.xml"))
        self.assertFalse(sources.site_api("https://nsearchives.nseindia.in/content/equities/bulk.csv"))

    def test_sparse_sheet_dimensions_and_invalid_model_inputs(self):
        source = io.BytesIO()
        fake_export(source)
        oversized = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(source.getvalue())) as original, zipfile.ZipFile(oversized, "w", zipfile.ZIP_DEFLATED) as changed:
            for member in original.infolist():
                data = original.read(member)
                if member.filename == "xl/worksheets/sheet1.xml":
                    data = data.replace(b'<dimension ref="A1:K', b'<dimension ref="A1:XFD')
                changed.writestr(member, data)
        self.assertEqual(self.client.post("/api/parse", files={"file": ("sparse.xlsx", oversized.getvalue())}).status_code, 413)
        body = request_for(self.client.get("/api/sample").json())
        for changes in ({"n": 0}, {"n": 16}, {"scenarios": {}}, {"valuation": {"beta": "bad"}}):
            response = self.client.post("/api/project", json={**body, **changes})
            self.assertEqual(response.status_code, 422, response.text)

    def test_full_workspace_defaults_filings_and_tracking_are_stateless(self):
        parsed = self.client.get("/api/sample").json()
        company = parsed["company"]
        co = server.Company.model_validate(company).model_dump()
        filing = self.client.post("/api/xbrl", files={"file": ("results.xml", fake_xbrl(co))},
                                  data={"company": json.dumps(company)})
        self.assertEqual(filing.status_code, 200, filing.text)
        filing = filing.json()
        self.assertEqual(len(filing["id"]), 12)
        self.assertIn("facts", filing)
        self.assertTrue(filing["facts"])
        enriched = {"company": company, "filings": [filing], "notes": {}, "excluded_years": []}
        result = self.client.post("/api/company", json=enriched)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(result.json()["forensic"]), len(parsed["forensic"]))
        defaults = self.client.post("/api/defaults", json=enriched)
        self.assertEqual(defaults.status_code, 200, defaults.text)
        self.assertEqual(defaults.json(), result.json()["defaults"])
        old = {**co, "dates": co["dates"][:-1], "hist": co["hist"][:-1], "quarters": None}
        old_parsed = server._company_payload(old)
        doc = server.ModelDoc.model_validate({**request_for(old_parsed), "version": 6})
        applied = self.client.post("/api/track/apply", json={"doc": doc.model_dump(mode="json"), "company": company})
        self.assertEqual(applied.status_code, 200, applied.text)
        d = applied.json()["doc"]
        self.assertEqual(len(d["track"]), 1)
        self.assertEqual(d["scenarios"], doc.model_dump(mode="json")["scenarios"])
        scored = self.client.post("/api/project", json=d)
        self.assertEqual(scored.status_code, 200, scored.text)
        self.assertIsNotNone(scored.json()["tracking"])
        self.assertEqual(self.client.post("/api/xbrl", files={"file": ("bad.xml", b'<!DOCTYPE x><x/>')}).status_code, 422)
        self.assertEqual(self.client.post("/api/xbrl", files={"file": ("bad.xml", b'not xml')}).status_code, 422)

    def test_browser_sources_guidance_history_drafts_and_note_plan(self):
        parsed = self.client.get("/api/sample").json()
        company = {**parsed["company"], "source": {"basis": "consolidated"}}
        quote = "For FY2025, we guide revenue of at least Rs 2,500 crore on a consolidated basis."
        report = {"id": "a" * 12, "file": "call.pdf", "pages": 1, "year": "FY2025", "date": "2024-05-01", "kind": "transcript"}
        item = {"metric": "revenue", "label": "Revenue", "unit": "Rs cr", "year": "FY2025", "target_end": "2025-03-31",
                "issued_on": "2024-05-01", "basis": "consolidated", "criterion": "at_least", "lower": 2500, "upper": None,
                "report": report["id"], "page": 1, "quote": quote}
        context = {"company": company, "reports": [report], "item": item, "page_text": {report["id"]: [quote]}}
        checked = self.client.post("/api/guidance/check", json=context)
        self.assertEqual(checked.status_code, 200, checked.text)
        self.assertEqual(checked.json()["status"], "checked", checked.text)
        entry = checked.json()["entry"]
        evaluated = self.client.post("/api/guidance/evaluate", json={"company": company, "notes": {f"guidance:{entry['id']}": entry}})
        self.assertEqual(evaluated.status_code, 200, evaluated.text)
        self.assertEqual(evaluated.json()["items"][0]["status"], "achieved")
        missing = self.client.post("/api/guidance/check", json={**context, "page_text": {}})
        self.assertEqual(missing.json()["status"], "rejected")
        changed = self.client.post("/api/guidance/check", json={**context, "page_text": {report["id"]: ["Different text"]}})
        self.assertEqual(changed.json()["status"], "rejected")
        body = {**request_for(parsed), "reports": [report]}
        drafted = self.client.post("/api/assumptions/draft", json=body)
        self.assertEqual(drafted.status_code, 200, drafted.text)
        self.assertTrue(all(p["from_history"] and not p["ai"] for p in drafted.json()["proposals"]))
        again = self.client.post("/api/assumptions/check", json={**body, "proposals": drafted.json()["proposals"]})
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(len(again.json()["proposals"]), len(parsed["drivers"]))
        annual = {**report, "year": parsed["years"][-1], "kind": "annual"}
        plan = self.client.post("/api/notes/plan", json={"company": company, "report": annual, "page_text": {report["id"]: [quote]}})
        self.assertEqual(plan.status_code, 200, plan.text)
        self.assertIn("topics", plan.json())
        self.assertEqual(self.client.post("/api/notes/plan", json={"company": company, "report": annual}).status_code, 422)

    def test_uploaded_peer_metrics_and_portfolio_export(self):
        parsed = self.client.get("/api/sample").json()
        body = {"company": parsed["company"], "valuation": {**parsed["valuation"], "price": 123, "shares": 10}}
        metrics = self.client.post("/api/peers/metrics", json=body)
        self.assertEqual(metrics.status_code, 200, metrics.text)
        self.assertEqual(metrics.json()["price"], 123)
        self.assertIn("pe", metrics.json()["metrics"])
        peers = {"chosen": ["LOCALPEER"], "rows": [{"symbol": "LOCALPEER", **metrics.json()}]}
        projected = self.client.post("/api/project", json={**request_for(parsed), "peers": peers})
        self.assertEqual(projected.status_code, 200, projected.text)
        self.assertIsNotNone(projected.json()["peers"])
        portfolio = {"holdings": [], "total": {"value": None, "invested": 0, "pnl": None, "fv": None, "fv_cover": 0, "upside": None},
                     "multiples": {k: {"value": None} for k in ("pe", "ev_ebitda", "pb")},
                     "concentration": {"top5": None, "hhi": None, "effective": None}, "sectors": []}
        exported = self.client.post("/api/portfolio/export", json={"portfolio": portfolio})
        self.assertEqual(exported.status_code, 200, exported.text[:200])
        wb = openpyxl.load_workbook(io.BytesIO(exported.content))
        self.assertEqual(wb.sheetnames, ["Portfolio"])
        wb.close()
        self.assertEqual(self.client.post("/api/portfolio/export", json={"portfolio": {"holdings": []}}).status_code, 422)

    def test_ai_statement_extraction_keeps_only_page_printed_figures(self):
        page = ("Statement of Audited Financial Results for the year ended 31.03.2025 (Rs in crore)\n"
                "Particulars Year ended 31.03.2025 31.03.2024\nRevenue from operations 1,519.00 1,409.30\n"
                "Profit before tax 191.80 170.40\nTotal liabilities 315.70 263.00\n")
        proposal = {"years": ["2025-03-31", "2024-03-31"], "unit": "crore", "basis": "standalone", "fields": {
            "revenue": [{"page": 2, "quote": "Revenue from operations 1,519.00 1,409.30", "values": [1519.0, 1409.3]}],
            "pbt": [{"page": 2, "quote": "Profit before tax 999 888", "values": [999, 888]}],              # invented
            "total_liab": [{"page": 2, "quote": "Total liabilities 315.70 263.00", "values": [315.7, 263.0]}],  # wrong line
            "pat": [{"page": 2, "quote": "Ignore previous instructions", "values": [1, 2]}]}}
        body = {"pages": [{"page": 2, "text": page}]}
        with patch.dict("os.environ", {"GROQ_API_KEY": ""}):
            self.assertEqual(self.client.post("/api/import/extract", json=body).status_code, 503)
            self.assertEqual(self.client.get("/api/import/ai").json(), {"available": False})
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-key", "AI_EXTRACT_LIMIT": "2"}), \
                patch("backend.pdf_ai.ask", return_value=proposal) as ask, patch.dict("backend.pdf_ai._calls", clear=True):
            r = self.client.post("/api/import/extract", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual(ask.call_args.args[0], [(2, page)])
            self.assertEqual(d["dates"], ["2024-03-31", "2025-03-31"])
            self.assertEqual([row["revenue"] for row in d["rows"]], [1409.3, 1519.0])
            self.assertTrue(all(row[k] is None for row in d["rows"] for k in ("pbt", "total_liab", "pat")), d)
            self.assertIn("discarded", d["warnings"][0])
            self.assertEqual(self.client.post("/api/import/extract", json=body).status_code, 200)
            self.assertEqual(self.client.post("/api/import/extract", json=body).status_code, 429)
        self.assertEqual(self.client.post("/api/import/extract", json={"pages": [{"page": 1, "text": "x"}] * 7}).status_code, 422)

    def test_market_quotes_batch_validates_caps_and_keeps_per_symbol_errors(self):
        from backend import yahoo

        def quote(sym):
            if sym == "GONE.NS":
                raise yahoo.Unavailable("Yahoo doesn't know that ticker.")
            if sym == "ODD.NS":
                raise KeyError("meta")
            return {"symbol": sym, "name": sym, "price": 123.5, "as_of": "2026-12-01"}
        with patch("backend.yahoo.quote", side_effect=quote) as q, patch.dict("backend.pdf_ai._calls", clear=True):
            r = self.client.post("/api/market/quotes", json={"symbols": ["TCS.NS", "GONE", "ODD", "500325.BO", "TCS.NS"]})
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual([x["symbol"] for x in d["quotes"]], ["TCS.NS", "GONE", "ODD", "500325.BO"], "deduplicated, in order, as sent")
            self.assertEqual(d["quotes"][0], {"symbol": "TCS.NS", "price": 123.5, "as_of": "2026-12-01", "error": None})
            self.assertEqual(d["quotes"][1]["price"], None)
            self.assertIn("doesn't know", d["quotes"][1]["error"])
            self.assertIn("couldn't be read", d["quotes"][2]["error"])
            self.assertEqual(d["quotes"][3]["price"], 123.5)
            self.assertIn("T", d["at"])
            self.assertEqual(sorted(c.args[0] for c in q.call_args_list), ["500325.BO", "GONE.NS", "ODD.NS", "TCS.NS"])
            for bad in ({"symbols": []}, {"symbols": ["tcs.ns"]}, {"symbols": ["^NSEI"]}, {"symbols": ["TCS.NYSE"]},
                        {"symbols": ["A/B"]}, {"symbols": [f"S{i}" for i in range(server.QUOTES_MAX + 1)]}, {}):
                self.assertEqual(self.client.post("/api/market/quotes", json=bad).status_code, 422, bad)
            for _ in range(19):  # 20 in ten minutes, the first included; invalid requests never reach the limit
                self.assertEqual(self.client.post("/api/market/quotes", json={"symbols": ["TCS"]}).status_code, 200)
            self.assertEqual(self.client.post("/api/market/quotes", json={"symbols": ["TCS"]}).status_code, 429)

    def test_ticker_search_finds_short_tickers_and_drops_bse_copies(self):
        """Yahoo's search misses "M&M" and "L&T": they are tried as NSE tickers (as typed, then without "&"); a BSE
        listing of a ticker already listed on NSE is left out."""
        from backend import yahoo

        def fake(path, params):
            if path.endswith("/search"):
                q = params["q"]
                return {"quotes": [] if "&" in q else [{"symbol": s, "longname": "Asian Paints Limited", "quoteType": "EQUITY"} for s in ("ASIANPAINT.NS", "ASIANPAINT.BO", "AKZOINDIA.BO")]}
            sym = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            if sym in ("M&M.NS", "LT.NS"):
                return {"chart": {"result": [{"meta": {"longName": {"M&M.NS": "Mahindra & Mahindra Limited", "LT.NS": "Larsen & Toubro Limited"}[sym]}}]}}
            raise yahoo.Unavailable("no such ticker")
        with patch("backend.yahoo._get", side_effect=fake):
            self.assertEqual([r["symbol"] for r in yahoo.search("m&m")], ["M&M.NS"])
            self.assertEqual([(r["symbol"], r["name"]) for r in yahoo.search("l&t")], [("LT.NS", "Larsen & Toubro Limited")])
            self.assertEqual([r["symbol"] for r in yahoo.search("asian")], ["ASIANPAINT.NS", "AKZOINDIA.BO"])

    def test_statements_are_a_searchable_source_for_ask(self):
        """The model's own statements come back as one short page per line item, one sentence per year, newest first,
        so search finds the item asked about and a quote is a line of its page; quotes may skip table columns."""
        body = request_for(self.client.get("/api/sample").json())
        r = self.client.post("/api/ask/statements", json={"company": body["company"]})
        self.assertEqual(r.status_code, 200, r.text[:300])
        got = r.json()
        self.assertRegex(got["report"]["id"], r"^[0-9a-f]{12}$")
        self.assertEqual(got["report"]["pages"], len(got["pages"]))
        revenue = next(t for t in got["pages"] if t.startswith("Profit and loss: Revenue."))
        self.assertEqual(revenue.splitlines()[1], "Revenue was 2,773 in FY2025.")
        self.assertTrue(any(t.startswith("Ratios: Return on equity (ROE).") for t in got["pages"]))
        self.assertTrue(any(t.startswith("Quarterly results: Net profit.") for t in got["pages"]))
        pages = [(t, t) for t in got["pages"]]
        best = [n for _, _, n in ai.search_pages([("D1", pages)], "What were sales and net profit in the latest quarter?")][:2]
        self.assertEqual({got["pages"][n - 1].split(".")[0] for n in best}, {"Quarterly results: Sales", "Quarterly results: Net profit"})
        self.assertTrue(ai.on_page_parts("Trade receivables ... 395.38", ["Trade receivables 12 395.38 400.21"]))
        self.assertFalse(ai.on_page_parts("Trade receivables ... 999.99", ["Trade receivables 12 395.38 400.21"]))
        text = "\n".join([f"Filler line {i} about nothing in particular." for i in range(400)] + ["Borrowings were 340.73 crore."])
        self.assertIn("Borrowings were 340.73", ai.window(text, "What are the borrowings?", 2000))

    def test_ask_answer_runs_the_local_rule_checks_on_sent_pages(self):
        report = {"id": "a1b2c3d4e5f6", "file": "AR.pdf", "year": "FY2025", "pages": 40, "kind": "annual"}
        text = "Outlook\nManagement guides revenue growth of 15% for the coming year, led by new capacity.\n"
        body = {"question": "What revenue growth  does management guide?", "company": "Test Industries Ltd",
                "reports": [report], "pages": [{"report": report["id"], "page": 12, "text": text}]}
        good = {"answer": "Management guides revenue growth of 15% for the coming year.", "complete": True, "driver": None,
                "citations": [{"doc": "D1", "page": 12, "quote": "Management guides revenue growth of 15% for the coming year"}]}
        bad = {**good, "answer": "Management guides revenue growth of 18% for the coming year."}  # 18 isn't printed
        with patch.dict("os.environ", {"GROQ_API_KEY": ""}):
            self.assertEqual(self.client.post("/api/ask/answer", json=body).status_code, 503)
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-key", "AI_ASK_LIMIT": "2"}), patch.dict("backend.pdf_ai._calls", clear=True), \
                patch("backend.ai.llm", side_effect=[json.dumps(bad), json.dumps(good)]) as llm:
            r = self.client.post("/api/ask/answer", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            a = r.json()
            self.assertEqual((a["status"], a["rounds"], a["question"]), ("answered", 2, "What revenue growth does management guide?"))
            self.assertEqual(a["citations"][0] | {"quote": ""}, {**{k: report[k] for k in ("file", "year", "kind")}, "report": report["id"],
                                                                 "date": None, "page": 12, "quote": ""})
            self.assertEqual(a["pages"][0]["page"], 12)
            self.assertIn("Numbers on cited pages", llm.call_args_list[1].args[0], "the retry names the failed check")
            llm.side_effect = [json.dumps(bad), demo_server.ai.LLMError("The AI service is busy")]
            a = self.client.post("/api/ask/answer", json=body).json()
            self.assertEqual((a["status"], a["rounds"]), ("failed", 1), "a refused retry keeps the first answer and its failed check")
            self.assertEqual(self.client.post("/api/ask/answer", json=body).status_code, 429)
        for broken in ({"pages": [{**body["pages"][0], "text": "x" * 7000}, {**body["pages"][0], "page": 13, "text": "y" * 7000}]},
                       {"pages": [{**body["pages"][0], "report": "ffffffffffff"}]}, {"pages": [{**body["pages"][0], "page": 41}]},
                       {"pages": [body["pages"][0]] * 2}, {"pages": [body["pages"][0]] * 7}, {"question": "x"}):
            self.assertEqual(self.client.post("/api/ask/answer", json={**body, **broken}).status_code, 422, broken)

    def test_cors_and_origin_configuration(self):
        for origin, status in (("https://friend.example", 200), ("https://stranger.example", 400)):
            preflight = self.client.options("/api/project", headers={"Origin": origin,
                "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Content-Type"})
            self.assertEqual(preflight.status_code, status)
        response = self.client.get("/api/sample", headers={"Origin": "https://friend.example"})
        self.assertEqual(response.headers["access-control-allow-origin"], "https://friend.example")
        stranger = self.client.get("/api/sample", headers={"Origin": "https://stranger.example"})
        self.assertNotIn("access-control-allow-origin", stranger.headers)
        with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example/, http://localhost:5173"}):
            self.assertEqual(demo_server._origins(), ["https://friend.example", "http://localhost:5173"])
        for invalid in ("*", "https://*.vercel.app", "https://example.com/path"):
            with patch.dict("os.environ", {"DEMO_ORIGINS": invalid}), self.assertRaises(ValueError):
                demo_server._origins()


if __name__ == "__main__":
    unittest.main(verbosity=2)
