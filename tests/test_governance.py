"""Board & management (governance.py) on NSE filings kept as fixtures, trimmed to the elements read (PAN, date of birth
and long profiles taken out): TCS (a promoter-related chair, nothing flagged) and Sadbhav Engineering (an executive
chair, its statutory auditor and independent directors resigning, resignation files packed as zips), plus three
Popular Vehicles filings (a subsidiary's auditor resigning, the CEO resigning). The parsers in each layout, the rules,
the fetch with NSE refusing, and both endpoints. Run: .venv/bin/python -m tests.test_governance"""
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import governance as gv, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "governance"
MANIFEST = json.loads((FIX / "manifest.json").read_text())
TODAY = date(2026, 12, 3)
REFUSED = sources.Offline("NSE refused the request; it sometimes blocks automated requests for a while.")


def fx(name):
    return (FIX / name).read_bytes()


F = {("TCS", "INTEGRATED_FILING_GOVERNANCE"): "INTEGRATED_FILING_GOVERNANCE_1749234_29102026065901_WEB.xml",
     ("SADBHAV", "INTEGRATED_FILING_GOVERNANCE"): "INTEGRATED_FILING_GOVERNANCE_1747687_28102026035501_WEB.xml",
     ("SADBHAV", "INTEGRATED_FILING_INDAS"): "INTEGRATED_FILING_INDAS_1681054_12062026100135_WEB.xml",
     ("TCS", "CIMG_"): "CIMG_532540_127202616554_CIM_WebXMLFile_20260712_165512556.xml"}


def file_of(symbol, part):
    """A kept file: the symbol's file whose name has `part`."""
    if (symbol, part) in F:
        return F[symbol, part]
    listed = [x["attachment"] for x in json.loads(fx(f"{symbol}_changes_list.json"))]
    return next(MANIFEST[u] for u in listed if u in MANIFEST and part in MANIFEST[u])


def kept(cache):
    """A client whose cache holds every list and file fetch() read for TCS and SADBHAV."""
    c = sources.Client(cache)
    for url, name in MANIFEST.items():
        p = c.path(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(fx(name))
    return c


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Board(unittest.TestCase):
    def test_tcs(self):
        b = gv.board(fx(file_of("TCS", "INTEGRATED_FILING_GOVERNANCE")))
        self.assertEqual((b["as_of"], b["symbol"], b["isin"], b["bse_code"]), ("2026-09-30", "TCS", "INE467B01029", "532540"))
        ds = {d["name"]: d for d in b["directors"]}
        self.assertEqual(len(ds), 8)
        self.assertEqual(sum(d["independent"] for d in ds.values()), 5)
        self.assertEqual(sorted(n for n, d in ds.items() if d["woman"]), ["Aarthi Subramanian", "Hanne Birgitte Breinbjerg Sorensen"], "Ms or Mrs")
        chair = ds["Chandrasekaran Natarajan"]
        self.assertTrue(chair["chair"] and chair["promoter_chair"] and not chair["executive"] and not chair["independent"])
        self.assertEqual((ds["Kunchitham Krithivasan"]["roles"], ds["Kunchitham Krithivasan"]["din"]), (["CEO-MD"], "10106739"))
        self.assertIn({"name": "Audit Committee", "position": "Chairperson"}, ds["Keki M Mistry"]["committees"])
        self.assertIn({"name": "Samir Seksaria", "designation": "Chief Financial Officer"}, b["people"], "a CFO on a committee is no director")
        self.assertEqual(b["meetings"], ["2026-07-09", "2026-08-24"], "meetings in the quarter, not the previous one")
        self.assertFalse(any(k in json.dumps(b) for k in ("1963-06-02", "DateOfBirth", "PermanentAccount")), "no personal data read")

    def test_sadbhav_executive_chair(self):
        b = gv.board(fx(file_of("SADBHAV", "INTEGRATED_FILING_GOVERNANCE")))
        chair = next(d for d in b["directors"] if d["chair"])
        self.assertEqual((chair["name"], chair["executive"], chair["roles"]), ("Shashin Vishnubhai Patel", True, ["Chairperson", "MD"]))
        vyas = next(d for d in b["directors"] if d["name"].startswith("Siddharth"))
        self.assertFalse(vyas["independent"], "'Non-Executive - Non Independent Director' is not independent")

    def test_refuses_other_files(self):
        for bad in (b"<html/>", b"not xml", b'<!DOCTYPE x [<!ENTITY a "b">]><xbrl/>', b"<xbrl/>"):
            with self.assertRaises(ValueError):
                gv.board(bad)
        with self.assertRaises(ValueError):
            gv.board(fx(file_of("TCS", "CIMG_")))


class Changes(unittest.TestCase):
    def one(self, name):
        return gv.changes(fx(name))

    def test_2023_layout_names_run_together(self):
        c = self.one(file_of("TCS", "CIM_80051"))
        rows = {r["name"]: r for r in c["rows"]}
        self.assertEqual((c["symbol"], c["listed"]), ("TCS", True))
        self.assertEqual((rows["Madhav Anchan"]["action"], rows["Madhav Anchan"]["date"]), ("retired", "2026-03-31"), "'MadhavAnchan' as filed")
        audit = next(r for r in c["rows"] if r["kind"] == "auditor")
        self.assertEqual((audit["action"], audit["date"]), ("appointed", "2027-04-01"))
        bhatt = self.one(file_of("TCS", "CIM_28584"))["rows"][0]
        self.assertEqual((bhatt["name"], bhatt["kind"], bhatt["action"]), ("Om Prakash Bhatt", "independent director", "term ended"),
                         "a term ending is not a resignation")

    def test_2026_layout(self):
        rows = self.one(file_of("TCS", "CIMG_"))["rows"]
        self.assertEqual([(r["name"], r["kind"], r["action"]) for r in rows],
                         [("Ramakrishna Mohan Veeturi", "smp", "appointed"), ("Arun Pradeep Surendra Mohan", "smp", "appointed")])

    def test_resignation_detail_joins_its_change(self):
        c = self.one("PVSL_CIMG_544144_2252026182418_CIM_WebXMLFile_20260522_182427839.xml")
        self.assertEqual(len(c["rows"]), 1, "the resignation's detail is the same person's change")
        r = c["rows"][0]
        self.assertEqual((r["name"], r["kind"], r["action"], r["date"]), ("Raj Narayan", "md_ceo", "resigned", "2026-08-21"))
        self.assertEqual(r["reason"], "To pursue new career opportunity in a different industry.")

    def test_subsidiary_is_not_the_company(self):
        c = self.one("PVSL_CIM_19896_WebXMLFile_20261112_184927606.xml")
        self.assertEqual((c["listed"], c["entity"]), (False, "PRABAL MOTORS PRIVATE LIMITED"))
        r = c["rows"][0]
        self.assertEqual((r["kind"], r["action"], r["appointed"], r["term_end"]), ("auditor", "resigned", "2023-09-30", "2028-09-30"))

    def test_zip_with_the_xbrl_inside(self):
        xs = gv._xmls(fx(file_of("SADBHAV", "ROSA_103586")))
        self.assertEqual(len(xs), 1, "the letter's PDF is not read")
        r = gv.changes(xs[0])["rows"][0]
        self.assertEqual((r["name"], r["kind"], r["action"], r["date"], r["term_end"]),
                         ("Manubhai & Shah LLP", "auditor", "resigned", "2026-11-05", "3030-09-30"), "the term as filed")
        old = gv.changes(gv._xmls(fx(file_of("SADBHAV", "ROID_16741")))[0])["rows"][0]
        self.assertEqual((old["name"], old["kind"], old["action"]), ("ANJALI NIRAV CHOKSI", "independent director", "resigned"), "the 2024 layout")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("letter.pdf", b"%PDF")
        with self.assertRaises(ValueError):
            gv._xmls(buf.getvalue())

    def test_kinds(self):
        self.assertEqual(gv._kind("Non - Executive Non -Independent Director"), "director")
        self.assertEqual(gv._kind("Non - Executive Independent Director"), "independent director")
        self.assertEqual(gv._kind("Chief Financial Officer & Executive Director"), "cfo")
        self.assertEqual(gv._kind("Managing Director & CEO"), "md_ceo")
        self.assertEqual(gv._kind("Deputy CEO"), "other")
        self.assertEqual(gv._kind("Secretarial auditor"), "other auditor")
        self.assertEqual(gv._action("Cessation – Resignation"), "resigned")
        self.assertEqual(gv._action("Re-appointment"), "reappointed")


class Rules(unittest.TestCase):
    def payload(self, rows=(), directors=None, read=True):
        gov = None
        if directors is not None:
            gov = {"name": "X", "isin": None, "bse_code": None, "as_of": "2026-09-30", "meetings": [], "committees": [], "people": [],
                   "said": {"regular_chair": True}, "directors": directors}
        found = [{"listed": True, "entity": None, "rows": [dict(r) for r in rows], "filed": None, "url": "https://nsearchives.nseindia.in/x.xml"}]
        return gv.report("X", gov, None, found if rows else [], None, TODAY, read=len(rows) if read else None)

    def status(self, p):
        return {r["key"]: r["status"] for r in p["rules"]}

    @staticmethod
    def row(kind, action, d, name="A", role=""):
        return {"date": d, "name": name, "role": role or kind, "kind": kind, "action": action, "type": action, "reason": None,
                "appointed": None, "term_end": None}

    @staticmethod
    def director(i, independent=False, executive=False, chair=False):
        return {"name": f"D{i}", "din": str(i), "woman": False, "category": "", "independent": independent, "executive": executive,
                "roles": ["Chairperson"] if chair else [], "chair": chair, "promoter_chair": False, "appointed": None, "committees": []}

    def test_board_thresholds(self):
        execu = [self.director(0, executive=True, chair=True), *(self.director(i, independent=i <= 3) for i in range(1, 7))]
        self.assertEqual(self.status(self.payload(directors=execu))["board"], "flagged", "3 of 7 independent under an executive chair")
        nonexec = [self.director(0, chair=True), *(self.director(i, independent=i <= 3) for i in range(1, 7))]
        self.assertEqual(self.status(self.payload(directors=nonexec))["board"], "clear", "one third is enough under a non-executive chair")
        self.assertEqual(self.status(self.payload(directors=nonexec[:6]))["board"], "clear", "3 of 6 is half")

    def test_churn_auditor_and_independent(self):
        two_cfos = [self.row("cfo", "resigned", "2024-05-01", "A"), self.row("cfo", "appointed", "2024-06-01", "B"),
                    self.row("cfo", "resigned", "2026-01-01", "B"), self.row("cfo", "appointed", "2026-02-01", "C")]
        p = self.payload(two_cfos)
        self.assertEqual(self.status(p)["churn"], "flagged")
        self.assertIn("CFO: 2 changes", next(r for r in p["rules"] if r["key"] == "churn")["detail"])
        self.assertEqual(self.status(self.payload(two_cfos[:2]))["churn"], "clear", "one change")
        self.assertEqual(self.status(self.payload([self.row("cfo", "resigned", "2023-01-01"), *two_cfos[2:]]))["churn"], "clear",
                         "older than three years")
        self.assertEqual(self.status(self.payload([self.row("auditor", "resigned", "2026-11-05")]))["auditor"], "flagged")
        self.assertEqual(self.status(self.payload([self.row("auditor", "term ended", "2026-11-05")]))["auditor"], "clear")
        self.assertEqual(self.status(self.payload([self.row("independent director", "term ended", "2026-01-01")]))["independent"], "clear")
        p = self.payload([self.row("independent director", "resigned", "2026-01-01")])
        self.assertEqual(self.status(p)["independent"], "flagged")
        self.assertEqual(p["rules"][2]["filings"][0]["url"], "https://nsearchives.nseindia.in/x.xml", "each flag cites its filing")

    def test_not_tested(self):
        self.assertEqual(set(self.status(self.payload(read=False)).values()), {"not_tested"})


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.c = kept(Path(self.temp.name))

    def fetch(self, sym, **k):
        with patch.object(self.c, "fetch", side_effect=REFUSED) as f:
            d = gv.fetch(self.c, sym, today=TODAY, **k)
        return d, f

    def test_tcs(self):
        d, fetched = self.fetch("TCS")
        self.assertEqual(fetched.call_count, 0, "every list and file is kept")
        self.assertEqual((d["error"], d["changes_read"], d["changes_listed"]), (None, 14, 14))
        self.assertEqual(d["summary"]["independent_pct"], 62.5)
        self.assertEqual(d["auditor"]["names"], ["B S R & Co. LLP"])
        self.assertEqual(d["company"]["listed"], "2004-08-25")
        self.assertEqual((d["kmp"]["cfo"]["name"], d["kmp"]["cs"]["name"], d["kmp"]["md_ceo"][0]["name"]),
                         ("Samir Seksaria", "Yashaswin Sheth", "Kunchitham Krithivasan"))
        self.assertEqual({r["key"]: r["status"] for r in d["rules"]}, {"auditor": "clear", "churn": "clear", "independent": "clear", "board": "clear"})
        self.assertTrue(all(r["url"] for r in d["changes"]), "each change links its filing")
        json.dumps(d, allow_nan=False)

    def test_sadbhav(self):
        d, _ = self.fetch("SADBHAV")
        rules = {r["key"]: r for r in d["rules"]}
        self.assertEqual({k: r["status"] for k, r in rules.items()}, {"auditor": "flagged", "churn": "clear", "independent": "flagged", "board": "clear"})
        self.assertIn("Manubhai & Shah LLP resigned on 5 Nov 2026", rules["auditor"]["detail"])
        self.assertIn("ROSA", rules["auditor"]["filings"][0]["url"], "NSE's readable copy of the filing")
        self.assertEqual(len([r for r in d["changes"] if r["kind"] == "auditor"]), 1, "two zips of one resignation: one row")
        self.assertIn("ANJALI NIRAV CHOKSI", rules["independent"]["detail"])
        self.assertIn("executive director, so at least half", rules["board"]["detail"])
        self.assertEqual(d["kmp"]["cfo"]["name"], "Hitesh Chelani", "appointed after the MD signed as CFO")
        self.assertEqual(d["auditor"]["as_of"], "2026-03-31", "the quarter's results name no auditor; the year's do")

    def test_refused_and_budget(self):
        empty = sources.Client(Path(self.temp.name) / "empty")
        with patch.object(empty, "fetch", side_effect=REFUSED):
            d = gv.fetch(empty, "TCS", today=TODAY)
        self.assertIn("refused", d["error"])
        self.assertEqual({r["status"] for r in d["rules"]}, {"not_tested"})
        ticks = iter(range(0, 10000, 30))
        d, _ = self.fetch("TCS", budget=40, clock=lambda: next(ticks))
        self.assertTrue(d["cut"])
        self.assertEqual(d["changes_read"], 14, "what was kept is still read")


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
        r = client.post("/api/company/governance", json={"symbol": "tcs"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["symbol"], r.json()["summary"]["directors"]), ("TCS", 8))
        self.assertEqual(client.post("/api/company/governance", json={"symbol": "TC S"}).status_code, 422)

    def test_hosted_rate_limit(self):
        client = TestClient(demo_server.app)
        with patch.dict("os.environ", {"GOVERNANCE_LIMIT": "2"}):
            for _ in range(2):
                self.assertEqual(client.post("/api/company/governance", json={"symbol": "TCS"}).status_code, 200)
            self.assertEqual(client.post("/api/company/governance", json={"symbol": "TC S"}).status_code, 422, "not counted")
            self.assertEqual(client.post("/api/company/governance", json={"symbol": "TCS"}).status_code, 429)


class NotPublished(sources.Offline):
    """As sources.NotPublished: the hosted site never calls an exchange's /api/ (sources.SITE_API False)."""


class Hosted(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()

        def get(client, url, *a, **k):
            if "/api/" in url:
                raise NotPublished("Not read on the online app.")
            raise AssertionError(f"nothing else is fetched: {url}")
        self.patches = [patch.object(server, "MODELS", Path(self.temp.name)), patch.object(sources, "NotPublished", NotPublished),
                        patch.object(sources.Client, "get", get), patch.dict("backend.pdf_ai._calls", clear=True)]
        for p in self.patches:
            p.start()
        self.client = TestClient(demo_server.app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        server._clients.clear()
        self.temp.cleanup()

    def test_not_published_gives_links(self):
        r = self.client.post("/api/company/governance", json={"symbol": "TCS"})
        self.assertEqual(r.status_code, 200, "never an error page")
        d = r.json()
        self.assertEqual((d["published"], d["board"], d["changes"]), (False, None, []))
        self.assertIn("app on your computer", d["notice"])
        self.assertTrue(all(x["url"].startswith(sources.NSE) for x in d["links"]))
        self.assertEqual({x["status"] for x in d["rules"]}, {"not_tested"})
        self.assertEqual(list(Path(self.temp.name).rglob("*.bin")), [], "nothing from the exchange is stored")

    def test_uploaded_files_are_read(self):
        names = [file_of("SADBHAV", "INTEGRATED_FILING_GOVERNANCE"), file_of("SADBHAV", "ROSA_103586"), file_of("SADBHAV", "ROID_16741"),
                 file_of("SADBHAV", "INTEGRATED_FILING_INDAS")]
        r = self.client.post("/api/company/governance/files", files=[("files", (n, fx(n), "application/octet-stream")) for n in names])
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["symbol"], d["summary"]["directors"], d["changes_read"]), ("SADBHAV", 7, 2))
        self.assertEqual(d["auditor"]["names"], ["Manubhai & Shah LLP"])
        self.assertEqual({x["key"]: x["status"] for x in d["rules"]}, {"auditor": "flagged", "churn": "clear", "independent": "flagged", "board": "clear"})
        self.assertEqual(d["changes"][0]["file"], names[1], "each change names the file it was read from")
        bad = self.client.post("/api/company/governance/files", files=[("files", ("x.xml", b"<html/>", "text/xml"))])
        self.assertEqual(bad.status_code, 422)
        self.assertIn("x.xml", bad.json()["detail"])
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [], "uploads are read in memory, never kept")


if __name__ == "__main__":
    unittest.main(verbosity=2)
