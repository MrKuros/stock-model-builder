"""Insiders & deals: who is buying and selling the shares of the companies in your library, by rules (no AI).

Words used:
- PIT: SEBI's Prohibition of Insider Trading rules. A company's promoters, directors, key staff and their families must
  report each trade in its shares within days. NSE lists these reports per company.
- SAST: SEBI's Substantial Acquisition of Shares and Takeovers rules. Anyone whose holding crosses 5% must say so, and
  then report each further change of 2% or more (Regulation 29). Crossing 25% means an open offer to the other owners.
- Pledge: shares given to a lender as security for a loan. If the loan isn't repaid the lender can sell them
  ("invoke" the pledge), so many pledged promoter shares can mean selling pressure later.
- Bulk deal: one client trading more than 0.5% of a company's shares in a day, in the normal market. Block deal: one
  large trade (Rs 10 crore or more) in a separate 15-minute window. NSE publishes both lists after each day.

Where the data comes from:
- On your computer (sources.SITE_API on): NSE's insider-trade and SAST lists per company, the same ones the Events &
  disclosures page reads, kept in the same cache (events.pit_url, events.sast_url). This page only reads what is kept;
  "Refresh all" (refresh()) asks NSE for each library company in turn, one request a second, skipping lists still fresh.
- Everywhere, the hosted site too: NSE's published files of today's bulk and block deals, and today's filings that
  mention a PIT, SAST or pledge disclosure in NSE's and BSE's announcement feeds (RSS / XML). Fetched when the page
  opens, kept 15 minutes, each row linked to the original. The hosted site never asks NSE's data service.

Pure functions on plain dicts; the network is only in refresh() and today(), through the polite client passed in."""
import re
from datetime import timedelta

from backend import events, feeds, sources

WINDOWS = {"3m": 91, "6m": 182, "12m": 365}  # days back for net promoter buying
CROSS = (5.0, 10.0, 25.0)  # SAST levels: 5% must be disclosed, 10% is a large holder, 25% triggers an open offer
CROSS_DAYS = 2 * 365  # crossings shown from the last two years
FELL_DAYS, FELL_BEFORE = 182, 91  # promoter market buys in the last 6 months, against the price 3 months before the first
TOP = 15  # rows in each "biggest trades" list
KEEP_DAYS = 30  # a kept PIT list is looked for under the URLs of the last 30 days (its URL carries the day asked)
TRIES = 3  # NSE refusing this many companies in a row stops a refresh: it is blocking for now


def _pledge(kind):
    """'created', 'released' or 'invoked' for a PIT row's transaction type naming a pledge; None for any other."""
    t = (kind or "").lower()
    if re.search(r"revo|releas|discharg|clos", t) and re.search(r"pledge|encumb|revo", t):
        return "released"
    if re.search(r"invo", t):
        return "invoked"
    if re.search(r"pledge|encumb", t):
        return "created"
    return None


def _promoter(r):
    return "promoter" in (r.get("category") or "").lower()


def _day(r):
    return r.get("to") or r.get("reported") or ""


def _side(r):
    t = (r.get("type") or "").lower()
    return t if t in ("buy", "sell") else None


def shares_out(pit, sast):
    """The company's total shares, worked out from the filings themselves: a holding and its % of all shares give the
    total (52,700,369 shares = 38.42% -> 137.2 million). From the newest filing (the count changes with buybacks and
    new issues), its largest holding of 1% or more (the % has two decimals, so a big holding gives the most exact
    count); None when no filing has both."""
    est = [(_day(r), r["after_pct"], r["after"] * 100 / r["after_pct"]) for r in [*pit, *sast]
           if (r.get("after") or 0) > 0 and (r.get("after_pct") or 0) >= 1]
    return max(est)[2] if est else None


def net(pit, today, days, shares=None):
    """Net promoter buying in the last `days` (events.promoter_summary: buys less sells, Rs) and the net shares as %
    of all shares (pct, None without the share count)."""
    s = events.promoter_summary(pit, today, days)
    s["pct"] = s["shares_net"] / shares * 100 if shares else None
    return s


def fell(pit, today, series=None):
    """Promoters bought in the market while the price fell: their market purchases in the last 6 months, and the
    price change over that time. With the daily prices saved with the model: the close on the last buy against the
    close 3 months before the first ("prices"). Without them: the price paid on the last buying day against the first
    ("paid"; needs two buying days). Returns {bought (Rs), shares, first, last, change, basis} when the price fell,
    else None."""
    since = (today - timedelta(days=FELL_DAYS)).date().isoformat()
    buys = [r for r in pit if _promoter(r) and _side(r) == "buy" and "market" in (r.get("mode") or "").lower()
            and since <= _day(r) <= today.date().isoformat() and r.get("quantity") and r.get("value")]
    if not buys:
        return None
    first, last = min(_day(r) for r in buys), max(_day(r) for r in buys)
    change, basis = None, None
    if series and series.get("dates"):
        on = lambda d: next((c for x, c in zip(reversed(series["dates"]), reversed(series["close"])) if str(x)[:10] <= d), None)  # noqa: E731
        start = (events._date(first, "%Y-%m-%d") - timedelta(days=FELL_BEFORE)).date().isoformat()
        a, b = on(start), on(last)
        if a and b:
            change, basis = b / a - 1, "prices"
    if change is None and first != last:
        paid = lambda d: sum(r["value"] for r in buys if _day(r) == d) / sum(r["quantity"] for r in buys if _day(r) == d)  # noqa: E731
        change, basis = paid(last) / paid(first) - 1, "paid"
    if change is None or change >= 0:
        return None
    return {"bought": sum(r["value"] for r in buys), "shares": sum(r["quantity"] for r in buys), "first": first,
            "last": last, "change": change, "basis": basis, "trades": len(buys)}


def crossings(sast, today):
    """SAST filings whose holding crossed 5%, 10% or 25% (either way) in the last two years: [{..row, level, up}]."""
    since = (today - timedelta(days=CROSS_DAYS)).date().isoformat()
    out = []
    for r in sast:
        b, a = r.get("before_pct"), r.get("after_pct")
        if b is None or a is None or not since <= _day(r) <= today.date().isoformat():
            continue
        for level in CROSS:
            if min(a, b) < level <= max(a, b):
                out.append({**r, "level": level, "up": a > b})
    return out


def company(pit, sast, today, series=None):
    """One company's reading: {shares, net: {3m, 6m, 12m}, fell, pledges, crossings}. pit, sast: events.insider() and
    events.sast() rows."""
    shares = shares_out(pit, sast)
    year = (today - timedelta(days=365)).date().isoformat()
    pledges = [{**r, "pledge": k} for r in pit if (k := _pledge(r.get("type"))) and year <= _day(r) <= today.date().isoformat()]
    return {"shares": shares, "net": {k: net(pit, today, d, shares) for k, d in WINDOWS.items()},
            "fell": fell(pit, today, series), "pledges": pledges, "crossings": crossings(sast, today)}


def brief(pit, sast, today):
    """The few numbers Screens and the alerts read, kept small for the library list: net promoter buying over 3, 6 and
    12 months (Rs and % of all shares) and the promoters' market purchases of the last 90 days."""
    c = company(pit, sast, today)
    since = (today - timedelta(days=90)).date().isoformat()
    out = {f"net_{k}": v["net"] for k, v in c["net"].items()} | {f"pct_{k}": v["pct"] for k, v in c["net"].items()}
    out["buys"] = [{k: r[k] for k in ("person", "quantity", "value", "to", "url")} for r in pit
                   if _promoter(r) and _side(r) == "buy" and "market" in (r.get("mode") or "").lower() and _day(r) >= since]
    return out


# ---------- today's published files and feeds (on the hosted site too) ----------

# Words, not regulation numbers alone: Regulations 29 and 31 of the listing rules (LODR) are board-meeting notices and
# shareholding patterns. Regulation 31 of the takeover rules is the pledge (encumbrance) disclosure.
SAST_WORDS = r"substantial acquisition|takeover|\bsast\b"
FILING = [("pledge", re.compile(rf"encumb|pledge|regulation\s*31\b.*(?:{SAST_WORDS})", re.I | re.S)),
          ("sast", re.compile(SAST_WORDS, re.I)),
          ("pit", re.compile(r"insider trading|\bpit\b", re.I))]
NOT_A_TRADE = re.compile(r"trading window", re.I)  # a trading-window closure names the PIT rules but reports no trade


def filing_kinds(a):
    """Which disclosures a feed item mentions: ['pledge', 'sast', 'pit'] in that order, [] for none."""
    words = f"{a.get('subject') or ''} {a.get('text') or ''}"
    return [] if NOT_A_TRADE.search(words) else [k for k, rx in FILING if rx.search(words)]


def repeats(deals):
    """Bulk and block deal clients seen in two or more of the companies: [{client, symbols, deals, value_cr}], the
    most companies first. Names are matched without case, punctuation or "Limited"."""
    by = {}
    for d in deals:
        if d.get("client"):
            by.setdefault(feeds._name(d["client"]), []).append(d)
    out = [{"client": ds[0]["client"], "symbols": sorted({d["symbol"] for d in ds}), "deals": ds,
            "value_cr": round(sum(d["value_cr"] for d in ds), 2)} for ds in by.values()]
    out = [x for x in out if len(x["symbols"]) >= 2]
    return sorted(out, key=lambda x: (-len(x["symbols"]), -x["value_cr"]))


def today(nse, bse, companies):
    """Today's bulk and block deals in the companies, and today's filings mentioning PIT, SAST or pledge disclosures
    (the announcement feeds, and NSE's own PIT, Regulation 29 and Regulation 31 feeds): (deals, filings, problems). Published files and feeds only, so the hosted site reads these too."""
    ours, syms = feeds.matcher(companies)
    problems, deals, filings = [], [], []
    for kind, url in feeds.DEALS.items():
        got, why = feeds._get(nse, url, feeds.deals, kind)
        problems += [why] if why else []
        deals += [d for d in got if (d["symbol"] or "").upper() in syms]
    for url, parse, c in ((feeds.NSE_RSS, feeds.nse_announcements, nse), (feeds.BSE_RSS, feeds.bse_announcements, bse)):
        got, why = feeds._get(c, url, parse)
        problems += [why] if why else []
        filings += [{**a, "kinds": k} for a in got if ours(a) and (k := filing_kinds(a))]
    for kind, url in feeds.DISCLOSURES.items():
        got, why = feeds._get(nse, url, feeds.nse_disclosures, kind)
        problems += [why] if why else []
        filings += [a for a in got if ours(a)]
    filings.sort(key=lambda a: a["published"] or "", reverse=True)
    return sorted(deals, key=lambda d: -d["value_cr"]), filings, list(dict.fromkeys(problems))


# ---------- reading the kept lists, and the refresh walk (the app on your computer only) ----------

def kept(c, sym, today):
    """(PIT rows, SAST rows, when NSE answered as ISO or None) from the cache only, never online: the newest PIT list
    kept in the last KEEP_DAYS days (the Events page's or a refresh's) and the SAST list. ([], [], None) when neither
    was read yet."""
    pit = sast = at = None
    for k in range(KEEP_DAYS):
        try:
            d, age = c.json(events.pit_url(sym, today - timedelta(days=k)), cached=True)
        except sources.Offline:
            continue
        pit, at = events.insider(d.get("data") if isinstance(d, dict) else d), events._at(age)
        break
    try:
        d, age = c.json(events.sast_url(sym), cached=True)
        sast, at = events.sast(d.get("data") if isinstance(d, dict) else d), at or events._at(age)
    except sources.Offline:
        pass
    return pit or [], sast or [], at if pit is not None or sast is not None else None


def refresh(c, symbols, today):
    """Ask NSE for each symbol's PIT and SAST lists, in turn, through the polite client (one request a second; a list
    asked within sources.LIST_AGE comes from the cache, no request). Yields {step}, {failed: {symbol, text}}, then
    {done, checked, asked, missed, stopped}. Closing the generator stops it after the request in hand; TRIES refusals
    in a row stop it too (NSE is blocking for now)."""
    checked = asked = missed = run = 0
    stopped = False
    for i, sym in enumerate(symbols):
        yield {"step": f"Reading insider trades and SAST disclosures from NSE: {sym} ({i + 1} of {len(symbols)})…"}
        try:
            fresh = True
            for url in (events.pit_url(sym, today), events.sast_url(sym)):
                _, age = c.json(url, stale=False)  # a refusal is a miss, never an old copy passed off as new
                fresh = fresh and age > 0
            checked, asked, run = checked + 1, asked + (not fresh), 0
        except sources.Offline as e:
            missed, run = missed + 1, run + 1
            yield {"failed": {"symbol": sym, "text": str(e)}}
            if run >= TRIES:
                stopped = True
                break
    yield {"done": True, "checked": checked, "asked": asked, "missed": missed, "stopped": stopped,
           "left": len(symbols) - checked - missed}


# ---------- the page ----------

def view(cos, today, deals=(), filings=()):
    """The Insiders & deals page from each company's reading. cos: [{symbol, name, slug, pit, sast, at, series?,
    holding?}] (pit, sast: events rows, [] when not read). -> {companies, buys, sells, fell, pledges, crossings,
    deals, repeats, filings}; every trade row carries its company's symbol, name and slug and its filing's url."""
    rows, trades, fells, pledges, crosses = [], [], [], [], []
    year = (today - timedelta(days=365)).date().isoformat()
    for co in cos:
        who = {k: co.get(k) for k in ("symbol", "name", "slug")}
        pit, sast = co.get("pit") or [], co.get("sast") or []
        c = company(pit, sast, today, co.get("series"))
        pc = lambda q: q / c["shares"] * 100 if c["shares"] and q is not None else None  # noqa: E731
        h = (co.get("holding") or {}).get("latest") or {}
        rows.append({**who, "read": co.get("at") is not None, "at": co.get("at"), "shares": c["shares"],
                     **{f"net_{k}": v["net"] for k, v in c["net"].items()}, **{f"pct_{k}": v["pct"] for k, v in c["net"].items()},
                     "trades_12m": c["net"]["12m"]["trades"], "pledged": h.get("pledge"),
                     "pledged_before": ((co.get("holding") or {}).get("previous") or {}).get("pledge")})
        trades += [{**who, **r, "pct": pc(r["quantity"])} for r in pit if _side(r) and r.get("value") and year <= _day(r) <= today.date().isoformat()]
        if c["fell"]:
            fells.append({**who, **c["fell"], "pct": pc(c["fell"]["shares"])})
        pledges += [{**who, **r, "pct": pc(r["quantity"])} for r in c["pledges"]]
        crosses += [{**who, **r} for r in c["crossings"]]
    big = lambda side: sorted((t for t in trades if _side(t) == side), key=lambda t: -t["value"])[:TOP]  # noqa: E731
    newest = lambda xs: sorted(xs, key=_day, reverse=True)  # noqa: E731
    deals = list(deals)
    return {"companies": sorted(rows, key=lambda r: -(r["net_12m"] or 0)), "buys": big("buy"), "sells": big("sell"),
            "fell": sorted(fells, key=lambda r: r["change"]), "pledges": newest(pledges), "crossings": newest(crosses),
            "deals": deals, "repeats": repeats(deals), "filings": list(filings), "windows": WINDOWS, "levels": CROSS}
