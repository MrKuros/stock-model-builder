"""Guidance provenance and comparison rules; no exchange or AI calls."""
import copy
import io
import unittest
from datetime import datetime

from backend import guidance
from backend import model
from tests.test_model import fake_export


class GuidanceTests(unittest.TestCase):
    def setUp(self):
        book = io.BytesIO()
        fake_export(book)
        book.seek(0)
        self.company = model.parse_export(book)
        self.company["source"] = {"basis": "consolidated"}
        self.report = {"id": "a" * 12, "file": "FY2025 call.pdf", "year": "FY2025", "date": "2024-05-01"}
        self.quote = "For FY2025, we guide revenue of at least Rs 2,500 crore on a consolidated basis."
        self.item = {"metric": "revenue", "label": "Revenue", "unit": "Rs cr", "year": "FY2025",
                     "target_end": "2025-03-31", "issued_on": "2024-05-01", "basis": "consolidated",
                     "criterion": "at_least", "lower": 2500, "upper": None, "report": self.report["id"],
                     "page": 1, "quote": self.quote}
        self.loader = lambda r: [(self.quote, self.quote)]

    def checked(self, item=None, reports=None, loader=None):
        result = guidance.check(item or self.item, reports or [self.report], loader or self.loader, company=self.company)
        self.assertEqual(result["status"], "checked", result)
        return result["entry"]

    def scored(self, entry, company=None, extra=None):
        return guidance.evaluate(company or self.company, {f"guidance:{entry['id']}": entry, **(extra or {})})[0]

    def test_source_check_then_achieved_without_mutation(self):
        before = copy.deepcopy(self.company)
        entry = self.checked()
        result = self.scored(entry)
        self.assertEqual(result["status"], "achieved")
        self.assertEqual(result["actual"], self.company["hist"][-1]["revenue"])
        self.assertEqual(self.company, before)
        self.assertNotIn("actual", entry)

    def test_bad_source_bounds_unit_period_and_direction_are_rejected(self):
        for changed in ({"quote": self.quote.replace("revenue", "volumes")}, {"lower": 2501}, {"unit": "Rs million"},
                        {"year": "FY2024"}, {"page": 2}, {"quote": "For FY2025 revenue was Rs 2,500 crore on a consolidated basis."},
                        {"criterion": "at_most", "lower": None, "upper": 2500}, {"issued_on": "2025-05-01"},
                        {"issued_on": "2024-04-01"}, {"lower": float("nan")}, {"lower": True}):
            result = guidance.check({**self.item, **changed}, [self.report], self.loader, company=self.company)
            self.assertEqual(result["status"], "rejected", changed)
            self.assertIsNone(result["entry"])
        result = guidance.check(self.item, [], self.loader, company=self.company)
        self.assertEqual(result["status"], "rejected")
        self.assertFalse(guidance._number_in_quote(5, "not minus -5"))
        self.assertFalse(guidance._number_in_quote(-5, "positive 5"))

    def test_pending_unknown_basis_period_and_undated_source_stay_unscored(self):
        entry = self.checked()
        for basis in (None, "standalone"):
            co = {**self.company, "source": {"basis": basis}}
            self.assertEqual(self.scored(entry, co)["status"], "unavailable")
        future_quote = self.quote.replace("FY2025", "FY2027")
        future = self.checked({**self.item, "year": "FY2027", "target_end": "2027-03-31", "quote": future_quote}, loader=lambda r: [(future_quote, future_quote)])
        self.assertEqual(self.scored(future)["status"], "pending")
        irregular_quote = self.quote.replace("FY2025", "FY2024")
        irregular = self.checked({**self.item, "year": "FY2024", "target_end": "2024-12-31", "quote": irregular_quote}, loader=lambda r: [(irregular_quote, irregular_quote)])
        self.assertEqual(self.scored(irregular)["status"], "unavailable")
        undated = self.checked(reports=[{**self.report, "date": None}])
        self.assertEqual(self.scored(undated)["status"], "unavailable")
        self.assertIn("issue date", self.scored(undated)["reason"])

    def test_range_maximum_and_exact_kpi_units(self):
        quote = "For FY2025, we guide revenue between Rs 2,000 and 2,500 crore on a consolidated basis."
        entry = self.checked({**self.item, "quote": quote, "criterion": "range", "lower": 2000, "upper": 2500}, loader=lambda r: [(quote, quote)])
        self.assertEqual(self.scored(entry)["status"], "missed")
        quote = "For FY2025 headcount will be at most 150 employees on a consolidated basis."
        entry = self.checked({**self.item, "metric": "kpi", "label": "headcount", "unit": "employees", "quote": quote,
                              "criterion": "at_most", "lower": None, "upper": 150}, loader=lambda r: [(quote, quote)])
        note = {"year": "FY2025", "rows": [{"label": "headcount", "unit": "employees", "amount": 140}]}
        extra = {"ar:kpis:FY2025": note}
        self.assertEqual(self.scored(entry, extra=extra)["status"], "achieved")
        note["rows"][0]["unit"] = "people"
        self.assertEqual(self.scored(entry, extra=extra)["status"], "unavailable")
        note["rows"][0]["unit"] = "employees"
        note["rows"].append(dict(note["rows"][0]))
        self.assertEqual(self.scored(entry, extra=extra)["status"], "unavailable")

    def test_comparator_currency_basis_and_denominator_must_match_selected_claim(self):
        bad_quotes = [
            self.quote.replace("at least", "not at least"),
            self.quote.replace("at least", "not exceed"),
            self.quote.replace("at least", "strictly above"),
            self.quote.replace("Rs", "USD"),
            self.quote.replace("consolidated", "standalone") + "; consolidated capex is planned.",
            "For FY2025 consolidated revenue is Rs 100 crore and capex is at least Rs 2,500 crore.",
        ]
        for quote in bad_quotes:
            result = guidance.check({**self.item, "quote": quote}, [self.report], lambda r: [(quote, quote)], company=self.company)
            self.assertEqual(result["status"], "rejected", quote)
        lender_company = {**self.company, "kind": "lender"}
        for metric, label, quote in (
            ("nim", "NIM", "For FY2025 consolidated NIM is at least 3 percent on average interest-earning assets, not average total assets."),
            ("credit_cost", "Credit cost", "For FY2025 consolidated credit cost is at least 3 percent on closing advances."),
            ("cost_income", "Cost-to-income", "For FY2025 consolidated cost-to-income is at least 3 percent of gross income."),
        ):
            item = {**self.item, "metric": metric, "label": label, "unit": "%", "lower": 3, "quote": quote}
            result = guidance.check(item, [self.report], lambda r: [(quote, quote)], company=lender_company)
            self.assertEqual(result["status"], "rejected", quote)
        for metric, label, tail in (("nim", "NIM", "average total assets"), ("credit_cost", "Credit cost", "average advances")):
            quote = f"For FY2025 consolidated {label} is at least 3 percent on {tail}."
            item = {**self.item, "metric": metric, "label": label, "unit": "%", "lower": 3, "quote": quote}
            result = guidance.check(item, [self.report], lambda r: [(quote, quote)], company=lender_company)
            self.assertEqual(result["status"], "checked", result)

    def test_ratio_units_are_percent_and_missing_actual_is_not_zero(self):
        quote = "For FY2025 revenue growth is guided at least 10 percent on a consolidated basis."
        entry = self.checked({**self.item, "metric": "growth", "label": "Revenue growth", "unit": "%", "lower": 10,
                              "quote": quote}, loader=lambda r: [(quote, quote)])
        self.assertAlmostEqual(self.scored(entry)["actual"], 12, places=3)
        co = copy.deepcopy(self.company)
        co["hist"][-1]["revenue"] = None
        direct = self.checked()
        self.assertEqual(self.scored(direct, co)["status"], "unavailable")

    def test_bound_cannot_come_from_a_following_metric(self):
        for tail in (", while capex is Rs 2,500 crore.",
                     " and capex is Rs 2,500 crore.",
                     ", and EBITDA is Rs 2,500 crore."):
            quote = "For FY2025 consolidated revenue is at least Rs 100 crore" + tail
            item = {**self.item, "quote": quote}
            result = guidance.check(item, [self.report], lambda r: [(quote, quote)], company=self.company)
            self.assertEqual(result["status"], "rejected", quote)
            self.assertTrue(any(c["name"] == "Bounds in quote" and not c["pass"] for c in result["checks"]))
            # The actual revenue bound in the same source still passes.
            result = guidance.check({**item, "lower": 100}, [self.report], lambda r: [(quote, quote)], company=self.company)
            self.assertEqual(result["status"], "checked", result)

    def test_stub_flows_are_not_compared_with_annual_guidance(self):
        entry = self.checked()
        co = copy.deepcopy(self.company)
        co["dates"][-2] = datetime(2024, 6, 30)  # nine-month reporting interval
        result = self.scored(entry, co)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("full annual", result["reason"])
        # A lender's advances are a stock on the target date, so a stub interval
        # does not invalidate the exact point-in-time comparison.
        quote = "For FY2025 consolidated advances are at least Rs 2,500 crore."
        lender_co = {**co, "kind": "lender", "hist": [dict(r, advances=3000) for r in co["hist"]]}
        item = {**self.item, "metric": "advances", "label": "Advances", "quote": quote}
        checked = guidance.check(item, [self.report], lambda r: [(quote, quote)], company=lender_co)
        self.assertEqual(checked["status"], "checked", checked)
        self.assertEqual(self.scored(checked["entry"], lender_co)["status"], "achieved")


if __name__ == "__main__":
    unittest.main()
