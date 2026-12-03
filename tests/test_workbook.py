"""An analyst's own workbook (no Data Sheet) is read by rules: statements found by their lines, years from the header,
forecast columns left out, units from the title, split lines added up. Synthetic workbooks in several layouts.
Run: uv run python -m tests.test_workbook"""
import io
import unittest
from datetime import datetime

import openpyxl

from backend import model, workbook

# three reported years and two forecasts of one company, Rs crore
PL = {"Revenue from Operations (Net)": [1000, 1100, 1250, 1400, 1550], "Cost of Materials Consumed": [400, 440, 500, 560, 620],
      "Employee Benefits Expense": [100, 110, 120, 130, 140], "Other Expenses": [250, 270, 300, 330, 360],
      "EBITDA": [250, 280, 330, 380, 430], "Depreciation and Amortisation Expense": [40, 44, 50, 55, 60],
      "Finance Costs": [20, 18, 15, 12, 10], "Other Income": [10, 12, 15, 15, 15],
      "Profit Before Tax": [200, 230, 280, 328, 375], "Tax Expense": [50, 58, 70, 82, 94],
      "Profit After Tax": [150, 172, 210, 246, 281]}
BS = {"Property, Plant and Equipment": [500, 520, 560, 600, 640], "Capital Work-in-Progress": [20, 30, 10, 0, 0],
      "Intangible Assets": [30, 28, 26, 24, 22], "Non-current Investments": [50, 60, 70, 70, 70],
      "Inventories": [150, 165, 190, 210, 230], "Trade Receivables": [120, 130, 150, 170, 190],
      "Cash and Cash Equivalents": [30, 40, 60, 90, 120], "Other Bank Balances": [10, 10, 10, 10, 10],
      "Other Current Assets": [40, 47, 54, 60, 66], "Total Assets": [950, 1030, 1130, 1234, 1348],
      "Equity Share Capital": [20, 20, 20, 20, 20], "Other Equity": [500, 620, 770, 950, 1150],
      "Long-term Borrowings": [150, 120, 90, 60, 30], "Short-term Borrowings": [80, 70, 60, 50, 40],
      "Trade Payables": [120, 130, 125, 100, 70], "Other Current Liabilities": [80, 70, 65, 54, 38],
      "Total Equity and Liabilities": [950, 1030, 1130, 1234, 1348]}
CF = {"Profit Before Tax": [200, 230, 280, 328, 375], "Cash flow from operating activities": [None] * 5,
      "Net Cash Generated from Operating Activities": [180, 210, 250, 290, 330],
      "Purchase of Property, Plant and Equipment": [-60, -70, -80, -90, -95],
      "Net Cash Used in Investing Activities": [-70, -80, -90, -95, -100],
      "Dividend Paid": [-30, -35, -40, -45, -50], "Net Cash Used in Financing Activities": [-100, -120, -140, -165, -200]}
YEARS_AE = ["FY 20-21 A", "FY 21-22 A", "FY 22-23 A", "FY 23-24 E", "FY 24-25 E"]


def sheet(ws, title, head, lines, scale=1.0, first=0):
    ws.append([title])
    ws.append(["Particulars", "Comment", *head])
    for label, vals in (lines.items() if isinstance(lines, dict) else lines):
        ws.append([label, None, *[None if v is None else v * scale for v in vals]])


def read(wb, name="Test Co"):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return model.parse_export(buf, name=name)


def separate(years=YEARS_AE, times=1, extra=False):
    """The three statements on their own sheets; times scales every figure; extra adds a row at the top of the
    balance sheet (the template changed)."""
    wb = openpyxl.Workbook()
    sheet(wb.active, "Income Statement (INR in Crores)", years, PL, scale=times)
    wb.active.title = "Income Statement"
    bs = {"Deferred Tax Assets": [5] * 5, **BS} if extra else BS
    sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet (INR in Crores)", years, bs, scale=times)
    sheet(wb.create_sheet("Cash Flow"), "Cash Flow Statement (INR in Crores)", years, CF, scale=times)
    return wb


def _book(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


class Workbooks(unittest.TestCase):
    def check(self, co, years=("FY2021", "FY2022", "FY2023")):
        self.assertEqual(model.labels(co["dates"]), list(years))
        h = co["hist"][-1]
        self.assertAlmostEqual(h["revenue"], 1250)
        self.assertAlmostEqual(h["pat"], 210)
        self.assertAlmostEqual(h["borrowings"], 150)  # long + short term
        self.assertAlmostEqual(h["cash"], 70)  # cash + other bank balances
        self.assertAlmostEqual(h["net_block"], 586)  # PPE + intangibles
        self.assertAlmostEqual(h["total_assets"], 1130)
        self.assertAlmostEqual(h["other_liab"], 1130 - 20 - 770 - 150)
        self.assertAlmostEqual(h["cfo"], 250)
        self.assertAlmostEqual(h["dividend"], 40)  # paid, as no declared dividend is given
        self.assertAlmostEqual(h["ebitda"], 280 + 15 + 50 - 15)  # PBT + interest + D&A - other income
        self.assertEqual(model.data_checks(co), [])

    def test_separate_sheets_with_actual_and_forecast_columns_and_decoys(self):
        """One sheet per statement, A / E columns; a vertical-analysis sheet (percentages of revenue, same labels) and a
        revenue driver sheet must not be taken for the P&L."""
        wb = openpyxl.Workbook()
        wb.active.title = "Assumptions"
        sheet(wb.active, "Assumptions", YEARS_AE, {"Revenue growth": [None, .1, .14, .12, .11]})
        sheet(wb.create_sheet("Vertical Analysis_IS"), "Common size", YEARS_AE, {k: [x / v0 for x, v0 in zip(v, PL["Revenue from Operations (Net)"])] for k, v in PL.items()})
        sheet(wb.create_sheet("Income Statement"), "Income Statement (INR in Crores)", YEARS_AE, PL)
        sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet (INR in Crores)", YEARS_AE, BS)
        sheet(wb.create_sheet("Cash Flow"), "Cash Flow Statement (INR in Crores)", YEARS_AE, CF)
        self.check(read(wb))

    def test_one_sheet_in_lakhs_with_date_headers_and_a_forecast_row(self):
        """All three statements on one sheet under their own headings, figures in Rs lakh, year-end dates as headers,
        "Actual" / "Forecast" in the row above, and a year not yet ended."""
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Financials"
        dates = [datetime(2021 + i, 3, 31) for i in range(5)]
        ws.append(["Model of Test Co (Rs in lakhs)"])
        ws.append(["", "", "Actual", None, None, "Forecast", None])
        ws.append(["Particulars", "Notes", *dates])
        for title, lines in (("Statement of Profit and Loss", PL), ("Balance Sheet", BS), ("Cash Flow Statement", CF)):
            ws.append([title])
            for label, vals in lines.items():
                ws.append([label, None, *[None if v is None else v * 100 for v in vals]])
        self.check(read(wb))

    def test_fiscal_year_spellings_and_no_markers(self):
        """FY2021 / 2021-22 / Mar-23 style headers without A or E: years after today are forecasts all the same."""
        for head in (["FY2021", "FY2022", "FY2023", "FY2028", "FY2029"], ["2020-21", "2021-22", "2022-23", "2027-28", "2028-29"],
                     ["Mar-21", "Mar-22", "Mar-23", "Mar-28", "Mar-29"], [2021, 2022, 2023, 2028, 2029]):
            wb = openpyxl.Workbook()
            sheet(wb.active, "P&L (Rs crore)", head, PL)
            sheet(wb.create_sheet("BS"), "Balance sheet (Rs crore)", head, BS)
            sheet(wb.create_sheet("CF"), "Cash flows (Rs crore)", head, CF)
            with self.subTest(head=head[0]):
                self.check(read(wb))

    def test_year_header_spellings(self):
        y = lambda v: workbook.year_of(v)  # noqa: E731
        self.assertEqual(y("FY 14-15 A"), (datetime(2015, 3, 31), False))
        self.assertEqual(y("FY 21-22E"), (datetime(2022, 3, 31), True))
        self.assertEqual(y("FY2019P"), (datetime(2019, 3, 31), True))
        self.assertEqual(y("2014-2015"), (datetime(2015, 3, 31), None))
        self.assertEqual(y("Dec-19"), (datetime(2019, 12, 31), None))
        self.assertIsNone(y("Particulars"))
        self.assertIsNone(y("12.5"))
        self.assertEqual(workbook.number("(1,234.5)"), -1234.5)

    def test_refusals_say_what_is_missing(self):
        wb = openpyxl.Workbook()
        sheet(wb.active, "Income Statement (USD millions)", YEARS_AE, PL)
        sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet (USD millions)", YEARS_AE, BS)
        with self.assertRaisesRegex(ValueError, "Indian rupees"):
            read(wb)
        wb = openpyxl.Workbook()
        sheet(wb.active, "Income Statement", YEARS_AE, PL)
        with self.assertRaisesRegex(ValueError, "balance sheet"):
            read(wb)
        wb = openpyxl.Workbook()
        wb.active.append(["Some notes", "no years here"])
        with self.assertRaisesRegex(ValueError, "row of years"):
            read(wb)

    def test_a_pasted_export_sheet_under_another_name(self):
        """A financials export's Data Sheet copied into a model as "Raw Data" is read by the export's own rules."""
        from backend.sample import fake_export
        buf = io.BytesIO()
        fake_export(buf)
        buf.seek(0)
        wb = openpyxl.load_workbook(buf)
        wb["Data Sheet"].title = "Raw Data Test"
        wb.create_sheet("DCF").append(["Particulars", "FY2026E", "FY2027E"])
        co = read(wb)
        self.assertEqual(co["name"], "Test Industries Ltd")
        self.assertEqual(len(co["hist"]), 10)
        self.assertIsNotNone(co.get("quarters"))

    def test_the_company_is_named_by_a_title_cell(self):
        wb = openpyxl.Workbook()
        sheet(wb.active, "Statement of Profit and Loss of Test Industries Ltd (Rs crore)", YEARS_AE, PL)
        sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet", YEARS_AE, BS)
        self.assertEqual(read(wb, name="test-model-v3")["name"], "Test Industries Ltd")
        wb.active["A1"] = "Finance >>Profit & Loss IND (Consolidated)>>Test Industries Ltd(Curr. in Cr)"
        self.assertEqual(read(wb, name="test-model-v3")["name"], "Test Industries Ltd")

    def test_a_missing_usual_line_is_said(self):
        wb = openpyxl.Workbook()
        sheet(wb.active, "Income Statement", YEARS_AE, PL)
        sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet", YEARS_AE, {k: v for k, v in BS.items() if "Borrowings" not in k})
        co = read(wb)
        self.assertTrue(any("No borrowings line" in c for c in model.data_checks(co)), model.data_checks(co))

    def test_broken_workbooks_are_read_right_or_flagged(self):
        """A debt total beside its parts isn't added twice; expenses typed as negatives read the same; a net profit that
        doesn't follow from PBT less tax is flagged, never imported quietly. (Cash flows aren't tied to the change in
        cash: real statements miss by a median 8% of the largest flow, as balance-sheet cash holds bank balances.)"""
        def make(pl=PL, bs=BS):
            wb = openpyxl.Workbook()
            sheet(wb.active, "Income Statement", YEARS_AE, pl)
            sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet", YEARS_AE, bs)
            sheet(wb.create_sheet("Cash Flow"), "Cash Flow", YEARS_AE, CF)
            return read(wb)
        lines = list(BS.items())
        lines.insert([k for k, _ in lines].index("Trade Payables"), ("Total Borrowings", [230, 190, 150, 110, 70]))
        self.check(make(bs=dict(lines)))
        costs = ("Cost of Materials", "Employee", "Other Expenses", "Depreciation", "Finance", "Tax")
        self.check(make(pl={k: [-x for x in v] if k.startswith(costs) else v for k, v in PL.items()}))
        checks = model.data_checks(make(pl={**PL, "Profit After Tax": [x * 10 for x in PL["Profit After Tax"]]}))
        self.assertTrue(any("PBT - tax vs net profit" in c for c in checks), checks)

    def test_labels_seen_in_real_models(self):
        """Wordings from real analyst models: PP&E (net) or a typo'd "Propert, Plant & Equipment", singular
        "Trade receivable", "Lease Liablities", a total cash line, a "Cash ratio" row beside it, both sides of the
        balance sheet footed by a bare "TOTAL", a "Tax Expense" row holding the rate with the tax in its parts, the
        dividend as a negative "Total Dividend payout", and "Cash from Operating Activity"."""
        pl = {**PL, "Tax Expense": [.25] * 5, "Current Tax": [40, 46, 56, 66, 75], "Deferred Tax": [10, 12, 14, 16, 19],
              "Total Dividend payout": [-30, -35, -40, -45, -50]}
        pl = {k: pl[k] for k in [*PL, "Current Tax", "Deferred Tax", "Total Dividend payout"]}  # parts after the rate row
        cf = {("Cash from Operating Activity" if k.startswith("Net Cash Generated") else k): v for k, v in CF.items() if k != "Dividend Paid"}
        for ppe in ("PP&E (net)", "Propert, Plant & Equipment"):
            names = {"Property, Plant and Equipment": ppe, "Trade Receivables": "Trade receivable", "Long-term Borrowings": "Lease Liablities",
                     "Total Assets": "TOTAL", "Total Equity and Liabilities": "TOTAL"}
            bs = []  # rows, as "TOTAL" appears twice
            for k, v in BS.items():
                if k == "Cash and Cash Equivalents":
                    bs += [("Total Cash and Bank Balances", [a + b for a, b in zip(v, BS["Other Bank Balances"])]), ("Cash ratio", [.4, .5, .6, .7, .8])]
                elif k != "Other Bank Balances":
                    bs.append((names.get(k, k), v))
            wb = openpyxl.Workbook()
            sheet(wb.active, "Income Statement", YEARS_AE, pl)
            sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet", YEARS_AE, bs)
            sheet(wb.create_sheet("Cash Flow"), "Cash Flow", YEARS_AE, cf)
            with self.subTest(ppe=ppe):
                co = read(wb)
                self.assertAlmostEqual(co["hist"][-1]["tax"], 70)
                self.check(co)

    def test_nested_lines_and_equity_parts(self):
        """A data provider's nested lines are read once (cash and its parts, debt and its total), and reserves from
        total equity when the reserve rows found miss a part of it (additional paid-in capital)."""
        bs = {"Cash Financial": [21, 28, 42, 60, 80], "Cash Equivalents": [9, 12, 18, 30, 40], "Cash And Cash Equivalents": [30, 40, 60, 90, 120],
              "Other Bank Balances": [10, 10, 10, 10, 10], **{k: v for k, v in BS.items() if k not in ("Cash and Cash Equivalents", "Other Bank Balances", "Other Equity")},
              "Additional Paid In Capital": [100, 100, 100, 100, 100], "Retained Earnings": [400, 520, 670, 850, 1050],
              "Stockholders Equity": [520, 640, 790, 970, 1170], "Total Debt": [230, 190, 150, 110, 70]}
        wb = openpyxl.Workbook()
        sheet(wb.active, "Income Statement", YEARS_AE, PL)
        sheet(wb.create_sheet("Balance Sheet"), "Balance Sheet", YEARS_AE, bs)
        sheet(wb.create_sheet("Cash Flow"), "Cash Flow", YEARS_AE, CF)
        self.check(read(wb))

    def test_the_import_map_says_where_each_line_came_from(self):
        co = read(separate())
        m = co["import_map"]
        self.assertRegex(m["fingerprint"], r"^[0-9a-f]{16}$")
        self.assertEqual([y["why"] for y in m["years"]], [None, None, None, "forecast", "forecast"])
        line = {x["key"]: x for x in m["lines"]}
        self.assertEqual([(r["ref"], r["label"]) for r in line["cash"]["refs"]],
                         [("Balance Sheet!A9", "Cash and Cash Equivalents"), ("Balance Sheet!A10", "Other Bank Balances")])
        self.assertEqual((line["tax"]["how"], line["cfo"]["statement"]), ("rule", "cf"))
        self.assertEqual(m["statements"]["pl"]["scale_from"], "title")
        rev = next(r for r in m["statements"]["pl"]["rows"] if r["label"].startswith("Revenue"))
        self.assertEqual(rev["values"], {"2021-03-31": 1000, "2022-03-31": 1100, "2023-03-31": 1250})  # actual years only

    def test_fixes_repoint_a_line_change_a_unit_and_stick_to_the_layout(self):
        ref = lambda sheet, cell, label: {"ref": f"{sheet}!{cell}", "label": label}  # noqa: E731
        fixes = {"lines": {"cash": {"refs": [ref("Balance Sheet", "A9", "Cash and Cash Equivalents")]},  # not the bank balances
                           "other_income": {"refs": []},  # the workbook has none
                           "dividend": {"refs": [ref("Cash Flow", "A8", "Dividend Paid")]},
                           "revenue": {"refs": []}},  # never set absent: the model needs it
                 "scale": {"bs": 0.01}}  # the balance sheet is in lakh
        co = model.parse_export(_book(separate()), "Test Co", overrides=fixes)
        h, m = co["hist"][-1], co["import_map"]
        self.assertAlmostEqual(h["cash"], 0.6)
        self.assertAlmostEqual(h["total_assets"], 11.3)
        self.assertEqual((h["other_income"], h["dividend"], h["revenue"]), (0.0, 40, 1250))
        line = {x["key"]: x for x in m["lines"]}
        self.assertEqual((line["cash"]["how"], line["cash"]["fixed"], line["other_income"]["refs"]), ("you", True, []))
        self.assertEqual((m["statements"]["bs"]["scale_from"], m["applied"]), ("you", False))
        # the next file from the same template: other figures, a year on, the fixes applied by themselves
        later = separate(years=["FY 21-22 A", "FY 22-23 A", "FY 23-24 A", "FY 24-25 E", "FY 25-26 E"], times=2)
        co2 = model.parse_export(_book(later), "Test Co", saved={m["fingerprint"]: fixes})
        self.assertTrue(co2["import_map"]["applied"])
        self.assertAlmostEqual(co2["hist"][-1]["cash"], 2 * 0.6)  # FY2024: the third column
        # a fix without "dividend" lets the rules find it again; an unrelated layout ignores the saved fixes
        self.assertFalse(model.parse_export(_book(separate(extra=True)), "Test Co", saved={m["fingerprint"]: fixes})["import_map"]["applied"])

    def test_a_fixed_row_is_found_by_its_label_when_rows_move_and_said_when_gone(self):
        fixes = {"lines": {"cash": {"refs": [{"ref": "Balance Sheet!A9", "label": "Cash and Cash Equivalents"}]},
                           "inventory": {"refs": [{"ref": "Balance Sheet!A7", "label": "Stock of goods"}]}}}
        co = model.parse_export(_book(separate(extra=True)), "Test Co", overrides=fixes)  # a row added above: A9 is A10 now
        line = {x["key"]: x for x in co["import_map"]["lines"]}
        self.assertEqual(line["cash"]["refs"][0]["ref"], "Balance Sheet!A10")
        self.assertAlmostEqual(co["hist"][-1]["cash"], 60)
        self.assertEqual(co["import_map"]["stale"], ["inventory"])  # no such row: the rules' reading stands, and it's said
        self.assertAlmostEqual(co["hist"][-1]["inventory"], 190)
        self.assertTrue(any(n.startswith("Inventories: the row chosen for it ('Stock of goods')") for n in model.data_checks(co)), model.data_checks(co))

    def test_the_analysts_forecast_years_become_the_analyst_case(self):
        """The E columns are kept as the analyst's forecast; as drivers, year by year, they give back the analyst's own
        revenue, profit and net block; a value outside the limits falls back to the base case, and is said."""
        co = read(separate())
        a = co["analyst"]
        self.assertEqual(model.labels(a["dates"]), ["FY2024", "FY2025"])
        self.assertEqual((a["lines"][0]["revenue"], a["lines"][1]["pat"], a["lines"][0]["dividend"]), (1400, 281, 45))
        base = model.expand({k: {"start": v} for k, v in model.default_assumptions(co["hist"]).items()}, 2)
        case = model.analyst_case(co["hist"], a, base, {"payout": (0.0, 0.18, "a share of net profit")})
        self.assertAlmostEqual(case["drivers"]["growth"][0], 1400 / 1250 - 1)
        self.assertEqual((case["source"]["growth"], case["source"]["dpo"], case["source"]["payout"]), ("analyst", "base", "mixed"))
        self.assertEqual([(k, t) for k, t, _ in case["dropped"]], [("payout", 0)])  # 45 / 246 = 18.3% is over an 18% limit; 50 / 281 = 17.8% is not
        rows = model.project(co["hist"], case["drivers"], 2)
        for r, x in zip(rows, a["lines"]):
            for k in ("revenue", "pat", "net_block"):
                self.assertAlmostEqual(r[k], x[k], places=6, msg=k)
        self.assertNotIn("analyst", read(separate(years=["FY 20-21 A", "FY 21-22 A", "FY 22-23 A", "FY 23-24 A", "FY 24-25 A"])))
        paths = model.expand({"growth": {"start": 0.1, "end": 0.3, "path": [0.1, 0.2, 0.3]}}, 5)["growth"]
        self.assertEqual(paths, [0.1, 0.2, 0.3, 0.3, 0.3])  # a path wins over start/end; its last year holds

    def test_real_companies_in_every_layout(self):
        """Ten companies' real statements (tests/fixtures/statements.json) in each analyst layout of
        tests/workbook_layouts.py: every model line, every year, within 0.5%."""
        from tests import workbook_layouts as L
        for lname, make in L.LAYOUTS.items():
            for sym in L.DATA:
                with self.subTest(layout=lname, company=sym):
                    co = read(make(sym), sym)
                    ys = L.years(sym)
                    self.assertEqual(len(co["hist"]), len(ys), model.labels(co["dates"]))
                    for y, h in zip(ys, co["hist"]):
                        for k, want in L.expected(y).items():
                            if want is not None:
                                self.assertIsNotNone(h.get(k), k)
                                self.assertLessEqual(abs(h[k] - want), max(0.05, 0.005 * abs(want)), (k, h[k], want))


if __name__ == "__main__":
    unittest.main()
