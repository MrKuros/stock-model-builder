"""Quick look: one listed Indian company at a glance, before (or without) building a model. Rules only, no AI. A plain
dict; each part carries its own error or note, so one source failing leaves the rest.

Where each part comes from:
- Price, day change, 52-week range and the dividends paid: Yahoo Finance's daily chart (yahoo.chart). On the app on
  your computer and on the hosted site alike.
- Revenue and net profit by year, P/E and P/B: Yahoo's annual statements (yahoo.headline, the last four or five
  years). P/E is today's price over the last reported year's net profit per share; P/B the same over book value
  (shareholders' equity) per share. Their range is the same ratio on every trading day since the first of those years
  applied (bands.bands: a year's figures count from 60 days after its year end, when its results are out).
- Size group and NSE industry: NSE's published lists of the Nifty 50, Next 50, Midcap 150, Smallcap 250 and Microcap
  250 (together the Nifty Total Market, about 750 companies): small files on nsearchives.nseindia.in, kept a day.
- On your computer only (NSE's website data, read politely through sources.Client and cached): sector and industry
  from NSE's quote, promoter holding and pledge from the latest shareholding filing (shareholding.py), and the latest
  announcements. The hosted site reads only what the exchanges publish as files and feeds (sources.SITE_API False):
  announcements from their feeds of the last day or two, and links to the exchange for the rest.

Words used:
- P/E: price over earnings (net profit) per share. P/B: price over book value per share.
- Dividend yield: the dividends that went ex in the last 12 months, over today's price.
- Promoter: the founders or parent group that control the company. Pledge: promoter shares given to a lender as
  security for a loan."""
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from backend import bands, events, indices, shareholding, sources, yahoo

# NSE's size indices, largest first: together they are the Nifty Total Market, so a company is in one of them or none
SIZES = (("Nifty 50", "the 50 largest companies on NSE"), ("Nifty Next 50", "the next 50 largest, ranked 51 to 100"),
         ("Nifty Midcap 150", "mid-sized companies, ranked 101 to 250"), ("Nifty Smallcap 250", "small companies, ranked 251 to 500"),
         ("Nifty Microcap 250", "very small companies, ranked 501 to 750"))
FILINGS = 5  # latest announcements shown
YEARS = 5  # reported years shown
AGE = 15 * 60  # seconds a look is kept: a price is 15 minutes old at most, like NSE's quotes here (sources.PRICE_AGE)
KEEP = 200  # looks kept in memory; the oldest goes first
_kept, _lock = {}, threading.Lock()


def price(ch):
    """Today's price against the day before and its 52-week range (Yahoo's, else the closes of the last 365 days)."""
    p, prev = ch["price"], ch["prev_close"]
    since = (date.fromisoformat(ch["as_of"]) - timedelta(days=365)).isoformat()
    year = [c for d, c in zip(ch["dates"], ch["close"]) if d > since] or [p]
    lo, hi = ch["low52"] or min(year), ch["high52"] or max(year)
    return {"price": p, "as_of": ch["as_of"], "prev_close": prev, "change": p - prev if prev else None,
            "change_pct": p / prev - 1 if prev else None, "low52": lo, "high52": hi,
            "in_range": min(1.0, max(0.0, (p - lo) / (hi - lo))) if hi > lo else None, "source": "Yahoo Finance"}


def dividend(ch):
    """The last dividend (ex-date, Rs a share) and the yield: dividends that went ex in the last 12 months / price."""
    since = (date.fromisoformat(ch["as_of"]) - timedelta(days=365)).isoformat()
    year = [a for d, a in ch["dividends"] if d > since]
    last = ch["dividends"][-1] if ch["dividends"] else None
    return {"last": last and {"date": last[0], "amount": last[1]}, "ttm": sum(year), "count": len(year),
            "yield": sum(year) / ch["price"] if ch["price"] else None, "since": ch["dates"][0], "source": "Yahoo Finance"}


def valuation(ch, rows):
    """P/E and P/B today and their range over the reported years in `rows` (yahoo.headline): median, the 5th to 95th
    percentile, and where today sits (0..1). A loss or negative book value has no ratio (None)."""
    hist = [{"pat": r["pat"], "share_cap": 0.0, "reserves": r["equity"]} for r in rows]
    shares = [r["shares"] for r in rows]
    now = next((s for s in reversed(shares) if s), None)
    b = bands.bands({"dates": ch["dates"], "close": ch["close"]}, hist, [r["year_end"] for r in rows], shares, now, lender=True)
    if b.get("error"):
        return {"error": "Not enough reported years inside the price history to place today’s P/E."}
    out = {"error": None, "from": max(b["years"][0]["from"], ch["dates"][0]), "source": "Yahoo Finance (prices and annual statements)"}
    for k in ("pe", "pb"):
        m = b["multiples"][k]
        out[k] = {"now": m["current"], "year": m["years"][-1] if m["years"] else None, "median": m["median"],
                  "low": m["p5"], "high": m["p95"], "percentile": m["percentile"]}
    return out


def figures(rows):
    """The last YEARS reported years: revenue and net profit, Rs crore."""
    return [{"year": f"FY{r['year_end'][:4]}", "end": r["year_end"], "revenue": r["revenue"], "pat": r["pat"]} for r in rows[-YEARS:]]


def size(c, sym, isin=None):
    """Which of NSE's size indices lists the company, with NSE's industry for it; none of them: not in the Total
    Market. Largest first, stopping at the first that lists it."""
    for name, what in SIZES:
        rows = indices._list(c, indices.list_file(name)[1])
        hit = next((r for r in rows if r["symbol"] == sym or (isin and r["isin"] == isin)), None)
        if hit:
            return {"index": name, "what": what, "industry": hit["industry"] or None, "error": None}
    return {"index": None, "what": None, "industry": None, "error": None}


def holding(c, sym):
    """Promoter holding and pledge from the latest shareholding filing (local app); on the hosted site a note."""
    r = shareholding.history(c, sym, quarters=1, budget=15)
    if not r.get("published", True):
        return {"note": "Promoter holding is read from NSE’s shareholding filings in the app on your computer.", "links": r["links"]}
    latest = (r.get("snapshot") or {}).get("latest")
    if not latest:
        return {"error": r.get("error") or "NSE lists no shareholding filing for it.", "links": r["links"]}
    return {"date": latest["date"], "promoter": latest["promoter"], "pledge": latest["pledge"],
            "source": r["snapshot"]["source"], "error": None, "links": r["links"]}


def filings(c, sym, name, bse=None, today=None):
    """The latest announcements, newest first, each linked to its filing. On your computer from NSE's list (the same
    request, and cache, as the Events page); on the hosted site from the exchanges' published feeds."""
    today = today or datetime.now(events.IST).replace(tzinfo=None)
    if not sources.SITE_API:
        got = events.fetch(c, sym, today=today, bse=bse, name=name)["announcements"]
        return {"rows": got["rows"][:FILINGS], "error": got["error"], "links": events.links(sym, "announcements"),
                "note": "From the exchanges’ feeds of the last day or two. Every filing is on the exchange."}
    d, _ = c.json(f"{sources.NSE}/api/corporate-announcements?index=equities&symbol={urllib.parse.quote(sym)}"
                  f"&from_date={events._back(today, events.NEWS_YEARS):%d-%m-%Y}&to_date={today:%d-%m-%Y}")
    return {"rows": events.announcements(d)[:FILINGS], "error": None, "links": events.links(sym, "announcements")}


def _part(f, *a):
    """f(*a), or {"error": why} in plain words when a source fails; a page the hosted site doesn't read is a note."""
    try:
        return f(*a)
    except sources.NotPublished as e:
        return {"note": str(e), "error": None}
    except (yahoo.Unavailable, sources.Offline, ValueError) as e:
        return {"error": str(e)}


def look(nse, bse, s, today=None, clock=time.monotonic):
    """The quick look for a listing: s is an NSE symbol (TCS), a BSE scrip code (500325) or a Yahoo ticker (TCS.NS).
    ValueError when it can't be a ticker. Kept AGE seconds per listing (and per kind of site)."""
    s = (s or "").strip().upper().removesuffix(".NS")
    ticker = yahoo.symbol(s)
    if not ticker:
        raise ValueError("Type an NSE symbol (TCS), a BSE scrip code (500325) or a Yahoo ticker (TCS.NS).")
    code = s if sources.is_code(s) else None
    sym = None if code or "." in s else s  # the NSE symbol, for NSE's files and pages
    key = (ticker, sources.SITE_API)
    with _lock:
        hit = _kept.get(key)
    if hit and clock() - hit[0] < AGE:
        return hit[1]
    nse_only = {"note": "Read for companies listed on NSE."}
    with ThreadPoolExecutor(6) as pool:  # Yahoo, NSE's site and NSE's archive answer side by side
        f_ch = pool.submit(_part, yahoo.chart, ticker)
        f_rows = pool.submit(_part, yahoo.headline, ticker)
        f_quote = pool.submit(_part, sources.bse_quote, bse, code) if code else pool.submit(_part, sources.quote, nse, sym) \
            if sym and sources.SITE_API else None  # the hosted site doesn't read the exchanges' quote data
        f_held = pool.submit(_part, holding, nse, sym) if sym else None
        f_size = pool.submit(_part, size, nse, sym) if sym else None
        # the hosted site matches the exchanges' feeds by the company's name, which comes with the price
        f_news = pool.submit(lambda: _part(filings, nse, sym, f_ch.result().get("name"), bse, today)) if sym else None
        ch, rows = f_ch.result(), f_rows.result()
        q = f_quote.result() if f_quote else {}
        g = f_size.result() if f_size else nse_only
        out = {"symbol": s, "ticker": ticker, "nse": sym, "bse": code, "site_api": sources.SITE_API,
               "name": q.get("name") or ch.get("name") or s, "at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "holding": f_held.result() if f_held else nse_only, "filings": f_news.result() if f_news else {"rows": [], **nse_only},
               "nse_page": sym and f"{sources.NSE}/get-quotes/equity?symbol={urllib.parse.quote(sym)}", "index": g,
               "profile": {"sector": q.get("sector") or g.get("industry"), "industry": q.get("basic_industry") or q.get("industry"),
                           "listed": (d := sources._date(q.get("listed"), "%d-%b-%Y %H:%M:%S")) and d.date().isoformat(),
                           "error": q.get("error")}}
    if "error" in ch:
        out.update(price={"error": ch["error"]}, dividend={"error": ch["error"]}, valuation={"error": ch["error"]}, market_cap=None)
    else:
        out.update(price=price(ch), dividend=dividend(ch))
        out["valuation"] = rows if "error" in rows else valuation(ch, rows)
        shares = q.get("shares") or (None if "error" in rows else next((r["shares"] for r in reversed(rows) if r["shares"]), None))
        out["market_cap"] = shares and ch["price"] * shares  # Rs crore: crore shares x Rs
    out["figures"] = rows if "error" in rows else {"years": figures(rows), "error": None, "source": "Yahoo Finance (annual statements)"}
    if "error" not in ch:  # a failed price is asked again next time, not kept
        with _lock:
            _kept[key] = (clock(), out)
            while len(_kept) > KEEP:
                _kept.pop(next(iter(_kept)))
    return out
