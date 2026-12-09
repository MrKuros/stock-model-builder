"""Market data from Yahoo Finance's public chart and search endpoints (no key, no cookie): daily prices with the
Nifty 50 beside them, the last price and the 52-week range. Rules only. A plain, honest client: its own user agent,
an allow-listed host, small timeouts and a size cap; nothing is logged in to and no token is used. When Yahoo
doesn't answer, callers say so and the price CSV upload still works."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
UA = "stock-model-lab/1.0 (+https://github.com/MrKuros/stock-model-lab)"
INDEX = "^NSEI"  # Nifty 50
SYMBOL = re.compile(r"\^?[A-Z0-9&\-]{1,20}(\.(NS|BO))?")
TIMEOUT = 12
CAP = 4_000_000  # bytes per answer
RANGES = ("1y", "2y", "5y", "10y")


class Unavailable(Exception):
    """Yahoo didn't answer usefully; the message says what to do instead."""


def _get(path, params):
    last = None
    for host in HOSTS:  # the second host is a mirror: tried once when the first fails
        url = f"{host}{path}?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"}),
                                        timeout=TIMEOUT) as r:
                data = r.read(CAP + 1)
            if len(data) > CAP:
                raise Unavailable("Yahoo's answer was too large.")
            return json.loads(data)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = e
    if isinstance(last, urllib.error.HTTPError) and last.code == 404:
        raise Unavailable("Yahoo doesn't know that ticker.")
    raise Unavailable("Yahoo Finance didn't answer. Try again, or upload a CSV of daily prices.")


def symbol(s):
    """A Yahoo ticker from what was typed: 'tcs' -> 'TCS.NS', '500325' -> '500325.BO'; None if it can't be one."""
    s = (s or "").strip().upper()
    if re.fullmatch(r"\d{6}", s):
        return s + ".BO"
    if s and "." not in s and not s.startswith("^"):
        s += ".NS"
    return s if SYMBOL.fullmatch(s) else None


def search(q):
    """Indian listings matching a name or ticker: [{symbol, name, exchange, industry}], NSE first."""
    q = (q or "").strip()[:60]
    if not q:
        return []
    d = _get("/v1/finance/search", {"q": q, "quotesCount": 10, "newsCount": 0, "listsCount": 0})
    out = [{"symbol": x["symbol"], "name": x.get("longname") or x.get("shortname") or x["symbol"],
            "exchange": "NSE" if x["symbol"].endswith(".NS") else "BSE", "industry": x.get("industry")}
           for x in d.get("quotes") or [] if x.get("quoteType") == "EQUITY" and str(x.get("symbol", "")).endswith((".NS", ".BO"))]
    if not out:
        out = _as_ticker(q)
    nse = {x["symbol"][:-3] for x in out if x["exchange"] == "NSE"}
    out = [x for x in out if x["exchange"] == "NSE" or x["symbol"][:-3] not in nse]  # the BSE copy of an NSE listing adds nothing
    return sorted(out, key=lambda x: x["exchange"] != "NSE")


def _as_ticker(q):
    """Yahoo's search misses short tickers people type ("M&M", "L&T", "LT"): try the text as an NSE ticker, as typed and
    without "&", and take the name from its price data."""
    t = re.sub(r"\s+", "", q.upper())
    if not re.fullmatch(r"[A-Z0-9&-]{1,20}", t):
        return []
    for cand in dict.fromkeys((t, t.replace("&", ""))):
        try:
            meta = ((_get(f"/v8/finance/chart/{urllib.parse.quote(cand + '.NS')}", {"range": "5d", "interval": "1d"}).get("chart") or {})
                    .get("result") or [None])[0]["meta"]
        except (Unavailable, TypeError, KeyError, IndexError):
            continue
        return [{"symbol": cand + ".NS", "name": meta.get("longName") or meta.get("shortName") or cand, "exchange": "NSE", "industry": None}]
    return []


def _chart(sym, rng, raw=False):
    d = _get(f"/v8/finance/chart/{urllib.parse.quote(sym)}", {"range": rng, "interval": "1d", "events": "div,split"})
    res = ((d.get("chart") or {}).get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise Unavailable(f"Yahoo has no daily prices for {sym}.")
    meta, q = res["meta"], res["indicators"]
    off = meta.get("gmtoffset") or 0
    # adjusted for splits and dividends, so returns across them are real; the raw close where Yahoo gives no adjusted one.
    # raw=True: the close adjusted for splits and bonuses only, as valuation bands and price returns read it
    adj = (not raw and (q.get("adjclose") or [{}])[0].get("adjclose")) or q["quote"][0]["close"]
    days, vols = {}, {}
    for t, c, v in zip(res["timestamp"], adj, q["quote"][0].get("volume") or [None] * len(adj)):
        if c is not None and c > 0:  # Yahoo leaves holidays and halts as null
            d = datetime.fromtimestamp(t + off, timezone.utc).date().isoformat()
            days[d], vols[d] = float(c), float(v) if v else None  # shares traded that day (technicals: traded value)
    if not days:  # every close null (a suspended or newly listed stock): no last price, no series
        raise Unavailable(f"Yahoo has no daily prices for {sym}.")
    divs = sorted((datetime.fromtimestamp(int(x["date"]) + off, timezone.utc).date().isoformat(), float(x["amount"]))
                  for x in ((res.get("events") or {}).get("dividends") or {}).values() if x.get("date") and x.get("amount"))
    return {**meta, "dividends": divs}, days, vols  # dividends: (ex-date, Rs a share, split-adjusted), oldest first


def history(sym, rng="5y", raw=False):
    """Daily adjusted closes with the Nifty on the same dates (risk.parse_csv's shape), plus price, 52-week range.
    raw=True: closes adjusted for splits and bonuses but not dividends (_chart)."""
    if rng not in RANGES:
        raise ValueError("range")
    meta, days, vols = _chart(sym, rng, raw)
    if meta.get("currency") not in (None, "INR"):
        raise Unavailable(f"{sym} is quoted in {meta['currency']}, not rupees.")
    try:
        index = _chart(INDEX, rng)[1]
    except Unavailable:
        index = {}  # no beta then; the rest still works
    dates = sorted(days)
    t = meta.get("regularMarketTime")
    return {"symbol": meta.get("symbol") or sym, "name": meta.get("longName") or meta.get("shortName"),
            "dates": dates, "close": [days[x] for x in dates], "index": [index.get(x) for x in dates],
            "volume": [vols.get(x) for x in dates],
            "price": meta.get("regularMarketPrice"), "low52": meta.get("fiftyTwoWeekLow"), "high52": meta.get("fiftyTwoWeekHigh"),
            "as_of": datetime.fromtimestamp(t + (meta.get("gmtoffset") or 0), timezone.utc).date().isoformat() if t else dates[-1],
            "source": "Yahoo Finance"}


def quote(sym, currency="INR"):
    """{symbol, name, price, as_of} from the chart's header (five days, so it is one small answer). currency: what the
    price must be quoted in (USD for a US company, sec.py)."""
    meta, days, _ = _chart(sym, "5d")
    if meta.get("currency") not in (None, currency):
        raise Unavailable(f"{sym} is quoted in {meta['currency']}, not {'rupees' if currency == 'INR' else currency}.")
    return {"symbol": meta.get("symbol") or sym, "name": meta.get("longName") or meta.get("shortName") or sym,
            "price": meta.get("regularMarketPrice") or days[max(days)], "as_of": max(days)}


def chart(sym, rng="5y"):
    """One chart answer for a quick look: closes adjusted for splits and bonuses (not dividends), the last price and
    the close of the trading day before it, the 52-week range and the dividends paid [(ex-date, Rs a share)]."""
    meta, days, _ = _chart(sym, rng, raw=True)
    if meta.get("currency") not in (None, "INR"):
        raise Unavailable(f"{sym} is quoted in {meta['currency']}, not rupees.")
    dates = sorted(days)
    t = meta.get("regularMarketTime")
    as_of = datetime.fromtimestamp(t + (meta.get("gmtoffset") or 0), timezone.utc).date().isoformat() if t else dates[-1]
    return {"symbol": meta.get("symbol") or sym, "name": meta.get("longName") or meta.get("shortName") or sym,
            "price": meta.get("regularMarketPrice") or days[dates[-1]], "as_of": as_of,
            "prev_close": next((days[d] for d in reversed(dates) if d < as_of), None),
            "low52": meta.get("fiftyTwoWeekLow"), "high52": meta.get("fiftyTwoWeekHigh"),
            "dates": dates, "close": [days[d] for d in dates], "dividends": meta["dividends"]}


def similar(sym):
    """Tickers Yahoo shows beside this one ("people also watch"): a starting point, not a peer set."""
    d = _get(f"/v6/finance/recommendationsbysymbol/{urllib.parse.quote(sym)}", {})
    res = ((d.get("finance") or {}).get("result") or [{}])[0]
    return [x["symbol"] for x in res.get("recommendedSymbols") or [] if str(x.get("symbol", "")).endswith((".NS", ".BO"))]


# Yahoo's annual lines -> this model's (Rs crore). EBITDA is operating income + depreciation: like the statements this
# app reads (sales - operating expenses), it leaves other income out; Yahoo's own EBITDA line includes it.
LINES = {"revenue": "TotalRevenue", "op_income": "OperatingIncome", "dep": "ReconciledDepreciation", "interest": "InterestExpense",
         "pbt": "PretaxIncome", "tax": "TaxProvision", "pat": "NetIncomeCommonStockholders", "equity": "CommonStockEquity",
         "total_debt": "TotalDebt", "lease": "LongTermCapitalLeaseObligation", "cash": "CashAndCashEquivalents",
         "investments": "OtherShortTermInvestments", "total_assets": "TotalAssets", "cfo": "OperatingCashFlow",
         "shares": "OrdinarySharesNumber"}
NEED = ("revenue", "op_income", "dep", "pbt", "tax", "pat", "equity", "total_assets")


def _annual(sym, lines, now=None):
    """{year end: {line: Rs crore (shares: crore)}} from Yahoo's annual statements. Unavailable when not in rupees."""
    """{year end: {line: value}} for Yahoo's annual `lines` (TotalRevenue...), Rs crore (and crore shares).
    Unavailable when the statements aren't in rupees."""
    now = int(now or datetime.now(timezone.utc).timestamp())
    lines = list(lines) + ["OperatingRevenue"] * ("TotalRevenue" in lines)
    d = _get(f"/ws/fundamentals-timeseries/v1/finance/timeseries/{urllib.parse.quote(sym)}",
             {"type": ",".join("annual" + v for v in lines), "period1": 1262304000, "period2": now})
    by, currencies = {}, set()
    for r in (d.get("timeseries") or {}).get("result") or []:
        t = r["meta"]["type"][0]
        for x in r.get(t) or []:
            if x and x.get("asOfDate") and x.get("reportedValue") and x["reportedValue"].get("raw") is not None:
                if t != "annualOrdinarySharesNumber":
                    currencies.add(x.get("currencyCode") or "INR")
                by.setdefault(x["asOfDate"], {})[t.removeprefix("annual")] = x["reportedValue"]["raw"] / 1e7
    if currencies - {"INR"}:  # Infosys: statements in USD on Yahoo, its price in rupees; mixing them is off ~83x
        raise Unavailable(f"Yahoo gives {sym}'s statements in {', '.join(sorted(currencies - {'INR'}))}, not rupees: compare it from uploaded statements.")
    for v in by.values():  # since Dec 2026 Yahoo sends Indian companies' revenue only as OperatingRevenue (revenue from operations)
        if v.get("TotalRevenue") is None and v.get("OperatingRevenue") is not None:
            v["TotalRevenue"] = v["OperatingRevenue"]
    return by


HEADLINE = {"revenue": "TotalRevenue", "pat": "NetIncomeCommonStockholders", "equity": "CommonStockEquity", "shares": "OrdinarySharesNumber"}


def headline(sym, now=None):
    """A few lines per reported year for any company, banks too (fundamentals() needs lines a bank's accounts don't
    have): [{year_end, revenue, pat, equity, shares}] oldest first, Rs crore and crore shares (Yahoo restates past
    share counts for splits and bonuses). A year without net profit is left out; a zero share count is a missing one."""
    rows = [{"year_end": end, **{k: v.get(line) for k, line in HEADLINE.items()}}
            for end, v in sorted(_annual(sym, HEADLINE.values(), now).items()) if v.get("NetIncomeCommonStockholders") is not None]
    for r in rows:
        r["shares"] = r["shares"] or None
    if not rows:
        raise Unavailable(f"Yahoo has no annual statements for {sym}.")
    return rows


def fundamentals(sym, now=None):
    """The last four or so reported years as model rows (oldest first): [{year_end, revenue, ebitda, pbt, tax, pat,
    interest, share_cap, reserves, borrowings, lease, cash, investments, total_assets, cfo, shares}], Rs crore and crore
    shares. A year missing a line in NEED is left out; optional lines (debt, cash, investments, interest) read as 0."""
    by = _annual(sym, LINES.values(), now)
    rows = []
    for end in sorted(by):
        y = {k: by[end].get(v) for k, v in LINES.items()}
        if any(y[k] is None for k in NEED):
            continue
        lease = y["lease"] or 0.0
        rows.append({"year_end": end, "revenue": y["revenue"], "ebitda": y["op_income"] + y["dep"], "dep": y["dep"],
                     "interest": y["interest"] or 0.0, "pbt": y["pbt"], "tax": y["tax"], "pat": y["pat"],
                     "share_cap": 0.0, "reserves": y["equity"],
                     "borrowings": max(0.0, (y["total_debt"] or 0.0) - lease), "lease": lease,  # Yahoo's total debt includes leases
                     "cash": y["cash"] or 0.0, "investments": y["investments"] or 0.0, "total_assets": y["total_assets"],
                     "cfo": y["cfo"], "shares": y["shares"] or None})  # a zero count is a missing one
    if not rows:
        raise Unavailable(f"Yahoo has no annual statements for {sym}.")
    return rows


# A whole model's lines (statements()), by Yahoo's names, read into the reviewed import's keys
# (server.FinancialImportRequest). Checked against the filed (XBRL) figures of several companies (tests/test_listed.py).
STATEMENTS = ("TotalRevenue", "OperatingIncome", "ReconciledDepreciation", "InterestExpense", "PretaxIncome", "TaxProvision",
              "NetIncomeCommonStockholders", "CashDividendsPaid", "CommonStock", "CapitalStock", "CommonStockEquity", "TotalDebt",
              "TotalAssets", "NetPPE", "GoodwillAndOtherIntangibleAssets", "ConstructionInProgress", "OtherShortTermInvestments",
              "InvestmentinFinancialAssets", "LongTermEquityInvestment", "AccountsReceivable", "Inventory",
              "CashAndCashEquivalents", "OperatingCashFlow", "InvestingCashFlow", "FinancingCashFlow", "OrdinarySharesNumber")
INVESTMENTS = ("OtherShortTermInvestments", "InvestmentinFinancialAssets", "LongTermEquityInvestment")
CORE = ("TotalRevenue", "OperatingIncome", "ReconciledDepreciation", "PretaxIncome", "TaxProvision",
        "NetIncomeCommonStockholders", "CommonStockEquity", "TotalAssets")  # a year without one of these is left out
ZERO = {"InterestExpense": "finance costs", "CashDividendsPaid": "dividends paid", "TotalDebt": "borrowings",
        "ConstructionInProgress": "capital work in progress", "AccountsReceivable": "receivables", "Inventory": "inventory",
        "CashAndCashEquivalents": "cash"}  # a line Yahoo doesn't list for a year reads as 0, and the build says so


def statement_rows(by):
    """{year end: {line: Rs crore}} (_annual) -> {dates, rows, zero, shares}: the years with every CORE line, oldest
    first, as the reviewed import's rows; `zero` names the ZERO lines read as 0; `shares` is the last year's count
    (crore). The rules: other income is what PBT has beyond operating profit (PBT + finance costs - operating income),
    so EBITDA is operating income + depreciation; net block is property, plant and equipment plus intangibles, less
    capital work in progress (Yahoo's PP&E includes it); investments are the INVESTMENTS lines (short-term,
    long-term financial, equity stakes); borrowings include lease liabilities; reserves are equity less share capital."""
    dates, rows, zero = [], [], set()
    for end in sorted(by):
        y = by[end]
        if any(y.get(k) is None for k in CORE):
            continue

        def z(k):
            if y.get(k) is None:
                zero.add(ZERO[k])
            return y.get(k) or 0.0
        cap, cwip = y.get("CommonStock") or y.get("CapitalStock") or 0.0, z("ConstructionInProgress")
        block = (y.get("NetPPE") or 0.0) + (y.get("GoodwillAndOtherIntangibleAssets") or 0.0)
        dates.append(end)
        rows.append({"revenue": y["TotalRevenue"], "other_income": y["PretaxIncome"] + z("InterestExpense") - y["OperatingIncome"],
                     "dep": y["ReconciledDepreciation"], "interest": z("InterestExpense"), "pbt": y["PretaxIncome"],
                     "tax": y["TaxProvision"], "pat": y["NetIncomeCommonStockholders"], "dividend": abs(z("CashDividendsPaid")),
                     "share_cap": cap, "reserves": y["CommonStockEquity"] - cap, "borrowings": z("TotalDebt"),
                     "total_liab": y["TotalAssets"], "total_assets": y["TotalAssets"],
                     # ponytail: a PP&E smaller than the work in progress can't include it: then the two are kept apart
                     "net_block": block - cwip if block > cwip else block, "cwip": cwip,
                     "investments": sum(y.get(k) or 0.0 for k in INVESTMENTS),
                     "receivables": z("AccountsReceivable"), "inventory": z("Inventory"), "cash": z("CashAndCashEquivalents"),
                     "cfo": y.get("OperatingCashFlow"), "cfi": y.get("InvestingCashFlow"), "cff": y.get("FinancingCashFlow")})
    return {"dates": dates, "rows": rows, "zero": sorted(zero), "shares": (by[dates[-1]].get("OrdinarySharesNumber") or None) if dates else None}


def statements(sym, now=None):
    """statement_rows for a ticker; Unavailable when no year has every CORE line (a bank, NBFC or insurer reports
    other lines)."""
    out = statement_rows(_annual(sym, STATEMENTS, now))
    if not out["dates"]:
        raise Unavailable(f"Yahoo has no full annual statements for {sym}.")
    return out


if __name__ == "__main__":  # offline self-check of the parsing; LIVE=1 also asks Yahoo
    import os
    assert symbol("tcs") == "TCS.NS" and symbol("500325") == "500325.BO" and symbol("M&M") == "M&M.NS"
    assert symbol("^NSEI") == "^NSEI" and symbol("a b") is None and symbol("") is None
    fake = {"chart": {"result": [{"meta": {"symbol": "X.NS", "currency": "INR", "gmtoffset": 19800, "regularMarketPrice": 101.0,
                                           "fiftyTwoWeekLow": 80.0, "fiftyTwoWeekHigh": 120.0, "regularMarketTime": 1700000000},
                                  "timestamp": [1699848000, 1699934400, 1700020800],
                                  "indicators": {"quote": [{"close": [100.0, None, 102.0]}], "adjclose": [{"adjclose": [99.0, None, 101.0]}]}}]}}
    real = _get
    _get = lambda path, params: fake  # noqa: E731
    h = history("X.NS", "1y")
    assert h["close"] == [99.0, 101.0] and len(h["dates"]) == 2 and h["index"] == [99.0, 101.0], h  # fake index = same chart
    assert h["volume"] == [None, None], "no volume in the answer: none"
    assert h["low52"] == 80.0 and h["price"] == 101.0 and h["dates"][0] == "2023-11-13", h
    assert history("X.NS", "10y", raw=True)["close"] == [100.0, 102.0], "raw: the split-adjusted close, not the dividend-adjusted one"
    ts = lambda t, v: {"meta": {"type": ["annual" + t]}, "annual" + t: [{"asOfDate": "2025-03-31", "reportedValue": {"raw": v * 1e7}}]}  # noqa: E731
    vals = {"TotalRevenue": 1000, "OperatingIncome": 150, "ReconciledDepreciation": 50, "PretaxIncome": 160, "TaxProvision": 40,
            "NetIncomeCommonStockholders": 115, "CommonStockEquity": 800, "TotalDebt": 300, "LongTermCapitalLeaseObligation": 20,
            "TotalAssets": 1500, "OperatingCashFlow": 170, "OrdinarySharesNumber": 10}
    _get = lambda path, params: {"timeseries": {"result": [ts(t, v) for t, v in vals.items()]}}  # noqa: E731
    f = fundamentals("X.NS", 1800000000)
    assert len(f) == 1 and f[0]["ebitda"] == 200 and f[0]["borrowings"] == 280 and f[0]["lease"] == 20 and f[0]["cash"] == 0.0, f
    usd = {"timeseries": {"result": [dict(ts(t, v), **{"annual" + t: [{"asOfDate": "2025-03-31", "currencyCode": "USD", "reportedValue": {"raw": v}}]}) for t, v in vals.items()]}}
    _get = lambda path, params: usd  # noqa: E731
    try:
        fundamentals("X.NS", 1800000000)
        raise AssertionError("statements in USD must be refused")
    except Unavailable as e:
        assert "USD" in str(e)
    _get = lambda path, params: {"timeseries": {"result": [ts(t, v) for t, v in vals.items()]}}  # noqa: E731
    vals.pop("PretaxIncome")
    try:
        fundamentals("X.NS", 1800000000)
        raise AssertionError("a year without PBT must be left out")
    except Unavailable:
        pass
    vals.update(PretaxIncome=160, OrdinarySharesNumber=0)
    vals["OperatingRevenue"] = vals.pop("TotalRevenue")
    assert fundamentals("X.NS", 1800000000)[0]["revenue"] == 1000, "revenue from operations stands in when Yahoo has no total revenue"
    vals["TotalRevenue"] = vals.pop("OperatingRevenue")
    nodate = {"meta": {"type": ["annualTotalRevenue"]}, "annualTotalRevenue": [{"reportedValue": {"raw": 5}}]}
    _get = lambda path, params: {"timeseries": {"result": [ts(t, v) for t, v in vals.items()] + [nodate]}}  # noqa: E731
    assert fundamentals("X.NS", 1800000000)[0]["shares"] is None, "a zero share count is missing; a point without a date is skipped"
    halted = json.loads(json.dumps(fake))
    halted["chart"]["result"][0]["indicators"] = {"quote": [{"close": [None] * 3}]}
    _get = lambda path, params: halted  # noqa: E731
    for f in (lambda: quote("X.NS"), lambda: history("X.NS", "1y")):
        try:
            f()
            raise AssertionError("no closes at all must be Unavailable, not an empty series or a max() error")
        except Unavailable:
            pass
    _get = real
    if os.environ.get("LIVE") == "1":
        f = fundamentals("ASIANPAINT.NS")
        assert len(f) >= 3 and 20000 < f[-1]["revenue"] < 60000 and f[-1]["ebitda"] < f[-1]["pbt"] + f[-1]["interest"] + f[-1]["dep"] + 1, f[-1]
        h = history("RELIANCE.NS", "1y")
        assert len(h["close"]) > 200 and sum(x is not None for x in h["index"]) > 200 and h["low52"] < h["price"] * 2, h["price"]
        assert search("asian paints")[0]["symbol"] == "ASIANPAINT.NS"
        print("live OK", h["price"], h["low52"], h["high52"], len(h["close"]))
    print("OK yahoo")
