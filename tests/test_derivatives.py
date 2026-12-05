"""Derivatives (F&O): NSE's F&O bhavcopy and ban list read by rules, the walk back over a weekend, only the latest day
kept, and the company and library endpoints, locally and hosted. Fixtures: the real F&O bhavcopy of 4 Dec 2026 (zipped,
real header) trimmed to three stocks (RELIANCE, TCS and KAYNES, every contract), one index (FINNIFTY, every contract)
and NIFTY's futures with its nearest weekly options; the real ban list for 7 Dec 2026; and NSE's real participant-wise
open interest files of 3 and 4 Dec 2026 and volume file of 4 Dec 2026 (whole: about 1 KB each); NSE's real FII
derivatives statistics of 3 and 4 Dec 2026 (old binary .xls, whole: 9 KB each) and a small .xls LibreOffice wrote.
Run: .venv/bin/python -m tests.test_derivatives"""
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import derivatives as dv, market, server, sources

FIX = Path(__file__).parent / "fixtures" / "derivatives"
ZIP = (FIX / "BhavCopy_NSE_FO_0_0_0_20261204_F_0000.csv.zip").read_bytes()


def local_mode(test):
    """The local app (tests.test_shareholding's, not imported: that module imports the hosted server)."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def published(asked=None):
    """Client.fetch over the fixtures: a dated file NSE hasn't published is NotFound; nothing else is ever asked."""
    def fetch(url, limit):
        if asked is not None:
            asked.append(url)
        if not url.startswith(("https://nsearchives.nseindia.in/content/fo/", "https://nsearchives.nseindia.in/content/nsccl/")):
            raise AssertionError(f"read something other than NSE's published F&O files: {url}")
        p = FIX / url.rsplit("/", 1)[1]
        if not p.is_file():
            raise sources.NotFound("no such file")
        return p.read_bytes()
    return fetch


class Parse(unittest.TestCase):
    def setUp(self):
        self.day, self.rows = dv.parse(ZIP)

    def test_file(self):
        self.assertEqual(self.day, "2026-12-04")
        self.assertEqual(set(self.rows), {"RELIANCE", "TCS", "KAYNES", "FINNIFTY", "NIFTY"})
        self.assertTrue(self.rows["NIFTY"]["index"] and self.rows["FINNIFTY"]["index"])
        self.assertFalse(self.rows["TCS"]["index"])
        self.assertEqual(len(self.rows["RELIANCE"]["futures"]), 3, "one future a month")
        self.assertEqual(self.rows["RELIANCE"]["underlying"], 1341.6)

    def test_two_stocks(self):
        r = dv.summary("RELIANCE", self.rows["RELIANCE"], self.day)
        f = r["future"]
        self.assertEqual((f["expiry"], f["days"], f["price"], f["lot"], f["basis"]), ("2026-12-29", 25, 1347.2, 500, 5.6))
        self.assertAlmostEqual(f["annualised"], (1347.2 / 1341.6 - 1) * 365 / 25)
        self.assertEqual((r["futures_oi"], r["futures_oi_change"]), (220555000, 1284000), "all three months added up")
        self.assertEqual(r["reading"]["key"], "long", "price up, OI up")
        o = r["options"]
        self.assertEqual((o["expiry"], o["max_pain"], o["call_wall"]["strike"], o["put_wall"]["strike"]), ("2026-12-29", 1350, 1400, 1350))
        self.assertAlmostEqual(o["pcr"], 49447500 / 84014000)
        self.assertEqual(r["expiries"], ["2026-12-29", "2027-01-25", "2027-02-23"])
        t = dv.summary("TCS", self.rows["TCS"], self.day)
        self.assertEqual((t["future"]["price"], t["future"]["lot"], t["options"]["max_pain"], t["options"]["call_wall"]["strike"],
                          t["options"]["put_wall"]["strike"]), (2568, 225, 2500, 2700, 2200))
        k = dv.summary("KAYNES", self.rows["KAYNES"], self.day, banned=True)
        self.assertEqual((k["reading"]["key"], k["banned"]), ("short", True), "price down, OI up")
        self.assertLess(k["future"]["basis_pct"], 0, "a future below the share price: a discount")

    def test_index(self):
        n = dv.summary("NIFTY", self.rows["NIFTY"], self.day)
        self.assertEqual((n["future"]["expiry"], n["options"]["expiry"], n["options"]["days"]), ("2026-12-29", "2026-12-08", 4),
                         "monthly futures, the nearest weekly options")
        self.assertEqual(n["reading"]["key"], "covering", "price up, OI down")
        self.assertEqual(dv.summary("FINNIFTY", self.rows["FINNIFTY"], self.day)["future"]["expiry"], "2026-12-29")

    def test_rules(self):
        opts = [{"strike": s, "type": t, "oi": oi} for s, t, oi in ((100, "CE", 0), (110, "CE", 10), (120, "CE", 5),
                                                                    (100, "PE", 5), (110, "PE", 10), (120, "PE", 0))]
        self.assertEqual(dv.max_pain(opts), 110, "where buyers get the least")
        self.assertEqual(dv._near(["2026-12-04", "2026-12-29"], "2026-12-04"), "2026-12-29", "on expiry day, the next one")
        u = {"index": False, "underlying": 100.0, "options": [], "futures": [
            {"expiry": "2026-12-29", "close": 99.0, "prev_close": 101.0, "oi": 900, "oi_change": -100, "volume": 1, "lot": 1}]}
        s = dv.summary("X", u, "2026-12-04")
        self.assertEqual((s["reading"]["key"], s["options"]), ("unwinding", None), "price down, OI down; no options")
        self.assertAlmostEqual(s["oi_change_pct"], -0.1)

    def test_ban(self):
        on, syms = dv.parse_ban((FIX / "fo_secban.csv").read_text())
        self.assertEqual((on, syms), ("2026-12-07", ["AMBUJACEM", "APLAPOLLO", "KAYNES"]))
        self.assertEqual(dv.parse_ban("Securities in Ban For Trade Date 08-DEC-2026:\n"), ("2026-12-08", []), "nothing banned")


class Participants(unittest.TestCase):
    def setUp(self):
        self.day, self.oi = dv.parse_participants((FIX / "fao_participant_oi_04122026.csv").read_text())
        self.prev_day, self.prev = dv.parse_participants((FIX / "fao_participant_oi_03122026.csv").read_text())
        self.vol = dv.parse_participants((FIX / "fao_participant_vol_04122026.csv").read_text())[1]

    def test_file(self):
        self.assertEqual((self.day, self.prev_day), ("2026-12-04", "2026-12-03"), "the date from the title line")
        self.assertEqual(set(self.oi), {"Client", "DII", "FII", "Pro", "TOTAL"})
        self.assertEqual(self.oi["FII"]["future_stock_short"], 2565785, "'Future Stock Short       ' read despite its spaces")
        self.assertEqual(self.oi["TOTAL"]["total_long_contracts"], 23234766)
        self.assertEqual(self.vol["Pro"]["future_index_long"], 47656)
        self.assertTrue(dv.is_participant((FIX / "fao_participant_vol_04122026.csv").read_bytes()))
        self.assertFalse(dv.is_participant(b"<html>Access denied</html>"))
        with self.assertRaises(ValueError):  # a column the readings need is gone
            dv.parse_participants((FIX / "fao_participant_oi_04122026.csv").read_text().replace("Future Index Long", "Something"))

    def test_positions(self):
        rows = {r["who"]: r for r in dv.positions(self.oi, self.prev, self.vol, self.prev_day)}
        self.assertEqual(list(rows), ["FII", "DII", "Pro", "Client"])
        f = rows["FII"]
        self.assertEqual(f["net"], {"index_futures": 41451 - 130657, "stock_futures": 3487541 - 2565785,
                                    "index_calls": 587271 - 685273, "index_puts": 792422 - 600361})
        self.assertEqual(f["change"]["index_futures"], (41451 - 130657) - (37638 - 132152))
        self.assertAlmostEqual(f["long_short"], 41451 / 130657)
        self.assertEqual(f["traded"], {"bought": 20558, "sold": 15250})
        self.assertIn("FIIs are net short index futures: they hold 3.2 short contracts for each long.", f["reading"])
        self.assertIn("Since 3 Dec they moved towards long.", f["reading"])
        self.assertIn("lean towards a fall", f["reading"], "more puts bought, more calls sold")
        c = rows["Client"]
        self.assertIn("Clients are net long index futures: they hold 1.9 long contracts for each short.", c["reading"])
        self.assertIn("stays in a range", c["reading"], "more calls and puts sold than bought")
        self.assertIn("big move either way", rows["DII"]["reading"])
        alone = dv.positions(self.oi)[0]
        self.assertEqual((alone["change"], alone["traded"]), (None, None), "no day before, no volume: left out")
        self.assertNotIn("Since", alone["reading"])

    def test_rules(self):
        r = dict(self.oi["FII"], future_index_long=0, option_index_call_long=1, option_index_call_short=0,
                 option_index_put_long=0, option_index_put_short=1)
        x = dv.positions({p: r for p in dv.PARTIES})[0]
        self.assertEqual(x["long_short"], 0)
        self.assertIn("hold only short index futures", x["reading"])
        self.assertIn("lean towards a rise", x["reading"])


class FiiStats(unittest.TestCase):
    """NSE's FII derivatives statistics (old binary .xls) through backend/xls.py: two real days' files (whole, 9 KB each),
    and a small file LibreOffice wrote (numbers as NUMBER, RK and MULRK records, Hindi text, a stream small enough for
    the compound file's mini stream: the paths NSE's files don't take)."""

    def test_two_days(self):
        day, s = dv.parse_fii_stats((FIX / "fii_stats_04-Dec-2026.xls").read_bytes())
        self.assertEqual(day, "2026-12-04")
        self.assertEqual(s["index_futures"], {"buy_contracts": 20558, "buy_cr": 3764.63, "sell_contracts": 15250, "sell_cr": 2732.5,
                                              "oi_contracts": 172108, "oi_cr": 30005.12, "net_cr": 1032.13})
        self.assertEqual((s["index_options"]["buy_contracts"], s["index_options"]["oi_cr"]), (9770284, 455902.95), "not NIFTY OPTIONS below it")
        self.assertEqual((s["stock_futures"]["sell_cr"], s["stock_options"]["oi_contracts"]), (17436.3, 943898))
        day, s = dv.parse_fii_stats((FIX / "fii_stats_03-Dec-2026.xls").read_bytes())
        self.assertEqual(day, "2026-12-03")
        self.assertEqual(s["index_futures"]["net_cr"], round(1111.73 - 1871.03, 2), "sold more than bought")
        self.assertEqual((s["stock_options"]["buy_cr"], s["stock_futures"]["oi_contracts"]), (16248.35, 6031293))
        vol = dv.parse_participants((FIX / "fao_participant_vol_04122026.csv").read_text())[1]["FII"]
        self.assertEqual((vol["future_index_long"], vol["future_index_short"]), (20558, 15250), "agrees with the participant-wise volume")

    def test_reader(self):
        from backend import xls
        self.assertEqual(xls.rows((Path(__file__).parent / "fixtures" / "xls" / "libreoffice_sample.xls").read_bytes()), [
            ["Name", "Value", "Count", "Ratio"], ["alpha", 1.5, 7, -0.25], ["beta", 1234567.89, 100, 3.14159265358979],
            ["gamma, नमस्ते", -42, 0, 12.34]])
        self.assertEqual([xls._rk(v) for v in (0x3FF00000, (123 << 2) | 2, (123 << 2) | 3, (-5 << 2 & 0xFFFFFFFF) | 2)], [1.0, 123, 1.23, -5])
        # a string whose characters run on into a CONTINUE record, which switches them to 2 bytes each
        parts = [b"\x02\x00\x00\x00\x02\x00\x00\x00" + b"\x02\x00\x00ab" + b"\x05\x00\x00xy", b"\x01" + "zनम".encode("utf-16-le")]
        self.assertEqual(xls._strings(parts), ["ab", "xyzनम"])
        for bad in (b"", b"PK\x03\x04", (FIX / "fii_stats_04-Dec-2026.xls").read_bytes()[:700]):
            with self.assertRaises(ValueError):
                xls.rows(bad)
        with self.assertRaises(ValueError):  # a real .xls, but not NSE's layout
            dv.parse_fii_stats((Path(__file__).parent / "fixtures" / "xls" / "libreoffice_sample.xls").read_bytes())


class Fetch(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.c = sources.Client(Path(self.tmp.name) / "nse")
        market._latest.clear()

    def test_walk_back_and_keep_only_the_latest(self):
        old = self.c.path(dv.BHAV.format(date(2026, 12, 3)))
        old.parent.mkdir(parents=True)
        old.write_bytes(ZIP)
        asked = []
        with patch.object(sources.Client, "fetch", side_effect=published(asked)):
            r = dv.company(self.c, "KAYNES", today=date(2026, 12, 6))  # a Sunday: back to Friday 4 Dec
            self.assertEqual((r["date"], r["fo"], r["summary"]["banned"]), ("2026-12-04", True, True))
            self.assertTrue(r["source"].endswith("BhavCopy_NSE_FO_0_0_0_20261204_F_0000.csv.zip"))
            self.assertEqual(r["ban"]["date"], "2026-12-07")
            self.assertFalse(old.exists(), "an older day's copy is deleted: never an archive")
            self.assertFalse([u for u in asked if "20261205" in u or "20261206" in u], "no file asked for on a weekend")
            n = len(asked)
            lib = dv.library(self.c, ["tcs", "RELIANCE", "INFY"], today=date(2026, 12, 6))
            self.assertEqual(len(asked), n, "the same day again: nothing fetched")
        self.assertEqual(([x["symbol"] for x in lib["rows"]], lib["not_fo"]), (["RELIANCE", "TCS"], ["INFY"]))
        self.assertEqual([x["symbol"] for x in lib["indices"]], ["NIFTY", "FINNIFTY"], "largest open futures value first")
        self.assertEqual(dv.company(self.c, "INFY", today=date(2026, 12, 6))["fo"], False)

    def test_participants_two_days_kept_no_more(self):
        older = [self.c.path(dv.PART_OI.format(date(2026, 12, 1))), self.c.path(dv.PART_VOL.format(date(2026, 12, 3))),
                 self.c.path(dv.FII_STATS.format(date(2026, 12, 3)))]
        older[0].parent.mkdir(parents=True)
        for p in older:
            p.write_bytes((FIX / "fao_participant_oi_03122026.csv").read_bytes())
        asked = []
        with patch.object(sources.Client, "fetch", side_effect=published(asked)):
            r = dv.participants(self.c, today=date(2026, 12, 6))  # a Sunday: back to Friday 4 Dec, and Thursday 3 Dec before it
            self.assertEqual((r["date"], r["previous"]), ("2026-12-04", "2026-12-03"))
            self.assertTrue(r["source"].endswith("fao_participant_oi_04122026.csv") and r["previous_source"].endswith("_03122026.csv"))
            self.assertTrue(r["volume_source"].endswith("fao_participant_vol_04122026.csv"))
            self.assertEqual(r["rows"][0]["change"]["index_futures"], 5308)
            f = r["fii_stats"]
            self.assertEqual((f["date"], f["source"], f["kinds"]["index_futures"]["buy_cr"]),
                             ("2026-12-04", "https://nsearchives.nseindia.in/content/fo/fii_stats_04-Dec-2026.xls", 3764.63))
            self.assertFalse([p for p in older if p.exists()], "an older day's copies are deleted: never an archive")
            self.assertTrue(self.c.path(dv.PART_OI.format(date(2026, 12, 3))).exists(), "the day before stays, for the change")
            self.assertFalse([u for u in asked if "0512" in u or "0612" in u], "no file asked for on a weekend")
            n = len(asked)
            self.assertEqual(dv.participants(self.c, today=date(2026, 12, 6))["rows"], r["rows"])
            self.assertEqual(len(asked), n, "the same day again: nothing fetched")

    def test_participants_day_before_refused(self):
        def fetch(url, limit):
            if "_03122026" in url or "vol" in url:
                raise sources.Offline("refused")
            return published()(url, limit)
        with patch.object(sources.Client, "fetch", side_effect=fetch):
            r = dv.participants(self.c, today=date(2026, 12, 4))
        self.assertEqual((r["previous"], r["volume_source"], r["rows"][0]["change"]), (None, None, None), "the positions still show")
        self.assertEqual(r["fii_stats"]["date"], "2026-12-04")
        c = sources.Client(Path(self.tmp.name) / "damaged")
        with patch.object(sources.Client, "fetch", side_effect=lambda url, limit: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 cut" if "fii" in url else published()(url, limit)):
            r = dv.participants(c, today=date(2026, 12, 4))
        self.assertEqual((r["fii_stats"], r["rows"][0]["who"]), (None, "FII"), "an unreadable statistics file leaves just that out")
        self.assertFalse(c.path(dv.FII_STATS.format(date(2026, 12, 4))).exists(), "and isn't kept")
        with patch.object(sources.Client, "fetch", side_effect=lambda url, limit: b"<html>Access denied</html>"):
            with self.assertRaises(sources.Offline):  # nothing kept to fall back on
                dv.participants(sources.Client(Path(self.tmp.name) / "fresh"), today=date(2026, 12, 8))

    def test_refused_and_damaged(self):
        with patch.object(sources.Client, "fetch", side_effect=sources.Offline("refused")):
            with self.assertRaises(sources.Offline):
                dv.latest(self.c, today=date(2026, 12, 4))
        with patch.object(sources.Client, "fetch", side_effect=lambda url, limit: b"PK\x03\x04 not really a zip"):
            with self.assertRaises(sources.Offline):
                dv.latest(self.c, today=date(2026, 12, 4))
        self.assertFalse(self.c.path(dv.BHAV.format(date(2026, 12, 4))).exists(), "a damaged file is not kept")

    def test_ban_refused(self):
        def fetch(url, limit):
            if url == dv.BAN:
                return b"<html>Access denied</html>"
            return published()(url, limit)
        with patch.object(sources.Client, "fetch", side_effect=fetch):
            r = dv.company(self.c, "TCS", today=date(2026, 12, 4))
        self.assertTrue(r["ban"]["error"])
        self.assertEqual(r["summary"]["future"]["price"], 2568, "the readings still show")


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(server, "MODELS", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        market._latest.clear()

    def test_local(self):
        with patch.object(sources.Client, "fetch", side_effect=published()), \
                patch.object(market, "datetime", wraps=market.datetime) as dt, TestClient(server.app) as client:
            dt.now.return_value = datetime(2026, 12, 4, 20, 0)
            r = client.post("/api/derivatives/company", json={"symbol": "tcs"}).json()
            self.assertEqual((r["symbol"], r["summary"]["options"]["max_pain"]), ("TCS", 2500))
            self.assertEqual(client.post("/api/derivatives/company", json={"symbol": "bad symbol!"}).status_code, 422)
            lib = client.post("/api/derivatives/library", json={"symbols": ["RELIANCE", "../x"]}).json()
            self.assertEqual([x["symbol"] for x in lib["rows"]], ["RELIANCE"], "only real symbols looked up")
            who = client.post("/api/derivatives/participants").json()
            self.assertEqual((who["date"], who["previous"], [x["who"] for x in who["rows"]]), ("2026-12-04", "2026-12-03", ["FII", "DII", "Pro", "Client"]))
        with patch.object(sources.Client, "fetch", side_effect=sources.Offline("refused")), \
                patch.object(server, "MODELS", Path(self.tmp.name) / "other"), TestClient(server.app) as client:
            market._latest.clear()
            r = client.post("/api/derivatives/library", json={"symbols": ["TCS"]})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["error"])
            r = client.post("/api/derivatives/participants")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["error"])

    def test_hosted(self):
        from backend import demo_server  # sets sources.SITE_API False and server.CACHE_HOME for this process
        asked = []
        with patch.object(sources, "SITE_API", False), patch.object(server, "CACHE_HOME", Path(self.tmp.name) / "scratch"), \
                patch.dict("backend.pdf_ai._calls", clear=True), patch.object(sources.Client, "fetch", side_effect=published(asked)), \
                patch.object(market, "datetime", wraps=market.datetime) as dt, TestClient(demo_server.app) as client:
            dt.now.return_value = datetime(2026, 12, 4, 20, 0)
            server._clients.clear()
            r = client.post("/api/derivatives/company", json={"symbol": "RELIANCE"}).json()
            self.assertEqual(r["summary"]["reading"]["key"], "long")
            self.assertEqual(client.post("/api/derivatives/participants").json()["rows"][0]["who"], "FII")
            self.assertTrue(asked and all(u.startswith(("https://nsearchives.nseindia.in/content/fo/", "https://nsearchives.nseindia.in/content/nsccl/"))
                                          for u in asked), asked)
        with patch.dict("backend.pdf_ai._calls", clear=True), patch.dict("os.environ", {"DERIVATIVES_LIMIT": "1"}), \
                patch.object(server, "derivatives_library", return_value={"error": None}), TestClient(demo_server.app) as client:
            self.assertEqual(client.post("/api/derivatives/library", json={"symbols": []}).status_code, 200)
            self.assertEqual(client.post("/api/derivatives/library", json={"symbols": []}).status_code, 429)
            self.assertEqual(client.post("/api/derivatives/participants").status_code, 429, "the same limit as the other F&O requests")


if __name__ == "__main__":
    unittest.main(verbosity=2)
