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

Who holds what (participants() below): NSE's participant-wise open interest and volume files, by type of trader, and
its FII derivatives statistics (FIIs' trades and open positions in Rs crore).

Plain dicts; parse(), summary(), parse_ban(), parse_participants(), positions() and parse_fii_stats() need no network."""
import csv
import functools
import io
import re
import zipfile
from datetime import date, datetime, timedelta

from backend import market, sources, xls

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


# ---------- who holds what: NSE's participant-wise open interest and volume, by type of trader ----------
# Two small CSVs NSE's clearing house publishes each trading day (about 1 KB each): open contracts (OI) and the day's
# traded contracts, split into Client (individuals and firms trading for themselves through a broker), DII (Indian
# funds, banks, insurers), FII (foreign investors) and Pro (brokers trading their own money). Counted in contracts,
# not shares. Only the latest day and the trading day before it are kept (the day before gives the change).
# With them, NSE's FII derivatives statistics for the same day (fii_stats_DD-Mon-YYYY.xls, an old binary Excel file,
# read by backend/xls.py): FIIs' contracts and Rs crore bought, sold and still open, by kind. Only the latest day is kept.
FII_STATS = "https://nsearchives.nseindia.in/content/fo/fii_stats_{:%d-%b-%Y}.xls"
FII_KINDS = {"INDEX FUTURES": "index_futures", "INDEX OPTIONS": "index_options", "STOCK FUTURES": "stock_futures",
             "STOCK OPTIONS": "stock_options"}
FII_COLS = ("buy_contracts", "buy_cr", "sell_contracts", "sell_cr", "oi_contracts", "oi_cr")

PART_OI = "https://nsearchives.nseindia.in/content/nsccl/fao_participant_oi_{:%d%m%Y}.csv"
PART_VOL = "https://nsearchives.nseindia.in/content/nsccl/fao_participant_vol_{:%d%m%Y}.csv"
PARTIES = {"FII": "FIIs", "DII": "DIIs", "Pro": "Pros", "Client": "Clients"}  # NSE's row names -> plain plural
PART_COLS = ("future_index_long", "future_index_short", "future_stock_long", "future_stock_short",
             "option_index_call_long", "option_index_call_short", "option_index_put_long", "option_index_put_short")
LEAN = {  # (net index calls > 0, net index puts > 0) -> what their index options say, roughly
    (True, True): "In index options they bought more calls and more puts than they sold: they gain from a big move either way.",
    (False, False): "In index options they sold more calls and more puts than they bought: they gain if the index stays in a range.",
    (True, False): "In index options they bought more calls and sold more puts: they lean towards a rise.",
    (False, True): "In index options they bought more puts and sold more calls: they lean towards a fall, or are hedging against one.",
}


def is_participant(data):
    return b"Participant wise" in data[:300]


def parse_participants(text):
    """A participant-wise file -> (trade date, {Client|DII|FII|Pro|TOTAL: {future_index_long: contracts, ...}}).
    Line 1 is a title with the date ("... as on Dec 04, 2026"), line 2 the header (stray spaces in some names).
    ValueError when a column the readings need is missing."""
    lines = text.splitlines()
    m = re.search(r"as on ([A-Za-z]{3}) (\d{1,2}), (\d{4})", lines[0] if lines else "")
    day = datetime.strptime(" ".join(m.groups()).title(), "%b %d %Y").date().isoformat() if m else None
    rows = {}
    for r in csv.DictReader(lines[1:]):
        x = {"_".join(k.lower().split()): (v or "").strip() for k, v in r.items() if k}
        who = x.pop("client_type", "")
        if who:
            rows[who] = {k: int(n) for k, v in x.items() if (n := _num(v)) is not None}
    if not day or any(k not in rows.get(p, {}) for p in PARTIES for k in PART_COLS):
        raise ValueError("NSE's participant-wise file isn't laid out as expected.")
    return day, rows


def _nets(r):
    return {"index_futures": r["future_index_long"] - r["future_index_short"],
            "stock_futures": r["future_stock_long"] - r["future_stock_short"],
            "index_calls": r["option_index_call_long"] - r["option_index_call_short"],
            "index_puts": r["option_index_put_long"] - r["option_index_put_short"]}


def _reading(name, lng, sht, net, change, traded, prev_day):
    """A rough plain reading of one type of trader's positions: words and one ratio; the counts are in the table."""
    if lng == sht:
        out = [f"{name} hold as many long index futures as short."]
    elif min(lng, sht) == 0:
        out = [f"{name} hold only {'long' if lng else 'short'} index futures."]
    else:
        side, other = ("long", "short") if lng > sht else ("short", "long")
        out = [f"{name} are net {side} index futures: they hold {max(lng, sht) / min(lng, sht):.1f} {side} contracts for each {other}."]
    if change and change["index_futures"]:
        d = date.fromisoformat(prev_day)
        out.append(f"Since {d.day} {d:%b} they moved towards {'long' if change['index_futures'] > 0 else 'short'}.")
    if traded and traded["bought"] != traded["sold"]:
        out.append(f"In the day's trading they bought {'more' if traded['bought'] > traded['sold'] else 'fewer'} index futures than they sold.")
    if net["index_calls"] and net["index_puts"]:
        out.append(LEAN[(net["index_calls"] > 0, net["index_puts"] > 0)])
    return " ".join(out)


def positions(oi, prev=None, vol=None, prev_day=None):
    """Each type of trader's positions in contracts from parse_participants rows: net = long - short for index futures,
    stock futures, index calls and index puts; the long/short ratio of index futures; the change in each net against
    `prev` (the trading day before's rows); the day's index futures bought and sold from `vol`; and a rough reading."""
    out = []
    for who, name in PARTIES.items():
        r, p, v = oi[who], (prev or {}).get(who), (vol or {}).get(who)
        net, lng, sht = _nets(r), r["future_index_long"], r["future_index_short"]
        change = p and {k: net[k] - x for k, x in _nets(p).items()}
        traded = v and {"bought": v["future_index_long"], "sold": v["future_index_short"]}
        out.append({"who": who, "long": lng, "short": sht, "long_short": lng / sht if sht else None, "net": net,
                    "change": change, "traded": traded, "reading": _reading(name, lng, sht, net, change, traded, prev_day)})
    return out


def is_xls(data):
    return data[:8] == xls.MAGIC


def parse_fii_stats(data):
    """NSE's FII derivatives statistics (.xls) -> (trade date, {index_futures|index_options|stock_futures|stock_options:
    {buy_contracts, buy_cr, sell_contracts, sell_cr, oi_contracts, oi_cr, net_cr}}). The sheet: a title with the date
    ("FII DERIVATIVES STATISTICS FOR 04-Dec-2026"), a header (BUY, BUY, SELL, SELL, OPEN INTEREST AT THE END OF THE DAY;
    each as contracts and Rs crore), then a row a kind, the indices' own rows under each (left out here). The numbers are
    written as text. net_cr: bought less sold, in Rs crore. ValueError when it isn't laid out so."""
    rows = [[str(v).strip() if v is not None else "" for v in r] for r in xls.rows(data)]
    m = re.search(r"STATISTICS FOR (\d{1,2}-[A-Za-z]{3}-\d{4})", " ".join(rows[0]) if rows else "")
    head = next((r for r in rows if "BUY" in r), [])
    if not m or [h.split(" ")[0] for h in head[1:6]] != ["BUY", "BUY", "SELL", "SELL", "OPEN"]:
        raise ValueError("NSE's FII derivatives statistics aren't laid out as expected.")
    out = {}
    for r in rows:
        if r and r[0].upper() in FII_KINDS:
            v = [_num(x.replace(",", "")) for x in r[1:7]]
            if len(v) == 6 and None not in v:
                out[FII_KINDS[r[0].upper()]] = dict(zip(FII_COLS, v)) | {"net_cr": round(v[1] - v[3], 2)}
    if len(out) != len(FII_KINDS):
        raise ValueError("NSE's FII derivatives statistics aren't laid out as expected.")
    return datetime.strptime(m[1].title(), "%d-%b-%Y").date().isoformat(), out


def fii_stats(c, d):
    """FIIs' F&O statistics for trading day d (parse_fii_stats) with the file's link, or None (not out yet, refused or
    unreadable). Older days' files are deleted: only the latest stays."""
    url = FII_STATS.format(d)
    try:
        data = market._bytes(c, url, is_xls)
        day, stats = parse_fii_stats(data) if data else (None, None)
    except sources.Offline:
        return None
    except ValueError:
        c.path(url).unlink(missing_ok=True)
        return None
    for j in range(1, market.WALK + 7):
        c.path(FII_STATS.format(d - timedelta(days=j))).unlink(missing_ok=True)
    return stats and {"date": day, "source": url, "kinds": stats}


def _part(c, url, d):
    """A participant-wise file's parsed rows for day d, or None (not published or not readable); Offline when refused."""
    try:
        data = market._bytes(c, url.format(d), is_participant)
        return data and parse_participants(data.decode("utf-8-sig", "replace"))[1]
    except ValueError:
        return None


def participants(c, today=None):
    """{error, date, previous, source, previous_source, volume_source, rows}: who holds what in index and stock futures
    and index options on the latest trading day (market.walk), with the change since the trading day before."""
    d, data = market.walk(c, PART_OI, is_participant, today, "participant-wise open interest file", drop=(PART_VOL,))
    try:
        day, oi = parse_participants(data.decode("utf-8-sig", "replace"))
    except ValueError as e:
        c.path(PART_OI.format(d)).unlink(missing_ok=True)
        raise sources.Offline(str(e)) from None
    prev = p = None
    try:  # the trading day before, for the change; NSE refusing just leaves the change out
        for k in range(1, market.WALK + 1):  # ponytail: a holiday in between is asked for (a 404) on each call; rare
            p = d - timedelta(days=k)
            if p.weekday() < 5 and (prev := _part(c, PART_OI, p)) is not None:
                break
    except sources.Offline:
        pass
    keep = p if prev else d
    for j in range(1, market.WALK + 7):  # walk keeps the OI files (drop=PART_VOL): only this day and the one before stay
        c.path(PART_OI.format(keep - timedelta(days=j))).unlink(missing_ok=True)
    try:
        vol = _part(c, PART_VOL, d)
    except sources.Offline:
        vol = None
    return {"error": None, "date": day, "previous": prev and p.isoformat(), "source": PART_OI.format(d),
            "previous_source": prev and PART_OI.format(p), "volume_source": vol and PART_VOL.format(d),
            "rows": positions(oi, prev, vol, prev and p.isoformat()), "fii_stats": fii_stats(c, d)}
