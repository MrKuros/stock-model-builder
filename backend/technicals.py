"""Technical indicators from the daily prices stored with a model (deals.prices: Yahoo Finance closes, or the user's
CSV). Rules only, standard library only, no network: the same prices the Price & market risk page already has, so
the hosted site makes no new exchange call for them.

What each one is, in plain words:
- Moving average (20, 50, 200 days): the average close over the last N trading days. A smoothed price line.
- RSI (14 days, Wilder's method): compares the size of recent up days with recent down days, on a 0 to 100 scale.
  Above 70: the price rose fast lately. Below 30: it fell fast lately.
- MACD (12, 26, 9): the gap between a fast and a slow average that weights recent days more (an EMA, exponential
  moving average). The signal line is a 9-day EMA of that gap; the histogram is the gap minus the signal.
- Golden cross: the 50-day average moves above the 200-day. Death cross: it moves below.
- Average daily traded value: close x shares traded, averaged over the last 20 days with a volume, in Rs crore.
  A measure of liquidity: how much money changes hands on a normal day.
- Relative strength against the Nifty 50: (1 + the stock's return) / (1 + the Nifty's return) - 1 over the same
  months. Above 0: the stock did better than the index."""
from backend import bands

AVERAGES = (20, 50, 200)
RSI_DAYS = 14
MACD = (12, 26, 9)
ADTV_DAYS = 20
RS_MONTHS = (("3m", 3), ("6m", 6), ("1y", 12))


def sma(xs, n):
    """Simple moving average: None until n values are in."""
    out, s = [], 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def ema(xs, n):
    """Exponential moving average, seeded with the simple average of the first n values (leading Nones skipped)."""
    out, k, start = [None] * len(xs), 2 / (n + 1), next((i for i, x in enumerate(xs) if x is not None), len(xs))
    if len(xs) - start < n:
        return out
    prev = sum(xs[start:start + n]) / n
    out[start + n - 1] = prev
    for i in range(start + n, len(xs)):
        prev = xs[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(close, n=RSI_DAYS):
    """Wilder's RSI: the first average gain and loss are plain averages of n daily changes, then each day
    avg = (avg x (n - 1) + today's) / n. 100 when there were no down days."""
    out = [None] * len(close)
    if len(close) <= n:
        return out
    ch = [b - a for a, b in zip(close, close[1:])]
    up = sum(max(c, 0.0) for c in ch[:n]) / n
    dn = sum(max(-c, 0.0) for c in ch[:n]) / n
    for i in range(n, len(close)):
        if i > n:
            c = ch[i - 1]
            up, dn = (up * (n - 1) + max(c, 0.0)) / n, (dn * (n - 1) + max(-c, 0.0)) / n
        out[i] = 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)
    return out


def macd(close, fast=MACD[0], slow=MACD[1], signal=MACD[2]):
    """(MACD line, signal line, histogram), each a list beside close."""
    f, s = ema(close, fast), ema(close, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(f, s)]
    sig = ema(line, signal)
    return line, sig, [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]


def crosses(dates, fast, slow):
    """Every day the fast average crossed the slow one: [{kind: golden|death, on}], oldest first."""
    out = []
    for i in range(1, len(dates)):
        a0, b0, a1, b1 = fast[i - 1], slow[i - 1], fast[i], slow[i]
        if None in (a0, b0, a1, b1):
            continue
        if a0 <= b0 and a1 > b1:
            out.append({"kind": "golden", "on": dates[i]})
        elif a0 >= b0 and a1 < b1:
            out.append({"kind": "death", "on": dates[i]})
    return out


def traded_value(close, volume, n=ADTV_DAYS):
    """Average close x volume over the last n days that have a volume, in Rs crore; None without volumes."""
    days = [c * v for c, v in zip(close, volume or []) if v is not None and v > 0][-n:]
    return sum(days) / len(days) / 1e7 if days else None


def relative(dates, close, index, months):
    """(1 + stock return) / (1 + Nifty return) - 1 over the last `months`; None when the history is shorter or the
    index is missing at either end."""
    end = bands._d(dates[-1])
    start = bands._back(end, months)
    if start < bands._d(dates[0]):
        return None
    _, p0 = bands._at(dates, close, start)
    _, n0 = bands._at(dates, index, start)
    _, n1 = bands._at(dates, index, end)
    return (close[-1] / p0) / (n1 / n0) - 1 if p0 and n0 and n1 else None


def summary(series):
    """Today's reading of every indicator from {dates, close, index[, volume]} (oldest first), as plain numbers the
    page and Screens both read. An indicator without enough history is None."""
    dates, close = list(series["dates"]), list(series["close"])
    if not close:
        return None
    index = list(series.get("index") or [None] * len(close))
    last = close[-1]
    out = {"as_of": dates[-1], "price": last, "days": len(close)}
    avg = {n: sma(close, n) for n in AVERAGES}
    for n in AVERAGES:
        a = avg[n][-1]
        out[f"sma{n}"], out[f"px_sma{n}"] = a, (last / a - 1 if a else None)
    out["rsi"] = rsi(close)[-1]
    line, sig, hist = macd(close)
    out.update(macd=line[-1], macd_signal=sig[-1], macd_hist=hist[-1])
    cx = crosses(dates, avg[50], avg[200])
    out["cross"] = cx[-1] if cx else None
    # days since the latest cross, while it still holds (the last cross is golden: the 50-day is above the 200-day)
    gap = lambda k: (bands._d(dates[-1]) - bands._d(cx[-1]["on"])).days if cx and cx[-1]["kind"] == k else None  # noqa: E731
    out["golden_days"], out["death_days"] = gap("golden"), gap("death")
    hl = bands.high_low(series)
    out.update({k: hl[k] for k in ("high", "high_on", "low", "low_on", "from_high", "from_low")})
    out["adtv"] = traded_value(close, series.get("volume"))
    for k, m in RS_MONTHS:
        out[f"rs_{k}"] = relative(dates, close, index, m)
    return out

