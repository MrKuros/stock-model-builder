"""Deal analyses (deals.py): hand-calculated cases. Run: .venv/bin/python -m unittest test_deals"""
import copy
import unittest

from fastapi.testclient import TestClient

import deals
import demo_server
import model
from test_demo import request_for

BRIDGE = {"net": 100.0, "nci": 0.0, "shares": 10.0}  # net cash 100, 10 shares


class Stats(unittest.TestCase):
    def test_quartiles_match_excel_quartile_inc(self):
        # Excel: QUARTILE.INC({4,6,10,12,30},1) = 6, ,2 = 10, ,3 = 12
        s = deals.stats([12, None, 4, 30, 6, 10])
        self.assertEqual((s["n"], s["min"], s["q1"], s["median"], s["q3"], s["max"]), (5, 4, 6, 10, 12, 30))
        self.assertAlmostEqual(s["mean"], 12.4)
        # Excel: QUARTILE.INC({7.5,20},1) = 10.625
        self.assertAlmostEqual(deals.stats([7.5, 20])["q1"], 10.625)
        self.assertEqual(deals.stats([9])["q3"], 9)
        self.assertEqual(deals.stats([None])["n"], 0)


class Implied(unittest.TestCase):
    def test_ev_and_equity_multiples(self):
        # EV 10x 50 = 500; + net cash 100 = 600 equity; / 10 shares = 60
        self.assertAlmostEqual(deals.implied(10, "ev", 50, BRIDGE), 60)
        # minorities own 20% of the group's equity: 600 x 0.8 / 10 = 48
        self.assertAlmostEqual(deals.implied(10, "ev", 50, {**BRIDGE, "nci": 0.2}), 48)
        # P/E 15 x profit 20 = 300 equity / 10 = 30 (no bridge: already equity)
        self.assertAlmostEqual(deals.implied(15, "equity", 20, BRIDGE), 30)
        for bad in ((None, "ev", 50), (10, "ev", None), (10, "ev", -5), (1, "ev", 10)):
            if bad == (1, "ev", 10):  # EV 10 + net debt 200 -> negative equity: no value
                self.assertIsNone(deals.implied(*bad, {**BRIDGE, "net": -200}))
            else:
                self.assertIsNone(deals.implied(*bad, BRIDGE))


class Precedents(unittest.TestCase):
    def test_stake_gross_up_multiples_and_range(self):
        target = {"ltm": {"ebitda": 50, "revenue": 400, "pat": 20, "book": 300}, "ntm": {}}
        p = deals.precedents([
            {"name": "A", "ev": 500, "revenue": 1000, "ebitda": 100, "stake": 0.5},  # 100% EV 1000: 10x, 1x
            {"name": "B", "ev": 1200, "revenue": 800, "ebitda": 100},                # 12x, 1.5x
            {"name": "C", "ev": 900, "revenue": None, "ebitda": -20},                # no usable multiple
        ], target, BRIDGE)
        self.assertEqual([r["ev_ebitda"] for r in p["rows"]], [10, 12, None])
        ebitda = p["multiples"][0]
        self.assertEqual((ebitda["n"], ebitda["median"]), (2, 11))
        # median 11x on EBITDA 50 = EV 550, + 100 net cash = 650 / 10 = 65
        self.assertAlmostEqual(ebitda["implied"]["median"], 65)


class ExitMultiple(unittest.TestCase):
    def test_cross_check(self):
        # Two years of FCFF 100, 110 at 10%, g 4%, year-end discounting
        fcff, w, g = [100.0, 110.0], 0.10, 0.04
        x = model._dcf(fcff, [1, 2], w, g)
        scenario = {**x, "fcff": fcff}
        out = deals.exit_multiple(scenario, w, 200.0, 8.0, BRIDGE, [1, 2])
        self.assertAlmostEqual(out["implied_multiple"], x["tv"] / 200)
        tv = 1600.0
        ev = x["pv_sum"] + tv / 1.1 ** 2
        self.assertAlmostEqual(out["ev"], ev)
        self.assertAlmostEqual(out["value"], (ev + 100) / 10)
        # the growth that makes a Gordon TV equal 1600: 110 (1+g) / (0.1-g) = 1600
        gi = out["implied_g"]
        self.assertAlmostEqual(110 * (1 + gi) / (0.1 - gi), 1600)
        # mid-year periods (0.5, 1.5): the exit value is still discounted at the year end (2)
        mid = deals.exit_multiple({**model._dcf(fcff, [0.5, 1.5], w, g), "fcff": fcff}, w, 200.0, 8.0, BRIDGE, [0.5, 1.5])
        self.assertAlmostEqual(mid["ev"] - model._dcf(fcff, [0.5, 1.5], w, g)["pv_sum"], tv / 1.1 ** 2)
        self.assertIsNone(deals.exit_multiple({"ev": None}, w, 200.0, 8.0, BRIDGE, [1, 2]))


class ReviewCases(unittest.TestCase):
    """Cases an independent review found giving wrong numbers."""
    def test_moved_out_business_not_valued_twice(self):
        last = {"ebitda": 100.0, "revenue": 500.0, "pat": 40.0, "share_cap": 10.0, "reserves": 290.0,
                "ebitda_out": 20.0, "revenue_out": 100.0, "assets_out": 60.0, "debt_out": 10.0}
        t = deals.target_metrics(last, None)
        self.assertEqual((t["ltm"]["ebitda"], t["ltm"]["revenue"], t["ltm"]["book"]), (80.0, 400.0, 250.0))

    def test_football_skips_negative_and_failed_scenarios(self):
        dcf = {"bear": {"per_share": -40, "error": "no equity"}, "base": {"per_share": 30}, "bull": {"per_share": 80}}
        bar = deals.football(dcf, [], None, None, None, None)["bars"][0]
        self.assertEqual((bar["low"], bar["high"]), (30, 80))

    def test_exit_growth_matches_the_dcf_under_mid_year(self):
        fcff, w, g, period = [100.0, 110.0, 120.0], 0.12, 0.05, [0.5, 1.5, 2.5]
        x = model._dcf(fcff, period, w, g)
        # the exit multiple whose year-end value equals the Gordon value discounted at N - 0.5
        m = x["tv"] * (1 + w) ** -2.5 / (1 + w) ** -3 / 200.0
        out = deals.exit_multiple({**x, "fcff": fcff}, w, 200.0, m, BRIDGE, period)
        self.assertAlmostEqual(out["ev"], x["ev"])
        self.assertAlmostEqual(out["implied_g"], g)


class Football(unittest.TestCase):
    def test_bars_need_two_ends(self):
        dcf = {"bear": {"per_share": 80}, "base": {"per_share": 100}, "bull": {"per_share": 130}}
        ff = deals.football(dcf, [], None, None, {"low52": 70, "high52": None}, 95)
        self.assertEqual([(b["label"], b["low"], b["mid"], b["high"]) for b in ff["bars"]], [("DCF, bear to bull", 80, 100, 130)])
        self.assertEqual(ff["price"], 95)


class Endpoint(unittest.TestCase):
    """/api/project returns the deal outputs; the peers' NTM multiples come from their own base case."""
    def test_project_and_peer_ntm(self):
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        body["valuation"] = {**body["valuation"], "price": 1600, "shares": 5}
        for s, shift in (("bear", -0.03), ("bull", 0.03)):  # distinct scenarios, as the app's defaults are
            body["scenarios"][s]["growth"] = {"start": body["scenarios"][s]["growth"]["start"] + shift, "end": None}
        body["deals"] = {"precedents": [{"name": "A", "ev": 5000, "revenue": 2500, "ebitda": 500, "stake": 0.5}],
                         "exit_multiple": 9, "market": {"low52": 1200, "high52": 1900}}
        peer = copy.deepcopy(body)
        metrics = c.post("/api/peers/metrics", json={"company": peer["company"], "price": 1500, "shares": 5,
                                                      "scenarios": peer["scenarios"]}).json()["metrics"]
        for k in ("ntm_pe", "ntm_ev_ebitda", "ntm_ev_sales", "ev_sales"):
            self.assertIsNotNone(metrics[k], k)
        self.assertLess(metrics["ntm_ev_ebitda"], metrics["ev_ebitda"], "a growing company is cheaper on next year's EBITDA")
        body["peers"] = {"rows": [{"symbol": "UPLOAD-1", "name": "Peer", "metrics": metrics}], "chosen": ["UPLOAD-1"]}
        r = c.post("/api/project", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()["deals"]
        self.assertEqual(d["exit"]["source"], "typed")
        bars = {b["label"]: b for b in d["football"]["bars"]}
        self.assertLess(bars["DCF, bear to bull"]["low"], bars["DCF, bear to bull"]["high"])
        self.assertIn("Comps EV/EBITDA, NTM", bars)
        self.assertIn("52-week range", bars)
        ntm = next(x for x in d["comps"] if x["key"] == "ntm_ev_ebitda")
        self.assertAlmostEqual(ntm["median"], metrics["ntm_ev_ebitda"])
        # older documents without deal inputs still calculate
        del body["deals"]
        self.assertEqual(c.post("/api/project", json=body).status_code, 200)
        # an out-of-range deal input costs only the deal outputs, never the model (the pages stay up)
        bad = c.post("/api/project", json={**body, "deals": {"precedents": [{"ev": -5}], "lbo": {"fees": 0.5}}})
        self.assertEqual(bad.status_code, 200)
        self.assertIn("precedents", bad.json()["deal_input_error"])
        self.assertIn("lbo > fees", bad.json()["deal_input_error"])
        half = c.post("/api/project", json={**body, "deals": {"precedents": [{"ev": 500, "ebitda": 50}], "lbo": {"fees": 0.5}}}).json()
        self.assertEqual(half["deals"]["precedents"]["multiples"][0]["n"], 1, "a valid section survives a bad one")
        self.assertIsNotNone(bad.json()["valuation"]["scenarios"]["base"]["per_share"])
        self.assertEqual(c.post("/api/export", json={**body, "deals": {"lbo": {"fees": 0.5}}}).status_code, 200)


if __name__ == "__main__":
    unittest.main()


class ExcelParity(unittest.TestCase):
    """The Precedents and Comps sheets' formulas, recalculated by LibreOffice, equal the engine's numbers."""
    def test_sheets_match_engine(self):
        import io
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        import openpyxl
        if not shutil.which("soffice"):
            self.skipTest("LibreOffice (soffice) not installed")
        c = TestClient(demo_server.app)
        body = request_for(c.get("/api/sample").json())
        body["valuation"] = {**body["valuation"], "price": 1600, "shares": 5}
        body["deals"] = {"precedents": [{"name": "A", "ev": 5000, "revenue": 2500, "ebitda": 500, "stake": 0.5},
                                        {"name": "B", "ev": 3000, "revenue": 2000, "ebitda": 400},
                                        {"name": "C", "ev": 900, "revenue": 700, "ebitda": None}], "market": {"low52": 1200, "high52": 1900}}
        peers = []
        for i, price in enumerate((1200, 1500, 2100)):
            m = c.post("/api/peers/metrics", json={"company": body["company"], "price": price, "shares": 5, "scenarios": body["scenarios"]}).json()["metrics"]
            peers.append({"symbol": f"UPLOAD-{i + 1}", "name": f"Peer {i + 1}", "metrics": m})
        # a net-cash peer worth less than its cash, saved before the NM rule: negative EV multiples and P/E are NM
        peers.append({"symbol": "UPLOAD-4", "name": "Peer 4", "metrics": {**m, "ev_ebitda": -4.0, "ntm_ev_ebitda": -3.5, "pe": -10.0}})
        body["peers"] = {"rows": peers, "chosen": [p["symbol"] for p in peers]}
        d = c.post("/api/project", json=body).json()["deals"]
        self.assertEqual(next(r for r in d["comps"] if r["key"] == "ev_ebitda")["n"], 3, "the negative-EV peer is NM")
        self.assertEqual(next(r for r in d["comps"] if r["key"] == "ev_sales")["n"], 4)
        x = c.post("/api/export", json=body)
        self.assertEqual(x.status_code, 200, x.text[:300])
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "in" / "m.xlsx"
            src.parent.mkdir()
            src.write_bytes(x.content)
            subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", t, str(src)], check=True, capture_output=True, timeout=120)
            wb = openpyxl.load_workbook(Path(t) / "m.xlsx", data_only=True)
        self.assertIn("Football field", wb.sheetnames)
        ps = wb["Precedents"]
        cells = {ps.cell(r, 9).value: r for r in range(1, ps.max_row + 1) if ps.cell(r, 9).value in deals.STAT_LABELS}
        want = {m["key"]: m for m in d["precedents"]["multiples"]}
        for col, key in ((10, "ev_ebitda"), (11, "ev_revenue")):
            for label, k in zip(deals.STAT_LABELS, ("n", "min", "q1", "median", "mean", "q3", "max")):
                self.assertAlmostEqual(ps.cell(cells[label], col).value, want[key][k], places=6, msg=(key, label))
        implied = next(r for r in range(1, ps.max_row + 1) if ps.cell(r, 1).value == "EV/EBITDA on LTM EBITDA")
        for j, q in enumerate(("q1", "median", "q3")):
            self.assertAlmostEqual(ps.cell(implied, 2 + j).value, want["ev_ebitda"]["implied"][q], places=6)
        cs = wb["Comps"]
        self.assertEqual(next(cs.cell(r, 2).value for r in range(1, cs.max_row + 1) if cs.cell(r, 1).value == "Peer 4"), "NM")
        labels = {cs.cell(3, j).value: j for j in range(2, cs.max_column + 1)}
        row_of = {cs.cell(r, 1).value: r for r in range(1, cs.max_row + 1)}
        for r in d["comps"]:
            if r["n"] == 0:
                continue
            j = labels[r["label"]]
            for label, k in zip(deals.STAT_LABELS, ("n", "min", "q1", "median", "mean", "q3", "max")):
                self.assertAlmostEqual(cs.cell(row_of[label], j).value, r[k], places=6, msg=(r["key"], label))
            for k, q in (("Implied value per share: lower quartile", "q1"), ("median", "median"), ("upper quartile", "q3")):
                got, exp = cs.cell(row_of[k], j).value, r["implied"][q]
                if exp is None:
                    self.assertIn(got, (None, ""), (r["key"], q))
                else:
                    self.assertAlmostEqual(got, exp, places=6, msg=(r["key"], q))


class DeployAllowlist(unittest.TestCase):
    """Every local module the hosted backend imports is copied into the Vercel deployment."""
    def test_modules_listed(self):
        import ast
        import importlib.util
        from pathlib import Path
        root = Path(__file__).parent
        spec = importlib.util.spec_from_file_location("prep", root / "scripts" / "prepare_vercel_demo.py")
        prep = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prep)
        seen, todo = set(), ["demo_server.py"]
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            for node in ast.walk(ast.parse((root / f).read_text())):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                todo += [f"{n.split('.')[0]}.py" for n in names if (root / f"{n.split('.')[0]}.py").exists()]
        missing = sorted(seen - set(prep.MODULES))
        self.assertEqual(missing, [], f"add to scripts/prepare_vercel_demo.py MODULES: {missing}")
