"""Market today: the whole NSE cash market on the last trading day, read by rules from two files NSE publishes each
trading day, after the close:

- the full bhavcopy (nsearchives.nseindia.in/products/content/sec_bhavdata_full_DDMMYYYY.csv, about 400 KB): every
  security's previous close, open, high, low, close, traded quantity, turnover and delivery;
- the 52-week high/low file (nsearchives.nseindia.in/content/CM_52_wk_High_low_DDMMYYYY.csv, about 330 KB): a
  disclaimer line, a date line, then each symbol's 52-week high and low with their dates, adjusted for bonuses,
  splits and rights;
- the ETF list (nsearchives.nseindia.in/content/equities/eq_etfseclist.csv, about 40 KB, kept a week): exchange-traded
  funds trade like shares, but they are funds, so they are left out of the lists (a liquid ETF is always near 100%
  delivered and barely moves). Rights entitlements (symbols ending -RE) are left out too.

No file on a weekend or a holiday: the reader walks back to the last day that has one. Only the latest day is kept;
older days' copies are deleted when a newer day is found (never an archive). Delivery % is the share of traded shares
actually taken for delivery (moved to the buyer's demat account), not bought and sold again the same day.

From these: the day's gainers and losers (with a turnover floor, so tiny thinly traded shares don't fill the list),
the most traded, the highest delivery % (with a higher floor), shares at or within 2% of their 52-week high or low,
and how many rose, fell or stayed flat. One symbol's figures (eod) serve the library. Plain dicts; parse_bhav(),
parse_high_low() and lists() need no network."""
import csv
import functools
import io
import time
from datetime import datetime, timedelta, timezone

from backend import sources

BHAV = "https://nsearchives.nseindia.in/products/content/sec_bhavdata_full_{:%d%m%Y}.csv"
HIGH_LOW = "https://nsearchives.nseindia.in/content/CM_52_wk_High_low_{:%d%m%Y}.csv"
ETF_LIST = "https://nsearchives.nseindia.in/content/equities/eq_etfseclist.csv"
ETF_AGE = 7 * 24 * 3600  # the ETF list changes a few times a month
SERIES = ("EQ", "BE")  # main board: EQ trades normally, BE trade-for-trade (every trade must be delivered)
LIBRARY_SERIES = ("EQ", "BE", "SM", "ST")  # a library company may be on the SME board (SM, ST): first found wins
WALK = 7  # calendar days back to look for a file (a weekend and a holiday or two)
TOP = 20  # rows per list
MOVE_FLOOR = 1.0  # Rs crore traded at least, for gainers and losers
DELIVERY_FLOOR = 10.0  # Rs crore traded at least, for the highest delivery %
NEAR = 0.02  # within 2% of the 52-week high or low
HOSTED_AGE = 24 * 3600  # the hosted site keeps a file a day in its temporary folder
LATEST_AGE = 30 * 60  # seconds the latest trading day found is trusted before today's file is looked for again
IST = timezone(timedelta(hours=5, minutes=30))


def _num(v):
    try:
        return float((v or "").strip())
    except ValueError:
        return None  # "-": no figure (no delivery for a trade-for-trade share, or no 52-week data)


def _day(v, fmt):
    try:
        return datetime.strptime((v or "").strip(), fmt).date().isoformat()
    except ValueError:
        return None


def is_bhav(data):
    """Is this NSE's full bhavcopy (not a block page)?"""
    return data.lstrip(b"\xef\xbb\xbf").lstrip().startswith(b"SYMBOL")


def is_high_low(data):
    """Is this NSE's 52-week high/low file?"""
    return b"Adjusted_52_Week_High" in data[:4096]


@functools.lru_cache(maxsize=4)  # ponytail: the same day's text parsed once per process; it's ~400 KB
def parse_bhav(text, series=SERIES):
    """The full bhavcopy -> [{symbol, series, date, prev_close, open, high, low, close, change_pct, volume, turnover,
    trades, delivery_qty, delivery}] for the given series, in the file's order. change_pct and delivery are fractions
    (0.0123 = 1.23%); turnover in Rs crore (the file gives lakh); delivery None when NSE prints "-"."""
    out = []
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿")), skipinitialspace=True):
        s = (r.get("SERIES") or "").strip()
        if s not in series:
            continue
        prev, close, lacs, dp = (_num(r.get(k)) for k in ("PREV_CLOSE", "CLOSE_PRICE", "TURNOVER_LACS", "DELIV_PER"))
        out.append({"symbol": (r.get("SYMBOL") or "").strip(), "series": s, "date": _day(r.get("DATE1"), "%d-%b-%Y"),
                    "prev_close": prev, "open": _num(r.get("OPEN_PRICE")), "high": _num(r.get("HIGH_PRICE")),
                    "low": _num(r.get("LOW_PRICE")), "close": close,
                    "change_pct": round(close / prev - 1, 6) if close is not None and prev else None,
                    "volume": _num(r.get("TTL_TRD_QNTY")), "turnover": None if lacs is None else round(lacs / 100, 4),
                    "trades": _num(r.get("NO_OF_TRADES")), "delivery_qty": _num(r.get("DELIV_QTY")),
                    "delivery": None if dp is None else round(dp / 100, 6)})
    return tuple(out)


def parse_high_low(text, series=SERIES):
    """The 52-week file -> {(symbol, series): {high, high_on, low, low_on}}; the disclaimer and date lines before the
    header are skipped. A symbol with no 52-week figures ("-") is left out."""
    lines = text.lstrip("﻿").splitlines()
    start = next((i for i, x in enumerate(lines) if x.lstrip('"').startswith("SYMBOL")), len(lines))
    out = {}
    for r in csv.DictReader(lines[start:], skipinitialspace=True):
        s, hi, lo = (r.get("SERIES") or "").strip(), _num(r.get("Adjusted_52_Week_High")), _num(r.get("Adjusted_52_Week_Low"))
        if s in series and hi and lo:
            out[((r.get("SYMBOL") or "").strip(), s)] = {"high": hi, "high_on": _day(r.get("52_Week_High_Date"), "%d-%b-%Y"),
                                                         "low": lo, "low_on": _day(r.get("52_Week_Low_DT"), "%d-%b-%Y")}
    return out


def parse_etfs(text):
    """The ETF list -> the set of ETF symbols."""
    return frozenset(s for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff")), skipinitialspace=True)
                     if (s := (r.get("Symbol") or "").strip()))


def lists(rows, high_low=None, etfs=frozenset(), top=TOP):
    """The day's market-wide lists from parse_bhav rows (and parse_high_low, for the 52-week lists); ETFs and rights
    entitlements left out."""
    rows = [r for r in rows if r["symbol"] not in etfs and not r["symbol"].endswith("-RE")]
    def row(r):
        x = {k: r[k] for k in ("symbol", "series", "close", "prev_close", "change_pct", "turnover", "delivery")}
        hl = (high_low or {}).get((r["symbol"], r["series"]))
        return x | ({"high52": hl["high"], "low52": hl["low"], "high52_on": hl["high_on"], "low52_on": hl["low_on"]} if hl else {})

    moved = [r for r in rows if r["change_pct"] is not None]
    liquid = [r for r in moved if (r["turnover"] or 0) >= MOVE_FLOOR]
    by = lambda k, rs, rev=True: [row(r) for r in sorted(rs, key=lambda r: r[k], reverse=rev)[:top]]  # noqa: E731
    out = {"breadth": {"advances": sum(r["change_pct"] > 0 for r in moved), "declines": sum(r["change_pct"] < 0 for r in moved),
                       "unchanged": sum(r["change_pct"] == 0 for r in moved), "total": len(moved)},
           "gainers": by("change_pct", liquid), "losers": by("change_pct", liquid, False),
           "turnover": by("turnover", [r for r in rows if r["turnover"] is not None]),
           "delivery": by("delivery", [r for r in rows if r["delivery"] is not None and (r["turnover"] or 0) >= DELIVERY_FLOOR]),
           "floors": {"move": MOVE_FLOOR, "delivery": DELIVERY_FLOOR}, "near": NEAR, "top": top,
           "near_high": None, "near_low": None}
    if high_low:
        def near(side):  # at or within NEAR of the 52-week high (low): most traded first
            hit = [r for r in rows if r["close"] and (hl := high_low.get((r["symbol"], r["series"])))
                   and (r["close"] >= hl["high"] * (1 - NEAR) if side == "high" else r["close"] <= hl["low"] * (1 + NEAR))]
            return {"count": len(hit), "rows": by("turnover", [r for r in hit if r["turnover"] is not None])}
        out["near_high"], out["near_low"] = near("high"), near("low")
    return out


# ---------- fetching: one polite client (sources.Client), only the latest day kept ----------

def _age():
    return None if sources.SITE_API else HOSTED_AGE  # a dated file never changes


def _get(c, url, check, cached=False):
    """The file's text, or None (no file: a weekend, a holiday, or today's not out yet)."""
    try:
        data, _ = c.get(url, max_age=_age(), check=check, cached=cached)
    except sources.NotFound:
        return None
    except sources.Offline:
        if cached:
            return None
        raise
    if not check(data):
        c.path(url).unlink(missing_ok=True)  # a block page cached before pages were checked
        raise sources.Offline("NSE sent a page instead of its daily file. Try again in a minute.")
    return data.decode("utf-8-sig", "replace")


_latest = {}  # cache folder -> (time checked, date): today's file isn't asked for again within LATEST_AGE


def latest(c, today=None):
    """(date, text) of the latest full bhavcopy NSE has published; Offline when there's none in WALK days. Once NSE
    refuses, only a kept copy is used. Older days' kept copies are deleted."""
    today = today or datetime.now(IST).date()
    seen = _latest.get(c.cache)
    if seen and time.time() - seen[0] < LATEST_AGE and seen[1] <= today:
        text = _get(c, BHAV.format(seen[1]), is_bhav, cached=True)
        if text:
            return seen[1], text
    refused = None
    for k in range(WALK):
        d = today - timedelta(days=k)
        if d.weekday() > 4:
            continue
        try:
            text = _get(c, BHAV.format(d), is_bhav, cached=refused is not None)
        except sources.Offline as e:
            refused = e
            continue
        if text:
            _latest[c.cache] = (time.time(), d)
            for j in range(1, WALK + 7):  # never an archive: only the latest day stays
                for url in (BHAV, HIGH_LOW):
                    c.path(url.format(d - timedelta(days=j))).unlink(missing_ok=True)
            return d, text
    raise refused or sources.Offline(f"NSE has published no bhavcopy in the last {WALK} days.")


def snapshot(c, today=None):
    """The market-wide lists for the latest trading day, with the two source files' links. The 52-week lists are
    None (with a note) when that day's 52-week file isn't there."""
    d, text = latest(c, today)
    note, hl, etfs = None, None, frozenset()
    try:
        got, _ = c.get(ETF_LIST, max_age=ETF_AGE, check=lambda b: b.lstrip(b"\xef\xbb\xbf").startswith(b"Symbol"))
        etfs = parse_etfs(got.decode("utf-8-sig", "replace"))
    except sources.Offline:  # incl. NotFound: the lists keep the ETFs, said in the note
        note = "NSE's ETF list couldn't be read, so ETFs are in these lists. "
    try:
        got = _get(c, HIGH_LOW.format(d), is_high_low)
        hl = parse_high_low(got) if got else None
        if not got:
            note = (note or "") + f"NSE's 52-week high/low file for {d:%d %b %Y} isn't out yet."
    except sources.Offline as e:
        note = (note or "") + f"Couldn't read NSE's 52-week high/low file: {e}"
    return {"error": None, "date": d.isoformat(), "source": BHAV.format(d), "high_low_source": HIGH_LOW.format(d),
            "etf_source": ETF_LIST,
            "note": note, **lists(parse_bhav(text), hl, etfs)}


def eod(c, symbols, today=None):
    """Each symbol's figures on the latest trading day ({symbol: {series, close, prev_close, change_pct, turnover,
    delivery, ...}}); a symbol not in the file is left out. EQ first, then BE, SM, ST."""
    d, text = latest(c, today)
    want, rows = {s.strip().upper() for s in symbols}, {}
    for r in parse_bhav(text, LIBRARY_SERIES):
        if r["symbol"] in want and (r["symbol"] not in rows or
                                    LIBRARY_SERIES.index(r["series"]) < LIBRARY_SERIES.index(rows[r["symbol"]]["series"])):
            rows[r["symbol"]] = r
    return {"error": None, "date": d.isoformat(), "source": BHAV.format(d), "rows": rows}
