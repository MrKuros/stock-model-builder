"""Segment results (segments.py) on NSE results XBRL filings kept as fixtures, trimmed to the segment facts and their
contexts: ITC (a conglomerate; the 2026 integrated format and the older 2024 one), TCS (an IT company that renamed a
segment), HDFC Bank (a bank: treasury, retail, wholesale, other banking, unallocated) and Hindustan Unilever (a segment
split in two). Then the history across filings, the NSE list read from cache, and both endpoints with the network
refused. Run: .venv/bin/python -m tests.test_segments"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import segments as sg, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "segments"
XBRL = "https://nsearchives.nseindia.in/corporate/xbrl/"
TCS = {"tcs_2023_03": "INDAS_90701_817055_13042023124544.xml", "tcs_2026_09": "INTEGRATED_FILING_INDAS_1734607_08102026100810_WEB.xml"}
LISTS = {"annual": "/api/corporates-financial-results?index=equities&symbol=TCS&period=Annual",
         "quarterly": "/api/corporates-financial-results?index=equities&symbol=TCS&period=Quarterly",
         "integrated": "/api/integrated-filing-results?index=equities&symbol=TCS&type=Integrated%20Filing-%20Financials"}
REFUSED = sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")


def raw(name):
    return (FIX / f"{name}.xml").read_bytes()


def read(name):
    return sg.parse(raw(name))


def history(*names):
    """build() over fixtures, newest filing first, each named as an uploaded file."""
    files = [({"file": f"{n}.xml"}, read(n)) for n in names]
    return sg.build(sorted(files, key=lambda x: x[1]["end"], reverse=True))


def seg(h, label):
    return next(x for x in h["segments"] if label in x["names"])


def kept(cache):
    """A client whose cache holds TCS's results lists (trimmed) and its two consolidated filings."""
    c = sources.Client(cache)
    lists = json.loads((FIX / "tcs_lists.json").read_text())
    for key, path in LISTS.items():
        p = c.path(sources.NSE + path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(lists[key]))
    for name, f in TCS.items():
        c.path(XBRL + f).write_bytes(raw(name))
    return c


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Parse(unittest.TestCase):
    def test_integrated_format_itc(self):
        r = read("itc_2026_09")
        self.assertEqual((r["company"], r["symbol"], r["consolidated"], r["single"]), ("ITC Limited", "ITC", True, False))
        (p,) = r["periods"]
        self.assertEqual((p["kind"], p["start"], p["end"]), ("quarter", "2026-07-01", "2026-09-30"),
                         "the half year to date is left out: only quarters and years")
        self.assertEqual(p["segments"][0], {"label": "FMCG - Cigarettes", "reconciling": False, "revenue": 16237.11,
                                            "result": 4044.49, "assets": 14376.24, "liabilities": 9833.01},
                         "revenue, result, assets and liabilities joined by the segment's name across four axes; Rs crore")
        self.assertEqual(len(p["segments"]), 5)
        self.assertAlmostEqual(sum(s["revenue"] for s in p["segments"]), p["totals"]["revenue"], places=2)
        self.assertAlmostEqual(sum(s["result"] for s in p["segments"]), p["totals"]["result"], places=2)
        self.assertEqual((p["totals"]["inter"], p["totals"]["revenue_ops"]), (2042.38, 30431.01))
        self.assertEqual(r["checks"], [])

    def test_older_format_year_to_date_takes_its_column_dates(self):
        r = read("itc_2024_03")  # every Four... segment context is defined with the quarter's dates; FourD isn't
        self.assertEqual([(p["kind"], p["start"]) for p in r["periods"]], [("annual", "2023-04-01"), ("quarter", "2024-01-01")])
        for p in r["periods"]:
            self.assertAlmostEqual(sum(s["revenue"] for s in p["segments"]), p["totals"]["revenue"], places=2)
        self.assertEqual([p["totals"]["revenue"] for p in r["periods"]], [85893.49, 21104.98], "the year, then the quarter")
        self.assertIn("Hotels", [s["label"] for s in r["periods"][0]["segments"]])
        self.assertEqual(r["checks"], [])

    def test_bank_year_from_the_financial_year_start(self):
        r = read("hdfcbank_2022_03")  # FourD gives only an end date
        self.assertEqual((r["company"], r["consolidated"]), ("HDFC Bank Limited", False))
        year = r["periods"][0]
        self.assertEqual((year["kind"], year["start"]), ("annual", "2021-04-01"))
        by = {s["label"]: s for s in year["segments"]}
        self.assertEqual(set(by), {"Treasury", "Retail Banking", "Wholesale Banking", "Other Banking Operations", "Unallocated"})
        self.assertTrue(by["Unallocated"]["reconciling"])
        self.assertEqual(by["Retail Banking"]["revenue"], 115189.91)
        self.assertEqual(r["checks"], [])

    def test_not_xbrl(self):
        for data in (b"not xml", b"<html/>", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>', "<x/>".encode("utf-16")):
            with self.assertRaises(ValueError):
                sg.parse(data)

    def test_name_rules(self):
        n = sg._norm
        self.assertTrue(sg._alike(n("Fiancial Services"), n("Financial Services")), "a misspelling")
        self.assertTrue(sg._alike(n("Hi Tech"), n("Hi-Tech")))
        self.assertTrue(sg._alike(n("Branded - Tea"), n("Branded Business - Tea")), "'business' left out")
        self.assertFalse(sg._alike(n("Retail Banking"), n("Other Banking")), "differs by a whole word")
        self.assertTrue(sg._within(n("Retail and Consumer Business"), n("Consumer Business"), [n("Manufacturing")]))
        self.assertFalse(sg._within(n("Retail Banking"), n("Other Banking"), [n("Wholesale Banking")]),
                         "the shared word belongs to other names too")
        self.assertFalse(sg._within(n("Beauty & Personal Care"), n("Personal Care"), [n("Beauty & Wellbeing"), n("Home Care")]),
                         "split: 'beauty' sets another segment apart")
        self.assertEqual(sg.FOOTNOTE.sub(" ", "Jewellery (refer note 4)").strip(), "Jewellery")
        self.assertTrue(sg.RECONCILING.search("Less: Inter-segment eliminations"))
        self.assertFalse(sg.RECONCILING.search("Treasury"))


class Build(unittest.TestCase):
    def test_renamed_segment_is_matched(self):
        h = history("tcs_2023_03", "tcs_2026_09")
        self.assertEqual([p["label"] for p in h["periods"]], ["Q2 FY2027", "Q4 FY2023", "FY2023"])
        c = seg(h, "Consumer Business")
        self.assertEqual(c["names"], ["Consumer Business", "Retail and Consumer Business"])
        self.assertEqual(c["label"], "Consumer Business", "the newest name")
        self.assertEqual(len(c["values"]), 3)
        self.assertEqual([x["current"] for x in h["segments"]], [["annual", "quarter"]] * 6, "every segment in both latest periods")
        json.dumps(h, allow_nan=False)

    def test_split_segment_is_shown_apart(self):
        h = history("hul_2024_03", "hul_2026_03")
        bpc = seg(h, "Beauty & Personal Care")
        self.assertEqual((bpc["names"], bpc["current"]), (["Beauty & Personal Care"], []),
                         "split into Personal Care and Beauty & Wellbeing: neither, and no longer reported")
        self.assertEqual(seg(h, "Personal Care")["names"], ["Personal Care"])
        self.assertIn("Foods & Refreshment", seg(h, "Foods")["names"], "renamed")
        order = [bool(x["current"]) for x in h["segments"] if not x["reconciling"]]
        self.assertEqual(order, sorted(order, reverse=True), "segments no longer reported come after the current ones")

    def test_demerged_segment_and_mix(self):
        h = history("itc_2024_03", "itc_2026_09")
        hotels = seg(h, "Hotels")
        self.assertEqual((hotels["current"], sorted(hotels["values"])), (["annual"], ["annual:2024-03-31", "quarter:2024-03-31"]),
                         "in the latest year here (FY2024), not in the latest quarter (demerged)")
        for p in h["periods"]:
            shares = [v["share"] for x in h["segments"] if (v := x["values"].get(p["key"])) and v["share"] is not None]
            self.assertAlmostEqual(sum(shares), 1, places=6, msg="the mix adds up to the whole")
        cig = seg(h, "FMCG - Cigarettes")["values"]["quarter:2026-09-30"]
        self.assertAlmostEqual(cig["margin"], 4044.49 / 16237.11)
        self.assertAlmostEqual(cig["capital_employed"], 14376.24 - 9833.01)
        self.assertAlmostEqual(cig["roce"], 4044.49 * 4 / (14376.24 - 9833.01), msg="a quarter's result is annualised")

    def test_bank_rename_growth_and_reconciling(self):
        h = history("hdfcbank_2022_03", "hdfcbank_2024_03")
        other = seg(h, "Other Banking Business")
        self.assertEqual(other["names"], ["Other Banking Business", "Other Banking Operations"])
        un = seg(h, "Unallocated")
        self.assertTrue(un["reconciling"])
        self.assertIsNone(un["values"]["annual:2024-03-31"]["share"], "unallocated isn't part of the mix")
        self.assertTrue(h["segments"][-1]["reconciling"], "reconciling lines come last")
        self.assertIsNone(seg(h, "Treasury")["values"]["annual:2024-03-31"]["growth"], "FY2023 isn't in these files")

    def test_growth_on_the_same_period_a_year_before(self):
        a, b = read("itc_2024_03"), read("itc_2024_03")
        for p in b["periods"]:  # the same filing, moved a year on, with revenue up 10%
            p["end"] = p["end"].replace("2024", "2025")
            for s in p["segments"]:
                s["revenue"] *= 1.1
        h = sg.build([({"file": "b"}, b), ({"file": "a"}, a)])
        self.assertAlmostEqual(seg(h, "Hotels")["values"]["annual:2025-03-31"]["growth"], 0.1)
        self.assertAlmostEqual(seg(h, "Hotels")["values"]["quarter:2025-03-31"]["growth"], 0.1)


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)

    def test_history_from_the_kept_list(self):
        with tempfile.TemporaryDirectory() as t:
            c = kept(Path(t))
            with patch.object(c, "fetch", side_effect=AssertionError("all kept: nothing is downloaded")):
                d = sg.history(c, "TCS")
        self.assertEqual((d["basis"], d["bases"], d["files"], d["error"], d["published"]),
                         ("consolidated", ["consolidated", "standalone"], 2, None, True))
        self.assertEqual(d["periods"][0]["source"], {"url": XBRL + TCS["tcs_2026_09"]}, "each period links its filing")
        self.assertEqual(d["company"], "Tata Consultancy Services Limited")

    def test_refused_keeps_what_is_kept(self):
        with tempfile.TemporaryDirectory() as t:
            c = kept(Path(t))
            with patch.object(c, "fetch", side_effect=REFUSED) as fetch:
                d = sg.history(c, "TCS", "standalone")
            self.assertEqual(fetch.call_count, 1, "after one refusal nothing more is asked for")
        self.assertEqual((d["basis"], d["files"]), ("standalone", 0))
        self.assertIn("refused", d["error"])

    def test_time_budget(self):
        ticks = iter(range(0, 1000, 50))
        with tempfile.TemporaryDirectory() as t:
            c = kept(Path(t))
            with patch.object(c, "fetch", side_effect=AssertionError("no download after the budget")):
                d = sg.history(c, "TCS", "standalone", budget=40, clock=lambda: next(ticks))
        self.assertTrue(d["cut"])
        self.assertIsNone(d["error"])


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch.object(server, "MODELS", root), patch.object(sources.Client, "fetch", side_effect=REFUSED),
                        patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()
        kept(root / server.CACHE / "nse")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_local(self):
        client = TestClient(server.app)
        r = client.post("/api/company/segments", json={"symbol": "tcs"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["symbol"], r.json()["files"]), ("TCS", 2))
        self.assertEqual(client.post("/api/company/segments", json={"symbol": "TC S"}).status_code, 422)
        self.assertEqual(client.post("/api/company/segments", json={"symbol": "TCS", "basis": "both"}).status_code, 422)
        self.assertEqual(client.post("/api/company/segments", json={"symbol": "INFY"}).status_code, 503,
                         "nothing kept and NSE refuses: a plain message")

    def test_files_and_links(self):
        for app in (server.app, demo_server.app):
            client = TestClient(app)
            files = [("files", (f"{n}.xml", raw(n), "text/xml")) for n in ("hdfcbank_2022_03", "hdfcbank_2024_03")]
            r = client.post("/api/company/segments/files", files=files)
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertEqual((d["symbol"], d["basis"], d["files"], d["periods"][0]["source"]),
                             ("HDFCBANK", "standalone", 2, {"file": "hdfcbank_2024_03.xml"}))
            bad = client.post("/api/company/segments/files", files=[("files", ("x.xml", b"<html/>", "text/xml"))])
            self.assertEqual(bad.status_code, 422)
            self.assertIn("x.xml", bad.json()["detail"])
            r = client.post("/api/company/segments", json={"symbol": "TCS", "links": [XBRL + TCS["tcs_2026_09"]]})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["periods"][0]["source"], {"url": XBRL + TCS["tcs_2026_09"]})
            for link in ("https://example.com/a.xml", sources.NSE + "/api/x.xml", XBRL + "a.pdf"):
                self.assertEqual(client.post("/api/company/segments", json={"symbol": "TCS", "links": [link]}).status_code, 422, link)

    def test_mixed_basis_keeps_the_most(self):
        d = sg.read_files([({"file": n}, raw(n)) for n in ("itc_2026_09", "itc_2024_03", "hdfcbank_2024_03")])
        self.assertEqual((d["basis"], d["files"]), ("consolidated", 2))
        self.assertEqual(len(d["problems"]), 1)


class Hosted(unittest.TestCase):
    """The online app reads no exchange data interface: the page says to add files or links."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(sources, "SITE_API", False), patch.object(server, "CACHE_HOME", Path(self.temp.name)),
                        patch.object(sources.Client, "fetch", side_effect=AssertionError("nothing is downloaded")),
                        patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()
        self.client = TestClient(demo_server.app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_not_published(self):
        r = self.client.post("/api/company/segments", json={"symbol": "TCS"})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["published"], d["files"], d["segments"]), (False, 0, []))
        self.assertIn("add", d["notice"])
        self.assertTrue(all(sources.allowed(x["url"], sources.HOSTS | {"www.bseindia.com"}) for x in d["links"]))

    def test_rate_limit(self):
        with patch.dict("os.environ", {"SEGMENTS_LIMIT": "2"}):
            for _ in range(2):
                self.assertEqual(self.client.post("/api/company/segments", json={"symbol": "TCS"}).status_code, 200)
            self.assertEqual(self.client.post("/api/company/segments", json={"symbol": "TC S"}).status_code, 422, "not counted")
            self.assertEqual(self.client.post("/api/company/segments", json={"symbol": "TCS"}).status_code, 429)


if __name__ == "__main__":
    unittest.main()
