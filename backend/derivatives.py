"""Futures & options (F&O): each underlying's readings from two files NSE publishes after every trading day:

- the F&O bhavcopy (nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip, about 1.2 MB
  zipped, 7 MB inside): one row per contract (every future and every option of every stock and index), with its close,
  settlement price, the underlying's price, open interest and its change, and volume. Contract types: STF stock future,
  STO stock option, IDF index future, IDO index option;
- the ban list (nsearchives.nseindia.in/content/fo/fo_secban.csv, a few lines): shares in the F&O ban period. A share
  goes into the ban when its open positions pass 95% of the limit NSE allows; while banned, traders may only close
  positions, not open new ones.

No file on a weekend or a holiday: the reader walks back to the last trading day (market.walk). Only the latest day is
kept, never an archive. Fetched when a page asks, locally and on the hosted site alike (both files are published).

Terms, in plain words:
- Open interest (OI): contracts still open (bought and not yet sold back, or the other way), counted here in shares.
  NSE's file gives it in shares, not in lots.
- Basis: the near future's price against the underlying's. A future above the price is at a premium; below, a discount.
  Annualised: that gap spread over the days left to expiry, as a yearly rate (roughly the cost of carrying the position).
- Build-up reading: the near future's price change against the change in all futures' OI. Price up with OI up is long
  build-up (new buyers); price down with OI up, short build-up (new sellers); price up with OI down, short covering
  (sellers closing); price down with OI down, long unwinding (buyers closing). A one-day reading, not a forecast.
- Put-call ratio (PCR): put OI over call OI on the nearest options expiry.
- Max pain: the strike at which option buyers, together, would get the least at expiry (sellers pay out the least).
- Highest call OI and put OI strikes: often read as a ceiling (resistance) and a floor (support). A rough reading only.

Plain dicts; parse(), summary() and parse_ban() need no network."""
import csv
import functools
import io
import re
import zipfile
from datetime import date, datetime

from backend import market, sources

BHAV = "https://nsearchives.nseindia.in/content/fo/BhavCopy_NSE_FO_0_0_0_{:%Y%m%d}_F_0000.csv.zip"
BAN = "https://nsearchives.nseindia.in/content/fo/fo_secban.csv"
BAN_AGE = 3600  # NSE updates the ban list once a day, in the evening for the next trading day
MAX_CSV = 64 << 20  # the file inside the zip is about 7 MB; never unzip anything far bigger
FUT, OPT = {"STF", "IDF"}, {"STO", "IDO"}
INDEX = {"IDF", "IDO"}
READINGS = {  # (price rose, OI rose) -> (key, label, what it means)
    (True, True): ("long", "Long build-up", "The price rose and more futures were opened: new buyers are coming in."),
    (False, True): ("short", "Short build-up", "The price fell and more futures were opened: new sellers are coming in."),
    (True, False): ("covering", "Short covering", "The price rose while futures were closed: sellers are closing their positions."),
    (False, False): ("unwinding", "Long unwinding", "The price fell while futures were closed: buyers are closing their positions."),
}


def _num(v):
    try:
        return float((v or "").strip())
    except ValueError:
        return None


def is_zip(data):
    """Is this a zip file (not a block page)?"""
    return data[:4] == b"PK\x03\x04"


def is_ban(data):
    return data.lstrip(b"\xef\xbb\xbf").lstrip().startswith(b"Securities in Ban")


@functools.lru_cache(maxsize=2)  # ponytail: the same day's file parsed once per process (38,000 rows)
def parse(data):
    """The zipped F&O bhavcopy -> (trade date, {symbol: {index, underlying, lot, futures: [...], options: [...]}}).
    Futures: {expiry, close, prev_close, oi, oi_change, volume}; options: {expiry, strike, type (CE or PE), close, oi,
    oi_change, volume}. Prices in rupees (index points for an index), OI and volume in shares."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next((m for m in z.infolist() if m.filename.lower().endswith(".csv")), None)
        if member is None or member.file_size > MAX_CSV:
            raise ValueError("NSE's F&O file has no readable table inside.")
        text = z.read(member).decode("utf-8-sig", "replace")
    out, day = {}, None
    for r in csv.DictReader(io.StringIO(text), skipinitialspace=True):
        kind, sym = (r.get("FinInstrmTp") or "").strip(), (r.get("TckrSymb") or "").strip()
        if not sym or kind not in FUT | OPT:
            continue
        day = day or (r.get("TradDt") or "").strip()
        u = out.setdefault(sym, {"index": kind in INDEX, "underlying": None, "lot": None, "futures": [], "options": []})
        u["underlying"] = u["underlying"] or _num(r.get("UndrlygPric"))
        row = {"expiry": (r.get("XpryDt") or "").strip(), "close": _num(r.get("ClsPric")) or _num(r.get("SttlmPric")),
               "oi": _num(r.get("OpnIntrst")) or 0, "oi_change": _num(r.get("ChngInOpnIntrst")) or 0,
               "volume": _num(r.get("TtlTradgVol")) or 0}
        if kind in FUT:
            u["futures"].append(row | {"prev_close": _num(r.get("PrvsClsgPric")), "lot": _num(r.get("NewBrdLotQty"))})
        else:
            u["options"].append(row | {"strike": _num(r.get("StrkPric")), "type": (r.get("OptnTp") or "").strip()})
    return day, out


def parse_ban(text):
    """The ban list -> (trade date it applies to, [symbols]). NSE writes "Securities in Ban For Trade Date 07-DEC-2026:"
    then one "n,SYMBOL" line each; no such lines when nothing is banned."""
    m = re.search(r"Trade Date\s+(\d{1,2}-[A-Za-z]{3}-\d{4})", text)
    on = datetime.strptime(m[1].title(), "%d-%b-%Y").date().isoformat() if m else None
    return on, [x[1] for line in text.splitlines()[1:] if (x := re.fullmatch(r"\s*\d+\s*,\s*([A-Z0-9&-]+)\s*", line))]


def _near(expiries, day):
    """The nearest expiry after the trade day (on expiry day those contracts are settled that evening), else the last."""
    after = sorted(e for e in set(expiries) if e > day)
    return after[0] if after else max(expiries, default=None)


def _days(expiry, day):
    return (date.fromisoformat(expiry) - date.fromisoformat(day)).days


def max_pain(options):
    """The strike at which all open options, settled there, would pay their buyers the least (in rupees, OI x payoff)."""
    calls = [(o["strike"], o["oi"]) for o in options if o["type"] == "CE" and o["oi"]]
    puts = [(o["strike"], o["oi"]) for o in options if o["type"] == "PE" and o["oi"]]
    strikes = sorted({o["strike"] for o in options if o["strike"] is not None})
    if not strikes or not (calls or puts):
        return None
    # ponytail: O(strikes x options), a few hundred each: well under a millisecond an underlying
    pay = lambda s: sum(oi * max(0, s - k) for k, oi in calls) + sum(oi * max(0, k - s) for k, oi in puts)  # noqa: E731
    return min(strikes, key=pay)


def summary(sym, u, day, banned=False):
    """One underlying's readings (see the module docstring for what each means). Fractions for percentages."""
    futs, opts = u["futures"], u["options"]
    out = {"symbol": sym, "index": u["index"], "underlying": u["underlying"], "banned": banned,
           "expiries": sorted({x["expiry"] for x in futs + opts}), "future": None, "futures_oi": None,
           "futures_oi_change": None, "oi_change_pct": None, "reading": None, "options": None}
    if futs:
        e = _near([f["expiry"] for f in futs], day)
        f = max((f for f in futs if f["expiry"] == e), key=lambda f: f["oi"])
        days, px, spot = _days(e, day), f["close"], u["underlying"]
        basis = px / spot - 1 if px and spot else None
        out["future"] = {"expiry": e, "days": days, "price": px, "prev_close": f["prev_close"], "lot": f["lot"],
                         "change_pct": px / f["prev_close"] - 1 if px and f["prev_close"] else None,
                         "basis": round(px - spot, 2) if px and spot else None,
                         "basis_pct": basis, "annualised": basis * 365 / days if basis is not None and days > 0 else None}
        oi, chg = sum(f["oi"] for f in futs), sum(f["oi_change"] for f in futs)  # all months: a roll moves OI between them
        out |= {"futures_oi": oi, "futures_oi_change": chg, "oi_change_pct": chg / (oi - chg) if oi - chg > 0 else None}
        move = out["future"]["change_pct"]
        if move and chg:
            k, label, text = READINGS[(move > 0, chg > 0)]
            out["reading"] = {"key": k, "label": label, "text": text}
    if opts:
        e = _near([o["expiry"] for o in opts], day)
        near = [o for o in opts if o["expiry"] == e]
        call, put = sum(o["oi"] for o in near if o["type"] == "CE"), sum(o["oi"] for o in near if o["type"] == "PE")
        top = lambda t: max((o for o in near if o["type"] == t and o["oi"]), key=lambda o: o["oi"], default=None)  # noqa: E731
        c, p = top("CE"), top("PE")
        out["options"] = {"expiry": e, "days": _days(e, day), "call_oi": call, "put_oi": put,
                          "pcr": put / call if call else None, "max_pain": max_pain(near),
                          "call_wall": c and {"strike": c["strike"], "oi": c["oi"]},
                          "put_wall": p and {"strike": p["strike"], "oi": p["oi"]}}
    return out


# ---------- fetching: market.walk over NSE's published daily files, only the latest kept ----------

def latest(c, today=None):
    """(date, trade day, {symbol: underlying}) of the latest F&O bhavcopy NSE has published."""
    d, data = market.walk(c, BHAV, is_zip, today, "F&O bhavcopy")
    try:
        day, rows = parse(data)
    except (zipfile.BadZipFile, ValueError):
        c.path(BHAV.format(d)).unlink(missing_ok=True)  # a damaged download: fetched again next time
        raise sources.Offline("NSE's F&O file couldn't be opened. Try again in a minute.") from None
    return d, day or d.isoformat(), rows


def ban(c):
    """{date, symbols, source, error}: the ban list; NSE refusing is an `error`, never a failure."""
    try:
        data, _ = c.get(BAN, max_age=BAN_AGE, check=is_ban)
        on, syms = parse_ban(data.decode("utf-8-sig", "replace"))
        return {"date": on, "symbols": syms, "source": BAN, "error": None}
    except sources.Offline as e:
        return {"date": None, "symbols": [], "source": BAN, "error": str(e)}


def company(c, sym, today=None):
    """One NSE symbol's F&O readings ({..., fo: False} when it has no futures or options), the ban list and sources."""
    d, day, rows = latest(c, today)
    b = ban(c)
    u = rows.get(sym)
    return {"error": None, "date": day, "source": BHAV.format(d), "ban": b, "symbol": sym, "fo": u is not None,
            "summary": summary(sym, u, day, sym in b["symbols"]) if u else None}


def library(c, symbols, today=None):
    """The library's F&O companies' readings, the index futures', those not in F&O, and the ban list."""
    d, day, rows = latest(c, today)
    b = ban(c)
    want = sorted({s.strip().upper() for s in symbols})
    return {"error": None, "date": day, "source": BHAV.format(d), "ban": b,
            "rows": [summary(s, rows[s], day, s in b["symbols"]) for s in want if s in rows],
            "not_fo": [s for s in want if s not in rows],
            "indices": sorted((summary(s, u, day) for s, u in rows.items() if u["index"] and u["futures"]),
                              key=lambda x: -(x["futures_oi"] or 0) * (x["underlying"] or 0))}
