"""Tables for Excel's "From Web" (backend/tables.py, /api/table/...): the CSV holds the saved model's own numbers
(reported years, then the forecast for the case the model is set to), its column names never change, the newest saved
version is read, and only a valid company folder inside the library is ever opened. Run on the sample company (with
quarters) and a bank. Run: .venv/bin/python -m tests.test_tables"""
import copy
import csv
import io
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import lender, model, server, sources, tables
from tests.test_model import bank_company


def rows_of(text):
    assert text.startswith("﻿"), "a byte-order mark, so Excel reads UTF-8"
    return list(csv.reader(io.StringIO(text[1:])))


def num(s):
    return None if s == "" else float(s)


class Tables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root, self.models, self.site, self.cache = Path(self.tmp.name), server.MODELS, sources.SITE_API, server.CACHE_HOME
        server.MODELS, sources.SITE_API, server.CACHE_HOME = self.root, True, None  # never the real library; the app on your computer
        self.client = TestClient(server.app)
        parsed = self.client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        sc = {s: copy.deepcopy(base) for s in model.SCENARIOS}
        sc["bull"]["growth"] = {"start": 0.25, "end": 0.10}  # so the bull case differs from base
        self.doc = server.ModelDoc.model_validate({"version": 6, "company": parsed["company"], "n": 5, "scenarios": sc,
                                                   "active": "bull"})
        self.id, _ = server.save_model(self.doc, self.root, now=datetime(2026, 11, 2, 9, 0))
        self.slug = self.id.split("/")[0]
        b = bank_company()
        self.bank = server.ModelDoc.model_validate({"version": 6, "company": b, "n": 5, "scenarios": {
            s: {k: {"start": v, "end": None} for k, v in lender.defaults(b["hist"]).items()} for s in model.SCENARIOS}})
        self.bank_slug = server.save_model(self.bank, self.root)[0].split("/")[0]

    def tearDown(self):
        server.MODELS, sources.SITE_API, server.CACHE_HOME = self.models, self.site, self.cache
        self.tmp.cleanup()

    def get(self, path):
        r = self.client.get(path)
        self.assertEqual(r.status_code, 200, r.text)
        return r

    def test_headers_never_change(self):
        """Excel's saved query steps name the columns, so a rename breaks every workbook that loads the table."""
        self.assertEqual(tables.HEAD, ("company", "table", "line", "key", "unit", "period", "period_end", "type", "value"))
        for name in tables.STATEMENTS:
            r = self.get(f"/api/table/{self.slug}/{name}.csv")
            self.assertTrue(r.headers["content-type"].startswith("text/csv"))
            self.assertEqual(tuple(rows_of(r.text)[0]), tables.HEAD, name)
        self.assertEqual(tuple(rows_of(self.get("/api/table/library.csv").text)[0]), tables.LIBRARY)

    def test_statements_match_the_model(self):
        co, sc, n, out = self.doc.projection()
        proj, inputs = out["bull"], model.expand(sc["bull"], n)
        labels = [y + "A" for y in model.labels(co["dates"])] + [model.fy(d, True) for d in model.projected_dates(co, n)]
        got = {}
        for name in ("profit-and-loss", "balance-sheet", "cash-flow", "ratios"):
            for r in rows_of(self.get(f"/api/table/{self.slug}/{name}.csv").text)[1:]:
                self.assertEqual((r[0], r[1]), (co["name"], name))
                got[(r[3], r[5])] = (num(r[8]), r[7], r[4])
        nh = len(co["hist"])
        for i, y in enumerate(labels):
            want = co["hist"][i] if i < nh else proj[i - nh]
            for k in ("revenue", "pat", "borrowings", "cash", "cfo", "roce"):
                v, typ, _ = got[(k, y)]
                self.assertAlmostEqual(v, want[k], places=3, msg=(k, y))
                self.assertEqual(typ, "reported" if i < nh else "forecast (bull case)")
        # drivers: as they were in a reported year, as assumed (the active case's path) in a forecast year
        self.assertAlmostEqual(got[("growth", labels[nh - 1])][0], model.ratios(co["hist"])[-1]["growth"], places=4)
        self.assertAlmostEqual(got[("growth", labels[nh])][0], inputs["growth"][0], places=4)
        self.assertAlmostEqual(got[("growth", labels[-1])][0], 0.10, places=4)
        self.assertEqual(got[("ebitda_margin", labels[0])][2], "fraction (0.15 = 15%)")
        self.assertEqual(got[("revenue", labels[0])][2], "Rs crore")

    def test_quarters(self):
        q = self.doc.upgraded()["quarters"]
        rows = rows_of(self.get(f"/api/table/{self.slug}/quarters.csv").text)[1:]
        sales = [num(r[8]) for r in rows if r[3] == "sales"]
        self.assertEqual(sales, [round(v, 4) for v in q["rows"]["sales"]])
        opm = [r for r in rows if r[3] == "opm"][-1]
        self.assertAlmostEqual(num(opm[8]), q["rows"]["op_profit"][-1] / q["rows"]["sales"][-1], places=4)
        self.assertEqual(rows[-1][6], q["dates"][-1].date().isoformat())
        self.assertIn("", [r[8] for r in rows if r[3] == "tax"], "a quarter the export left blank stays blank, never 0")

    def test_library(self):
        rows = rows_of(self.get("/api/table/library.csv").text)
        self.assertEqual([r[0] for r in rows[1:]], sorted([self.doc.company.name, self.bank.company.name], key=str.lower))
        listed = {m["company"]: m for m in server.latest_models(self.root)}
        for r in rows[1:]:
            m, d = listed[r[0]], dict(zip(tables.LIBRARY, r))
            self.assertEqual(d["slug"], m["id"].split("/")[0])
            for case in ("bear", "base", "bull"):
                self.assertAlmostEqual(num(d[f"fair_value_{case}"]), m["values"][case], places=3)
            self.assertAlmostEqual(num(d["cmp"]), m["price"], places=3)
            self.assertAlmostEqual(num(d["revenue"]), m["history"]["lines"]["revenue"][-1], places=3)

    def test_newest_version(self):
        later = self.doc.model_copy(update={"n": 3})
        server.save_model(later, self.root, now=datetime(2026, 11, 3, 9, 0))
        server.save_model(self.doc, self.root, now=datetime(2026, 11, 3, 18, 0), keep=True)  # 3 Nov kept as -0900
        self.assertTrue((self.root / self.slug / "2026-11-03-0900.json").exists())
        rows = rows_of(self.get(f"/api/table/{self.slug}/profit-and-loss.csv").text)
        self.assertEqual(sum(r[3] == "revenue" and r[7].startswith("forecast") for r in rows), 5,
                         "the day's own file, not the copy kept earlier that day")

    def test_lender(self):
        rows = rows_of(self.get(f"/api/table/{self.bank_slug}/ratios.csv").text)
        self.assertIn("adv_growth", {r[3] for r in rows})
        self.assertIn("gnpa_pct", {r[3] for r in rows})
        for name in ("cash-flow", "quarters"):
            r = self.client.get(f"/api/table/{self.bank_slug}/{name}.csv")
            self.assertEqual(r.status_code, 404, name)
            self.assertIn("has no", r.json()["detail"])
        # a bank with quarters: its table holds the lender lines (NII, provisions, GNPA %), not revenue and EBITDA
        withq = self.bank.model_copy(deep=True)
        withq.company.name = "Quarterly Bank Ltd"
        withq.company.quarters = server.Quarters(dates=[datetime(2025, 12, 31)], rows={
            k: [0.02 if k == "gnpa_pct" else None if k == "advances" else 10.0] for k in lender.Q_KEYS})
        slug = server.save_model(withq, self.root)[0].split("/")[0]
        rows = rows_of(self.get(f"/api/table/{slug}/quarters.csv").text)[1:]
        self.assertEqual([r[3] for r in rows], list(lender.Q_KEYS))
        self.assertEqual({r[3]: r[-1] for r in rows}["gnpa_pct"], "0.02")

    def test_html_and_web_query(self):
        h = self.get(f"/api/table/{self.slug}/profit-and-loss.html").text
        self.assertIn("<th>FY2025A</th>", h)
        self.assertEqual(h.count("<tr>"), 1 + len(tables._lines(("PROFIT & LOSS",), False)))
        r = self.get(f"/api/table/{self.slug}/profit-and-loss.iqy")
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertEqual(r.text.split("\r\n")[:3], ["WEB", "1", f"http://testserver/api/table/{self.slug}/profit-and-loss.html"])
        self.assertIn("/api/table/library.html", self.get("/api/table/library.iqy").text)
        name = self.doc.company.name
        evil = self.doc.model_copy(deep=True)
        evil.company.name = "<script>x</script> Ltd"
        s = server.save_model(evil, self.root)[0].split("/")[0]
        self.assertNotIn("<script>", self.get(f"/api/table/{s}/ratios.html").text, f"names are escaped ({name})")

    def test_only_library_folders(self):
        (self.root / "_cache").mkdir()
        (self.root / "_cache" / "2026-01-01.json").write_text("{}")
        outside = Path(self.tmp.name + "-outside")
        outside.mkdir()
        (self.root / "linked").symlink_to(outside)
        (outside / "2026-01-01.json").write_bytes((self.root / f"{self.id}.json").read_bytes())
        try:
            for path, code in [("/api/table/_cache/ratios.csv", 422), ("/api/table/Test-Industries/ratios.csv", 422),
                               ("/api/table/a..b/ratios.csv", 422), ("/api/table/..%2F..%2Fetc/ratios.csv", 404),
                               ("/api/table/%2E%2E/ratios.csv", 422), ("/api/table/linked/ratios.csv", 422),
                               ("/api/table/nobody/ratios.csv", 404), (f"/api/table/{self.slug}/secrets.csv", 404),
                               (f"/api/table/{self.slug}/ratios.json", 404), (f"/api/table/{self.slug}/ratios.exe", 404),
                               ("/api/table/library.exe", 404)]:
                r = self.client.get(path)
                self.assertEqual(r.status_code, code, path)
                self.assertNotIn("Test Industries", r.text, path)
        finally:
            (self.root / "linked").unlink()
            for p in outside.iterdir():
                p.unlink()
            outside.rmdir()
        self.assertEqual(self.client.post("/api/table/library.csv").status_code, 405, "read-only")

    def test_hosted_site_has_none(self):
        """The shared site keeps models in the visitor's browser, so there is nothing for Excel to read there."""
        with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
            from backend import demo_server
        sources.SITE_API, server.MODELS, server.CACHE_HOME = True, self.root, None  # importing it flips these process-wide
        r = TestClient(demo_server.app).get("/api/table/library.csv")
        self.assertIn(r.status_code, (404, 405))


if __name__ == "__main__":
    unittest.main(verbosity=2)
