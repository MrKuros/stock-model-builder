"""Indices: NSE's index levels and valuations, read by rules from the one file NSE publishes each trading day
(nsearchives.nseindia.in/content/indices/ind_close_all_DDMMYYYY.csv, about 18 KB, every Nifty index: open, high, low,
close, change, volume, turnover, P/E, P/B and dividend yield). No file on a weekend or a holiday: the reader walks back
to the last day that has one.

Latest: today's file, else the last trading day's. History: one file per month end (the last trading day of the month)
for up to ten years, plus the latest; a few files a request (BUDGET seconds), each one kept in the cache, so the page
asks again to finish. Where today's P/E sits in the index's own range uses bands.stats, the same as a company's bands.

An index's P/E is NSE's: the combined market value of its companies over their combined profit for the last four
quarters. P/B the same over book value; dividend yield is the last year's dividends over market value. Plain dicts;
parse(), group() and match() need no network.

Members: which companies are in which index, from NSE's published list of each index's companies
(nsearchives.nseindia.in/content/indices/ind_<name>list.csv, a few KB each, LISTS below), read when a page asks and
kept a day."""
import csv
import io
import re
import time
from datetime import date, datetime, timedelta, timezone

from backend import bands, market, sources

URL = "https://nsearchives.nseindia.in/content/indices/ind_close_all_{:%d%m%Y}.csv"
WALK = 7  # calendar days back to look for a file (a weekend and a holiday or two)
YEARS = (1, 3, 5, 10)  # history windows offered
BUDGET = 25  # seconds of downloading per request; what was fetched stays cached and the page asks again
HOSTED_AGE = 24 * 3600  # the hosted site keeps a file a day in its temporary folder; the app on your computer keeps it
MIN_POINTS = 12  # fewer month ends than this: no statistics (too short a history to place today in)
LATEST_AGE = 30 * 60  # seconds the latest trading day found is trusted before today's file is looked for again
IST = timezone(timedelta(hours=5, minutes=30))
KEYS = ("pe", "pb", "dy")

# group key, label; group() puts each index in one by rules on its name
GROUPS = [("broad", "Broad market"), ("sectoral", "Sectoral"), ("thematic", "Thematic"), ("strategy", "Strategy"),
          ("other", "Volatility, bonds and derivatives")]
BROAD = {"nifty 50", "nifty next 50", "nifty 100", "nifty 200", "nifty 500", "nifty next 100", "nifty 1000",
         "nifty total market", "nifty midcap 50", "nifty midcap 100", "nifty midcap 150", "nifty midcap select",
         "nifty smallcap 50", "nifty smallcap 100", "nifty smallcap 250", "nifty smallcap 500", "nifty microcap 250",
         "nifty largemidcap 250", "nifty midsmallcap 400", "nifty midsmallcap400 50:50", "nifty500 multicap 50:25:25",
         "nifty500 largemidsmall equal-cap weighted", "nifty sme emerge"}
SECTORAL = {"nifty auto", "nifty bank", "nifty private bank", "nifty psu bank", "nifty financial services",
            "nifty financial services 25/50", "nifty financial services ex-bank", "nifty midsmall financial services",
            "nifty fmcg", "nifty it", "nifty midsmall it & telecom", "nifty media", "nifty metal", "nifty pharma",
            "nifty healthcare index", "nifty midsmall healthcare", "nifty realty", "nifty consumer durables",
            "nifty oil & gas", "nifty chemicals", "nifty cement", "nifty capital goods", "nifty power",
            "nifty telecommunications", "nifty construction", "nifty insurance", "nifty energy"}
OTHER = re.compile(r"g-sec|bharat bond|rate index|vix|futures|arbitrage|inverse|leverage|dividend points|usd$", re.I)
STRATEGY = re.compile(r"alpha|quality|value|low[- ]volatility|momentum|equal|dividend|high beta|liquid 15|multifactor|"
                      r"growth (sectors )?\d|flexicap|shariah", re.I)

# a company's NSE industry (or, failing that, its sector) -> the sectoral indices that fit, the first one NSE
# publishes wins; neither matches: the Nifty 500
BY_INDUSTRY = {
    "banks": ["Nifty Bank"],
    "finance": ["Nifty Financial Services Ex-Bank", "Nifty Financial Services"],
    "insurance": ["Nifty Insurance", "Nifty Financial Services"],
    "capital markets": ["Nifty Capital Markets", "Nifty Financial Services"],
    "financial technology (fintech)": ["Nifty Financial Services"],
    "it - software": ["Nifty IT"], "it - services": ["Nifty IT"], "it - hardware": ["Nifty IT"],
    "automobiles": ["Nifty Auto"], "auto components": ["Nifty Auto"],
    "agricultural, commercial & construction vehicles": ["Nifty Auto"],
    "diversified fmcg": ["Nifty FMCG"], "food products": ["Nifty FMCG"], "personal products": ["Nifty FMCG"],
    "household products": ["Nifty FMCG"], "beverages": ["Nifty FMCG"], "cigarettes & tobacco products": ["Nifty FMCG"],
    "agricultural food & other products": ["Nifty FMCG"],
    "pharmaceuticals & biotechnology": ["Nifty Pharma"],
    "healthcare services": ["Nifty Healthcare Index"], "healthcare equipment & supplies": ["Nifty Healthcare Index"],
    "ferrous metals": ["Nifty Metal"], "non - ferrous metals": ["Nifty Metal"], "diversified metals": ["Nifty Metal"],
    "minerals & mining": ["Nifty Metal"], "metals & minerals trading": ["Nifty Metal"],
    "petroleum products": ["Nifty Oil & Gas"], "oil": ["Nifty Oil & Gas"], "gas": ["Nifty Oil & Gas"],
    "consumable fuels": ["Nifty Energy"], "power": ["Nifty Power", "Nifty Energy"],
    "realty": ["Nifty Realty"], "cement & cement products": ["Nifty Cement", "Nifty Commodities"],
    "consumer durables": ["Nifty Consumer Durables"],
    "media": ["Nifty Media"], "entertainment": ["Nifty Media"], "printing & publication": ["Nifty Media"],
    "telecom - services": ["Nifty Telecommunications"], "telecom - equipment & accessories": ["Nifty Telecommunications"],
    "chemicals & petrochemicals": ["Nifty Chemicals", "Nifty Commodities"],
    "fertilizers & agrochemicals": ["Nifty Chemicals", "Nifty Commodities"],
    "construction": ["Nifty Construction", "Nifty Infrastructure"],
    "aerospace & defense": ["Nifty India Defence"],
    "electrical equipment": ["Nifty Capital Goods"], "industrial manufacturing": ["Nifty Capital Goods"],
    "industrial products": ["Nifty Capital Goods"],
    "retailing": ["Nifty Retail", "Nifty India Consumption"], "leisure services": ["Nifty India Tourism"],
    "transport services": ["Nifty Transportation & Logistics"], "transport infrastructure": ["Nifty Transportation & Logistics"],
}
BY_SECTOR = {
    "financial services": ["Nifty Financial Services"], "information technology": ["Nifty IT"],
    "fast moving consumer goods": ["Nifty FMCG"], "automobile and auto components": ["Nifty Auto"],
    "healthcare": ["Nifty Healthcare Index"], "oil gas & consumable fuels": ["Nifty Oil & Gas", "Nifty Energy"],
    "metals & mining": ["Nifty Metal"], "realty": ["Nifty Realty"], "media entertainment & publication": ["Nifty Media"],
    "consumer durables": ["Nifty Consumer Durables"], "capital goods": ["Nifty Capital Goods"],
    "chemicals": ["Nifty Chemicals"], "power": ["Nifty Power", "Nifty Energy"],
    "telecommunication": ["Nifty Telecommunications"], "construction": ["Nifty Construction", "Nifty Infrastructure"],
    "construction materials": ["Nifty Cement", "Nifty Commodities"], "consumer services": ["Nifty Consumer Services"],
    "services": ["Nifty Services Sector"],
}
BENCHMARK, FALLBACK = "Nifty 50", "Nifty 500"


def key(name):
    """An index name as the files' names are compared: lower case, single spaces ("NIFTY Midcap 100" = "Nifty Midcap 100")."""
    return " ".join((name or "").split()).lower()


def group(name):
    """broad, sectoral, thematic, strategy or other (volatility, bonds, futures: no P/E), by rules on the name."""
    k = key(name)
    if OTHER.search(k):
        return "other"
    if k in BROAD:
        return "broad"
    if k in SECTORAL:
        return "sectoral"
    return "strategy" if STRATEGY.search(k) else "thematic"


def _num(v):
    s = (v or "").strip()
    try:
        return float(s)
    except ValueError:
        return None  # "-": NSE gives no figure (no P/E for a bond index, or a loss)


def _day(v):
    try:
        return datetime.strptime((v or "").strip(), "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


def is_file(data):
    """Is this NSE's daily indices file (not a block page)?"""
    return data.lstrip(b"\xef\xbb\xbf").lstrip().startswith(b"Index Name")


def parse(text):
    """The daily file -> [{name, group, date, open, high, low, close, change, change_pct, volume, turnover, pe, pb,
    dy}], in the file's order. change_pct and dy are fractions (0.0133 = 1.33%); turnover in Rs crore."""
    out = []
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿")), skipinitialspace=True):
        name = " ".join((r.get("Index Name") or "").split())
        if not name:
            continue
        pct, dy = _num(r.get("Change(%)")), _num(r.get("Div Yield"))
        pe, pb = _num(r.get("P/E")), _num(r.get("P/B"))
        out.append({"name": name, "group": group(name), "date": _day(r.get("Index Date")),
                    "open": _num(r.get("Open Index Value")), "high": _num(r.get("High Index Value")),
                    "low": _num(r.get("Low Index Value")), "close": _num(r.get("Closing Index Value")),
                    "change": _num(r.get("Points Change")), "change_pct": None if pct is None else round(pct / 100, 6),
                    "volume": _num(r.get("Volume")), "turnover": _num(r.get("Turnover (Rs. Cr.)")),
                    "pe": pe if pe and pe > 0 else None, "pb": pb if pb and pb > 0 else None,
                    "dy": None if dy is None or dy < 0 else round(dy / 100, 6)})
    return out


def match(rows, industry=None, sector=None):
    """The sectoral index for a company's NSE industry (else its sector) among the indices in `rows`: {name, why}.
    Neither matches, or the index isn't in today's file: the Nifty 500, the broad market."""
    have = {key(r["name"]): r["name"] for r in rows}
    for field, value, table in (("industry", industry, BY_INDUSTRY), ("sector", sector, BY_SECTOR)):
        for name in table.get(key(value), []):
            if key(name) in have:
                return {"name": have[key(name)], "why": f"NSE {field}: {value}"}
    why = (f"no sectoral index fits its NSE {'industry' if industry else 'sector'} ({industry or sector})"
           if industry or sector else "no NSE industry on record")
    return {"name": have.get(key(FALLBACK), FALLBACK), "why": f"The broad market: {why}"}


# ---------- fetching: one polite client (sources.Client), each dated file cached ----------

def _age():
    return None if sources.SITE_API else HOSTED_AGE  # a dated file never changes: kept for good on your computer


def day(c, d, cached=False):
    """The file for date d, parsed, or None (no file: a weekend, a holiday, or today's not out yet). cached=True
    never goes online (None when it isn't kept)."""
    try:
        data, _ = c.get(URL.format(d), max_age=_age(), check=is_file, cached=cached)
    except sources.NotFound:
        return None
    except sources.Offline:
        if cached:
            return None
        raise
    if not is_file(data):
        c.path(URL.format(d)).unlink(missing_ok=True)  # a block page cached before pages were checked
        raise sources.Offline("NSE sent a page instead of its indices file. Try again in a minute.")
    return parse(data.decode("utf-8-sig", "replace")) or None


def on_or_before(c, d, days=WALK, floor=None):
    """(date, rows) for the last trading day with a file on or before d, looking `days` back and never before
    `floor`; (None, None) when there's none. Once NSE refuses, only files already kept are looked at (no more
    requests), and the refusal is raised if none is."""
    refused = None
    for k in range(days):
        x = d - timedelta(days=k)
        if floor and x < floor:
            break
        if x.weekday() > 4:
            continue
        try:
            rows = day(c, x, cached=refused is not None)
        except sources.Offline as e:
            refused = e
            continue
        if rows:
            return x, rows
    if refused:
        raise refused
    return None, None


_latest = {}  # cache folder -> (time checked, date): today's file isn't asked for again within LATEST_AGE


def latest(c, today=None):
    """(date, rows) of the latest file NSE has published; Offline when there's none in WALK days."""
    today = today or datetime.now(IST).date()
    seen = _latest.get(c.cache)
    if seen and time.time() - seen[0] < LATEST_AGE and seen[1] <= today:
        rows = day(c, seen[1])
        if rows:
            return seen[1], rows
    d, rows = on_or_before(c, today)
    if not rows:
        raise sources.Offline(f"NSE has published no indices file in the last {WALK} days.")
    _latest[c.cache] = (time.time(), d)
    return d, rows


def snapshot(c, company=None, today=None):
    """Every index on the latest trading day, with the groups; for a company ({industry, sector}, NSE's), the index
    it is compared with (match) and the Nifty 50 as `benchmark`."""
    d, rows = latest(c, today)
    out = {"date": d.isoformat(), "source": URL.format(d), "groups": [{"key": k, "label": v} for k, v in GROUPS],
           "indices": rows}
    if company is not None:
        out["match"] = match(rows, company.get("industry"), company.get("sector")) | {"benchmark": BENCHMARK}
    return out


def month_ends(d, years):
    """The last calendar day of each month before d's month, `years` years back, newest first."""
    out, x = [], d.replace(day=1)
    for _ in range(years * 12):
        x -= timedelta(days=1)
        out.append(x)
        x = x.replace(day=1)
    return out


def history(c, name, years=5, today=None, budget=BUDGET):
    """An index's level, P/E, P/B and dividend yield at each month end (its last trading day) over `years`, and the
    latest day; statistics of each over the window and where today sits (bands.stats). Stops after `budget` seconds
    of downloading with complete False (the files read stay cached: ask again to go on); NSE refusing stops it too,
    with the reason in `error`."""
    d, rows = latest(c, today)
    k = key(name)
    now = next((r for r in rows if key(r["name"]) == k), None)
    if not now:
        raise ValueError(f"NSE's file of {d:%d %b %Y} has no index named {name}.")
    points, missing, error, complete = [now], [], None, True
    start = time.monotonic()
    for e in month_ends(d, years):
        if time.monotonic() - start > budget:
            complete = False
            break
        try:
            on, got = on_or_before(c, e, floor=e.replace(day=1))
        except sources.Offline as x:
            error, complete = str(x), False
            break
        r = next((r for r in got or [] if key(r["name"]) == k), None)
        if r:
            points.append(r | {"date": r["date"] or on.isoformat()})
        else:
            missing.append(e.isoformat()[:7])  # no file that month end, or the index didn't exist yet
    points.reverse()  # oldest first
    out = {"name": now["name"], "group": now["group"], "years": years, "date": d.isoformat(), "source": URL.format(d),
           "complete": complete, "error": error, "read": len(points), "months": years * 12, "missing": missing,
           "dates": [p["date"] for p in points], "close": [p["close"] for p in points], "stats": {}}
    for m in KEYS:
        vals = [p[m] for p in points]
        out[m] = vals
        xs = [v for v in vals if v is not None]
        st = {"current": now[m], "points": len(xs)}
        st |= bands.stats(xs, now[m]) if len(xs) >= MIN_POINTS else dict.fromkeys(
            ("median", "mean", "sd", "min", "max", "p5", "p95", "percentile"))
        out["stats"][m] = st
    return out


# ---------- members: which companies are in which index, from NSE's published list of each index ----------
# nsearchives.nseindia.in/content/indices/ind_<name>list.csv: Company Name, Industry, Symbol, Series, ISIN Code, one
# row a company; a few KB each. NSE changes the lists twice a year (March and September) and when a company leaves.

LIST_URL = "https://nsearchives.nseindia.in/content/indices/{}"
LIST_AGE = 24 * 3600  # a list is read again after a day, on your computer and online
TOTAL = "Nifty Total Market"  # the Nifty 500 and the Microcap 250: a company not in it is in none of the others
# index name (as in the daily file), its list's file; each one checked to be NSE's CSV (Dec 2026). Shown in this order.
LISTS = [
    ("Nifty 50", "ind_nifty50list.csv"), ("Nifty Next 50", "ind_niftynext50list.csv"), ("Nifty 100", "ind_nifty100list.csv"),
    ("Nifty 200", "ind_nifty200list.csv"), ("Nifty 500", "ind_nifty500list.csv"), ("Nifty Midcap 50", "ind_niftymidcap50list.csv"),
    ("Nifty Midcap 100", "ind_niftymidcap100list.csv"), ("Nifty Midcap 150", "ind_niftymidcap150list.csv"),
    ("Nifty Smallcap 50", "ind_niftysmallcap50list.csv"), ("Nifty Smallcap 100", "ind_niftysmallcap100list.csv"),
    ("Nifty Smallcap 250", "ind_niftysmallcap250list.csv"), ("Nifty Microcap 250", "ind_niftymicrocap250_list.csv"),
    ("Nifty LargeMidcap 250", "ind_niftylargemidcap250list.csv"), ("Nifty MidSmallcap 400", "ind_niftymidsmallcap400list.csv"),
    (TOTAL, "ind_niftytotalmarket_list.csv"),
    ("Nifty Auto", "ind_niftyautolist.csv"), ("Nifty Bank", "ind_niftybanklist.csv"), ("Nifty Private Bank", "ind_nifty_privatebanklist.csv"),
    ("Nifty PSU Bank", "ind_niftypsubanklist.csv"), ("Nifty Financial Services", "ind_niftyfinancelist.csv"),
    ("Nifty Financial Services 25/50", "ind_niftyfinancialservices25_50list.csv"),
    ("Nifty Financial Services Ex-Bank", "ind_niftyfinancialservicesexbank_list.csv"), ("Nifty IT", "ind_niftyitlist.csv"),
    ("Nifty FMCG", "ind_niftyfmcglist.csv"), ("Nifty Pharma", "ind_niftypharmalist.csv"),
    ("Nifty Healthcare Index", "ind_niftyhealthcarelist.csv"), ("Nifty Metal", "ind_niftymetallist.csv"),
    ("Nifty Realty", "ind_niftyrealtylist.csv"), ("Nifty Energy", "ind_niftyenergylist.csv"), ("Nifty Oil & Gas", "ind_niftyoilgaslist.csv"),
    ("Nifty Media", "ind_niftymedialist.csv"), ("Nifty Consumer Durables", "ind_niftyconsumerdurableslist.csv"),
    ("Nifty Infrastructure", "ind_niftyinfralist.csv"), ("Nifty Commodities", "ind_niftycommoditieslist.csv"),
    ("Nifty India Consumption", "ind_niftyconsumptionlist.csv"), ("Nifty PSE", "ind_niftypselist.csv"), ("Nifty CPSE", "ind_niftycpselist.csv"),
    ("Nifty MNC", "ind_niftymnclist.csv"), ("Nifty India Defence", "ind_niftyindiadefence_list.csv"),
]


is_list = market.is_sector_list  # one of NSE's index lists, not a block page


def parse_list(text):
    """An index list -> [{name, industry, symbol, series, isin}], in the file's order (A to Z by name)."""
    return [{"name": (r.get("Company Name") or "").strip(), "industry": (r.get("Industry") or "").strip(), "symbol": s,
             "series": (r.get("Series") or "").strip(), "isin": (r.get("ISIN Code") or "").strip().upper()}
            for r in csv.DictReader(io.StringIO(text.lstrip("﻿")), skipinitialspace=True)
            if (s := (r.get("Symbol") or "").strip().upper())]


def list_file(name):
    """(name as listed here, file) for an index whose list is read, or None."""
    return next(((n, f) for n, f in LISTS if key(n) == key(name)), None)


def _list(c, file, cached=False):
    """One index's list, parsed. Offline when NSE refuses (or sends a page) and nothing is kept."""
    url = LIST_URL.format(file)
    data, _ = c.get(url, max_age=LIST_AGE, check=is_list, cached=cached)
    if not is_list(data):
        c.path(url).unlink(missing_ok=True)  # a block page cached before pages were checked
        raise sources.Offline("NSE sent a page instead of its index list. Try again in a minute.")
    return parse_list(data.decode("utf-8-sig", "replace"))


def constituents(c, name):
    """The companies in one index: {name, group, source, rows}. ValueError for an index whose list isn't read."""
    hit = list_file(name)
    if not hit:
        raise ValueError(f"No list of companies is read for the index {name}.")
    return {"name": hit[0], "group": group(hit[0]), "source": LIST_URL.format(hit[1]), "rows": _list(c, hit[1])}


def members(c, companies, budget=BUDGET):
    """The lists each company is in. Companies are NSE symbols or ISINs (an ISIN still matches after a symbol
    changes). {indices: [{name, group, source}], members: {company in capitals: [index names, in LISTS order]},
    read, total, complete, error}. The Total Market list is read first: a company not in it is in none of the
    others, so when none of them is, nothing more is read. Stops after `budget` seconds of downloading with complete
    False (what was read stays cached: ask again to go on). Once NSE refuses, only lists already kept are read, and
    the reason is in `error`."""
    found = {x.strip().upper(): [] for x in companies if x and x.strip()}
    start, read, error, complete = time.monotonic(), 0, None, True
    for n, f in sorted(LISTS, key=lambda x: x[0] != TOTAL):
        if time.monotonic() - start > budget:
            complete = False
            break
        try:
            rows = _list(c, f, cached=error is not None)
        except sources.Offline as e:
            error, complete = error or str(e), False
            continue
        read += 1
        for r in rows:
            for x in {r["symbol"], r["isin"]}:
                if x in found:
                    found[x].append(n)
        if n == TOTAL and not any(found.values()):
            break  # in none of the broad market: no other list can have them
    rank = {n: i for i, (n, _) in enumerate(LISTS)}
    return {"indices": [{"name": n, "group": group(n), "source": LIST_URL.format(f)} for n, f in LISTS],
            "members": {x: sorted(v, key=rank.get) for x, v in found.items()},
            "read": read, "total": len(LISTS), "complete": complete, "error": error}
