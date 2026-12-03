"""What changed (changes.py) on trimmed real documents: Titan's FY2025 and FY2026 annual reports (the start of the
Management Discussion and Analysis, the Watches division page, the enterprise risks, then Corporate Governance), and
Tata Consumer's Q4 FY26 and Q1 FY27 call transcripts (the opening remarks and the start of the questions). The rules,
the optional AI summary with its quote checks, and both endpoints (local by report id, hosted by gzipped page text).
Run: .venv/bin/python -m tests.test_changes"""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import ai, changes, server

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "changes"


def pages(name):
    return json.loads((FIX / f"{name}.json").read_text())["pages"]


def find(items, kind, words):
    return [x for x in items if x["kind"] == kind and words in (x["new"] or x["old"])["text"]]


class AnnualReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old, cls.new = pages("titan_ar_fy2025"), pages("titan_ar_fy2026")
        cls.r = changes.compare(cls.old, cls.new, "annual")

    def test_sections(self):
        self.assertEqual(changes.heading("Management Discussion & Analysis"), changes.MDA)
        self.assertIsNone(changes.heading("Management Discussion and Analysis is presented in a"))  # a sentence about it
        self.assertEqual(changes.heading("KEY RISKS AND MITIGATION MEASURES AT ENTERPRISE LEVEL"), changes.RISKS)
        self.assertEqual(changes.heading("OUTLOOK FOR FINANCIAL YEAR 2026-27"), changes.OUTLOOK)
        self.assertEqual(changes.heading("Corporate Governance Report"), changes.END)
        self.assertEqual(changes.heading("WATCHES DIVISION"), "")  # another top heading: MD&A again
        self.assertIsNone(changes.heading("The Jewellery business delivered"))  # a line of a paragraph
        got = {s["label"]: s for s in self.r["sections"]}
        self.assertEqual(list(got), [changes.MDA, changes.RISKS])
        self.assertEqual(got[changes.RISKS]["old_pages"], [3, 3])
        self.assertEqual(got[changes.RISKS]["new_pages"], [3, 4])
        text = " ".join((x["new"] or x["old"])["text"] for x in self.r["items"])
        self.assertNotIn("Corporate Overview", text)  # the running header on three pages is left out
        self.assertNotIn("SEBI", text)  # Corporate Governance ends MD&A
        self.assertNotIn("\x07", text)

    def test_numbers_changed(self):
        [x] = [x for x in self.r["items"] if x["kind"] == "numbers"]
        self.assertEqual(x["changes"], [["1,235", "1,292"], ["720", "743"], ["272", "288"], ["239", "252"], ["4", "9"]])
        self.assertEqual((x["old"]["page"], x["new"]["page"]), (2, 2))
        self.assertIn("1,235 own stores", x["old"]["text"])
        self.assertTrue(any(op == "replace" and "1,235" in a and "1,292" in b for op, a, b in x["diff"]))
        # years move every year: "Financial Year 2024-25" against "2025-26" is no changed number
        self.assertFalse(any("Financial Year" in x["new"]["text"] for x in self.r["items"] if x["kind"] == "numbers"))

    def test_new_dropped_reworded(self):
        self.assertTrue(find(self.r["items"], "new", "Analog watches segment grew by 24%"))
        self.assertTrue(find(self.r["items"], "dropped", "Analog watches grew by 20%"))
        [x] = find(self.r["items"], "reworded", "marketplace E-commerce channels")
        self.assertIn("Marketplace E-commerce channels continued", x["old"]["text"])
        # the same sentence in both years is not listed
        self.assertFalse([x for x in self.r["items"] if "Probability of breach" in (x["new"] or x["old"])["text"]])
        self.assertEqual(self.r["counts"], {k: sum(x["kind"] == k for x in self.r["items"]) for k in changes.KINDS}
                         | {"risk": sum(bool(x["risk"]) for x in self.r["items"])})

    def test_risk_words(self):
        [geo] = find(self.r["items"], "new", "remain exposed to geopolitical developments")
        self.assertEqual(geo["section"], changes.RISKS)
        self.assertIn("new under Risks and concerns", geo["risk"])
        [hw] = find(self.r["items"], "dropped", "faced huge headwinds")
        self.assertEqual(hw["risk"], ["headwinds"])
        self.assertEqual(changes.risk_words("Litigation and a delay in the pledge release; an impairment."),
                         ["litigation", "delay", "pledge", "impairment"])

    def test_pages_and_quotes(self):
        """Every item's text is on the page it names, so its page link and an AI quote can be checked there."""
        for x in self.r["items"]:
            for side, pp in (("old", self.old), ("new", self.new)):
                if x[side]:
                    words = x[side]["text"].split()[:6]
                    self.assertTrue(ai.on_page(" ".join(words), [pp[x[side]["page"] - 1].replace("\x07", "")]), (side, x[side]))


class Transcript(unittest.TestCase):
    def test_calls(self):
        r = changes.compare(pages("tataconsum_call_q4fy26"), pages("tataconsum_call_q1fy27"), "transcript")
        got = {s["label"]: s for s in r["sections"]}
        self.assertEqual(list(got), [changes.OPENING, changes.QA])
        self.assertEqual(got[changes.OPENING]["old_pages"][0], 2)  # the covering letter on page 1 is skipped
        [x] = [x for x in r["items"] if x["kind"] == "numbers" and "consolidated revenue" in x["new"]["text"]]
        self.assertEqual(x["changes"], [["18%", "12%"], ["16%", "13%"]])
        self.assertTrue(find(r["items"], "new", "Sampann grew 58%"))
        self.assertTrue(find(r["items"], "dropped", "For the full year, we've crossed INR20,000 crores."))
        # in the questions only what carries a figure, a risk word or a plan is listed; who asks next never is
        qa = [x for x in r["items"] if x["section"] == changes.QA]
        self.assertTrue(qa)
        self.assertFalse([x for x in qa if changes.FILLER.search((x["new"] or x["old"])["text"])])
        self.assertTrue(all(x["kind"] != "new" or changes.FORWARD.search(x["new"]["text"]) or any(c.isdigit() for c in x["new"]["text"])
                            or x["risk"] for x in qa))


class Summary(unittest.TestCase):
    def setUp(self):
        self.old, self.new = pages("titan_ar_fy2025"), pages("titan_ar_fy2026")
        self.r = changes.compare(self.old, self.new, "annual")

    def test_checked_points_only(self):
        items = sorted(self.r["items"], key=lambda x: (not x["risk"], ("numbers", "new", "dropped", "reworded").index(x["kind"])))
        k = next(i for i, x in enumerate(items) if x["kind"] == "numbers")
        good = {"text": "The Watches division's store network grew to 1,292 from 1,235.", "item": k, "side": "new",
                "quote": "footprint to a total of 1,292 stores with a network of 743 Titan World"}
        made_up = {"text": "Stores rose to 1,400.", "item": k, "side": "new", "quote": "a total of 1,400 stores across India"}
        calls = []

        def reply(prompt):
            calls.append(prompt)
            return json.dumps({"points": [good, made_up]})
        with patch.object(ai, "llm", reply):
            s = changes.summarize("Titan", self.r, "FY2025 annual report", "FY2026 annual report", self.old, self.new)
        self.assertEqual(len(calls), 2)  # one retry fed what failed
        self.assertIn("Quote is on the page", calls[1])
        self.assertEqual([p["text"] for p in s["points"]], [good["text"]])
        self.assertEqual((s["points"][0]["page"], s["dropped"]), (2, 1))
        checks = changes.point_checks(made_up, items, self.old, self.new)
        self.assertEqual([c["pass"] for c in checks][:3], [True, False, False])


class Endpoints(unittest.TestCase):
    def test_local_by_report_id(self):
        with tempfile.TemporaryDirectory() as d, patch.object(server, "MODELS", Path(d)):
            reps = []
            for rid, name, year in (("aaaaaaaaaaa1", "titan_ar_fy2025", "FY2025"), ("aaaaaaaaaaa2", "titan_ar_fy2026", "FY2026")):
                (Path(d) / server.REPORTS).mkdir(parents=True, exist_ok=True)
                (Path(d) / server.REPORTS / f"{rid}.json").write_text(json.dumps({"file": name, "pages": [[p, p] for p in pages(name)]}))
                reps.append({"id": rid, "file": f"{name}.pdf", "year": year, "pages": 5, "kind": "annual"})
            c = TestClient(server.app)
            with patch.object(ai, "available", lambda: False):
                r = c.post("/api/changes", json={"old": reps[0], "new": reps[1], "company": "Titan", "summary": True})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["counts"]["numbers"], 1)
            self.assertIsNone(r.json()["summary"])
            self.assertIn("AI is off", r.json()["message"])
            bad = c.post("/api/changes", json={"old": reps[0], "new": {**reps[1], "kind": "transcript"}})
            self.assertEqual(bad.status_code, 422)

    def test_hosted_gzipped_pages(self):
        c = TestClient(demo_server.app)
        reps = [{"id": "bbbbbbbbbbb1", "file": "q4.pdf", "year": "FY2026", "pages": 3, "kind": "transcript", "date": "2026-05-12"},
                {"id": "bbbbbbbbbbb2", "file": "q1.pdf", "year": "FY2027", "pages": 3, "kind": "transcript", "date": "2026-07-28"}]
        files = {f"{s}_text": (f"{s}.json.gz", gzip.compress(json.dumps(pages(n)).encode()), "application/gzip")
                 for s, n in (("old", "tataconsum_call_q4fy26"), ("new", "tataconsum_call_q1fy27"))}
        with patch.object(demo_server.pdf_ai, "available", lambda: False):
            r = c.post("/api/changes/files", data={"old": json.dumps(reps[0]), "new": json.dumps(reps[1]), "company": "Tata Consumer"}, files=files)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["counts"]["numbers"], 2)
        broken = {**files, "new_text": ("new.json.gz", b"not gzip", "application/gzip")}
        r = c.post("/api/changes/files", data={"old": json.dumps(reps[0]), "new": json.dumps(reps[1])}, files=broken)
        self.assertEqual(r.status_code, 422)
        self.assertFalse(hasattr(demo_server.app, "changes_compare"))
        self.assertNotIn("/api/changes", [getattr(x, "path", "") for x in demo_server.app.routes])  # no library to read on the shared site


if __name__ == "__main__":
    unittest.main(verbosity=2)
