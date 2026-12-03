"""Price & market risk: valuation bands, returns against the Nifty and NSE's delivery figures. Rules only, standard
library only, no network (server.py fetches; this module reads what came back).

Bands: each trading day's P/E, P/B and EV/EBITDA, from that day's close against the trailing reported year's net
profit, book equity (share capital + reserves), EBITDA and net debt (borrowings incl. leases - cash - investments).
A year's figures apply from REPORT_LAG days after its year end (SEBI's deadline for annual results), so no day reads
results that weren't published yet. Per share on the export's adjusted share count for that year (else today's), so
it matches split- and bonus-adjusted prices. Per multiple: median, average +/- 1 standard deviation, the 5th-95th
percentile range, today's value and its percentile in its own history; and round constant-multiple levels chosen
from that range, for the price band chart (price at 15x, 20x, 25x... EPS)."""
import bisect
import math
import statistics
from datetime import date, timedelta

REPORT_LAG = 60  # days after a year end before its annual results are used (SEBI LODR: 60 days for annual results)
PERIODS = (("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12), ("3Y", 36), ("5Y", 60))
NAMES = {"pe": ("P/E", "EPS"), "pb": ("P/B", "Book value per share"), "ev_ebitda": ("EV/EBITDA", "EBITDA")}
MIN_DAYS = 60  # fewer days with a multiple than this: no statistics, too short a history to place today in


def _d(x):
    return date.fromisoformat(str(x)[:10])  # a date, a datetime or an ISO string


def levels(lo, hi, most=5):
    """Round multiples inside [lo, hi] for constant-multiple bands: the finest step of 1, 2, 2.5 or 5 x 10^k that
    gives at most `most` lines; [] for an empty range."""
    if lo is None or hi is None or hi <= 0 or hi <= lo:
        return []
    lo, mag = max(lo, 0.0), 10 ** (math.floor(math.log10(hi - max(lo, 0.0))) - 1)
    for m in (1, 2, 2.5, 5, 10, 20, 25, 50, 100):
        s = m * mag
        out = [round(k * s, 6) for k in range(math.ceil(lo / s - 1e-9), math.floor(hi / s + 1e-9) + 1) if k > 0]
        if len(out) <= most:
            return out
    return []


def percentile_rank(xs, x):
    """Share of xs at or below x (0..1): where today's multiple sits in its own history."""
    return sum(v <= x for v in xs) / len(xs) if xs else None


def _quantile(s, q):
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (pos - lo)


def stats(xs, now):
    """A multiple's history in brief: median, average and standard deviation, min, max, the 5th and 95th percentiles,
    and where `now` sits in it (0..1). xs needs at least two values."""
    s = sorted(xs)
    return {"median": statistics.median(s), "mean": statistics.fmean(s), "sd": statistics.stdev(s), "min": s[0],
            "max": s[-1], "p5": _quantile(s, 0.05), "p95": _quantile(s, 0.95),
            "percentile": percentile_rank(s, now) if now is not None else None}


def weekly(dates):
    """Indexes of each week's last trading day (and always the last day): the charts' points."""
    out = [i for i in range(len(dates) - 1) if _d(dates[i]).isocalendar()[:2] != _d(dates[i + 1]).isocalendar()[:2]]
    return out + [len(dates) - 1] if dates else []


def bands(series, hist, year_ends, shares_hist=None, shares_now=None, lender=False):
    """series: {dates, close} daily (split-adjusted closes); hist: the model's reported rows (oldest first) with
    year_ends beside them. -> {dates, close (weekly), years [{year, end, from, shares, pat, book, ebitda, net_debt}],
    multiples {pe, pb, ev_ebitda: {...}}, lag}; error when no year's results apply inside the price history."""
    ends = [_d(e) for e in year_ends]
    sh = list(shares_hist or []) + [None] * len(hist)
    years = []
    for i, (h, e) in enumerate(zip(hist, ends)):
        s = sh[i] if sh[i] and sh[i] > 0 else shares_now
        if not s or s <= 0 or h.get("pat") is None:
            continue
        nd = None if lender or h.get("ebitda") is None else (
            h.get("borrowings", 0.0) + (h.get("lease") or 0.0) - (h.get("cash") or 0.0) - (h.get("investments") or 0.0))
        years.append({"year": f"FY{e.year}", "end": e.isoformat(), "from": (e + timedelta(days=REPORT_LAG)).isoformat(),
                      "shares": s, "pat": h["pat"], "book": (h.get("share_cap") or 0.0) + (h.get("reserves") or 0.0),
                      "ebitda": None if nd is None else h["ebitda"], "net_debt": nd})
    dates, close = list(series["dates"]), list(series["close"])
    starts = [y["from"] for y in years]
    which = [bisect.bisect_right(starts, d) - 1 for d in dates]  # the trailing year in force on each day, -1 = none
    if not years or which[-1] < 0:
        return {"error": "No reported year's results fall inside the price history: bands need prices after "
                         f"{years[0]['from'] if years else 'the first reported year end'}."}
    keys = ("pe", "pb") if lender else ("pe", "pb", "ev_ebitda")

    def per_share(y, k):  # (a, b): price at multiple m is m * a - b
        if k == "pe":
            return y["pat"] / y["shares"], 0.0
        if k == "pb":
            return y["book"] / y["shares"], 0.0
        return (y["ebitda"] / y["shares"], y["net_debt"] / y["shares"]) if y["ebitda"] is not None else (None, None)

    def multiple(p, y, k):
        a, b = per_share(y, k)
        return (p + b) / a if a and a > 0 and p + b > 0 else None  # NM: a loss, negative book or EBITDA, EV <= 0

    wk = weekly(dates)
    out = {"error": None, "lag": REPORT_LAG, "from": dates[0], "to": dates[-1], "price": close[-1],
           "dates": [dates[i] for i in wk], "close": [close[i] for i in wk], "years": years, "multiples": {}}
    for k in keys:
        daily = [multiple(p, years[w], k) if w >= 0 else None for p, w in zip(close, which)]
        xs = [v for v in daily if v is not None]
        used = sorted({years[w]["year"] for w, v in zip(which, daily) if v is not None})
        steps = [{"year": y["year"], "from": y["from"], "a": a, "b": b} for y in years
                 for a, b in [per_share(y, k)] if a is not None]
        now = daily[-1]
        m = {"name": NAMES[k][0], "per": NAMES[k][1], "values": [daily[i] for i in wk], "steps": steps, "days": len(xs),
             "years": used, "current": now, "median": None, "mean": None, "sd": None, "p5": None, "p95": None,
             "min": None, "max": None, "percentile": None, "levels": []}
        if len(xs) >= MIN_DAYS:
            m.update(stats(xs, now))
            m["levels"] = levels(m["p5"], m["p95"])
        out["multiples"][k] = m
    return out


def _back(d, months):
    """The same day `months` earlier (the month's last day where it is shorter: 31 May - 3M = 28/29 Feb)."""
    y, mo = divmod(d.year * 12 + d.month - 1 - months, 12)
    mo += 1
    nxt = date(y + (mo == 12), mo % 12 + 1, 1)
    return date(y, mo, min(d.day, (nxt - timedelta(days=1)).day))


def _at(dates, vals, day):
    """The last value on or before `day` (None when the series starts after it)."""
    i = bisect.bisect_right(dates, day.isoformat()) - 1
    while i >= 0 and vals[i] is None:
        i -= 1
    return (dates[i], vals[i]) if i >= 0 else (None, None)


def returns(series):
    """Price returns over 1M to 5Y to the last close, the stock and the Nifty (series["index"]), on the last close on
    or before the same calendar day that many months back; 3Y and 5Y also a year (CAGR). A period longer than the
    history is None."""
    dates, close, idx = series["dates"], series["close"], series.get("index") or [None] * len(series["dates"])
    end = _d(dates[-1])
    _, n_end = _at(dates, idx, end)
    rows = []
    for name, months in PERIODS:
        start = _back(end, months)
        if start < _d(dates[0]):
            rows.append({"period": name, "from": None, "stock": None, "nifty": None, "relative": None, "stock_cagr": None, "nifty_cagr": None})
            continue
        on, p0 = _at(dates, close, start)
        _, n0 = _at(dates, idx, start)
        st = close[-1] / p0 - 1
        nf = n_end / n0 - 1 if n0 and n_end else None
        yrs = months / 12
        cagr = (lambda r: (1 + r) ** (1 / yrs) - 1) if months > 12 else (lambda r: None)
        rows.append({"period": name, "from": on, "stock": st, "nifty": nf, "relative": None if nf is None else st - nf,
                     "stock_cagr": cagr(st), "nifty_cagr": None if nf is None else cagr(nf)})
    return rows


def high_low(series):
    """52-week high and low on closing prices (the last 365 days), their dates, and the last close's distance."""
    dates, close = series["dates"], series["close"]
    cut = (_d(dates[-1]) - timedelta(days=365)).isoformat()
    win = [(c, d) for d, c in zip(dates, close) if d > cut]
    (hi, hd), (lo, ld), last = max(win), min(win), close[-1]
    return {"high": hi, "high_on": hd, "low": lo, "low_on": ld, "price": last, "on": dates[-1],
            "from_high": last / hi - 1, "from_low": last / lo - 1}


def delivery(quote):
    """NSE's delivery position from its quote answer (GetQuoteApi getSymbolData, tradeInfo): {quantity, traded, pct,
    as_of} or None when it isn't there. pct is NSE's delivery-to-traded quantity, as a fraction."""
    try:
        t = quote["equityResponse"][0]["tradeInfo"]
    except (KeyError, IndexError, TypeError):
        return None
    q, tr, pct = _num(t.get("deliveryquantity")), _num(t.get("quantitytraded")), _num(t.get("deliveryToTradedQuantity"))
    if q is None or pct is None:
        return None
    return {"quantity": q, "traded": tr, "pct": round(pct / 100, 6), "as_of": t.get("secwisedelposdate")}


def _num(v):
    s = str(v).strip()
    return float(s) if isinstance(v, (int, float, str)) and s.replace(".", "", 1).isdigit() else None


BHAV_SERIES = ("EQ", "BE", "SM", "ST")  # sources.SERIES: main board first


def bhav_delivery(text, sym):
    """A symbol's delivery from NSE's published full bhavcopy (sec_bhavdata_full_DDMMYYYY.csv: one file a day, every
    security): {quantity, traded, pct, as_of} for its main-board row, else None (not traded, or no delivery: "-")."""
    import csv
    import io
    rows = {}
    for r in csv.DictReader(io.StringIO(text), skipinitialspace=True):
        if (r.get("SYMBOL") or "").strip() == sym:
            rows[(r.get("SERIES") or "").strip()] = r
    r = next((rows[s] for s in BHAV_SERIES if s in rows), None)
    if not r:
        return None
    q, tr, pct = _num(r.get("DELIV_QTY")), _num(r.get("TTL_TRD_QNTY")), _num(r.get("DELIV_PER"))
    if q is None or pct is None:
        return None
    return {"quantity": q, "traded": tr, "pct": round(pct / 100, 6), "as_of": (r.get("DATE1") or "").strip() + " (end of day)"}
