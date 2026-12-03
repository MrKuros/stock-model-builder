"""Technical indicators (technicals.py): moving averages, Wilder's RSI, MACD, crosses, traded value and relative
strength against values worked out by hand, then two companies' real prices (TCS and Asian Paints from Yahoo, saved
under tests/fixtures/technicals) checked against the plain definitions. Offline.
Run: .venv/bin/python -m tests.test_technicals"""
import json
import statistics
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from backend import technicals as t
from backend import yahoo

FIX = Path(__file__).parent / "fixtures"


def near(case, a, b, places=9):
    case.assertIsNotNone(a)
    case.assertAlmostEqual(a, b, places=places)


class ByHand(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(t.sma([1, 2, 3, 4, 5], 3), [None, None, 2, 3, 4])

    def test_ema(self):
        # k = 2 / (3 + 1) = 0.5; seed = (1 + 2 + 3) / 3 = 2; then 4 x .5 + 2 x .5 = 3; 5 x .5 + 3 x .5 = 4
        self.assertEqual(t.ema([1, 2, 3, 4, 5], 3), [None, None, 2, 3, 4])
        self.assertEqual(t.ema([None, 1, 2, 3], 3), [None, None, None, 2], "leading gaps are skipped before the seed")
        self.assertEqual(t.ema([1, 2], 3), [None, None])

    def test_rsi_wilder(self):
        # changes +1 -1 +2 +1 -1. First three: gain 3/3 = 1, loss 1/3: RS 3, RSI 75.
        # Day 4 (+1): gain (1x2 + 1)/3 = 1, loss (1/3 x 2)/3 = 2/9: RS 4.5, RSI 100 - 100/5.5.
        # Day 5 (-1): gain 2/3, loss (4/9 + 1)/3 = 13/27: RS 18/13, RSI 100 - 1300/31.
        r = t.rsi([10, 11, 10, 12, 13, 12], 3)
        self.assertEqual(r[:3], [None] * 3)
        near(self, r[3], 75.0)
        near(self, r[4], 100 - 100 / 5.5)
        near(self, r[5], 100 - 1300 / 31)
        self.assertEqual(t.rsi([1, 2, 3, 4, 5], 3)[-1], 100.0, "no down days: 100")
        self.assertEqual(t.rsi([1, 2, 3], 3), [None] * 3, "too short")

    def test_macd(self):
        # fast 2 (k 2/3), slow 3 (k 1/2), signal 2 on 1 2 3 4 5 3: fast EMA 1.5 2.5 3.5 4.5 3.5, slow EMA 2 3 4 3.5,
        # MACD .5 .5 .5 0, signal seeded .5 at day 3, then 0 x 2/3 + .5/3 = 1/6; histogram -1/6
        line, sig, hist = t.macd([1, 2, 3, 4, 5, 3], 2, 3, 2)
        self.assertEqual(line[:2], [None, None])
        for a, b in zip(line[2:], [0.5, 0.5, 0.5, 0.0]):
            near(self, a, b)
        self.assertEqual(sig[:3], [None] * 3)
        near(self, sig[3], 0.5)
        near(self, sig[5], 1 / 6)
        near(self, hist[5], -1 / 6)

    def test_crosses(self):
        d = ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"]
        got = t.crosses(d, [1, 1, 3, 3, 1], [None, 2, 2, 2, 2])
        self.assertEqual(got, [{"kind": "golden", "on": "2025-01-03"}, {"kind": "death", "on": "2025-01-07"}])
        self.assertEqual(t.crosses(d, [1, 2, 2, 3, 3], [2, 2, 2, 2, 2]), [{"kind": "golden", "on": "2025-01-06"}],
                         "touching is not crossing; leaving from equal is")

    def test_traded_value(self):
        # 100 x 1 lakh shares = Rs 1 crore; a day without volume is left out of the average
        self.assertEqual(t.traded_value([100.0, 200.0, 50.0], [1e5, None, 2e5]), (1e7 + 1e7) / 2 / 1e7)
        self.assertEqual(t.traded_value([100.0, 200.0], [1e5, 4e5], n=1), 8.0, "the last n days only")
        self.assertIsNone(t.traded_value([100.0], None))

    def test_relative_strength(self):
        dates = ["2024-06-03", "2024-12-02", "2025-06-02", "2025-12-01"]
        close, nifty = [100.0, 110.0, 105.0, 120.0], [200.0, 210.0, None, 220.0]
        # 6 months back from 1 Dec 2025 is 1 Jun 2025: the last close on or before it is 2 Dec 2024's
        near(self, t.relative(dates, close, nifty, 6), (120 / 110) / (220 / 210) - 1)
        near(self, t.relative(dates, close, nifty, 12), 1.2 / 1.1 - 1)
        self.assertIsNone(t.relative(dates, close, nifty, 18), "longer than the history")
        self.assertIsNone(t.relative(dates, close, [None] * 4, 12), "no index")

    def test_summary_constructed(self):
        # 230 weekdays: down 1 a day for 150, then up 3 a day. The 50-day crosses above the 200-day on a day found below.
        d, day = [], date(2024, 1, 1)
        while len(d) < 230:
            if day.weekday() < 5:
                d.append(day.isoformat())
            day += timedelta(days=1)
        close = [300.0 - i for i in range(150)] + [151.0 + 3 * i for i in range(80)]
        s = t.summary({"dates": d, "close": close, "index": [100.0] * 230, "volume": [1e6] * 230})
        near(self, s["sma200"], statistics.fmean(close[-200:]))
        near(self, s["px_sma50"], close[-1] / statistics.fmean(close[-50:]) - 1)
        self.assertGreater(s["rsi"], 99, "80 straight up days: Wilder's average loss fades but never quite reaches 0")
        a50, a200 = t.sma(close, 50), t.sma(close, 200)
        first = next(i for i in range(200, 230) if a50[i] > a200[i])
        self.assertLessEqual(a50[first - 1], a200[first - 1])
        self.assertEqual(s["cross"], {"kind": "golden", "on": d[first]})
        self.assertGreater(s["golden_days"], 0)
        self.assertIsNone(s["death_days"])
        near(self, s["adtv"], statistics.fmean(c * 1e6 for c in close[-20:]) / 1e7)
        self.assertEqual(s["high"], close[-1])
        near(self, s["from_high"], 0.0)
        short = t.summary({"dates": d[:30], "close": close[:30], "index": [None] * 30})
        self.assertIsNone(short["sma200"])
        self.assertIsNone(short["macd_signal"], "34 days needed for the signal line")
        self.assertIsNone(short["cross"])
        self.assertIsNone(short["adtv"], "a CSV without volume")
        self.assertIsNone(short["rs_1y"])


class RealPrices(unittest.TestCase):
    """Two companies' saved Yahoo prices: each reading matches its plain definition worked out independently."""

    def check(self, name):
        series = json.loads((FIX / "technicals" / f"{name}.json").read_text())
        close, dates = series["close"], series["dates"]
        s = t.summary(series)
        for n in (20, 50, 200):
            near(self, s[f"sma{n}"], statistics.fmean(close[-n:]), 6)
        # RSI by the textbook loop, written apart from technicals.rsi
        ch = [b - a for a, b in zip(close, close[1:])]
        g = sum(max(c, 0) for c in ch[:14]) / 14
        lo = sum(max(-c, 0) for c in ch[:14]) / 14
        for c in ch[14:]:
            g, lo = (g * 13 + max(c, 0)) / 14, (lo * 13 + max(-c, 0)) / 14
        near(self, s["rsi"], 100 - 100 / (1 + g / lo), 6)
        self.assertTrue(0 < s["rsi"] < 100)
        near(self, s["macd_hist"], s["macd"] - s["macd_signal"], 9)
        cut = (date.fromisoformat(dates[-1]) - timedelta(days=365)).isoformat()
        self.assertEqual(s["high"], max(c for d, c in zip(dates, close) if d > cut))
        vols = [c * v for c, v in zip(close, series["volume"]) if v][-20:]
        near(self, s["adtv"], sum(vols) / len(vols) / 1e7, 6)
        self.assertGreater(s["adtv"], 1, f"{name} trades well over Rs 1 crore a day")
        self.assertIsNotNone(s["rs_6m"])
        a50, a200 = t.sma(close, 50), t.sma(close, 200)
        if s["cross"]:
            i = dates.index(s["cross"]["on"])
            self.assertEqual(a50[i] > a200[i], s["cross"]["kind"] == "golden")
        # whichever cross came last still holds today
        self.assertEqual(s["golden_days"] is not None, bool(s["cross"]) and a50[-1] > a200[-1])
        return s

    def test_tcs(self):
        self.check("tcs")

    def test_asian_paints(self):
        self.check("asianpaint")


class Feed(unittest.TestCase):
    def test_yahoo_volume(self):
        """yahoo.history keeps the day's volume beside each close; a day Yahoo leaves null has none."""
        fake = {"chart": {"result": [{"meta": {"symbol": "X.NS", "currency": "INR", "gmtoffset": 19800},
                                      "timestamp": [1699848000, 1699934400, 1700020800],
                                      "indicators": {"quote": [{"close": [100.0, None, 102.0], "volume": [5000, 7000, None]}]}}]}}
        with patch.object(yahoo, "_get", lambda path, params: fake):
            h = yahoo.history("X.NS", "1y", raw=True)
        self.assertEqual(h["close"], [100.0, 102.0])
        self.assertEqual(h["volume"], [5000.0, None], "the halted day's volume goes with its close")

    def test_projection(self):
        """/api/project carries the summary of the prices saved with the model; prices of mismatched length are refused."""
        import copy
        from fastapi.testclient import TestClient
        from backend import model, server
        series = json.loads((FIX / "technicals" / "tcs.json").read_text())
        prices = {k: series[k] for k in ("dates", "close", "index", "volume")}
        client = TestClient(server.app)
        parsed = client.get("/api/sample").json()
        base = {k: {"start": v, "end": None} for k, v in parsed["defaults"].items()}
        doc = {"version": 6, "company": copy.deepcopy(parsed["company"]), "n": 5,
               "scenarios": {s: copy.deepcopy(base) for s in model.SCENARIOS}, "deals": {"prices": prices}}
        self.assertEqual(client.post("/api/project", json=doc).json()["technicals"], json.loads(json.dumps(t.summary(prices))))
        doc["deals"]["prices"]["volume"] = prices["volume"][1:]
        self.assertIsNone(client.post("/api/project", json=doc).json()["technicals"], "volume of another length: the prices are refused")
        del doc["deals"]
        self.assertIsNone(client.post("/api/project", json=doc).json()["technicals"])


if __name__ == "__main__":
    unittest.main()
