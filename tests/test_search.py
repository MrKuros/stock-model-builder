"""Search filings (search.py): one question over every company's attached documents. Fixtures are real pages, trimmed:
Asian Paints' and Tata Consumer's call transcripts (price increases), Maruti's annual report (lithium-ion batteries),
TCS's call transcript (neither). Ranking across companies, the filters, the per-company cap, the document cache, and
the answer across companies with a stubbed model, checked by Ask's rules (here and on the shared site).
Run: .venv/bin/python -m tests.test_search    Timing on a 50 x 4 library: SEARCH_BENCH=1 .venv/bin/python -m tests.test_search"""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import ai, search, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "search"
DOCS = {  # slug -> (company, symbol, [(report id, kind, year, date)])
    "asian-paints-limited": ("Asian Paints Limited", "ASIANPAINT", [("357b79998b42", "transcript", "FY2027", "2026-07-29")]),
    "tata-consumer-products-limited": ("Tata Consumer Products Limited", "TATACONSUM", [("b691dc8ba3ea", "transcript", "FY2027", "2026-07-24")]),
    "maruti-suzuki-india-limited": ("Maruti Suzuki India Limited", "MARUTI", [("24bd0cf779f9", "annual", "FY2026", None)]),
    "tata-consultancy-services-limited": ("Tata Consultancy Services Limited", "TCS", [("7a01b31bb5ce", "transcript", "FY2027", "2026-10-14"),
                                                                                       ("0123456789ab", "annual", "FY2026", None)]),  # its text is gone
}


def library(root):
    """The fixtures as a local library: each report's page text in _reports, each company's newest model listing them
    (an older version without documents beside it, which search must not read)."""
    (root / search.REPORTS).mkdir(parents=True)
    for slug, (name, sym, reports) in DOCS.items():
        refs = []
        for rid, kind, year, date in reports:
            if (FIX / f"{rid}.json").is_file():
                d = json.loads((FIX / f"{rid}.json").read_text())
                (root / search.REPORTS / f"{rid}.json").write_text(json.dumps({"file": d["file"], "pages": [[t, t] for t in d["pages"]]}))
                n, file = len(d["pages"]), d["file"]
            else:
                n, file = 300, "gone.pdf"
            refs.append({"id": rid, "file": file, "year": year, "pages": n, "kind": kind, **({"date": date} if date else {})})
        (root / slug).mkdir()
        (root / slug / "2026-11-01.json").write_text(json.dumps({"company": {"name": name}, "reports": []}))
        (root / slug / "2026-12-01.json").write_text(json.dumps({"company": {"name": name, "source": {"symbol": sym}}, "reports": refs}))


class Search(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        library(self.root)

    def test_ranked_across_companies(self):
        r = search.search(self.root, "Which of my companies mention price increases?")
        cos = [h["slug"] for h in r["hits"]]
        self.assertEqual(list(dict.fromkeys(cos)), ["asian-paints-limited", "tata-consumer-products-limited", "maruti-suzuki-india-limited"], r["hits"])
        self.assertNotIn("tata-consultancy-services-limited", cos, "TCS's call never mentions prices")
        top = r["hits"][0]
        self.assertEqual((top["company"], top["kind"], top["page"], top["date"]), ("Asian Paints Limited", "transcript", 1, "2026-07-29"))
        self.assertIn("a weighted price increase of about 6.8%", top["snippet"])
        self.assertEqual(r["terms"], ["increase", "price"], "'companies' and 'mention' ask, they don't search")
        self.assertEqual(r["searched"], {"companies": 4, "documents": 4, "pages": 12})
        self.assertEqual(r["missing"], ["Tata Consultancy Services Limited: gone.pdf"])
        self.assertEqual(r["documents"]["tata-consultancy-services-limited"], 2)
        self.assertEqual(r["years"], ["FY2027", "FY2026"])
        self.assertEqual(sum(r["matches"].values()), sum(1 for _ in r["hits"]), "fewer pages than the cap: every match is shown")

    def test_joined_words_and_cap(self):
        r = search.search(self.root, "lithium")
        self.assertEqual([(h["slug"], h["page"]) for h in r["hits"]], [("maruti-suzuki-india-limited", 3), ("maruti-suzuki-india-limited", 2)],
                         "lithium-ion counts as lithium")
        with patch.object(search, "PER_COMPANY", 1):
            r = search.search(self.root, "price increase")
        self.assertEqual(r["matches"]["asian-paints-limited"], 2)
        self.assertEqual([h["slug"] for h in r["hits"]].count("asian-paints-limited"), 1, "one page a company; the count says 2")

    def test_filters(self):
        q = "price increase"
        self.assertEqual({h["slug"] for h in search.search(self.root, q, kind="annual")["hits"]}, {"maruti-suzuki-india-limited"})
        self.assertEqual({h["slug"] for h in search.search(self.root, q, year="FY2027")["hits"]},
                         {"asian-paints-limited", "tata-consumer-products-limited"})
        r = search.search(self.root, q, slugs={"tata-consumer-products-limited"})
        self.assertEqual(({h["slug"] for h in r["hits"]}, r["searched"]["companies"]), ({"tata-consumer-products-limited"}, 1))
        self.assertEqual(search.search(self.root, q, kind="presentation")["hits"], [])
        self.assertEqual(search.search(self.root, "the and of")["hits"], [], "stop words alone find nothing")

    def test_empty_query_reads_no_document(self):
        with patch.object(search, "_doc", side_effect=AssertionError("no document read without words")):
            r = search.search(self.root, "")
        self.assertEqual((r["hits"], r["searched"]["documents"], r["years"]), ([], 5, ["FY2027", "FY2026"]))

    def test_documents_kept_in_memory_until_changed(self):
        search.search(self.root, "price")
        with patch.object(search.json, "loads", side_effect=AssertionError("read again")):
            search.search(self.root, "margin")  # the models were read once as well
        p = self.root / search.REPORTS / "7a01b31bb5ce.json"
        p.write_text(json.dumps({"file": "x.pdf", "pages": [["Price increases of 4% across the portfolio.", ""]]}))
        os.utime(p, ns=(time.time_ns(), time.time_ns() + 10**9))
        self.assertIn("tata-consultancy-services-limited", {h["slug"] for h in search.search(self.root, "price increase")["hits"]})

    def test_warm_reads_every_document_and_forgets_removed_ones(self):
        stale = self.root / search.REPORTS / "ffffffffffff.json"
        search._DOCS[stale] = (0, [], [])
        search.warm(self.root).join()
        self.assertNotIn(stale, search._DOCS)
        self.assertTrue(all(self.root / search.REPORTS / f"{rid}.json" in search._DOCS for rid in ("357b79998b42", "24bd0cf779f9")))

    def test_picks_take_each_company_first(self):
        hits = [{"slug": s, "n": i} for i, s in enumerate("aaabbc")]
        self.assertEqual([h["n"] for h in search.picks(hits, 4)], [0, 3, 5, 1])

    def test_ask_ranking_unchanged(self):
        """Ask the filings ranks with the same function: one company's pages in the same order, by the same scores."""
        docs = [("D1", [(t, t) for t in json.loads((FIX / "357b79998b42.json").read_text())["pages"]])]
        asked = ai.search_pages(docs, "price increase")
        found = search.search(self.root, "price increase", slugs={"asian-paints-limited"})["hits"]
        self.assertEqual([(s, p) for s, _, p in asked], [(h["score"], h["page"]) for h in found])


class Endpoint(unittest.TestCase):
    """POST /api/search on the local app, with a stubbed model for the answer across companies."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        library(self.root)
        for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None), patch.object(server, "MODELS", self.root)):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(server.app)

    def reply(self, answer, quote, page=2):
        return json.dumps({"answer": answer, "complete": True, "citations": [{"doc": "D1", "page": page, "quote": quote}], "driver": None})

    def test_results_and_checked_answer(self):
        body = {"query": "price increase", "answer": True}
        with patch.dict("os.environ", {"LLM_CMD": ""}):
            r = self.client.post("/api/search", json=body).json()
        self.assertIsNone(r["answer"])
        self.assertIn("AI is off", r["message"])
        self.assertEqual(r["hits"][0]["slug"], "asian-paints-limited")
        good = self.reply("Asian Paints took price increases in April, May and June, a weighted average of around 7%.",
                          "the overall weighted average price increase was around 7%")
        with patch.dict("os.environ", {"LLM_CMD": "stub"}), patch("backend.ai.llm", side_effect=[good]) as llm:
            a = self.client.post("/api/search", json=body).json()["answer"]
        prompt = llm.call_args.args[0]
        self.assertIn("Asian Paints Limited: Q1 FY27 earnings-call transcript", prompt)
        self.assertIn("Tata Consumer Products Limited:", prompt, "each company's best page is read")
        self.assertIn("Name the company", prompt)
        self.assertEqual(a["status"], "answered", a["checks"])
        self.assertEqual((a["citations"][0]["company"], a["citations"][0]["page"]), ("Asian Paints Limited", 2))
        self.assertEqual({p["company"] for p in a["pages"]}, {"Asian Paints Limited", "Tata Consumer Products Limited", "Maruti Suzuki India Limited"})
        bad = [self.reply("Asian Paints raised prices by 9%.", "the overall weighted average price increase was around 7%"),  # 9 isn't printed
               self.reply("Buy Asian Paints: it took a 7% price increase.", "the overall weighted average price increase was around 7%"),
               self.reply("Asian Paints took a 7% price increase.", "prices rose sharply across every paint category")]  # not on the page
        for broken, check in zip(bad, ("Numbers on cited pages", "No recommendation wording", "Quotes are on the pages")):
            with patch.dict("os.environ", {"LLM_CMD": "stub"}), patch("backend.ai.llm", side_effect=[broken, broken]):
                a = self.client.post("/api/search", json=body).json()["answer"]
            self.assertEqual(a["status"], "failed")
            self.assertIn(check, [c["name"] for c in a["checks"] if not c["pass"]])
        with patch.dict("os.environ", {"LLM_CMD": "stub"}), patch("backend.ai.llm", side_effect=ai.LLMError("The AI service is busy")):
            r = self.client.post("/api/search", json=body).json()
        self.assertEqual((r["answer"], r["message"], len(r["hits"]) > 0), (None, "No AI answer this time: The AI service is busy", True))

    def test_filters_and_empty_query(self):
        r = self.client.post("/api/search", json={"query": "price increase", "slugs": ["maruti-suzuki-india-limited"], "kind": "annual"}).json()
        self.assertEqual({h["slug"] for h in r["hits"]}, {"maruti-suzuki-india-limited"})
        with patch.object(search, "warm") as warm:
            r = self.client.post("/api/search", json={}).json()
        warm.assert_called_once_with(self.root)
        self.assertEqual((r["hits"], r["years"]), ([], ["FY2027", "FY2026"]))
        self.assertEqual(self.client.post("/api/search", json={"query": "x", "kind": "letters"}).status_code, 422)


class Hosted(unittest.TestCase):
    """The shared site ranks in the browser and sends the best pages; its answer endpoint names each page's company."""

    def test_answer_across(self):
        d = json.loads((FIX / "357b79998b42.json").read_text())
        rep = {"id": "357b79998b42", "file": d["file"], "year": "FY2027", "pages": 3, "kind": "transcript", "date": "2026-07-29",
               "company": "Asian Paints Limited"}
        body = {"question": "Which companies took price increases?", "company": "companies in this browser", "across": True,
                "reports": [rep], "pages": [{"report": rep["id"], "page": 2, "text": d["pages"][1]}]}
        good = json.dumps({"answer": "Asian Paints took price increases averaging around 7%.", "complete": True, "driver": None,
                           "citations": [{"doc": "D1", "page": 2, "quote": "the overall weighted average price increase was around 7%"}]})
        client = TestClient(demo_server.app)
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-key"}), patch.dict("backend.pdf_ai._calls", clear=True), \
                patch("backend.ai.llm", side_effect=[good]) as llm:
            r = client.post("/api/ask/answer", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn("Asian Paints Limited: Q1 FY27 earnings-call transcript", llm.call_args.args[0])
            self.assertEqual((r.json()["status"], r.json()["citations"][0]["company"]), ("answered", "Asian Paints Limited"))
            nameless = {**body, "reports": [{k: v for k, v in rep.items() if k != "company"}]}
            self.assertEqual(client.post("/api/ask/answer", json=nameless).status_code, 422, "across needs each company's name")


def bench():
    """50 companies x 4 documents (an annual report of 300 pages, three of 30), built from the fixture pages: the first
    search reads every document's words, later ones use memory."""
    pages = [t for f in FIX.glob("*.json") for t in json.loads(f.read_text())["pages"]]
    page = lambda i: "\n".join(pages[(i + k) % len(pages)] for k in range(3))  # noqa: E731  ~4,500 characters, like a real page
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root / search.REPORTS).mkdir()
        n = 0
        for c in range(50):
            refs = []
            for j, (kind, size) in enumerate((("annual", 300), ("transcript", 30), ("presentation", 30), ("transcript", 30))):
                rid = f"{c:06x}{j:06x}"
                (root / search.REPORTS / f"{rid}.json").write_text(json.dumps({"file": f"{rid}.pdf", "pages": [[page(c + i), ""] for i in range(size)]}))
                refs.append({"id": rid, "file": f"{rid}.pdf", "year": "FY2026", "pages": size, "kind": kind})
                n += size
            (root / f"co-{c}").mkdir()
            (root / f"co-{c}" / "2026-12-01.json").write_text(json.dumps({"company": {"name": f"Company {c}"}, "reports": refs}))
        for q in ("price increase", "capex guidance FY27", "lithium", "margin"):
            t0 = time.perf_counter()
            r = search.search(root, q)
            print(f"{q!r}: {time.perf_counter() - t0:.2f} s over {r['searched']['documents']} documents, {n:,} pages, "
                  f"{len(r['matches'])} companies match")


if __name__ == "__main__":
    if os.environ.get("SEARCH_BENCH"):
        bench()
    else:
        unittest.main(verbosity=2)
