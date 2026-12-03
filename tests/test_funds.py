"""Fund holdings (backend/funds.py): a fund house's monthly portfolio disclosure, uploaded, read by rules: header row
found by its columns on each scheme's sheet, the scheme's name above it, values in lakh made crore, % of NAV as a
fraction, equity shares only, companies matched by ISIN or name; the endpoint on the local and the hosted app.
Run: uv run python -m tests.test_funds"""
import io
import json
import unittest
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

from backend import funds, sources

HEAD = ["ISIN", "Name of the Instrument", "Industry / Rating", "Quantity", "Market/Fair Value\n( Rs. in Lacs)", "% to NAV"]


def portfolio(pct_as_percent=False):
    """Two schemes in a fund house's layout: a code column first, the scheme above the header, an equity section with
    a bond of the same company below."""
    wb = openpyxl.Workbook()
    wb.active.title = "Index"
    wb.active.append(["Index of schemes"])
    for code, scheme, rows in (
            ("GF", "Example Growth Mid Cap Fund (An open-ended equity scheme)", [
                ["MCEX02", "INE745G01043", "Multi Commodity Exchange of India Limited", "Capital Markets", 4901000, 156283.09, 0.032],
                ["HDFB03", "INE040A01034", "HDFC Bank Limited", "Banks", 2896822, 20069.18, 0.0274],
                ["CFG01", "INE591G01025", "Coforge Limited", "IT - Software", 700000, 14315, 0.0195]]),
            ("ST", "Example Short Term Fund (An open-ended debt scheme)", [
                ["HDFB09", "INE040A08AB1", "HDFC Bank Limited (7.8% NCD)", "CRISIL AAA", 500, 5010.5, 0.05]])):
        ws = wb.create_sheet(code)
        ws.append(["RLMF00", scheme])
        ws.append([None, "Monthly Portfolio Statement as on October 31,2026"])
        ws.append([])
        ws.append([None, *HEAD])
        ws.append([None, None, "Equity & Equity related"])
        for r in rows:
            ws.append([r[0], *r[1:6], r[6] * 100 if pct_as_percent else r[6]])
        ws.append([None, None, "Total"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


LIST = b"Company Name,Industry,Symbol,Series,ISIN Code\nHDFC Bank Ltd.,Financial Services,HDFCBANK,EQ,INE040A01034\n"


class Listed:
    def get(self, url, *a, **kw):
        assert url == sources.SECTOR_LIST
        return LIST, 0


class Funds(unittest.TestCase):
    def test_read_any_fund_house_layout(self):
        for as_percent in (False, True):
            p = funds.read(portfolio(as_percent), "oct.xlsx")
            self.assertEqual((p["fund_house"], p["month"], len(p["schemes"])), ("Example Growth", "October 31,2026", 2))
            h = p["schemes"][0]["holdings"][1]
            self.assertEqual((h["isin"], h["quantity"], h["value_cr"]), ("INE040A01034", 2896822.0, 200.6918))  # lakh -> crore
            self.assertAlmostEqual(h["pct_nav"], 0.0274)

    def test_holders_by_isin_or_name_equity_only(self):
        p = funds.read(portfolio(), "oct.xlsx")
        got = funds.holders(p, [{"symbol": "HDFCBANK", "name": "HDFC Bank"}, {"name": "Coforge Ltd"}, {"name": "Unheld Ltd"}],
                            funds.isins(Listed()))
        by = {g["name"]: g for g in got}
        self.assertEqual(set(by), {"HDFC Bank", "Coforge Ltd"})
        self.assertEqual(len(by["HDFC Bank"]["schemes"]), 1)  # its debenture in the debt scheme isn't shares
        self.assertEqual(by["HDFC Bank"]["shares"], 2896822.0)

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "save it as .xlsx"):
            funds.read(b"\xd0\xcf\x11\xe0 old xls", "old.xls")
        wb = openpyxl.Workbook()
        wb.active.append(["No holdings here"])
        buf = io.BytesIO()
        wb.save(buf)
        with self.assertRaisesRegex(ValueError, "by ISIN"):
            funds.read(buf.getvalue(), "x.xlsx")

    def test_endpoint_local_and_hosted(self):
        from backend import demo_server, server
        companies = json.dumps([{"symbol": "HDFCBANK", "name": "HDFC Bank Ltd"}])
        with patch.object(server, "nse", return_value=Listed()):
            for app in (server.app, demo_server.app):
                r = TestClient(app).post("/api/funds/holders", files={"file": ("oct.xlsx", portfolio())}, data={"companies": companies})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual([h["symbol"] for h in r.json()["holders"]], ["HDFCBANK"])
                bad = TestClient(app).post("/api/funds/holders", files={"file": ("x.xls", b"not a workbook")}, data={"companies": "[]"})
                self.assertEqual(bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
