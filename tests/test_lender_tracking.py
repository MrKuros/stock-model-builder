"""Annual lender results tracking: run with `.venv/bin/python -m tests.test_lender_tracking`."""
import copy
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


if __name__ == "__main__":
    unittest.main()
