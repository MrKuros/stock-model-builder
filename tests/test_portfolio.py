"""Portfolio transactions (backend/ledger.py and the Portfolio endpoints): XIRR against Excel's own example and hand
sums, FIFO lots and the short/long split, splits and bonuses, dividends, the tax view, the Nifty benchmark, broker
tradebooks read by their header names (small made-up files with Zerodha's, Groww's, Upstox's, ICICI Direct's and
HDFC Securities' column names, tests/fixtures/portfolio; and one a broker in tests/fixtures/tradebooks, each naming the
page its columns come from), an Excel upload read as CSV, a bonus found in TCS's kept NSE corporate actions, and an old
portfolio.json (holdings only) read and saved in the new shape. Offline. Run: .venv/bin/python -m tests.test_portfolio"""
import csv
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import openpyxl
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

    def test_a_mistyped_year_gives_no_rate_not_a_crash(self):
        """A buy dated 1900 (a typo) spans 126 years: (1 + r) ** t overflows a float. No rate, and the summary still
        answers."""
        self.assertIsNone(ledger.xirr([("1900-04-01", -35000), ("2026-01-01", 40000)]))
        s = ledger.summary([], [t("1900-04-01", "TCS", "buy", 10, 3500)], {"TCS": 4000}, today="2026-01-01")
        self.assertIsNone(s["total"]["xirr"])
        self.assertEqual(s["total"]["value"], 40000)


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


class Tax(unittest.TestCase):
    """The capital gains estimate (ledger.cg_tax, tax_now): sums worked by hand on the rates of s.111A/112A."""

    def test_23_july_2024_switch(self):
        """FY2024-25 mixes both rates by sale date; the Rs 1.25 lakh limit covers the whole year and comes off the 12.5%
        gains first."""
        b = ledger.book([], [t("2023-01-02", "A", "buy", 100, 1000), t("2024-06-01", "A", "sell", 50, 3000),
                             t("2024-08-01", "A", "sell", 50, 3000),
                             t("2024-04-02", "B", "buy", 20, 1000), t("2024-07-22", "B", "sell", 10, 2000),
                             t("2024-07-23", "B", "sell", 10, 2000)])
        y = ledger.tax(b)[0]
        self.assertEqual((y["fy"], y["short"], y["long"], y["exempt"]), ("FY2024-25", 20_000, 200_000, 125_000))
        # short: 10,000 at 15% + 10,000 at 20%; long: 100,000 at 12.5% all exempt, then 75,000 of the 10% part taxed
        self.assertAlmostEqual(y["estimate"], 1500 + 2000 + 75_000 * 0.10)
        self.assertAlmostEqual(y["cess"], y["estimate"] * 0.04)
        self.assertAlmostEqual(y["total"], y["estimate"] * 1.04)
        self.assertEqual(ledger.rates(date(2024, 7, 22)), (0.15, 0.10))
        self.assertEqual(ledger.rates(date(2024, 7, 23)), (0.20, 0.125))
        self.assertEqual(ledger.exemption("FY2023-24"), 100_000)
        self.assertEqual(ledger.rates(date(2018, 3, 30))[1], 0.0, "long-term gains before April 2018 were exempt")

    def test_exemption_limit(self):
        d = date(2025, 6, 1)
        self.assertEqual(ledger.cg_tax([("long", d, 125_000)], 125_000)["estimate"], 0)
        self.assertAlmostEqual(ledger.cg_tax([("long", d, 125_100)], 125_000)["estimate"], 100 * 0.125)
        self.assertEqual(ledger.cg_tax([("long", d, 50_000)], 125_000)["exempt_used"], 50_000)

    def test_losses(self):
        d = date(2025, 6, 1)
        # a short-term loss: off short-term gains first, then long-term ones
        y = ledger.cg_tax([("short", d, -5000), ("short", d, 3000), ("long", d, 200_000)], 125_000)
        self.assertEqual((y["taxable_short"], y["taxable_long"]), (0, 73_000))
        self.assertAlmostEqual(y["estimate"], 73_000 * 0.125)
        # a long-term loss never comes off short-term gains; it is left over
        y = ledger.cg_tax([("long", d, -5000), ("short", d, 3000)], 125_000)
        self.assertAlmostEqual(y["estimate"], 600)
        self.assertEqual(y["loss_left"], 5000)
        y = ledger.cg_tax([("long", d, -5000), ("long", d, 140_000)], 125_000)
        self.assertAlmostEqual(y["estimate"], 10_000 * 0.125)

    def test_this_year_and_if_sold_today_fifo(self):
        b = ledger.book([], [t("2024-01-01", "A", "buy", 10, 100), t("2025-09-01", "A", "buy", 10, 200),
                             t("2025-10-01", "A", "sell", 15, 300)])
        n = ledger.tax_now(b, {"A": 400}, today="2026-01-15")
        # FIFO: the 2024 lot (long, +2,000) goes first, then 5 of the September lot (short, +500)
        self.assertEqual((n["fy"], n["realised"]["short"], n["realised"]["long"]), ("FY2025-26", 500, 2000))
        self.assertAlmostEqual(n["realised"]["estimate"], 500 * 0.20)
        # the 5 still held, sold today at 400: short-term +1,000
        self.assertEqual((n["if_sold"]["short"], n["if_sold"]["long"]), (1500, 2000))
        self.assertAlmostEqual(n["extra"], 1000 * 0.20 * 1.04)
        self.assertEqual((n["unpriced"], n["old"]), ([], []))
        self.assertEqual(ledger.tax_now(b, {}, today="2026-01-15")["unpriced"], ["A"])

    def test_grandfathering(self):
        txns = [t("2017-06-01", "A", "buy", 10, 100), t("2025-06-02", "A", "sell", 10, 300)]
        b = ledger.book([], txns)
        n = ledger.tax_now(b, {}, today="2025-07-01")
        self.assertEqual((n["realised"]["long"], n["old"]), (2000, ["A"]), "no FMV: actual cost, and said so")
        n = ledger.tax_now(b, {}, today="2025-07-01", fmv={"A": 250})
        self.assertEqual((n["realised"]["long"], n["old"]), (500, []), "cost = higher of 1,000 and lower of 2,500 and 3,000")
        n = ledger.tax_now(b, {}, today="2025-07-01", fmv={"A": 400})
        self.assertEqual(n["realised"]["long"], 0, "the FMV is capped at the sale value")
        n = ledger.tax_now(b, {}, today="2025-07-01", fmv={"A": 50})
        self.assertEqual(n["realised"]["long"], 2000, "a cost above the FMV stays")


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
        two = ledger.summary([{"symbol": "A", "qty": 10, "cost": 100}, {"symbol": "B", "qty": 5, "cost": 50}], [], {"A": 120, "B": 60}, today="2026-01-01")
        self.assertEqual(two["total"]["why"], "an opening holding has no buy date (A, B)", "each reason said once")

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


TRADEBOOKS = FIX / "tradebooks"
ISINS = {"INE009A01021": "INFY", "INE467B01029": "TCS"}  # a slice of NSE's list, for the ISIN rule
WANT = [("2023-04-12", "INFY", "buy", 10), ("2024-06-20", "INFY", "sell", 4), ("2024-06-21", "TCS", "buy", 2)]


class BrokerExports(unittest.TestCase):
    """tests/fixtures/tradebooks: one file a broker, its rows made up and its column names taken from the page named on
    its first line. No broker lists its export's columns on a public help page, so the names come from importers that
    quote the real file (Zerodha, Groww) or from the broker's own API (Upstox, Dhan, Motilal Oswal, ICICI Direct)."""

    def test_each_broker(self):
        for name, sym, buy_charges in (("zerodha_console_tradebook.csv", "INFY", 0),
                                       ("zerodha_console_tradebook_xlsx_layout.csv", "INFY", 0),
                                       ("groww_order_history.csv", "INFY", 0),
                                       ("upstox_trade_history_api_fields.csv", "INFY", 0),
                                       ("dhan_trade_history_api_fields.csv", "INFY", 0.01 + 13.86 + 0.45 + 2.08),
                                       ("motilal_oswal_tradebook_api_fields.csv", "INFY", 0),
                                       ("icici_direct_breeze_trade_list_fields.csv", "INFTEC", 0)):
            with self.subTest(name):
                txns, errors, skipped = ledger.read_trades((TRADEBOOKS / name).read_text(), lambda: ISINS)
                self.assertEqual(errors, [])
                self.assertEqual(skipped, 0 if name.startswith("groww") else 1, "the futures or options row")
                self.assertEqual([(x["date"], x["symbol"], x["type"], x["qty"]) for x in txns],
                                 [(d, sym if s == "INFY" else s, k, q) for d, s, k, q in WANT])
                self.assertEqual([x["price"] for x in txns], [1385.5, 1500, 3850])
                self.assertAlmostEqual(txns[0]["charges"], buy_charges)

    def test_isin_gives_the_symbol(self):
        text = (TRADEBOOKS / "groww_order_history.csv").read_text()
        _, errors, _ = ledger.read_trades(text)  # offline: no list of ISINs, so a company's name can't be a symbol
        self.assertEqual(len(errors), 3)
        self.assertIn("'Infosys Ltd' (ISIN INE009A01021) isn't an NSE symbol", errors[0]["text"])
        txns, _, _ = ledger.read_trades((FIX / "portfolio" / "icici_direct_transactions.csv").read_text(), lambda: ISINS)
        self.assertEqual({x["symbol"] for x in txns}, {"INFY", "TCS"}, "ICICI's own code INFTEC, by its ISIN")
        asked = []
        ledger.read_trades((TRADEBOOKS / "dhan_trade_history_api_fields.csv").read_text(), lambda: asked.append(1) or ISINS)
        self.assertEqual(asked, [1], "NSE's list is asked for once a file")

    def test_general_rules(self):
        text = "\n".join((
            "Trade report,,,,,,",
            "Period: 01-Apr-2023 to 31-Mar-2025,,,,,,",
            "Trade Date,Scrip,Buy/Sell,Qty.,Rate (Rs.),Order Status,Brokerage (Rs.)",
            '"12 Apr 2023, 10:15 AM",NSE:INFY,Purchase,10,"Rs 1,385.50",Executed,5',
            "13-Apr-2023 11:00:00,INFY-EQ,Purchase,5,1390,Rejected,0",
            "14/04/2023,NIFTY23APR17800CE,Sale,50,50,Executed,20",
            "20/06/2024,INFY.NS,Sale,-4,₹1500,Executed,2",
            "21-06-2024,TCS,B,2,3850,Executed,",
            "Trade Date,Scrip,Buy/Sell,Qty.,Rate (Rs.),Order Status,Brokerage (Rs.)",
            "Total,,,,,,27",
            ",,,,,,",
            "This is a computer-generated statement.",
            "22-06-2024,TCS,hold,1,1,Executed,0",
            "31-02-2024,TCS,B,1,1,Executed,0"))
        txns, errors, skipped = ledger.read_trades(text)
        self.assertEqual([(x["date"], x["symbol"], x["type"], x["qty"]) for x in txns], WANT)
        self.assertEqual([x["charges"] for x in txns], [5, 2, 0])
        self.assertEqual(skipped, 2, "the rejected order and the option")
        self.assertEqual([(e["line"], e["text"][:20]) for e in errors], [(13, "'hold' isn't buy, se"), (14, "'31-02-2024' isn't a")])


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
        p = patch.object(server, "_isin_symbols", lambda: ISINS)  # NSE's list, never fetched in a test
        p.start()
        self.addCleanup(p.stop)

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
        late = self.client.post("/api/portfolio", json={"holdings": [], "transactions": [t("2099-06-03", "TCS", "buy", 1, 1)]})
        self.assertEqual(late.status_code, 422)
        # a pasted tradebook names the trade that's wrong: a year typed as 2099, a price past any share's
        rows = (FIX / "portfolio" / "zerodha_tradebook.csv").read_text().splitlines()
        rows[1] = rows[1].replace("2023", "2099")
        msg = self.client.post("/api/portfolio/parse", json={"text": "\n".join(rows)}).json()["detail"]
        self.assertIn("Trade 1 (2099-", msg)
        self.assertIn("in the future", msg)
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

    def test_excel_tradebook_and_holdings_upload(self):
        wb = openpyxl.Workbook()
        wb.active.title = "Notes"
        wb.active.append(["Nothing to read here"])
        ws = wb.create_sheet("Equity")
        for row in csv.reader(io.StringIO((TRADEBOOKS / "zerodha_console_tradebook_xlsx_layout.csv").read_text())):
            ws.append([datetime.fromisoformat(x) if len(x) == 10 and x[4:5] == "-" and x[:2] == "20" else x for x in row])
        ws.append([])
        data = io.BytesIO()
        wb.save(data)
        for client in (self.client, TestClient(demo_server.app)):
            r = client.post("/api/portfolio/sheet", files={"file": ("tradebook.xlsx", data.getvalue())})
            self.assertEqual(r.status_code, 200, r.text[:200])
            last = [row[-1] for row in csv.reader(io.StringIO(r.json()["text"])) if row]
            self.assertTrue(any(last), "the last column is one in use, not a trail of empty ones")
            got = client.post("/api/portfolio/parse", json={"text": r.json()["text"]}).json()
            self.assertEqual([(x["date"], x["symbol"], x["type"], x["qty"]) for x in got["transactions"]], WANT)
            self.assertEqual(got["skipped"], 1)
        bad = self.client.post("/api/portfolio/sheet", files={"file": ("old.xls", b"\xd0\xcf\x11\xe0 old excel")})
        self.assertEqual(bad.status_code, 422)
        self.assertIn("Save an old .xls file", bad.json()["detail"])
        bomb = io.BytesIO()  # 70 MB of one repeated byte packs to well under 1 MB: refused before openpyxl unpacks it
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/sharedStrings.xml", b"a" * (70 * 1024 * 1024))
        big = self.client.post("/api/portfolio/sheet", files={"file": ("bomb.xlsx", bomb.getvalue())})
        self.assertEqual(big.status_code, 422)
        self.assertIn("too large once unpacked", big.json()["detail"])
        empty = io.BytesIO()
        openpyxl.Workbook().save(empty)
        r = self.client.post("/api/portfolio/sheet", files={"file": ("empty.xlsx", empty.getvalue())})
        self.assertEqual(r.status_code, 422, "an empty workbook says so, not an empty paste box")
        self.assertIn("nothing in it", r.json()["detail"])
        # a holdings export with a title above its header and a total under it
        hs, errors = server.parse_holdings("Holdings as on 30-06-2024\nClient,AB1234\nInstrument,Qty.,Avg. cost,LTP\n"
                                           "TCS,1,3000,3500\nINFY,2,1400,1500\nTotal,,,6500\n")
        self.assertEqual((errors, [h["symbol"] for h in hs]), ([], ["TCS", "INFY"]))

    def test_excel_export_sheets(self):
        txns = [t("2024-01-10", "TCS", "buy", 10, 100), t("2024-06-01", "TCS", "buy", 10, 120),
                t("2024-08-01", "TCS", "dividend", 10, 5, charges=5), t("2025-03-01", "TCS", "sell", 15, 150, charges=15),
                t("2025-05-02", "INFY", "buy", 4, 1500, charges=2), t("2025-06-02", "INFY", "split", ratio=[2, 1])]
        self.client.post("/api/portfolio", json={"holdings": [], "transactions": txns})
        r = self.client.get("/api/portfolio.xlsx")
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Portfolio", "Transactions", "Realised gains", "Dividends", "Returns"])
        ws = wb["Transactions"]
        self.assertEqual([c.value for c in ws[4]][:4], ["Date", "Symbol", "Type", "Quantity"])
        self.assertEqual(ws.max_row, 4 + len(txns))
        self.assertEqual((ws["A5"].value.date(), ws["H5"].value, ws["H7"].value, ws["G10"].value, ws["H8"].value),
                         (date(2024, 1, 10), 1000, 45, "2:1", 15 * 150 - 15), "a real date; buy with charges, dividend and sale after")
        self.assertEqual(ws["H5"].number_format, "#,##0.00;(#,##0.00);-")
        ws = wb["Realised gains"]
        self.assertEqual([c.value for c in ws[5]][:5], ["FY2024-25", 2, 145, 490, 0], "FIFO: 10 held over a year, 5 not")
        sales = [[c.value for c in row] for row in ws.iter_rows(min_row=9) if row[0].value]
        self.assertEqual([(s[1], s[2], s[4], s[7]) for s in sales], [("TCS", 10, "Long", 490), ("TCS", 5, "Short", 145)])
        ws = wb["Dividends"]
        self.assertEqual([ws["B5"].value, ws["C5"].value, ws["D5"].value, ws["A6"].value, ws["C6"].value], ["TCS", 45, "FY2024-25", "Total", 45])
        ws = wb["Returns"]
        rows = {row[0].value: [c.value for c in row] for row in ws.iter_rows(min_row=5)}
        self.assertEqual(set(rows), {"TCS", "INFY", "Total"})
        self.assertEqual((rows["INFY"][1], rows["TCS"][5], rows["Total"][5], rows["Total"][6]), (8, 635, 635, 45))
        self.assertIn("no price today", rows["TCS"][11], "no CMP here: the XIRR says why it is missing")
        wb.close()
        # the hosted site: the browser sends its snapshot with the ledger it was given
        led = self.client.post("/api/portfolio/ledger", json={"holdings": [], "transactions": txns, "prices": {"TCS": 200, "INFY": 800}}).json()
        snap = {"holdings": [], "total": {"value": None, "invested": 0, "pnl": None, "fv": None, "fv_cover": 0, "upside": None},
                "multiples": {k: {"value": None} for k in ("pe", "ev_ebitda", "pb")},
                "concentration": {"top5": None, "hhi": None, "effective": None}, "sectors": [], "transactions": txns, "ledger": led}
        r = TestClient(demo_server.app).post("/api/portfolio/export", json={"portfolio": snap})
        self.assertEqual(r.status_code, 200, r.text[:200])
        ws = openpyxl.load_workbook(io.BytesIO(r.content))["Returns"]
        total = next(row for row in ws.iter_rows(min_row=5, values_only=True) if row[0] == "Total")
        self.assertAlmostEqual(total[10], led["total"]["xirr"])
        self.assertEqual(TestClient(demo_server.app).post("/api/portfolio/export", json={"portfolio": {**snap, "transactions": [{"type": 1}]}}).status_code, 422)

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
