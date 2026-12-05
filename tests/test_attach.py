"""Attach a listed document in one click: which links may be fetched (server.DOC_LINK), the local app's
/api/report/link (the same Report and page text as uploading the same file), and the hosted site's /api/report/part
(a big PDF passed on in parts the browser puts together). The exchange is a fake opener behind the real polite
client, so the size cap, the final-address check and ranged requests run as they do live. No network; the PDF is
made here (tests.test_model.tiny_pdf).
Run: .venv/bin/python -m tests.test_attach"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import ai, pdf_ai, server, sources
from tests.test_model import tiny_pdf

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

AR = "https://nsearchives.nseindia.in/annual_reports/AR_32268_VIKASECO_2025_2026_A_4982562_04122026192542.pdf"
CALL = "https://nsearchives.nseindia.com/corporate/TCS_14102026190000_Transcript.pdf"
BSE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/72425bdb-1631-40de-8c2b-9167b81f8ede.pdf"
PDF = tiny_pdf([["Annual Report FY2026", "Chairman's letter."], ["Board report", "Revenue grew over the year."]])


class Answer(io.BytesIO):
    """What urllib's opener returns: the body, headers and final address."""
    def __init__(self, body, url, headers):
        super().__init__(body)
        self.url, self.headers = url, headers

    def geturl(self):
        return self.url


class Exchange:
    """A fake opener: files by address, honouring a Range header as the archives do; `moved` sends an address
    elsewhere (the final address a redirect would leave)."""
    def __init__(self, files, moved=None):
        self.files, self.moved, self.asked = files, moved or {}, []

    def open(self, req, timeout=None):
        url = req.full_url
        self.asked.append((url, req.get_header("Range")))
        if url not in self.files:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        body, rng = self.files[url], req.get_header("Range")
        if not rng:
            return Answer(body, self.moved.get(url, url), {"Content-Length": str(len(body))})
        a, b = (int(x) for x in rng.removeprefix("bytes=").split("-"))
        part = body[a:b + 1]
        return Answer(part, self.moved.get(url, url), {"Content-Length": str(len(part)),
                                                       "Content-Range": f"bytes {a}-{a + len(part) - 1}/{len(body)}"})


def client(cache, files, moved=None, hosts=sources.HOSTS):
    c = sources.Client(cache, hosts, gap=0)
    c.opener, c.warm = Exchange(files, moved), True
    return c


class Links(unittest.TestCase):
    def test_allowed(self):
        for url in (AR, AR.replace(".in/", ".com/"), CALL, BSE, BSE.replace("AttachLive", "AttachHis"),
                    "https://nsearchives.nseindia.in/corporate/Annual%20Report.PDF"):
            assert server.doc_link(url), url

    def test_refused(self):
        for url in ("http://nsearchives.nseindia.in/annual_reports/AR_1.pdf",  # not https
                    "https://nsearchives.nseindia.in.evil.example/annual_reports/AR_1.pdf",  # another host
                    "https://evil.example/https://nsearchives.nseindia.in/annual_reports/AR_1.pdf",
                    "https://user@nsearchives.nseindia.in/annual_reports/AR_1.pdf",  # a login in the address
                    "https://nsearchives.nseindia.in:8443/annual_reports/AR_1.pdf",  # a port
                    "https://www.nseindia.in/api/annual-reports?symbol=TCS",  # the site's data interface
                    "https://nsearchives.nseindia.in/content/indices/ind_close_all.pdf",  # another folder
                    "https://nsearchives.nseindia.in/corporate/xbrl/SHP_1.pdf",  # a subfolder
                    "https://nsearchives.nseindia.in/annual_reports/../content/x.pdf",
                    "https://nsearchives.nseindia.in/annual_reports/..%2fcontent%2fx.pdf",  # an escaped slash
                    "https://nsearchives.nseindia.in/annual_reports/AR_1.zip",  # not a PDF
                    "https://nsearchives.nseindia.in/annual_reports/AR_1.pdf?x=1",  # a query
                    "https://nsearchives.nseindia.in/annual_reports/AR_1.pdf#p=2",
                    "https://www.bseindia.com/xml-data/corpfiling/AttachLive/../../x.pdf",
                    "https://api.bseindia.com/xml-data/corpfiling/AttachLive/a.pdf",
                    "https://nsearchives.nseindia.in/annual_reports/AR_١.pdf", "", None):
            assert not server.doc_link(url), url

    def test_redirect_off_the_hosts(self):
        """The client never follows a redirect off its hosts (the request isn't made)."""
        req = urllib.request.Request(AR)
        with self.assertRaises(urllib.error.HTTPError):
            sources._Stay(sources.HOSTS).redirect_request(req, None, 302, "Found", {}, "https://evil.example/AR.pdf")


def local_mode(test):
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Local(unittest.TestCase):
    """/api/report/link: the same Report as uploading the file, fetched once and cached."""
    def setUp(self):
        if not ai.pdf_available():
            self.skipTest("pdftotext missing")
        local_mode(self)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.nse = client(self.root / "nse", {AR: PDF, CALL: PDF, AR.replace(".pdf", "_page.pdf"): b"<html>blocked</html>"},
                          moved={})
        self.bse = client(self.root / "bse", {BSE: PDF}, hosts=sources.BSE_HOSTS)
        for p in (patch.object(server, "MODELS", self.root), patch.object(server, "nse", lambda root=None: self.nse),
                  patch.object(server, "bse", lambda root=None: self.bse)):
            p.start()
            self.addCleanup(p.stop)
        self.app = TestClient(server.app)

    def test_same_as_upload(self):
        name = AR.rsplit("/", 1)[1]
        up = self.app.post("/api/report", files={"file": (name, PDF)}, data={"year": "FY2026", "kind": "annual"})
        assert up.status_code == 200, up.text
        kept = (self.root / server.REPORTS / f"{up.json()['id']}.json").read_bytes()
        (self.root / server.REPORTS / f"{up.json()['id']}.json").unlink()
        r = self.app.post("/api/report/link", json={"url": AR, "year": "FY2026", "kind": "annual"})
        assert r.status_code == 200, r.text
        assert r.json() == up.json() and r.json()["pages"] == 2, (r.json(), up.json())
        assert (self.root / server.REPORTS / f"{r.json()['id']}.json").read_bytes() == kept, "the same page text kept"
        again = self.app.post("/api/report/link", json={"url": AR, "year": "FY2026", "kind": "annual"})
        assert again.json() == r.json() and len(self.nse.opener.asked) == 1, "fetched once, then from the cache"

    def test_call_and_bse(self):
        r = self.app.post("/api/report/link", json={"url": CALL, "year": "FY2027", "kind": "transcript", "date": "2026-10-14"})
        assert r.status_code == 200 and r.json()["date"] == "2026-10-14" and r.json()["kind"] == "transcript", r.text
        assert r.json()["file"] == "TCS_14102026190000_Transcript.pdf"
        r = self.app.post("/api/report/link", json={"url": BSE, "year": "FY2027", "kind": "presentation"})
        assert r.status_code == 200 and self.bse.opener.asked == [(BSE, None)], (r.text, self.bse.opener.asked)

    def test_refusals(self):
        post = lambda **kw: self.app.post("/api/report/link", json={"url": AR, "year": "FY2026", **kw})  # noqa: E731
        assert post(url=AR.replace("https", "http")).status_code == 422
        assert post(url="https://evil.example/AR.pdf").status_code == 422
        assert post(kind="novel").status_code == 422
        assert post(date="14-10-2026").status_code == 422
        assert not self.nse.opener.asked, "nothing refused is fetched"
        r = post(url=AR.replace(".pdf", "_page.pdf"))
        assert r.status_code == 502 and "page instead of data" in r.json()["detail"], r.text
        assert post(url=AR.replace(".pdf", "_gone.pdf")).status_code == 502

    def test_size_cap(self):
        with patch.object(server, "MAX_PDF", len(PDF) - 1):
            r = self.app.post("/api/report/link", json={"url": AR, "year": "FY2026"})
        assert r.status_code == 502 and "is over" in r.json()["detail"], r.text
        assert not list((self.root / "nse").glob("*.bin")), "nothing over the cap is kept"


class Hosted(unittest.TestCase):
    """/api/report/part on the hosted app: parts put back together are the file; refusals cost nothing."""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.big = PDF + b"%" + bytes(range(256)) * 40  # a little over 10 kB
        self.nse = client(self.root / "nse", {AR: self.big, CALL: b"<html>blocked</html>"},
                          moved={CALL.replace(".pdf", "_moved.pdf"): "https://www.nseindia.in/api/x"})
        self.nse.opener.files[CALL.replace(".pdf", "_moved.pdf")] = PDF
        for p in (patch.object(server, "nse", lambda root=None: self.nse), patch.object(server, "PART", 4096),
                  patch.object(pdf_ai, "_calls", {})):
            p.start()
            self.addCleanup(p.stop)
        self.app = TestClient(demo_server.app)

    def part(self, url, n):
        return self.app.post("/api/report/part", json={"url": url, "part": n})

    def test_parts(self):
        got, size, n = b"", None, 0
        while size is None or len(got) < size:
            r = self.part(AR, n)
            assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
            size, got, n = int(r.headers["x-file-size"]), got + r.content, n + 1
        assert got == self.big and n == 3, (len(got), n)
        assert [a[1] for a in self.nse.opener.asked] == ["bytes=0-4095", "bytes=4096-8191", "bytes=8192-12287"]
        assert not list(self.root.rglob("*.bin")), "nothing kept"

    def test_refusals(self):
        assert self.part("https://evil.example/AR.pdf", 0).status_code == 422
        assert self.part(AR, 15).status_code == 422, "past 60 MB"
        assert not self.nse.opener.asked
        assert self.part(CALL, 0).status_code == 502, "a page, not a PDF"
        r = self.part(CALL.replace(".pdf", "_moved.pdf"), 0)
        assert r.status_code == 502 and "elsewhere" in r.json()["detail"], r.text
        with patch.object(server, "MAX_PDF", len(self.big) - 1):
            r = self.part(AR, 0)
        assert r.status_code == 413 and "60 MB" in r.json()["detail"], r.text

    def test_limit(self):
        with patch.dict(os.environ, {"REPORT_PART_LIMIT": "2"}):
            for _ in range(3):
                assert self.part("https://evil.example/AR.pdf", 0).status_code == 422, "a refusal isn't counted"
            assert [self.part(AR, 0).status_code for _ in range(3)] == [200, 200, 429]

    def test_registered(self):
        paths = {r.path for r in demo_server.app.routes}
        assert "/api/report/part" in paths and "/api/report/link" not in paths, "hosted: parts only, nothing kept"
        assert "/api/report/link" in {r.path for r in server.app.routes}


if __name__ == "__main__":
    unittest.main(verbosity=2)
