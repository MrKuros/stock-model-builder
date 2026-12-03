"""LBO (lbo.py): hand-calculated cases. Run: .venv/bin/python -m tests.test_lbo"""
import unittest

from tests.office import soffice
from backend import lbo

FLAT = [{"ebitda": 100.0, "dep": 10.0, "capex": 10.0, "dnwc": 0.0, "tax_rate": 0.25}] * 5
ONE = {"name": "Term loan", "multiple": 4.0, "rate": 0.10, "amort": 0.0, "sweep": True, "pik": False}


def deal(**kw):
    return {**lbo.DEFAULTS, "entry_multiple": 8.0, "exit_multiple": 8.0, "years": 1, "fees": 0.0, "financing_fees": 0.0,
            "tranches": [dict(ONE)], **kw}


class OneYear(unittest.TestCase):
    def test_sweep_returns_and_bridge(self):
        r = lbo.run(100.0, FLAT, deal())
        # EV 800, debt 400, equity 400. Year 1: interest 40; tax (100-10-40) x 25% = 12.5;
        # cash for debt 100 - 12.5 - 10 - 40 = 37.5, all swept: debt 362.5. Exit 800 - 362.5 = 437.5
        self.assertEqual((r["uses"]["ev"], r["sources"]["debt"], r["sources"]["equity"]), (800, 400, 400))
        y = r["schedule"][0]
        self.assertAlmostEqual(y["tax"], 12.5)
        self.assertAlmostEqual(y["cfads"], 37.5)
        self.assertAlmostEqual(y["balances"][0], 362.5)
        self.assertAlmostEqual(r["returns"]["equity_out"], 437.5)
        self.assertAlmostEqual(r["returns"]["moic"], 437.5 / 400)
        self.assertAlmostEqual(r["returns"]["irr"], 437.5 / 400 - 1)
        b = r["bridge"]
        self.assertAlmostEqual(b["deleveraging"], 37.5)
        self.assertAlmostEqual(b["total"], r["returns"]["equity_out"] - r["returns"]["equity_in"])

    def test_fees_growth_and_multiple_in_the_bridge(self):
        ops = [dict(FLAT[0], ebitda=120.0)] * 2
        r = lbo.run(100.0, ops, deal(years=2, exit_multiple=9.0, fees=0.02, financing_fees=0.01, min_cash=20.0))
        self.assertAlmostEqual(r["uses"]["fees"], 0.02 * 800 + 0.01 * 400)
        self.assertAlmostEqual(r["uses"]["total"], 800 + 20 + 20)
        b = r["bridge"]
        self.assertAlmostEqual(b["ebitda_growth"], 20 * 8)
        self.assertAlmostEqual(b["multiple"], 1 * 120)
        self.assertAlmostEqual(b["fees"], -20)
        self.assertAlmostEqual(b["total"], r["returns"]["equity_out"] - r["returns"]["equity_in"])
        self.assertAlmostEqual(r["returns"]["irr"], (r["returns"]["equity_out"] / r["returns"]["equity_in"]) ** 0.5 - 1)


class Mechanics(unittest.TestCase):
    def test_amortisation_pik_and_revolver(self):
        pik = {"name": "Mezzanine", "multiple": 1.0, "rate": 0.14, "amort": 0.0, "sweep": False, "pik": True}
        amort = dict(ONE, multiple=3.0, amort=0.2, sweep=False)
        r = lbo.run(100.0, FLAT, deal(tranches=[amort, pik]))
        y = r["schedule"][0]
        self.assertAlmostEqual(y["balances"][1], 100 * 1.14, msg="PIK interest accrues to the balance")
        self.assertAlmostEqual(y["mandatory"][0], 0.2 * 300)
        # tax deducts the PIK interest too: (100 - 10 - 30 - 14) x 25%
        self.assertAlmostEqual(y["tax"], (100 - 10 - 30 - 14) * 0.25)
        # a cash shortfall is met by the revolver, repaid first the next year
        tight = [dict(FLAT[0], capex=90.0), dict(FLAT[0])]
        r = lbo.run(100.0, tight, deal(years=2))
        self.assertGreater(r["schedule"][0]["revolver_draw"], 0)
        self.assertAlmostEqual(r["schedule"][0]["cash"], 0.0)
        self.assertGreater(r["schedule"][1]["revolver_repay"], 0)

    def test_covenants_and_errors(self):
        r = lbo.run(100.0, FLAT, deal(max_leverage=3.0))
        self.assertTrue(any(b["test"] == "Net debt / EBITDA" for b in r["breaches"]))
        self.assertIn("error", lbo.run(100.0, FLAT, deal(tranches=[dict(ONE, multiple=9.0)])))
        self.assertTrue(lbo.run(-5.0, FLAT, deal())["error"])
        self.assertTrue(lbo.analyse(100.0, FLAT, {}, None)["error"])


class Grids(unittest.TestCase):
    def test_irr_rises_with_exit_multiple_and_defaults(self):
        a = lbo.analyse(100.0, FLAT, {"years": 3}, 8.0)
        self.assertIsNone(a["error"])
        self.assertEqual(a["inputs"]["exit_multiple"], 8.0, "exit defaults to the entry multiple")
        row = a["grid_multiples"]["irr"][2]
        self.assertTrue(all(x < y for x, y in zip(row, row[1:])), row)
        col = [r[2] for r in a["grid_multiples"]["irr"]]
        self.assertTrue(all(x > y for x, y in zip(col, col[1:])), "a higher entry price lowers the IRR")
        self.assertEqual(a["grid_leverage"]["years"], [1, 2, 3, 4, 5])


class ExcelParity(unittest.TestCase):
    """The LBO sheet's formulas, recalculated by LibreOffice, equal run(): revolver, PIK, amortisation, partial sweep."""
    def test_sheet_matches_engine(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        import openpyxl
        if not shutil.which("soffice"):
            self.skipTest("LibreOffice (soffice) not installed")
        ops = [dict(FLAT[0], capex=130.0), dict(FLAT[0], ebitda=110.0), dict(FLAT[0], ebitda=125.0, dnwc=8.0), dict(FLAT[0], ebitda=140.0)]
        tr = [dict(ONE, multiple=3.0, amort=0.1), {"name": "Mezzanine", "multiple": 1.0, "rate": 0.14, "amort": 0.0, "sweep": False, "pik": True},
              dict(ONE, name="Term loan B", multiple=0.5, rate=0.12, amort=0.01)]
        r = lbo.analyse(100.0, ops, {"entry_multiple": 9.0, "exit_multiple": 10.0, "years": 4, "min_cash": 15.0, "sweep": 0.75,
                                     "fees": 0.02, "financing_fees": 0.015, "tranches": tr}, None)
        self.assertIsNone(r["error"])
        self.assertGreater(r["schedule"][0]["revolver_draw"], 0, "the case exercises the revolver")
        wb = openpyxl.Workbook()
        lbo.excel(wb, r, {"pct": "0.0%", "num": "#,##0.0", "x": '0.0"x"'})
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "in" / "l.xlsx"
            src.parent.mkdir()
            wb.save(src)
            subprocess.run(soffice("--headless", "--convert-to", "xlsx", "--outdir", t, str(src)), check=True, capture_output=True, timeout=120)
            ws = openpyxl.load_workbook(Path(t) / "l.xlsx", data_only=True)["LBO"]
        got = {ws.cell(i, 1).value: [ws.cell(i, j).value for j in range(2, 7)] for i in range(1, ws.max_row + 1)}
        for label, key in (("Total debt", "debt"), ("Cash", "cash"), ("Revolver: closing", "revolver"), ("Tax", "tax"), ("Cash for debt service", "cfads")):
            for t, y in enumerate(r["schedule"]):
                self.assertAlmostEqual(got[label][1 + t], y[key], places=6, msg=(label, t))
        self.assertAlmostEqual(got["Sponsor equity"][0], r["sources"]["equity"], places=6)
        self.assertAlmostEqual(got["IRR"][0], r["returns"]["irr"], places=9)
        self.assertAlmostEqual(got["Money multiple"][0], r["returns"]["moic"], places=9)
        self.assertEqual([got["Covenant broken (1 = yes)"][1 + t] for t in range(4)],
                         [1 if any(b["year"] == t + 1 for b in r["breaches"]) else 0 for t in range(4)])


if __name__ == "__main__":
    unittest.main()
