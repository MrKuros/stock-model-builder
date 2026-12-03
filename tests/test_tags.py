"""Tags and lists: they round-trip through models/tags.json, names are trimmed and kept once, bad input is refused,
and a damaged file is never overwritten. Run: .venv/bin/python -m tests.test_tags"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import server, sources


def local_mode(test):
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class Tags(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        p = patch.object(server, "MODELS", self.root)
        p.start()
        self.addCleanup(p.stop)
        self.c = TestClient(server.app)

    def test_round_trip(self):
        self.assertEqual(self.c.get("/api/tags").json(), {"tags": {}, "lists": {}, "damaged": False})
        got = self.c.post("/api/tags", json={"tags": {"tcs": [" Core ", "Core", "IT"], "infosys": []},
                                             "lists": {"Q3 review": ["tcs", "infosys", "tcs"]}}).json()
        want = {"tags": {"tcs": ["Core", "IT"]}, "lists": {"Q3 review": ["tcs", "infosys"]}, "damaged": False}
        self.assertEqual(got, want, "names trimmed and kept once; a company with no tags is dropped")
        self.assertEqual(self.c.get("/api/tags").json(), want)
        self.assertTrue((self.root / "tags.json").exists())
        self.assertEqual(server.list_models(self.root), [], "tags.json isn't a model")

    def test_bad_input_refused(self):
        self.c.post("/api/tags", json={"tags": {"tcs": ["Core"]}, "lists": {}})
        for bad in ({"tags": {"TCS/../x": ["Core"]}}, {"tags": {"tcs": [""]}}, {"tags": {"tcs": ["x" * 41]}},
                    {"tags": {"tcs": [f"t{i}" for i in range(21)]}}, {"lists": {"  ": ["tcs"]}}, {"lists": {"L": ["Bad Slug"]}}):
            self.assertEqual(self.c.post("/api/tags", json=bad).status_code, 422, bad)
        self.assertEqual(self.c.get("/api/tags").json()["tags"], {"tcs": ["Core"]}, "a refused save changes nothing")

    def test_damaged_file_kept(self):
        (self.root / "tags.json").write_text('{"tags": {"tcs": "not a list"}')
        self.assertEqual(self.c.get("/api/tags").json(), {"tags": {}, "lists": {}, "damaged": True})
        r = self.c.post("/api/tags", json={"tags": {"tcs": ["Core"]}})
        self.assertEqual(r.status_code, 409)
        self.assertIn("damaged", r.json()["detail"])
        self.assertEqual((self.root / "tags.json").read_text(), '{"tags": {"tcs": "not a list"}', "never overwritten")


if __name__ == "__main__":
    unittest.main()
