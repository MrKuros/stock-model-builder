"""Insurers (insurer.py) on real NSE results filings kept as fixtures: the integrated filing (financials) XBRL of SBI
Life, HDFC Life and LIC (life) and ICICI Lombard, Star Health and New India Assurance (general), FY2025 and FY2026,
trimmed to the year's facts the template reads. The rules, the projection and valuation identities, EV and VNB from
notes, the Excel workbook against Python (LibreOffice, when installed), and the API with the network refused.
Run: .venv/bin/python -m tests.test_insurer"""
import io
import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

from backend import insurer, lender, model, server, sources

FIX = Path(__file__).parent / "fixtures" / "insurer"
ARCH = "https://nsearchives.nseindia.in/corporate/xbrl/"


def facts(name):
    return model.parse_xbrl((FIX / f"{name}.xml").read_bytes())


def company(sym, market=None):
    return insurer.from_filings(sym, [facts(f"{sym}_2025"), facts(f"{sym}_2026")], market)[0]


def scenarios(d, **base):
    b = {k: {"start": v, "end": None} for k, v in d.items()} | {k: {"start": v, "end": None} for k, v in base.items()}
    move = lambda sign: {k: {"start": p["start"] + insurer.SHIFT.get(k, 0) * sign, "end": None} for k, p in b.items()}  # noqa: E731
    return {"base": b, "bull": move(1), "bear": move(-1)}


TYPED = {"adj:insurer:FY2026": {"ev": 75000.0, "vnb": 6000.0}, "adj:insurer:FY2025": {"ev": 70000.0, "vnb": 5950.0}}


class Parse(unittest.TestCase):
    def test_life(self):
        """Each life filing gives the year as published (PAT, premiums by type, solvency, persistency), whichever way
        the filer typed its ratios (SBI Life types 88% as 0.0088)."""
        for name, pat, gross, fyp, sol, p13 in (("SBILIFE_2026", 2470.3, 101286.104, 21840.99, 1.90, 0.88),
                                                 ("SBILIFE_2025", 2413.296, 84984.629, 19371.622, 1.96, 0.87),
                                                 ("HDFCLIFE_2026", 1909.99, 79387.07, 13879.32, 1.77, 0.849),
                                                 ("LICI_2026", 57418.55, 536748.56, 41935.3, 2.35, 0.7464)):
            x = facts(name)
            self.assertEqual((x["kind"], x["consolidated"]), ("annual", False), name)
            r = insurer.filing_row(x["facts"])
            self.assertAlmostEqual(r["pat"], pat, 2, name)
            self.assertAlmostEqual(r["gross_premium"], gross, 2, name)
            self.assertAlmostEqual(r["fyp"], fyp, 2, name)
            self.assertEqual((r["solvency"], r["persist_13"]), (sol, p13), name)
            self.assertAlmostEqual(r["pbt"] - r["tax"], r["pat"], 2, "PBT less shareholders' tax is PAT")
            self.assertAlmostEqual(r["total_assets"], r["investments"] + r["cash"] + r["other_assets"], 6)
            self.assertNotIn("nep", r)

    def test_general(self):
        """Each general filing ties: underwriting profit + investment income + other = PBT, and the combined ratio
        worked out from the money lines (claims / NEP + costs / NWP) is the one the insurer files."""
        for name, pat, gwp, sol, combined in (("ICICIGI_2026", 2771.94, 30618.09, 2.67, 1.0336),
                                              ("ICICIGI_2025", 2508.29, 28257.74, 2.69, 1.028),
                                              ("STARHEALTH_2026", 556.97, 18621.92, 2.05, 1.0042),
                                              ("NIACL_2026", 1383.59, 47173.8, 1.84, 1.2255)):
            r = insurer.filing_row(facts(name)["facts"])
            self.assertAlmostEqual(r["pat"], pat, 2, name)
            self.assertAlmostEqual(r["gwp"], gwp, 2, name)
            self.assertEqual(r["solvency"], sol, name)
            self.assertAlmostEqual(r["uw"] + r["inv_income"] + r["other"], r["pbt"], 6)
            self.assertAlmostEqual(r["claims"] / r["nep"] + r["expenses"] / r["nwp"], combined, delta=0.001, msg=name)
            self.assertNotIn("ape", r)

    def test_formats(self):
        """Solvency and persistency as filers type them; a non-insurer's filing never reads insurer tags."""
        self.assertEqual([insurer.times(v) for v in (0.0194, 1.94, 194.0, None, 0.0)], [1.94, 1.94, 1.94, None, None])
        self.assertEqual([insurer.frac(v) for v in (0.0088, 0.88, 88.0)], [0.88, 0.88, 0.88])
        self.assertIsNone(insurer.tags({"InterestEarned", "ReservesAndSurplus"}))
        self.assertIsNone(insurer.filing_row({"pbt": 1.0, "pat": 1.0, "share_cap": 1.0}))


class Template(unittest.TestCase):
    def test_general(self):
        co = company("ICICIGI", {"price": 1686.0, "shares": 49.98})
        h, labels = co["hist"], model.labels(co["dates"])
        self.assertEqual((labels, insurer.kind_of(h), co["kind"], co["quarters"]), (["FY2025", "FY2026"], "general", "lender", None))
        self.assertEqual(insurer.data_checks(co), [])
        r = insurer.ratios(h)
        self.assertIsNone(r[0]["inv_yield"], "a yield needs the opening investments")
        self.assertAlmostEqual(r[1]["inv_yield"], h[1]["inv_income"] / (h[0]["investments"] + h[0]["cash"]), 12)
        self.assertAlmostEqual(r[1]["gwp_growth"], 30618.09 / 28257.74 - 1, 6)
        d = insurer.defaults(h)
        self.assertAlmostEqual(d["loss_ratio"], (13986.81 + 15828.47) / (19800.2 + 22263.57), 6, "ratio of sums")
        self.assertAlmostEqual(d["rsm_pct"] * 2.67 * h[-1]["nwp"], h[-1]["equity"], 6, "first solvency = the filed one")
        self.assertEqual(d["solvency_min"], 1.5)
        sc = scenarios(d, gwp_growth=0.30, solvency_min=2.8)  # fast growth against a 2.8x floor: equity is raised
        ex = {s: model.expand(sc[s], 5) for s in model.SCENARIOS}
        projs = {s: insurer.project(h, ex[s], 5) for s in model.SCENARIOS}
        p = projs["base"]
        self.assertTrue(all(abs(c["chk_bs"]) < 1e-6 for c in p))
        self.assertAlmostEqual(p[0]["inv_income"], d["inv_yield"] * (h[-1]["investments"] + h[-1]["cash"]), 6)
        self.assertAlmostEqual(p[0]["pbt"], p[0]["nep"] - p[0]["claims"] - p[0]["expenses"] + p[0]["inv_income"] + p[0]["other"], 6)
        self.assertGreater(sum(c["raised"] for c in p), 0)
        self.assertTrue(all(c["solvency"] >= 2.8 - 1e-9 for c in p), [c["solvency"] for c in p])
        v = insurer.valuation(projs, h, None, co["market"], inputs=ex, note=True)
        sv = v["scenarios"]["base"]
        self.assertEqual((v["insurer"], v["kind"]), ("general", "lender"))
        self.assertAlmostEqual(sv["equity"], v["book"] + sv["pv_sum"] + sv["pv_tv"], 6)
        self.assertAlmostEqual(sv["grid"][2][2], sv["per_share"], 9, "the grid's centre is the fair value")
        self.assertAlmostEqual((v["implied_roe"] - v["g"]) / (v["ke"] - v["g"]) * v["bvps"], 1686.0, 6, "implied RoE prices CMP")
        self.assertGreater(v["scenarios"]["bull"]["per_share"], sv["per_share"])
        self.assertGreater(sv["per_share"], v["scenarios"]["bear"]["per_share"])
        self.assertEqual({i["key"] for i in v["note"]["impact"]}, {"gwp_growth", "loss_ratio", "expense_ratio", "inv_yield"})
        radar = {f["key"]: f for f in insurer.forensic(h, labels)}
        self.assertEqual(set(radar), {"capital", "combined", "loss_ratio", "related"})
        self.assertEqual(radar["combined"]["severity"], "ok", radar["combined"])  # 103.4%, up 0.5 pp
        worse = [dict(x) for x in h]
        worse[-1].update(claims=worse[-1]["nep"] * 0.80, solvency=1.45)
        radar = {f["key"]: f["severity"] for f in insurer.forensic(worse, labels)}
        self.assertEqual((radar["combined"], radar["loss_ratio"], radar["capital"]), ("high", "high", "high"))
        m = insurer.peer_metrics(h, 1686.0, 49.98)
        self.assertAlmostEqual(m["combined"], r[1]["combined"], 12)
        self.assertEqual(set(m), {k for k, *_ in insurer.PEERS["general"]})
        json.dumps(v, allow_nan=False)

    def test_life(self):
        co = company("SBILIFE", {"price": 1825.3, "shares": 100.35})
        h, labels = co["hist"], model.labels(co["dates"])
        self.assertEqual(insurer.kind_of(h), "life")
        self.assertAlmostEqual(h[-1]["ape"], 21840.99 + 0.1 * 20710.311, 2, "APE = FYP + 10% of single premium")
        r = insurer.ratios(h)
        self.assertAlmostEqual(r[1]["conservation"], 0.854, 3, "renewal over last year's FYP + renewal: the filed 85%")
        d = insurer.defaults(h)
        self.assertEqual((d["vnb_margin"], d["ev_unwind"]), (0.0, insurer.UNWIND), "no VNB typed: margin 0, never guessed")
        self.assertIn("vnb_margin", insurer.default_notes(h, labels_=labels))
        sc = scenarios(d)
        ex = {s: model.expand(sc[s], 5) for s in model.SCENARIOS}
        v = insurer.valuation({s: insurer.project(h, ex[s], 5) for s in model.SCENARIOS}, h, None, co["market"])
        self.assertIn("embedded value", v["error"])
        self.assertIsNone(v["scenarios"]["base"]["per_share"], "no EV, no fair value")
        self.assertGreater(v["pb"], 0, "P/B at CMP still shows")
        # EV and VNB typed for both years: margin, RoEV and the appraisal value
        co = insurer.with_kpis(co, TYPED)
        h = co["hist"]
        d = insurer.defaults(h)
        self.assertAlmostEqual(d["vnb_margin"], 6000.0 / h[-1]["ape"], 12)
        self.assertAlmostEqual(insurer.ratios(h)[-1]["roev"], (75000.0 - 70000.0 + h[-1]["dividend"]) / 70000.0, 12)
        sc = scenarios(d)
        ex = {s: model.expand(sc[s], 5) for s in model.SCENARIOS}
        projs = {s: insurer.project(h, ex[s], 5) for s in model.SCENARIOS}
        p = projs["base"]
        self.assertAlmostEqual(p[0]["vnb"], d["vnb_margin"] * p[0]["ape"], 6)
        self.assertAlmostEqual(p[0]["ev"], 75000.0 * (1 + insurer.UNWIND) + p[0]["vnb"] - p[0]["dividend"] + p[0]["raised"], 6)
        self.assertAlmostEqual(p[0]["renewal"], d["conservation"] * (h[-1]["fyp"] + h[-1]["renewal"]), 6)
        v = insurer.valuation(projs, h, None, co["market"], inputs=ex, note=True)
        sv, ke, g = v["scenarios"]["base"], v["ke"], v["g"]
        self.assertIsNone(v["error"])
        pv = sum(c["vnb"] / (1 + ke) ** (t + 1) for t, c in enumerate(p))
        tv = p[-1]["vnb"] * (1 + g) / (ke - g) / (1 + ke) ** 5
        self.assertAlmostEqual(sv["equity"], 75000.0 + pv + tv, 6, "appraisal = EV + PV of VNB + PV of terminal VNB")
        self.assertAlmostEqual(sv["grid"][2][2], sv["per_share"], 9)
        mcap = 1825.3 * 100.35
        self.assertAlmostEqual(v["pev"], mcap / 75000.0, 12)
        self.assertAlmostEqual(v["vnb_multiple_cmp"], (mcap - 75000.0) / 6000.0, 12)
        # the implied long-run VNB growth makes the appraisal value equal the market cap
        gi = v["implied_vnb_g"]
        self.assertAlmostEqual(75000.0 + sv["pv_sum"] + p[-1]["vnb"] * (1 + gi) / (ke - gi) / (1 + ke) ** 5, mcap, 4)
        self.assertGreater(v["scenarios"]["bull"]["per_share"], sv["per_share"])
        self.assertEqual({i["key"] for i in v["note"]["impact"]}, {"ape_growth", "vnb_margin"})
        radar = {f["key"]: f for f in insurer.forensic(h, labels)}
        self.assertEqual(set(radar), {"capital", "persistency", "vnb_margin", "expenses", "related"})
        self.assertEqual(radar["vnb_margin"]["severity"], "medium", radar["vnb_margin"]["fact"])  # 28.3% to 25.1%
        json.dumps(v, allow_nan=False)

    def test_kpis(self):
        """What you typed wins over an approved reading of the investor presentation; labels are matched by words."""
        notes = {"ar:insurer:FY2026": {"rows": [{"label": "Embedded value (Indian EV)", "amount": 74000.0},
                                                {"label": "Value of new business", "amount": 6100.0}]},
                 "ar:insurer:FY2025": {"rows": [{"label": "VNB", "amount": 5900.0}, {"label": "EV unwind", "amount": 1.0}]},
                 "adj:insurer:FY2026": {"ev": 75000.0}, "adj:moved_out": {"ev": 1.0}}
        self.assertEqual(insurer.kpis(notes), {"FY2026": {"ev": 75000.0, "vnb": 6100.0}, "FY2025": {"vnb": 5900.0}})
        gi = company("ICICIGI")
        self.assertIs(insurer.with_kpis(gi, notes), gi, "a general insurer has no EV")

    def test_track(self):
        """A forecast made a year earlier is scored against the year now reported, on the insurer's own drivers."""
        co = company("ICICIGI")
        early = {**co, "dates": [d.replace(year=d.year - 1) for d in co["dates"]]}  # the same books, a year earlier
        d = insurer.defaults(early["hist"])
        a = model.expand({k: {"start": v, "end": None} for k, v in d.items()}, 1)
        rec = insurer.forecast_record(early, a, insurer.project(early["hist"], a, 1))
        self.assertEqual((rec["years"], set(rec["lines"])), (["FY2026"], {"gwp", "nep", "uw", "pat"}))
        t = insurer.track([rec], co)
        got = {x["key"]: x for x in t["records"][0]["years"][0]["drivers"]}
        self.assertAlmostEqual(got["loss_ratio"]["actual"], 15828.47 / 22263.57, 6)
        self.assertEqual({x["key"] for x in t["hit_rate"]}, set(got))

    def test_life_and_general_never_mix(self):
        with self.assertRaises(ValueError):
            insurer.from_filings("X", [facts("SBILIFE_2025"), facts("ICICIGI_2026")])
        with self.assertRaises(ValueError):
            insurer.from_filings("X", [facts("SBILIFE_2026")])


@unittest.skipUnless(shutil.which("soffice"), "LibreOffice (soffice) isn't installed: no Excel parity check")
class Excel(unittest.TestCase):
    """The workbook's live formulas, recalculated in LibreOffice, equal Python in all three scenarios."""

    def check(self, co, sc, labels_):
        from tests.test_model import _same, _same_intrinsic, recalc  # noqa: PLC0415
        h, kind = co["hist"], insurer.kind_of(co["hist"])
        ex = {s: model.expand(sc[s], 5) for s in model.SCENARIOS}
        projs = {s: insurer.project(h, ex[s], 5) for s in model.SCENARIOS}
        v = insurer.valuation(projs, h, None, co["market"])
        rows = {k: 5 + i for i, (_, k, _) in enumerate(insurer.LAYOUT[kind]) if k}
        keys = [k for k, _, _ in insurer.DRIVERS[kind]]
        with tempfile.TemporaryDirectory() as t:
            for i, s in enumerate(model.SCENARIOS):
                d = Path(t) / s
                d.mkdir()
                (d / "m.xlsx").write_bytes(insurer.to_excel(co, sc, 5, s))
                ws = recalc(d / "m.xlsx", d / "calc")
                self.assertEqual(ws["B3"].value, i + 1)
                for j, c in enumerate(projs[s]):
                    _same(ws, rows, 2 + len(h) + j, {k: c.get(k) for k in rows if k in c} | {k: ex[s][k][j] for k in keys}, (s, j))
                for j, x in enumerate(h):
                    _same(ws, rows, 2 + j, {k: x[k] for k in ("equity", "total_liab", "chk_bs") + (("ape",) if kind == "life" else ())}, (s, "hist", j))
                vs = ws.parent["Valuation"]
                at = {c.value: c.row for c in vs["A"] if isinstance(c.value, str)}
                w = v["scenarios"][s]
                want = ((("Appraisal value = EV + PV of VNB + PV of TV", w["equity"]), ("Sum of PV of VNB", w["pv_sum"]),
                         ("Fair value per share (Rs)", w["per_share"]), ("P/EV at CMP", v["pev"]),
                         ("P/B at CMP", v["pb"]), ("VNB multiple at CMP = (market cap - EV) / VNB", v["vnb_multiple_cmp"]),
                         ("VNB multiple at fair value = (value - EV) / VNB", w["vnb_multiple"]))
                        + ((("Long-run VNB growth the price implies", v["implied_vnb_g"]),) if s == "base" else ())
                        if kind == "life" else
                        (("Fair value per share (Rs)", w["per_share"]), ("Sum of PV of residual income", w["pv_sum"]),
                         ("Justified P/B = (RoE - g) / (Ke - g)", w["justified_pb"]), ("P/B at CMP", v["pb"]),
                         ("Market-implied steady-state RoE = g + P/B x (Ke - g)", v["implied_roe"])))
                for label, x in want:
                    got = vs.cell(at[label], 2).value
                    self.assertTrue(isinstance(got, (int, float)) and abs(got - x) < 1e-6 * max(1, abs(x)), (s, label, got, x))
                self.assertNotIn("Net NPA (blank = not filed)", at, "no NPA rows for an insurer")
                top = next(r for label, r in at.items() if label.startswith("Fair value per share (Rs): Ke")) + 1
                for a, row in enumerate(w["grid"]):
                    for k, x in enumerate(row):
                        got = vs.cell(top + 1 + a, 2 + k).value
                        self.assertTrue(abs(got - x) < 1e-6 * max(1, abs(x)), (s, a, k, got, x))
                if kind == "general":
                    _same_intrinsic(ws.parent["DDM & RI"], v, s)

    def test_general(self):
        co = company("STARHEALTH", {"price": 589.8, "shares": 58.86})
        self.check(co, scenarios(insurer.defaults(co["hist"]), gwp_growth=0.25, payout=0.2, solvency_min=2.3), None)

    def test_life(self):
        co = insurer.with_kpis(company("HDFCLIFE", {"price": 575.9, "shares": 217.27}), {
            "adj:insurer:FY2026": {"ev": 61000.0, "vnb": 3900.0}, "adj:insurer:FY2025": {"ev": 55500.0, "vnb": 3960.0}})
        self.check(co, scenarios(insurer.defaults(co["hist"]), solvency_min=1.9), None)


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Api(unittest.TestCase):
    """An insurer by ticker: NSE's quote and filings list answered from records, each filing from the cache (the
    real files), nothing else asked; then its payload, projection, Excel, library row and peers."""

    def setUp(self):
        local_mode(self)
        self.root = Path(tempfile.mkdtemp())
        for p in (patch.object(server, "MODELS", self.root), patch.object(server, "local_source", None)):
            p.start()
            self.addCleanup(p.stop)
        server._clients.clear()
        self.addCleanup(server._clients.clear)
        self.client = TestClient(server.app)

    def fetch(self, sym, industry, price, shares):
        c = server.nse()
        fs = [{"end": datetime(y, 3, 31), "kind": "annual", "consolidated": False, "url": f"{ARCH}{sym}_{y}.xml",
               "filed": datetime(y, 4, 25)} for y in (2026, 2025)]
        for f in fs:
            p = c.path(f["url"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes((FIX / f"{sym}_{f['end'].year}.xml").read_bytes())
        q = {"name": f"{sym} Limited", "industry": "Insurance", "basic_industry": industry, "price": price, "shares": shares,
             "face_value": 10.0, "listed": "03-Oct-2017", "age": 0, "sector": "Financial Services"}
        refuse = lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"nothing else is fetched: {a}"))  # noqa: E731
        with patch.object(sources, "quote", lambda *_: q), patch.object(sources, "filings", lambda *_: fs), \
                patch.object(sources.Client, "fetch", refuse):
            ev = [json.loads(x) for x in self.client.post("/api/nse/fetch", json={"symbol": sym, "documents": False}).text.splitlines()]
        self.assertFalse([e for e in ev if "error" in e], ev)
        return next(e["company"] for e in ev if "company" in e)

    def test_life_by_ticker(self):
        p = self.fetch("SBILIFE", "Life Insurance", 1825.3, 100.35)
        co = p["company"]
        self.assertEqual((p["kind"], p["insurer"], co["kind"], co["source"]["basis"]), ("lender", "life", "lender", "standalone"))
        self.assertEqual([d[0] for d in p["drivers"]], insurer.LIFE.KEYS)
        self.assertAlmostEqual(co["hist"][-1]["pat"], 2470.3, 2)
        sc = {s: {k: {"start": x, "end": None} for k, x in p["defaults"].items()} for s in model.SCENARIOS}
        doc = {"version": 6, "company": co, "scenarios": sc, "n": 5, "active": "base"}
        v = self.client.post("/api/project", json=doc).json()["valuation"]
        self.assertTrue(v["error"] and v["scenarios"]["base"]["per_share"] is None, "no EV typed yet")
        doc["notes"] = TYPED
        r = self.client.post("/api/company", json={"company": co, "notes": TYPED}).json()
        self.assertEqual(r["hist"][-1]["ev"], 75000.0)
        self.assertAlmostEqual(r["defaults"]["vnb_margin"], 6000.0 / r["hist"][-1]["ape"], 12, "typed VNB sets the margin")
        v = self.client.post("/api/project", json=doc).json()["valuation"]
        self.assertIsNone(v["error"])
        self.assertGreater(v["scenarios"]["base"]["per_share"], 0)
        x = self.client.post("/api/export", json=doc)
        self.assertEqual(x.status_code, 200)
        self.assertTrue(openpyxl.load_workbook(io.BytesIO(x.content))["Valuation"]["A1"].value.startswith("Appraisal"))
        mid, _ = server.save_model(server.ModelDoc.model_validate(doc), self.root)
        row = next(m for m in server.list_models(self.root) if m["id"] == mid)
        self.assertEqual(row["values"]["base"], v["scenarios"]["base"]["per_share"])
        self.assertEqual(self.client.post("/api/assumptions/draft", json={"company": co, "scenarios": sc}).status_code, 422,
                         "AI drafts aren't set up for insurers")

    def test_general_by_ticker(self):
        p = self.fetch("ICICIGI", "General Insurance", 1686.0, 49.98)
        co = p["company"]
        self.assertEqual((p["insurer"], [d[0] for d in p["drivers"]]), ("general", insurer.GENERAL.KEYS))
        self.assertEqual([k for _, k, _ in p["layout"]], [k for _, k, _ in insurer.G_LAYOUT])
        sc = {s: {k: {"start": x, "end": None} for k, x in p["defaults"].items()} for s in model.SCENARIOS}
        doc = {"version": 6, "company": co, "scenarios": sc, "n": 5, "active": "base"}
        r = self.client.post("/api/project", json=doc).json()
        self.assertGreater(r["valuation"]["scenarios"]["base"]["per_share"], 0)
        self.assertEqual(r["valuation"]["insurer"], "general")
        bad = {**doc, "scenarios": {**sc, "bull": {**sc["bull"], "retention": {"start": 1.2, "end": None}}}}
        res = self.client.post("/api/project", json=bad)
        self.assertEqual(res.status_code, 422)
        self.assertIn("more premium than it writes", res.json()["detail"])
        x = self.client.post("/api/export", json=doc)
        wb = openpyxl.load_workbook(io.BytesIO(x.content))
        self.assertEqual(wb["Valuation"]["A1"].value, "Residual income valuation, for the scenario picked in Model!B3")
        self.assertIn("float", wb["Valuation"]["A2"].value)
        # a lender stays a lender: book() picks the template by the years' lines
        self.assertIs(server.book({"hist": [{"int_earned": 1.0}]}), lender)
        self.assertIs(server.book(co), insurer.GENERAL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
