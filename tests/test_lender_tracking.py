"""Annual lender results tracking: run with `.venv/bin/python -m tests.test_lender_tracking`."""
import copy
import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import lender
from backend import model
import openpyxl
from backend import server
from fastapi.testclient import TestClient
from tests.test_model import bank_company


class LenderTrackingTests(unittest.TestCase):
    def setUp(self):
        self.company = bank_company()
        initial = self.cut(3)
        base = {k: {"start": value, "end": None} for k, value in lender.defaults(initial["hist"]).items()}
        base["adv_growth"]["start"] = 0.05  # actual is 15%: a deliberate miss
        self.doc = server.ModelDoc.model_validate({
            "version": 6, "company": initial, "n": 5,
            "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS},
            "saved_at": "2026-05-01T10:00:00",
        })

    def cut(self, n):
        return {**self.company, "dates": self.company["dates"][:n], "hist": self.company["hist"][:n]}

    def test_results_record_score_and_preserve_inputs(self):
        with patch("backend.ai.llm", side_effect=AssertionError("Tracking must never call AI")):
            self.assertIsNone(server.project(self.doc)["tracking"])
            first, years, quarter = server.with_results(self.doc, self.cut(4))
            self.assertEqual(years, [model.labels(self.company["dates"])[3]])
            self.assertIsNone(quarter)
            self.assertEqual(first.scenarios, self.doc.scenarios)
            self.assertEqual(self.doc.track, [])
            recorded = first.track[0]
            before = server.project(self.doc)
            self.assertEqual(recorded["lines"]["nii"], [r["nii"] for r in before["scenarios"]["base"]])
            self.assertNotIn("cet1_min", recorded["drivers"])
            self.assertEqual(server.with_results(first, self.cut(4)), (None, [], None))
            second, _, _ = server.with_results(first, self.cut(5))
            result = server.project(second)
            tracking = result["tracking"]
            self.assertEqual([len(r["years"]) for r in tracking["records"]], [2, 1])
            growth = next(d for d in tracking["records"][0]["years"][0]["drivers"] if d["key"] == "adv_growth")
            self.assertAlmostEqual(growth["actual"], 0.15)
            self.assertFalse(growth["hit"])
            rate = next(r for r in tracking["hit_rate"] if r["key"] == "adv_growth")
            self.assertEqual((rate["hits"], rate["scored"]), (0, 3))
            self.assertEqual(tracking["proposals"], [])
            self.assertEqual(tracking["now"]["implied"], result["valuation"]["implied_roe"])
            self.assertEqual(tracking["was"]["values"], second.track[-1]["values"])
            plain = second.model_copy(update={"track": []})
            self.assertEqual(result["scenarios"], server.project(plain)["scenarios"])
            # Compare formula content, not ZIP timestamps in the workbook bytes.
            books = [openpyxl.load_workbook(io.BytesIO(server.export(d).body)) for d in (second, plain)]
            self.assertEqual(books[0].sheetnames, books[1].sheetnames)
            for name in books[0].sheetnames:
                self.assertEqual(list(books[0][name].values), list(books[1][name].values))
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                model_id, _ = server.save_model(second, root)
                reopened = server.load_model(model_id, root)
                self.assertEqual(reopened.track, second.track)
                row = server.list_models(root)[0]
                self.assertEqual(row["new_results"], second.track[-1]["new_years"])

    def test_missing_disclosures_and_zero_forecasts(self):
        first, _, _ = server.with_results(self.doc, self.cut(4))
        co = first.company.model_dump()
        co["hist"][-1]["provisions"] = None
        first.track[0]["drivers"]["nim"][0] = 0.0
        scored = lender.track(first.track, co)
        drivers = scored["records"][0]["years"][0]["drivers"]
        self.assertNotIn("credit_cost", [d["key"] for d in drivers])
        self.assertIsNone(next(d for d in drivers if d["key"] == "nim")["err"])
        self.assertNotIn("provisions", [l["key"] for l in scored["records"][0]["years"][0]["lines"]])

    def test_nonpositive_fair_values_are_unavailable_in_tracking(self):
        refreshed, _, _ = server.with_results(self.doc, self.cut(4))
        co, sc, n, out = refreshed.projection()
        valuation = refreshed.dcf(co, sc, n, out)
        for scenario, value in zip(model.SCENARIOS, (-10.0, 0.0, None)):
            valuation["scenarios"][scenario]["per_share"] = value
        comparison = server.tracking(refreshed, co, valuation)
        self.assertEqual(comparison["now"]["values"], dict.fromkeys(model.SCENARIOS))
        self.assertEqual(comparison["was"]["values"], refreshed.track[-1]["values"])

    def test_api_apply_project_save_reopen_and_review(self):
        client = TestClient(server.app)
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "MODELS", Path(tmp)), \
                patch("backend.ai.llm", side_effect=AssertionError("Tracking must never call AI")):
            body = self.doc.model_dump(mode="json")
            company = server.Company.model_validate(self.cut(4)).model_dump(mode="json")
            response = client.post("/api/track/apply", json={"doc": body, "company": company})
            self.assertEqual(response.status_code, 200, response.text)
            refreshed = response.json()["doc"]
            self.assertEqual(refreshed["scenarios"], body["scenarios"])
            result = client.post("/api/project", json=refreshed)
            self.assertEqual(result.status_code, 200, result.text)
            result = result.json()
            self.assertTrue(result["tracking"]["records"][0]["years"])
            self.assertEqual(result["tracking"]["now"]["implied"], result["valuation"]["implied_roe"])
            self.assertIsNone(result["quarter"])
            saved = client.post("/api/models", json=refreshed)
            self.assertEqual(saved.status_code, 200, saved.text)
            model_id = saved.json()["id"]
            reopened = client.get(f"/api/models/{model_id}")
            self.assertEqual(reopened.status_code, 200, reopened.text)
            reopened = reopened.json()["doc"]
            self.assertEqual(reopened["track"], refreshed["track"])
            self.assertEqual(client.post("/api/export", json=reopened).status_code, 200)
            listed = client.get("/api/models").json()
            self.assertEqual(listed[0]["new_results"], response.json()["years"])
            reopened["reviewed_at"] = "2099-01-01T00:00:00"
            self.assertEqual(client.post("/api/models", json=reopened).status_code, 200)
            self.assertIsNone(client.get("/api/models").json()[0]["new_results"])


AR = Path(__file__).parent / "fixtures" / "lender_ar"


def ar_pages(sym, edit=lambda t: t):
    """A trimmed real annual report (fixtures/lender_ar: the RBI disclosure pages, cut to the lines around them) as
    report pages [(reading order, layout)], the other pages blank so page numbers stay as in the PDF."""
    d = json.loads((AR / f"{sym}_FY2026.json").read_text())
    pages = [("", "")] * d["pages"]
    for n, t in d["text"].items():
        pages[int(n) - 1] = (edit(t), edit(t))
    return pages


class AssetQualityFromAnnualReport(unittest.TestCase):
    """An NBFC's GNPA %, NNPA %, PCR and CRAR, which its results XBRL doesn't file, read by rules from the RBI
    disclosures in its annual report (four NBFCs' FY2026 reports from NSE's archive, trimmed), proposed with page and
    quote, used only once approved, and only where the filing gives none."""
    WANT = {  # symbol: (GNPA, NNPA, PCR, CRAR, NPA page, CRAR page); GNPA worked out, the rest as printed
        "BAJFINANCE": (0.01281, 0.0052, 0.5971, 0.2155, 376, 368),
        "CHOLAFIN": (0.04371, 0.0287, 0.3536, 0.1921, 261, 257),  # its report prints GNPA (RBI) 4.4%
        "SHRIRAMFIN": (0.04583, 0.0233, 0.5034, 0.2040, 195, 192),  # prints Gross Stage 3 4.58%
        "MUTHOOTFIN": (0.02363, 0.0206, 0.1308, 0.2075, 174, 170),  # amounts in millions; prints Stage 3 2.37%
    }

    def test_four_nbfcs(self):
        for sym, (g, nn, pcr, crar, npa_p, cap_p) in self.WANT.items():
            with self.subTest(sym):
                got = lender.read_asset_quality(ar_pages(sym), 2026)
                f = got["figures"]
                for k, v in (("gnpa_pct", g), ("nnpa_pct", nn), ("pcr", pcr), ("crar", crar)):
                    self.assertAlmostEqual(f[k], v, 4, k)
                self.assertEqual([(r["key"], r["page"]) for r in got["rows"]],
                                 [("nnpa", npa_p), ("gross", npa_p), ("net", npa_p), ("crar", cap_p)])
                for r in got["rows"]:  # each quote is the printed line, label to both years' figures
                    self.assertIn(r["quote"].split()[0], ar_pages(sym)[r["page"] - 1][1])
        self.assertEqual(lender.read_asset_quality(ar_pages("MUTHOOTFIN"), 2026)["rows"][1]["unit"], "million")
        self.assertEqual(lender.read_asset_quality(ar_pages("BAJFINANCE"), 2026)["rows"][0]["quote"],
                         "Net NPAs to net advances (%) 0.52% 0.56%")

    def test_year_columns_and_nothing_printed(self):
        """A header printing the year before first moves every figure to the second column; a report without the
        disclosures reads nothing."""
        swap = lambda t: t.replace("2026                 2025", "2025                 2026")  # noqa: E731
        got = lender.read_asset_quality(ar_pages("BAJFINANCE", swap), 2026)
        self.assertEqual((got["figures"]["nnpa_pct"], got["rows"][1]["amount"]), (0.0056, 3677.75))
        self.assertIsNone(lender.read_asset_quality([("Directors' report", "Directors' report")], 2026))

    def nbfc(self):
        """The synthetic lender as an NBFC: no asset quality or capital ratio filed."""
        co = bank_company()
        none = dict.fromkeys(("gnpa", "nnpa", "gnpa_pct", "nnpa_pct", "pcr", "cet1"))
        return server.Company.model_validate({**co, "hist": [{**h, **none} for h in co["hist"]]}).model_dump(mode="json")

    def test_propose_approve_and_use(self):
        client = TestClient(server.app)
        report = {"id": "b" * 12, "file": "bajaj-ar-2026.pdf", "year": "FY2026", "kind": "annual", "pages": 400}
        co = self.nbfc()
        with patch("backend.server.report_pages", return_value=ar_pages("BAJFINANCE")), \
                patch("backend.ai.llm", side_effect=AssertionError("rules only")):
            r = client.post("/api/notes/asset_quality", json={"company": co, "report": report})
            self.assertEqual(r.status_code, 200, r.text)
            p = r.json()
            self.assertEqual((p["kind"], p["field"], p["status"], p["ai"], p["period"], p["pages"]),
                             ("ar_note", "asset_quality", "proposed", False, "FY2026", [368, 376]))
            self.assertEqual({c["name"]: c["pass"] for c in p["checks"]},
                             {"Year": True, "Standalone": True, "Makes sense": True, "Worked out": None})
            ok = client.post("/api/notes/approve", json={"company": co, "report": report, "proposal": p})
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertEqual((ok.json()["status"], ok.json()["id"]), ("approved", p["id"]))
            bad = {**p, "value": {**p["value"], "figures": {**p["value"]["figures"], "crar": 0.30}}}
            self.assertEqual(client.post("/api/notes/approve", json={"company": co, "report": report, "proposal": bad}).status_code, 422)
            # a bank's own filing is never replaced: its figures stay, the note is told so
            bank = server.Company.model_validate(bank_company()).model_dump(mode="json")
            b = client.post("/api/notes/asset_quality", json={"company": bank, "report": report}).json()
            self.assertIn("Filed already", [c["name"] for c in b["checks"]])
        with patch("backend.server.report_pages", return_value=ar_pages("BAJFINANCE", lambda t: t.replace("standalone", "consolidated"))):
            cons = client.post("/api/notes/asset_quality", json={"company": co, "report": report}).json()
            self.assertEqual(cons["status"], "rejected", "the consolidated notes: not the model's basis")
        with patch("backend.server.report_pages", return_value=[("Chairman's letter", "Chairman's letter")]):
            self.assertEqual(client.post("/api/notes/asset_quality", json={"company": co, "report": report}).status_code, 422)
        # approved: the dashboard's history, radar and the projection's company read FY2026's figures; the bank's stay
        notes = {"ar:asset_quality:FY2026": {**p["value"], "proposal": p["id"], "topic": "asset_quality", "year": "FY2026",
                                             "file": report["file"], "ai": False}}
        before = client.post("/api/company", json={"company": co}).json()
        after = client.post("/api/company", json={"company": co, "notes": notes}).json()
        f = p["value"]["figures"]
        self.assertEqual({k: after["hist"][-1][k] for k in lender.AQ_KEYS}, f)
        self.assertIsNone(after["company"]["hist"][-1]["gnpa_pct"], "the document keeps the years as filed")
        cap = lambda x: next(r for r in x["forensic"] if r["key"] == "capital")  # noqa: E731
        self.assertEqual((cap(before)["severity"], cap(after)["severity"], cap(after)["value"]), ("not_checked", "ok", 0.2155))
        self.assertEqual(lender.defaults(after["hist"])["cet1_min"], lender.CET1_FLOOR[1], "still an NBFC's floor")
        bank = server.Company.model_validate(bank_company()).model_dump(mode="json")
        kept = client.post("/api/company", json={"company": bank, "notes": notes}).json()
        self.assertEqual(kept["hist"][-1]["gnpa_pct"], bank["hist"][-1]["gnpa_pct"])
        self.assertEqual(kept["hist"][-1]["crar"], f["crar"], "the bank files CET1, not CRAR: the note adds it")
        sc = {s: {k: {"start": v, "end": None} for k, v in after["defaults"].items()} for s in model.SCENARIOS}
        doc = server.ModelDoc.model_validate({"version": 6, "company": co, "n": 3, "scenarios": sc, "notes": notes})
        self.assertEqual(doc.args()[0]["hist"][-1]["crar"], f["crar"])
        wb = openpyxl.load_workbook(io.BytesIO(server.export(doc).body))
        row = next(c.row for c in wb["Model"]["A"] if c.value == "CRAR (annual report, NBFC)")
        self.assertAlmostEqual(wb["Model"].cell(row, 1 + len(co["hist"])).value, f["crar"], 12)

    def test_hosted_reads_the_browsers_text(self):
        """The shared site: the same rules on the page text the visitor's browser read from their own report."""
        from backend import sources  # noqa: PLC0415
        site, home = sources.SITE_API, server.CACHE_HOME
        try:
            from backend import demo_server  # noqa: PLC0415  (switches the site-API flag off process-wide)
            report = {"id": "d" * 12, "file": "chola-ar-2026.pdf", "year": "FY2026", "kind": "annual", "pages": 300}
            text = [t for _, t in ar_pages("CHOLAFIN")]
            r = TestClient(demo_server.app).post("/api/notes/asset_quality", json={
                "company": self.nbfc(), "report": report, "page_text": {report["id"]: text}})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertAlmostEqual(r.json()["value"]["figures"]["crar"], 0.1921, 6)
        finally:
            sources.SITE_API, server.CACHE_HOME = site, home

    def test_not_for_other_companies(self):
        client = TestClient(server.app)
        co = client.get("/api/sample").json()["company"]
        report = {"id": "c" * 12, "file": "ar.pdf", "year": model.labels(server.Company.model_validate(co).dates)[-1],
                  "kind": "annual", "pages": 400}
        with patch("backend.server.report_pages", return_value=ar_pages("BAJFINANCE")):
            self.assertEqual(client.post("/api/notes/asset_quality", json={"company": co, "report": report}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
