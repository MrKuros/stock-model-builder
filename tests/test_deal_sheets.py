"""The Merger, Sum of the parts, Quality of earnings and Credit sheets, recalculated by LibreOffice, equal the engines.
Run: .venv/bin/python -m tests.test_deal_sheets"""
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.office import soffice
import openpyxl
from fastapi.testclient import TestClient

from backend import demo_server
from backend import model
from tests.test_demo import request_for


class Parity(unittest.TestCase):
    def test_sheets(self):
        if not shutil.which("soffice"):
            self.skipTest("LibreOffice (soffice) not installed")
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        body["valuation"] = {**body["valuation"], "price": 1600, "shares": 5}
        tgt = c.post("/api/merger/target", json={"company": body["company"], "scenarios": body["scenarios"], "valuation": {**body["valuation"], "price": 800}}).json()
        body["deals"] = {"merger": {"target": tgt, "synergies": 50, "integration": 20, "stock": 0.4, "cash_used": 100},
                         "sotp": {"parts": [{"name": "Core", "kind": "segment", "ebitda": 400, "multiple": 11}, {"name": "Listed sub", "kind": "listed", "value": 900},
                                            {"name": "Land", "kind": "other", "value": 150}], "holdco_discount": 0.25},
                         "qoe": {"adjustments": [{"label": "VRS", "amount": 25}, {"label": "Gain", "amount": -10}], "debt_like": [{"label": "Gratuity", "amount": 18}]}}
        d = c.post("/api/project", json=body).json()
        x = c.post("/api/export", json=body)
        self.assertEqual(x.status_code, 200, x.text[:300])
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "in" / "m.xlsx"
            src.parent.mkdir()
            src.write_bytes(x.content)
            subprocess.run(soffice("--headless", "--convert-to", "xlsx", "--outdir", t, str(src)), check=True, capture_output=True, timeout=180)
            wb = openpyxl.load_workbook(Path(t) / "m.xlsx", data_only=True)
        by_label = lambda ws: {ws.cell(r, 1).value: r for r in range(1, ws.max_row + 1)}  # noqa: E731
        m, ws = d["deals"]["merger"], wb["Merger"]
        rows = by_label(ws)
        for y, yr in enumerate(m["years"]):
            self.assertAlmostEqual(ws.cell(rows["Accretion / (dilution)"], 2 + y).value, yr["accretion"], places=9)
            self.assertAlmostEqual(ws.cell(rows["Synergies to break even"], 2 + y).value, yr["breakeven_synergies"], places=6)
        self.assertAlmostEqual(ws.cell(rows["Goodwill"], 2).value, m["deal"]["goodwill"], places=6)
        s, ws = d["deals"]["sotp"], wb["Sum of the parts"]
        self.assertAlmostEqual(ws.cell(by_label(ws)["Value per share, Rs"], 2).value, s["per_share"], places=6)
        q, ws = d["deals"]["qoe"], wb["Quality of earnings"]
        rows = by_label(ws)
        self.assertAlmostEqual(ws.cell(rows["Normalised EBITDA"], 2).value, q["normalised_ebitda"], places=6)
        self.assertAlmostEqual(ws.cell(rows["Working-capital peg, Rs cr"], 2).value, q["peg"], places=6)
        self.assertAlmostEqual(ws.cell(rows["Adjusted net debt"], 2).value, q["adjusted_net_debt"], places=6)
        cr, ws = d["quality"]["credit"], wb["Credit"]
        rows = by_label(ws)
        for k, label in (("nd_ebitda", "Net debt / EBITDA"), ("ebitda_cover", "EBITDA / interest"), ("debt_equity", "Debt / equity"),
                         ("cfo_debt", "Cash from operations / debt")):
            got = ws.cell(rows[label], 1 + len(cr)).value
            if cr[-1][k] is None:  # NM in Python is blank in Excel
                self.assertIn(got, (None, ""), msg=label)
            else:
                self.assertAlmostEqual(got, cr[-1][k], places=9, msg=label)

    def test_moved_out_and_minority_floor(self):
        """The DCF bridge's conventions everywhere: a business moved out of the base year leaves QoE and Credit net
        debt and the last-year multiples (with its EBITDA); SOTP minorities only claim positive equity."""
        if not shutil.which("soffice"):
            self.skipTest("LibreOffice (soffice) not installed")
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        body["valuation"] = {**body["valuation"], "price": 1600, "shares": 5}
        h = body["company"]["hist"][-1]  # net debt above the parts' value (balance sheet still ties)
        h.update(borrowings=h["borrowings"] + 1000, reserves=h["reserves"] - 1000)
        for s in body["scenarios"].values():
            s["mi_pct"] = {"start": -0.15, "end": None}
        last = model.labels([datetime.fromisoformat(str(x)[:10]) for x in body["company"]["dates"]])[-1]
        body["notes"] = {"adj:moved_out": {"year": last, "revenue": 0.2 * h["revenue"], "ebitda": 0.3 * h["ebitda"],
                                           "assets": 0.2 * h["net_block"], "debt": 300.0, "reason": "demerged"}}
        body["deals"] = {"sotp": {"parts": [{"name": "Core", "kind": "segment", "ebitda": 10, "multiple": 5}], "holdco_discount": 0.2},
                         "qoe": {"adjustments": [], "debt_like": []}}
        d = c.post("/api/project", json=body).json()
        nd = -d["deals"]["bridge"]["net"]
        self.assertAlmostEqual(d["deals"]["qoe"]["net_debt"], nd, places=9)
        self.assertAlmostEqual(d["quality"]["credit"][-1]["net_debt"], nd, places=9)
        s = d["deals"]["sotp"]
        self.assertLess(s["ev"] + s["net"], 0)
        self.assertAlmostEqual(s["equity"], s["ev"] + s["net"], places=9)  # no minority claim on negative equity
        v = d["valuation"]
        pl, ebitda = v["scenarios"]["base"]["multiples"]["price_last"], d["deals"]["target"]["ltm"]["ebitda"]
        self.assertAlmostEqual(pl["ev_ebitda"], (1600 * 5 / (1 - v["nci"]) + nd) / ebitda, places=9)
        x = c.post("/api/export", json=body)
        self.assertEqual(x.status_code, 200, x.text[:300])
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "in" / "m.xlsx"
            src.parent.mkdir()
            src.write_bytes(x.content)
            subprocess.run(soffice("--headless", "--convert-to", "xlsx", "--outdir", t, str(src)), check=True, capture_output=True, timeout=180)
            wb = openpyxl.load_workbook(Path(t) / "m.xlsx", data_only=True)
        by_label = lambda ws: {ws.cell(r, 1).value: r for r in range(1, ws.max_row + 1)}  # noqa: E731
        ws = wb["Sum of the parts"]
        self.assertAlmostEqual(ws.cell(by_label(ws)["Equity"], 2).value, s["equity"], places=6)
        ws = wb["Quality of earnings"]
        self.assertAlmostEqual(ws.cell(by_label(ws)["Net debt (borrowings and leases - cash - investments)"], 2).value, nd, places=6)
        cr, ws = d["quality"]["credit"], wb["Credit"]
        rows = by_label(ws)
        for k, label in (("debt_ebitda", "Debt / EBITDA"), ("nd_ebitda", "Net debt / EBITDA"), ("debt_equity", "Debt / equity"),
                         ("cfo_debt", "Cash from operations / debt")):
            for y in (-2, -1):
                got = ws.cell(rows[label], 2 + len(cr) + y).value
                if cr[y][k] is None:
                    self.assertIn(got, (None, ""), msg=label)
                else:
                    self.assertAlmostEqual(got, cr[y][k], places=9, msg=label)
        vs = wb["Valuation"]
        rows = by_label(vs)
        self.assertEqual(vs.cell(rows["P/E"] - 1, 5).value, f"Price, {last} ex moved-out business")
        for i, b in enumerate(("price_last", "price_next", "value_last", "value_next")):
            want = v["scenarios"][model.SCENARIOS[wb["Assumptions"]["B3"].value - 1]]["multiples"][b]["ev_ebitda"]
            self.assertAlmostEqual(vs.cell(rows["EV/EBITDA"], 5 + i).value, want, places=9, msg=b)
        # TTM at today's price stays as reported (the quarters still hold the business moved out), so it says so
        t = v["ttm"]
        self.assertTrue(t["moved_out"] and t["pe"] and t["ev_ebitda"], t)
        self.assertEqual(vs.cell(rows["P/E"] - 1, 9).value, "Price, TTM Dec 2025 as reported")
        for label, k in (("P/E", "pe"), ("EV/EBITDA", "ev_ebitda")):
            self.assertAlmostEqual(vs.cell(rows[label], 9).value, t[k], places=9, msg=label)
        self.assertIn(vs.cell(rows["P/B"], 9).value, (None, ""))

    def test_blank_parts_left_out(self):
        """An "Add a part" row never filled in doesn't reach the sheet; with nothing filled there is no sheet."""
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        blank = {"name": "", "kind": "segment", "ebitda": None, "multiple": None, "value": None, "source": None}
        for parts, want in (([blank], None), ([blank, {**blank, "name": "Core", "ebitda": 400, "multiple": 11}], ["Core"])):
            body["deals"] = {"sotp": {"parts": parts, "holdco_discount": 0.2}}
            x = c.post("/api/export", json=body)
            self.assertEqual(x.status_code, 200, x.text[:300])
            with tempfile.TemporaryDirectory() as t:
                (Path(t) / "m.xlsx").write_bytes(x.content)
                wb = openpyxl.load_workbook(Path(t) / "m.xlsx")
            if want is None:
                self.assertNotIn("Sum of the parts", wb.sheetnames)
            else:
                ws = wb["Sum of the parts"]
                self.assertEqual([ws.cell(4 + i, 1).value for i in range(len(want))], want)
                self.assertEqual(ws.cell(4 + len(want), 1).value, None)


if __name__ == "__main__":
    unittest.main()
