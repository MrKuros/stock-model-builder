"""Market risk (risk.py): constructed series with known answers. Run: .venv/bin/python -m tests.test_risk"""
import math
import random
import statistics
import unittest

from backend import risk


def series(rets, start=100.0, index_rets=None):
    p, m = [start], [1000.0]
    for i, r in enumerate(rets):
        p.append(p[-1] * (1 + r))
        if index_rets:
            m.append(m[-1] * (1 + index_rets[i]))
    dates = [f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(len(p))]
    return {"dates": dates, "close": p, "index": m if index_rets else [None] * len(p)}


class Parse(unittest.TestCase):
    def test_broker_and_yahoo_files(self):
        s = risk.parse_csv('"Date","Close","Nifty 50"\n"2025-03-28","1,520.50","23,519.40"\n"2025-03-27","1,510.00","23,400.10"')
        self.assertEqual((s["close"], s["index"]), ([1510.0, 1520.5], [23400.1, 23519.4]), "quoted thousands separators read whole")
        y = risk.parse_csv("Date,Open,High,Low,Close,Adj Close,Volume\n2025-03-28,10,12,9,11,10.5,100\n2025-03-27,9,10,8,9.5,9.1,90")
        self.assertEqual((y["close"], y["index"]), ([9.1, 10.5], [None, None]), "the close column by name, not by position")
        self.assertTrue(risk.parse_csv("2025-03-28,1,2,3,4")["error"], "five unnamed columns are refused, not guessed")
        long = "\n".join(f"{2000 + i // 365}-{1 + (i // 28) % 12:02d}-{1 + i % 28:02d},{100 + i}" for i in range(7000))
        self.assertTrue(risk.parse_csv(long)["dates"][-1].startswith("2019"), "the latest rows are kept")

    def test_impossible_dates_and_non_numbers_are_dropped(self):
        s = risk.parse_csv("Date,Close\n30-02-2024,10\n2024-02-29,nan\n2024-03-01,inf\n2024-03-04,12\n01-Jan-2024,9")
        self.assertEqual((s["dates"], s["close"]), (["2024-01-01", "2024-03-04"], [9.0, 12.0]),
                         "no 30 February (it broke the date maths later), no NaN/inf (not JSON); NSE's 01-Jan-2024 is read")

    def test_unchanged_price_has_no_correlation(self):
        s = series([0.0] * 30, index_rets=[0.01 * (-1) ** i for i in range(30)])
        out = risk.stock(s)
        self.assertEqual((out["beta"], out["correlation"]), (0.0, None), "a suspended stock: beta 0, correlation undefined")

    def test_csv(self):
        s = risk.parse_csv("Date,Close,Nifty\n02-01-2024,100,21000\n2024-01-01,99.5,20900\n2024-01-03,abc,1\n03/01/2024,101,\n")
        self.assertEqual(s["dates"], ["2024-01-01", "2024-01-02", "2024-01-03"])
        self.assertEqual(s["close"], [99.5, 100.0, 101.0])
        self.assertEqual(s["index"], [20900.0, 21000.0, None])


class Stock(unittest.TestCase):
    def test_beta_vol_drawdown_var(self):
        rng = random.Random(1)
        m = [rng.gauss(0.0005, 0.01) for _ in range(300)]
        s = [1.5 * x for x in m]  # exactly 1.5x the index's daily return
        out = risk.stock(series(s, index_rets=m), rf=0.0, levered={"tax": 0.25, "d_e_now": 0.5, "d_e_target": 1.0})
        self.assertAlmostEqual(out["beta"], 1.5, places=9)
        self.assertAlmostEqual(out["correlation"], 1.0, places=9)
        self.assertAlmostEqual(out["vol"], statistics.stdev(s) * math.sqrt(252), places=9)
        bu = 1.5 / (1 + 0.75 * 0.5)
        self.assertAlmostEqual(out["beta_unlevered"], bu)
        self.assertAlmostEqual(out["beta_relevered"], bu * (1 + 0.75 * 1.0))
        # historical VaR is the 5th percentile loss; ES the mean of the tail beyond it
        cut = sorted(s)
        pos = (len(s) - 1) * 0.05
        q = cut[math.floor(pos)] + (cut[math.floor(pos) + 1] - cut[math.floor(pos)]) * (pos - math.floor(pos))
        self.assertAlmostEqual(out["var95"], -q)
        self.assertGreaterEqual(out["es95"], out["var95"])

    def test_drawdown(self):
        out = risk.stock(series([0.1] * 10 + [-0.2, -0.25] + [0.01] * 20), rf=0.0)
        self.assertAlmostEqual(out["max_drawdown"], 0.8 * 0.75 - 1)
        self.assertTrue(risk.stock(series([0.01] * 5))["error"])


class Portfolio(unittest.TestCase):
    def test_two_assets(self):
        rng = random.Random(3)
        a = [rng.gauss(0, 0.01) for _ in range(400)]
        b = [rng.gauss(0, 0.02) for _ in range(400)]
        out = risk.portfolio([{"name": "A", "weight": 0.6, "series": series(a)}, {"name": "B", "weight": 0.4, "series": series(b)}], 1e7)
        port = [0.6 * x + 0.4 * y for x, y in zip(a, b)]
        v, e = risk.var_es(port, 0.99)
        self.assertAlmostEqual(out["var99_historical"], v)
        self.assertAlmostEqual(out["var99_historical_rs"], v * 1e7)
        self.assertAlmostEqual(sum(out["contribution"]), 1.0, places=9)
        self.assertAlmostEqual(out["correlation"][0][0], 1.0)
        # Monte Carlo from the same covariance lands near the parametric VaR
        self.assertAlmostEqual(out["var95_monte_carlo"], out["var95_parametric"], delta=0.15 * out["var95_parametric"])
        worst1 = min(port)
        self.assertAlmostEqual(out["stress"][0]["return"], worst1)

    def test_relever(self):
        r = risk.wacc_beta(1.2, 0.25, 0.4, 0.0)
        self.assertAlmostEqual(r["relevered"], r["unlevered"])
        self.assertAlmostEqual(r["unlevered"], 1.2 / 1.3)


if __name__ == "__main__":
    unittest.main()
