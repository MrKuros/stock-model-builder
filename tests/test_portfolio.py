"""Portfolio transactions (backend/ledger.py and the Portfolio endpoints): XIRR against Excel's own example and hand
sums, FIFO lots and the short/long split, splits and bonuses, dividends, the tax view, the Nifty benchmark, broker
tradebooks read by their header names (small made-up files with Zerodha's, Groww's, Upstox's, ICICI Direct's and
HDFC Securities' column names, tests/fixtures/portfolio), a bonus found in TCS's kept NSE corporate actions, and an old
portfolio.json (holdings only) read and saved in the new shape. Offline. Run: .venv/bin/python -m tests.test_portfolio"""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import events, ledger, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures"


def local_mode(test):
    """The local app: NSE's site may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


def t(d, s, kind, qty=0, price=0, charges=0, ratio=None):
    return {"date": d, "symbol": s, "type": kind, "qty": qty, "price": price, "charges": charges, "ratio": ratio}


class Xirr(unittest.TestCase):
    def test_excel_example(self):
        # Microsoft's XIRR help page: these five flows give 0.373362535
        r = ledger.xirr([("2008-01-01", -10000), ("2008-03-01", 2750), ("2008-10-30", 4250), ("2009-02-15", 3250),
                         ("2009-04-01", 2750)])
        self.assertAlmostEqual(r, 0.373362535, places=6)

    def test_by_hand(self):
        self.assertAlmostEqual(ledger.xirr([("2023-01-01", -1000), ("2024-01-01", 1100)]), 0.10, places=9)  # 365 days
        # 730 days: 1000 grows to 1210 at 10% a year
        self.assertAlmostEqual(ledger.xirr([("2021-01-01", -1000), ("2023-01-01", 1210)]), 0.10, places=9)
        self.assertAlmostEqual(ledger.xirr([("2023-01-01", -1000), ("2024-01-01", 500)]), -0.5, places=9)
        self.assertIsNone(ledger.xirr([("2023-01-01", -1000)]), "no money out: no rate")


class Book(unittest.TestCase):
    def test_fifo_and_terms(self):
        b = ledger.book([], [t("2023-01-10", "A", "buy", 10, 100), t("2023-06-01", "A", "buy", 10, 120),
                             t("2024-03-01", "A", "sell", 15, 150, charges=15)])
        r = b["realised"]
        self.assertEqual([(x["qty"], x["term"]) for x in r], [(10, "long"), (5, "short")])
        self.assertAlmostEqual(r[0]["gain"], 1490 - 1000)  # proceeds 149 a share after charges
        self.assertAlmostEqual(r[1]["gain"], 745 - 600)
        self.assertEqual(ledger.holdings_of(b), [{"symbol": "A", "qty": 5, "cost": 120}])

    def test_twelve_months_exactly_is_short(self):
        self.assertFalse(ledger.is_long(date(2023, 1, 10), date(2024, 1, 10)))
        self.assertTrue(ledger.is_long(date(2023, 1, 10), date(2024, 1, 11)))
        self.assertEqual(ledger.fy(date(2025, 3, 31)), "FY2024-25")
        self.assertEqual(ledger.fy(date(2025, 4, 1)), "FY2025-26")

    def test_split_and_bonus(self):
        txns = [t("2020-01-01", "A", "buy", 10, 1000), t("2021-01-01", "A", "split", ratio=[5, 1]),
                t("2022-01-01", "A", "bonus", ratio=[1, 1]), t("2022-06-01", "A", "sell", 60, 150)]
        b = ledger.book([], txns[:3])
        self.assertEqual(ledger.holdings_of(b), [{"symbol": "A", "qty": 100, "cost": 100}], "10 -> 50 -> 100, cost unchanged")
        b = ledger.book([], txns)
        r = b["realised"]
        # the split shares keep their 2020 date and cost; the bonus shares cost nil from 2022
        self.assertEqual([(x["qty"], x["term"], x["bought"]) for x in r], [(50, "long", "2020-01-01"), (10, "short", "2022-01-01")])
        self.assertAlmostEqual(r[0]["gain"], 7500 - 10000)
        self.assertAlmostEqual(r[1]["gain"], 1500)
        y = ledger.tax(b)[0]
        self.assertEqual((y["fy"], y["short"], y["long"]), ("FY2022-23", 1500, -2500))
        self.assertAlmostEqual(y["estimate"], 1500 * 0.15, msg="old rate before FY2024-25; a long loss isn't set against short gains")
        # an ex-date and a buy on the same day: the bought shares don't get the bonus
        b = ledger.book([], [t("2022-01-01", "A", "buy", 10, 10), t("2022-01-01", "A", "bonus", ratio=[1, 1])])
        self.assertEqual(ledger.holdings_of(b)[0]["qty"], 10)

    def test_oversold_and_opening(self):
        b = ledger.book([{"symbol": "A", "qty": 10, "cost": 50}], [t("2024-05-01", "A", "sell", 15, 60)])
        self.assertEqual([x["term"] for x in b["realised"]], [None, None])
        self.assertEqual(b["realised"][1]["cost"], None)
        self.assertIn("5 shares more than were held", b["problems"][0])
        self.assertAlmostEqual(b["realised"][0]["gain"], 100)

    def test_tax_new_rules(self):
        b = ledger.book([], [t("2024-01-01", "A", "buy", 1000, 100), t("2025-06-01", "A", "sell", 1000, 300),
                             t("2025-05-01", "B", "buy", 100, 100), t("2025-07-01", "B", "sell", 100, 90)])
        y = ledger.tax(b)[0]
        self.assertEqual((y["fy"], y["long"], y["short"]), ("FY2025-26", 200_000, -1000))
        # the short-term loss comes off the long-term gain, then Rs 1.25 lakh is exempt, the rest at 12.5%
        self.assertAlmostEqual(y["estimate"], (199_000 - 125_000) * 0.125)


class Returns(unittest.TestCase):
    def test_dividends_and_benchmark(self):
        txns = [t("2025-01-01", "A", "buy", 10, 100), t("2025-07-01", "A", "dividend", 10, 5, charges=5)]
        nifty = ledger.Closes({"2024-12-31": 100.0, "2025-07-01": 105.0, "2026-01-01": 110.0})
        s = ledger.summary([], txns, {"A": 120}, today="2026-01-01", nifty=nifty)
        row = s["rows"][0]
        self.assertEqual((row["value"], row["unrealised"], row["dividends"]), (1200, 200, 45))
        self.assertAlmostEqual(row["absolute"], (1200 + 45 - 1000) / 1000)
        self.assertAlmostEqual(row["yield_on_cost"], 45 / 1000)
        # Nifty: 10 units for 1000, 45 taken out at 105, worth 110 each on the last day
        units = 10 - 45 / 105
        self.assertAlmostEqual(row["bench_value"], units * 110)
        self.assertAlmostEqual(row["bench_xirr"], ledger.xirr([("2025-01-01", -1000), ("2025-07-01", 45), ("2026-01-01", units * 110)]))
        self.assertAlmostEqual(s["total"]["xirr"], ledger.xirr([("2025-01-01", -1000), ("2025-07-01", 45), ("2026-01-01", 1200)]))

    def test_undated_says_why(self):
        s = ledger.summary([{"symbol": "A", "qty": 10, "cost": 100}], [], {"A": 120}, today="2026-01-01")
        self.assertIsNone(s["total"]["xirr"])
        self.assertIn("no buy date", s["total"]["why"])
        self.assertEqual(s["total"]["put_in"], 1000)

    def test_series_counts_shares_in_todays_terms(self):
        txns = [t("2025-01-01", "A", "buy", 10, 100), t("2025-01-08", "A", "split", ratio=[2, 1])]
        closes = {"A": ledger.Closes({"2025-01-01": 50.0, "2025-01-08": 50.0, "2025-01-15": 55.0})}  # already split-adjusted
        nifty = ledger.Closes({"2025-01-01": 100.0, "2025-01-15": 110.0})
        s = ledger.series(txns, closes, nifty, today="2025-01-15")
        self.assertEqual(s["dates"], ["2025-01-01", "2025-01-08", "2025-01-15"])
        self.assertEqual(s["value"], [1000, 1000, 1100])
        self.assertEqual(s["nifty"], [1000, 1000, 1100])
        self.assertEqual(s["invested"], [1000, 1000, 1000])


class BrokerFiles(unittest.TestCase):
    def read(self, name):
        got = ledger.read_trades((FIX / "portfolio" / name).read_text())
        self.assertIsNotNone(got, name)
        txns, errors, skipped = got
        self.assertEqual(errors, [], name)
        return txns, skipped

    def test_each_layout(self):
        for name, sym, skipped, buy_charges in (("zerodha_tradebook.csv", "INFY", 1, 0), ("groww_orders.csv", "INFY", 1, 0),
                                                ("upstox_tradebook.csv", "INFY", 0, 0),
                                                ("icici_direct_transactions.csv", "INFTEC", 0, 6.93 + 0.45 + 2.08 + 13.86),
                                                ("hdfc_securities_tradebook.csv", "INFY", 0, 5 + 14)):
            with self.subTest(name):
                txns, n = self.read(name)
                self.assertEqual(n, skipped, "not executed, or futures and options")
                self.assertEqual([(x["date"], x["symbol"], x["type"], x["qty"]) for x in txns],
                                 [("2023-04-12", sym, "buy", 10), ("2024-06-20", sym, "sell", 4), ("2024-06-21", "TCS", "buy", 2)])
                self.assertAlmostEqual(txns[0]["price"], 1385.5)
                self.assertAlmostEqual(txns[1]["price"], 1500)
                self.assertAlmostEqual(txns[0]["charges"], buy_charges)

    def test_typed_and_bad_lines(self):
        txns, errors, _ = ledger.read_trades("date,symbol,type,qty,price,charges,ratio\n2024-01-02,TCS,buy,1,3500,10,\n"
                                             "2024-05-31,TCS,bonus,,,,1:1\n2024-02-30,TCS,buy,1,1,0,\nx,TCS,hold,1,1,0,\n")
        self.assertEqual([x["type"] for x in txns], ["buy", "bonus"])
        self.assertEqual(txns[1]["ratio"], [1, 1])
        self.assertEqual([e["line"] for e in errors], [4, 5])
        self.assertIsNone(ledger.read_trades("Instrument,Qty.,Avg. cost\nTCS,1,3000"), "a holdings list isn't a tradebook")


class CorporateActions(unittest.TestCase):
    def test_tcs_bonus(self):
        rows = events.actions(json.loads((FIX / "nse_events.json").read_text())["TCS"]["actions"], datetime(2026, 12, 3))
        b = ledger.book([], [t("2017-01-02", "TCS", "buy", 10, 2300)])
        got = ledger.suggest(b, [t("2017-01-02", "TCS", "buy", 10, 2300)], {"TCS": rows})
        self.assertEqual([(x["type"], x["date"], x["ratio"]) for x in got], [("bonus", "2018-05-31", [1, 1])],
                         "only the bonus after the first buy; the 2006 and 2009 ones came before")
        have = [t("2017-01-02", "TCS", "buy", 10, 2300), t("2018-05-31", "TCS", "bonus", ratio=[1, 1])]
        self.assertEqual(ledger.suggest(ledger.book([], have), have, {"TCS": rows}), [], "already recorded")

    def test_split_ratio(self):
        rows = [{"ex_date": "2024-02-01", "upcoming": False, "text": "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
                 "items": events.read_action("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share")}]
        txns = [t("2023-01-02", "X", "buy", 10, 500)]
        self.assertEqual(ledger.suggest(ledger.book([], txns), txns, {"X": rows})[0]["ratio"], [5, 1])


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        self.root = Path(tempfile.mkdtemp())
        p = patch.object(server, "MODELS", self.root)
        p.start()
        self.addCleanup(p.stop)
        server._clients.clear()
        self.addCleanup(server._clients.clear)
        self.client = TestClient(server.app)

    def test_old_file_migrates(self):
        (self.root / server.PORTFOLIO).write_text(json.dumps({"holdings": [{"symbol": "TCS", "qty": 10, "cost": 3000}]}))
        p = self.client.get("/api/portfolio").json()
        self.assertEqual([(h["symbol"], h["qty"], h["cost"]) for h in p["holdings"]], [("TCS", 10, 3000)])
        self.assertEqual((p["opening"], p["transactions"]), ([{"symbol": "TCS", "qty": 10, "cost": 3000}], []))
        self.assertIn("no buy date", p["ledger"]["total"]["why"])
        p = self.client.post("/api/portfolio", json={"holdings": p["opening"], "transactions": [t("2024-06-03", "TCS", "buy", 5, 3600)]}).json()
        self.assertEqual(p["holdings"][0]["qty"], 15)
        f = json.loads((self.root / server.PORTFOLIO).read_text())
        self.assertEqual((f["version"], len(f["holdings"]), len(f["transactions"])), (2, 1, 1))
        # holdings alone (the old form of the request): the transactions stay
        self.client.post("/api/portfolio", json={"holdings": []})
        self.assertEqual(len(json.loads((self.root / server.PORTFOLIO).read_text())["transactions"]), 1)
        bad = self.client.post("/api/portfolio", json={"holdings": [], "transactions": [t("2024-06-03", "TCS", "sell", 0, 1)]})
        self.assertEqual(bad.status_code, 422)
        # damaged: never written over
        (self.root / server.PORTFOLIO).write_text("{oops")
        self.assertEqual(self.client.post("/api/portfolio", json={"holdings": [], "transactions": []}).status_code, 409)
        self.assertEqual((self.root / server.PORTFOLIO).read_text(), "{oops")

    def test_paste_tradebook_and_kept_bonus(self):
        csv = (FIX / "portfolio" / "zerodha_tradebook.csv").read_text()
        p = self.client.post("/api/portfolio/paste", json={"text": csv}).json()
        self.assertEqual(p["pasted"], {"holdings": 0, "transactions": 3, "skipped": 1})
        self.assertEqual({h["symbol"]: h["qty"] for h in p["holdings"]}, {"INFY": 6, "TCS": 2})
        self.assertAlmostEqual(p["ledger"]["realised"][0]["gain"], 4 * (1500 - 1385.5))
        # the Events page fetched TCS's corporate actions three days ago: its 2018 bonus isn't offered (bought 2024)
        today = datetime.now(events.IST).replace(tzinfo=None)
        from datetime import timedelta  # noqa: PLC0415
        path = server.nse(self.root).path(events.actions_url("TCS", today - timedelta(days=3)))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(json.loads((FIX / "nse_events.json").read_text())["TCS"]["actions"]))
        self.assertEqual(self.client.get("/api/portfolio").json()["ledger"]["actions"], [])
        self.client.post("/api/portfolio", json={"holdings": [], "transactions": [t("2017-03-01", "TCS", "buy", 1, 2400)]})
        acts = self.client.get("/api/portfolio").json()["ledger"]["actions"]
        self.assertEqual([(a["symbol"], a["date"], a["ratio"]) for a in acts], [("TCS", "2018-05-31", [1, 1])])

    def test_hosted_parse_ledger_history(self):
        c = TestClient(demo_server.app)
        got = c.post("/api/portfolio/parse", json={"text": (FIX / "portfolio" / "groww_orders.csv").read_text()}).json()
        self.assertEqual((got["kind"], len(got["transactions"]), got["skipped"]), ("transactions", 3, 1))
        bad = c.post("/api/portfolio/parse", json={"text": "date,symbol,type,qty,price\n2024-01-01,TCS,buy,x,1\n"})
        self.assertEqual(bad.status_code, 422)
        self.assertIn("Line 2", bad.json()["detail"])
        body = {"holdings": [], "transactions": got["transactions"], "prices": {"INFY": 1600, "TCS": 4000}}
        s = c.post("/api/portfolio/ledger", json=body).json()
        self.assertEqual({h["symbol"]: h["qty"] for h in s["holdings"]}, {"INFY": 6, "TCS": 2})
        self.assertIsNotNone(s["total"]["xirr"])
        days = {"2023-04-12": 1.0, "2024-06-20": 1.1, "2024-06-21": 1.1, date.today().isoformat(): 1.2}
        with patch.object(server, "_yahoo_days", lambda sym, rng, raw, day: {d: v * (17000 if sym == "^NSEI" else 1400) for d, v in days.items()}):
            h = c.post("/api/portfolio/history", json=body).json()
        self.assertIsNone(h["error"])
        self.assertIsNotNone(h["total"]["bench_xirr"])
        self.assertEqual(h["series"]["dates"][0], "2023-04-12")
        self.assertEqual(c.post("/api/portfolio/history", json={**body, "holdings": [{"symbol": "TCS", "qty": 1, "cost": 1}]}).json()["error"][:30],
                         "Give your opening holdings a b")


if __name__ == "__main__":
    unittest.main()
