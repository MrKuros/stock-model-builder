"""Portfolio transactions: buys, sells, dividends, bonuses and splits, read into holdings, gains and returns. Rules
only, standard library only, no network (server.py fetches prices; this module reads what it is given).

- Holdings: each buy is a lot (a batch of shares bought together). A sell uses the oldest lots first: FIFO, "first
  in, first out", the order India's tax rules use for shares in a demat account. Its gain is realised (money made or
  lost on shares sold); what is still held carries an unrealised gain (on paper, at today's price).
- A bonus adds a new lot of free shares on the ex-date (cost nil, held from that date: India's tax rule). A split
  turns each lot into more shares at a lower cost each, keeping its buy date.
- An opening holding (symbol, quantity and average cost with no date) is a lot with no date: it counts in holdings and
  gains, but XIRR and the short- or long-term split need a date, so they leave it out and say so.
- XIRR: the yearly return that makes every rupee put in and taken out, on its own date, add up to today's value (the
  money-weighted return; what Excel's XIRR gives). The benchmark puts the same rupees into the Nifty 50 on the same
  dates (its closes: the price index, without dividends).
- Tax view: realised gains per financial year (April to March), short-term (held 12 months or less) or long-term,
  with the rates and exemption as of RULES["as_of"]. Information only, not tax advice.
- Broker CSVs: a tradebook is read by its header names (date, symbol, buy/sell, quantity, price, charges), so one
  reader covers Zerodha, Groww, Upstox, ICICI Direct, HDFC Securities and a typed list alike."""
import csv
import io
import math
import re
from bisect import bisect_right
from datetime import date, datetime, timedelta
from fractions import Fraction

TYPES = ("buy", "sell", "dividend", "bonus", "split")
ORDER = {"split": 0, "bonus": 0, "buy": 1, "sell": 2, "dividend": 3}  # same day: an ex-date applies to shares held before it
SYMBOL = re.compile(r"[A-Z0-9&-]{1,20}")
# Indian tax on listed shares (STT paid), as of the Union Budget of 23 July 2024. Sales before that date: 15% short,
# 10% long over Rs 1 lakh. Check the latest rules before relying on these.
RULES = {"as_of": "2024-07-23", "long_months": 12, "stcg_rate": 0.20, "ltcg_rate": 0.125, "ltcg_exempt": 125_000.0,
         "before": {"stcg_rate": 0.15, "ltcg_rate": 0.10, "ltcg_exempt": 100_000.0}}


def _d(x):
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def fy(d):
    """'FY2025-26' for 1 Apr 2025 to 31 Mar 2026."""
    y = d.year if d.month >= 4 else d.year - 1
    return f"FY{y}-{(y + 1) % 100:02d}"


def is_long(bought, sold):
    """Long-term: held more than 12 months (listed shares)."""
    try:
        year_on = bought.replace(year=bought.year + 1)
    except ValueError:  # 29 February
        year_on = bought.replace(year=bought.year + 1, day=28)
    return sold > year_on


def factor(t):
    """Shares after for each share before: a split of 5 for 1 is 5; a bonus of 1 for 1 is 2."""
    a, b = t["ratio"]
    return a / b if t["type"] == "split" else (a + b) / b


# ---------- the book: lots, realised gains, dividends ----------

def book(holdings, transactions):
    """holdings: opening positions [{symbol, qty, cost}] (no date); transactions: [{date, symbol, type, qty, price,
    charges, ratio}]. -> {positions {symbol: {qty, cost, lots}}, realised [...], dividends [...], flows {symbol:
    [(date, rupees)]}, problems [...]}. Rupees in flows: money put in is negative, money taken out positive."""
    lots, realised, dividends, flows, problems, opening = {}, [], [], {}, [], {}
    for h in holdings:
        s = h["symbol"]
        lots.setdefault(s, []).append({"date": None, "qty": h["qty"], "cost": h["qty"] * h["cost"]})
        flows.setdefault(s, [])
        opening[s] = opening.get(s, 0.0) + h["qty"] * h["cost"]
    for t in sorted(transactions, key=lambda t: (_d(t["date"]), ORDER[t["type"]])):
        s, d, kind = t["symbol"], _d(t["date"]), t["type"]
        held = lots.setdefault(s, [])
        f = flows.setdefault(s, [])
        if kind == "buy":
            cost = t["qty"] * t["price"] + t.get("charges", 0)
            held.append({"date": d, "qty": t["qty"], "cost": cost})
            f.append((d, -cost))
        elif kind == "sell":
            proceeds = t["qty"] * t["price"] - t.get("charges", 0)
            f.append((d, proceeds))
            left = t["qty"]
            while left > 1e-9 and held:
                lot = held[0]
                q = min(left, lot["qty"])
                cost = lot["cost"] * q / lot["qty"]
                get = proceeds * q / t["qty"]
                realised.append({"symbol": s, "bought": lot["date"] and lot["date"].isoformat(), "sold": d.isoformat(),
                                 "qty": q, "cost": cost, "proceeds": get, "gain": get - cost, "fy": fy(d),
                                 "term": None if lot["date"] is None else "long" if is_long(lot["date"], d) else "short"})
                lot["qty"] -= q
                lot["cost"] -= cost
                left -= q
                if lot["qty"] <= 1e-9:
                    held.pop(0)
            if left > 1e-9:
                get = proceeds * left / t["qty"]
                realised.append({"symbol": s, "bought": None, "sold": d.isoformat(), "qty": left, "cost": None,
                                 "proceeds": get, "gain": None, "fy": fy(d), "term": None})
                problems.append(f"{s}: the sale on {d:%d %b %Y} is {left:g} shares more than were held. Add the earlier "
                                "buys (or an opening holding), or its gain can't be worked out.")
        elif kind == "dividend":
            amount = t["qty"] * t["price"] - t.get("charges", 0)
            dividends.append({"symbol": s, "date": d.isoformat(), "amount": amount, "fy": fy(d)})
            f.append((d, amount))
        else:  # bonus or split
            k = factor(t)
            if kind == "split":
                for lot in held:
                    lot["qty"] *= k
            else:
                q = sum(lot["qty"] for lot in held) * (k - 1)
                if q > 0:
                    held.append({"date": d, "qty": q, "cost": 0.0})
    positions = {}
    for s, ls in lots.items():
        q = sum(lot["qty"] for lot in ls)
        c = sum(lot["cost"] for lot in ls)
        positions[s] = {"qty": q, "cost": c, "lots": [{**lot, "date": lot["date"] and lot["date"].isoformat()} for lot in ls]}
    return {"positions": positions, "realised": realised, "dividends": dividends, "flows": flows, "problems": problems,
            "opening": opening, "undated": list(opening)}


def holdings_of(b):
    """The holdings the rest of the portfolio values: [{symbol, qty, cost (average, Rs a share)}], order kept."""
    return [{"symbol": s, "qty": p["qty"], "cost": p["cost"] / p["qty"]} for s, p in b["positions"].items() if p["qty"] > 1e-9]


# ---------- XIRR ----------

def xirr(flows):
    """Yearly rate r with sum(amount / (1 + r) ** (days / 365)) = 0, as Excel's XIRR; None without both money in and
    out, or when no rate between -99.99% and 1,000,000% fits."""
    flows = [(_d(d), a) for d, a in flows if a]
    if not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)
    ts = [((d - t0).days / 365.0, a) for d, a in flows]

    def npv(r):
        return sum(a / (1 + r) ** t for t, a in ts)
    lo, hi = -0.9999, 1.0
    while npv(hi) * npv(lo) > 0 and hi < 1e4:
        hi *= 4
    if npv(hi) * npv(lo) > 0:
        return None
    for _ in range(200):  # bisection: slow but never lost; 200 halvings is far below a rupee
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


# ---------- returns ----------

class Closes:
    """A daily series ({date: close}) asked for the last close on or before a day."""

    def __init__(self, days):
        self.dates = sorted(_d(d) for d in days)
        self.close = [days[d] if d in days else days[d.isoformat()] for d in self.dates] if days else []

    def on(self, d):
        i = bisect_right(self.dates, _d(d)) - 1
        return self.close[i] if i >= 0 else None


def bench(flows, nifty, today):
    """The same rupees in the Nifty 50 on the same dates: (value today, XIRR); (None, None) when a date is before the
    Nifty history given."""
    if not flows or not nifty or not nifty.dates or min(d for d, _ in flows) < nifty.dates[0]:
        return None, None
    units = sum(-a / nifty.on(d) for d, a in flows)
    value = units * nifty.on(today)
    return value, xirr(flows + [(today, value)])


def returns(b, prices, today=None, nifty=None):
    """Per symbol and in total: invested now (cost of shares held), value, unrealised and realised gain, dividends
    (all and last 12 months, and yield on cost), absolute return, XIRR and, with `nifty` (a Closes), the same money in
    the Nifty 50. prices: {symbol: Rs a share or None}."""
    today = _d(today or date.today())
    year_ago = today - timedelta(days=365)
    rows, all_flows, all_ok = [], [], True
    for s, p in b["positions"].items():
        price = prices.get(s)
        value = p["qty"] * price if price and p["qty"] > 1e-9 else (0.0 if p["qty"] <= 1e-9 else None)
        real = [r for r in b["realised"] if r["symbol"] == s]
        divs = [x for x in b["dividends"] if x["symbol"] == s]
        flows = b["flows"].get(s, [])
        put_in = -sum(a for _, a in flows if a < 0) + b["opening"].get(s, 0.0)
        taken = sum(a for _, a in flows if a > 0)
        div12 = sum(x["amount"] for x in divs if _d(x["date"]) > year_ago)
        why = ("an opening holding has no buy date" if s in b["undated"] else
               "an unmatched sale" if any(r["cost"] is None for r in real) else
               "no price today" if value is None else None)
        ok = why is None
        all_ok &= ok
        x = xirr(flows + [(today, value)]) if ok else None
        bv, bx = bench(flows, nifty, today) if ok and nifty else (None, None)
        if ok:
            all_flows += flows
        rows.append({"symbol": s, "qty": p["qty"], "invested": p["cost"], "value": value,
                     "unrealised": value - p["cost"] if value is not None and p["qty"] > 1e-9 else None,
                     "realised": sum(r["gain"] for r in real if r["gain"] is not None),
                     "dividends": sum(x["amount"] for x in divs), "dividends_12m": div12,
                     "yield_on_cost": div12 / p["cost"] if p["cost"] > 0 and div12 else None,
                     "put_in": put_in, "taken_out": taken,
                     "absolute": (value + taken - put_in) / put_in if value is not None and put_in > 0 else None,
                     "xirr": x, "why": why, "bench_value": bv, "bench_xirr": bx})
    priced = all(r["value"] is not None for r in rows)  # a total value only when every holding has a price
    value = sum(r["value"] for r in rows) if priced else None
    put_in, taken = sum(r["put_in"] for r in rows), sum(r["taken_out"] for r in rows)
    tv, tx = bench(all_flows, nifty, today) if all_ok and nifty else (None, None)
    held_cost = sum(r["invested"] for r in rows if r["qty"] > 1e-9)
    div12 = sum(r["dividends_12m"] for r in rows)
    total = {"value": value, "invested": held_cost,
             "unrealised": sum(r["unrealised"] or 0 for r in rows) if priced else None,
             "realised": sum(r["realised"] for r in rows),
             "dividends": sum(r["dividends"] for r in rows), "dividends_12m": div12,
             "yield_on_cost": div12 / held_cost if held_cost > 0 and div12 else None,
             "put_in": put_in, "taken_out": taken,
             "absolute": (value + taken - put_in) / put_in if priced and put_in > 0 else None,
             "xirr": xirr(all_flows + [(today, value)]) if all_ok and all_flows else None,
             "why": None if all_ok else ", ".join(f"{r['symbol']} ({r['why']})" for r in rows if r["why"]),
             "bench_value": tv, "bench_xirr": tx}
    return {"rows": rows, "total": total}


def tax(b):
    """Realised gains per financial year, short and long term, with an estimate on RULES: short-term losses set off
    first against short-term gains, then long-term; the long-term exemption off the rest. Gains with no buy date
    (opening holdings, unmatched sales) are listed apart, never estimated."""
    years = {}
    for r in b["realised"]:
        y = years.setdefault(r["fy"], {"fy": r["fy"], "short": 0.0, "long": 0.0, "unknown": 0.0, "sales": 0})
        y["sales"] += 1
        if r["gain"] is None or r["term"] is None:
            y["unknown"] += r["proceeds"] if r["gain"] is None else r["gain"]
        else:
            y[r["term"]] += r["gain"]
    out = []
    for k in sorted(years, reverse=True):
        y = years[k]
        old = int(k[2:6]) < 2024  # FY2023-24 and before: the old rates and Rs 1 lakh exemption
        rule = RULES["before"] if old else RULES
        exempt = 100_000.0 if old else 125_000.0  # the Rs 1.25 lakh exemption applies to all of FY2024-25
        st, lt = y["short"], y["long"]
        if st < 0:
            st, lt = 0.0, lt + st
        y.update(exempt=exempt, stcg_rate=rule["stcg_rate"], ltcg_rate=rule["ltcg_rate"],
                 estimate=max(st, 0) * rule["stcg_rate"] + max(lt - exempt, 0) * rule["ltcg_rate"])
        out.append(y)
    return out


def summary(holdings, transactions, prices, today=None, nifty=None):
    """Everything the page shows from the transactions: derived holdings, returns, realised sales, dividends, tax."""
    b = book(holdings, transactions)
    return {"holdings": holdings_of(b), **returns(b, prices, today, nifty), "realised": b["realised"],
            "dividends": b["dividends"], "tax": tax(b), "rules": RULES, "problems": b["problems"], "undated": b["undated"]}


def series(transactions, closes, nifty, today=None):
    """Value over time, a point a week from the first dated transaction: {dates, value (the holdings at each day's
    close), nifty (the same money in the Nifty 50), invested (money put in less money taken out)}. closes: {symbol:
    Closes} adjusted for splits and bonuses (as Yahoo's are), so a day's shares are counted in today's terms."""
    today = _d(today or date.today())
    ts = sorted(transactions, key=lambda t: (_d(t["date"]), ORDER[t["type"]]))
    if not ts or not nifty or not nifty.dates:
        return None
    start = max(_d(ts[0]["date"]), nifty.dates[0])
    days = [start + timedelta(days=7 * i) for i in range((today - start).days // 7 + 1)]
    if days[-1] != today:
        days.append(today)
    later = {}  # symbol -> [(date, factor)] of its splits and bonuses
    for t in ts:
        if t["type"] in ("bonus", "split"):
            later.setdefault(t["symbol"], []).append((_d(t["date"]), factor(t)))
    out = {"dates": [], "value": [], "nifty": [], "invested": []}
    for day in days:
        b = book([], [t for t in ts if _d(t["date"]) <= day])
        v = 0.0
        for s, p in b["positions"].items():
            if p["qty"] <= 1e-9:
                continue
            c = closes.get(s)
            px = c.on(day) if c else None
            if px is None:
                v = None
                break
            v += p["qty"] * math.prod(k for d, k in later.get(s, []) if d > day) * px
        flows = [f for fs in b["flows"].values() for f in fs]
        n = nifty.on(day)
        out["dates"].append(day.isoformat())
        out["value"].append(v)
        out["nifty"].append(sum(-a / nifty.on(d) for d, a in flows) * n if n and flows else None)
        out["invested"].append(-sum(a for _, a in flows))
    return out


# ---------- corporate actions from the events cache ----------

def suggest(b, transactions, actions):
    """Bonuses and splits in a symbol's corporate actions (events.actions rows) since its first buy that aren't in
    the transactions yet: [{symbol, type, date, ratio, text}] for the user to confirm."""
    out = []
    for s, rows in actions.items():
        p = b["positions"].get(s)
        if not p:
            continue
        dated = [_d(t["date"]) for t in transactions if t["symbol"] == s and t["type"] == "buy"]
        first = None if s in b["undated"] else min(dated, default=None)
        have = {(t["type"], str(t["date"])[:10]) for t in transactions if t["symbol"] == s}
        for r in rows:
            if not r.get("ex_date") or r.get("upcoming") or first is None or _d(r["ex_date"]) <= first:
                continue  # with an undated opening holding we can't know whether the shares were held then
            for it in r.get("items") or []:
                if it["type"] == "bonus":
                    a, c = (int(x) for x in it["ratio"].split(":"))
                elif it["type"] == "split" and it.get("to_fv"):
                    k = Fraction(str(it["from_fv"])) / Fraction(str(it["to_fv"]))
                    a, c = k.numerator, k.denominator
                else:
                    continue
                if (it["type"], r["ex_date"]) not in have and a > 0 and c > 0:
                    out.append({"symbol": s, "type": it["type"], "date": r["ex_date"], "ratio": [a, c], "text": r["text"]})
    return out


# ---------- broker CSVs ----------

def number(x):
    v = float(re.sub(r"^(rs\.?|inr|₹)", "", str(x).strip().lower().replace(",", "").replace(" ", "")))
    if not math.isfinite(v):
        raise ValueError
    return v


DATES = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%m/%y", "%d-%m-%y", "%Y/%m/%d",
         "%d.%m.%Y", "%d %B %Y", "%b %d, %Y")  # Indian day-first; a time after the date is ignored


def read_date(x):
    s = " ".join(str(x).replace("T", " ").split())
    for cand in dict.fromkeys((s, s[:10], s.split(" ")[0], " ".join(s.split(" ")[:3]))):
        for f in DATES:
            try:
                return datetime.strptime(cand.title() if "%b" in f or "%B" in f else cand, f).date()
            except ValueError:
                pass
    return None


# a header's letters, lowercased -> its role; first listed wins, so the trade price is taken before a net rate
ROLES = {
    "date": ("tradedate", "transactiondate", "date", "executiondateandtime", "executiondate", "orderdate", "tradedatetime"),
    "symbol": ("symbol", "tradingsymbol", "stocksymbol", "nsesymbol", "scripcode", "scripsymbol", "ticker", "instrument",
               "stock", "scrip", "scripname", "securityname", "stockname", "company", "companyname"),
    "type": ("tradetype", "type", "side", "action", "buysell", "buyorsell", "transactiontype", "transaction", "bs"),
    "qty": ("quantity", "qty", "tradedquantity", "tradedqty", "filledqty", "shares", "noofshares"),
    "price": ("price", "tradeprice", "transactionprice", "tradedprice", "rate", "marketrate", "averageprice", "avgprice",
              "pricepershare", "netrate"),
    "value": ("value", "tradevalue", "amount", "totalvalue", "grossamount", "netamount"),
    "ratio": ("ratio",),
    "status": ("orderstatus", "status"),
    "segment": ("segment", "instrumenttype"),
}
CHARGE = re.compile(r"^(charges|brokerage|stt|stamp|gst|servicetax|transaction\w*charges|sebi|exchange.*charges|turnover|fees)")
EXECUTED = ("executed", "complete", "completed", "traded", "success", "successful", "filled")
NOT_EQUITY = re.compile(r"\b(fo|f&o|fut|futstk|futidx|opt|optstk|optidx|deriv\w*|cds|currency|com|mcx)\b", re.I)
KIND = {"b": "buy", "buy": "buy", "purchase": "buy", "s": "sell", "sell": "sell", "sale": "sell",
        "dividend": "dividend", "div": "dividend", "bonus": "bonus", "split": "split"}


def _cells(line):
    return [x.strip() for x in (line.split("\t") if "\t" in line else next(csv.reader([line])))]


def tradebook(head):
    """The column of each role in a header row, or None when it isn't a list of trades (no date, buy/sell or
    quantity column)."""
    names = [re.sub(r"[^a-z]", "", h.lower()) for h in head]
    cols = {}
    for role, wanted in ROLES.items():
        cols[role] = next((names.index(w) for w in wanted if w in names), None)
    if cols["date"] is None:
        cols["date"] = next((j for j, n in enumerate(names) if "date" in n and not n.startswith(("settle", "expiry"))), None)
    if None in (cols["date"], cols["type"], cols["qty"], cols["symbol"]):
        return None
    cols["charges"] = [j for j, n in enumerate(names) if CHARGE.match(n) and "incl" not in n and j not in cols.values()]
    return cols


def read_trades(text):
    """A tradebook pasted or uploaded as CSV -> (transactions, errors [{line, text}], skipped), or None when its first
    line isn't a tradebook header (then it may be a holdings list). Rows of orders that didn't execute, and futures,
    options, currency and commodity rows, are skipped and counted."""
    lines = [(i, line) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    if not lines:
        return None
    cols = tradebook(_cells(lines[0][1]))
    if not cols:
        return None
    out, errors, skipped = [], [], 0
    for i, line in lines[1:]:
        c = _cells(line)
        get = lambda role: c[cols[role]] if cols.get(role) is not None and cols[role] < len(c) else ""  # noqa: E731
        if cols["status"] is not None and get("status").lower() not in EXECUTED or NOT_EQUITY.search(get("segment")):
            skipped += 1
            continue
        kind = KIND.get(get("type").lower().strip(" ."))
        d = read_date(get("date"))
        sym = get("symbol").upper().removesuffix(".NS").removesuffix("-EQ")
        if not kind:
            errors.append({"line": i, "text": f"'{get('type')}' isn't buy, sell, dividend, bonus or split"})
            continue
        if not d:
            errors.append({"line": i, "text": f"'{get('date')}' isn't a date (use 2025-04-30 or 30-04-2025)"})
            continue
        if not SYMBOL.fullmatch(sym):
            errors.append({"line": i, "text": f"'{get('symbol')}' isn't an NSE symbol (like TCS) or BSE code"})
            continue
        t = {"date": d.isoformat(), "symbol": sym, "type": kind, "qty": 0.0, "price": 0.0, "charges": 0.0, "ratio": None}
        try:
            if kind in ("bonus", "split"):
                a, b = (number(x) for x in get("ratio").split(":"))
                if a <= 0 or b <= 0:
                    raise ValueError
                t["ratio"] = [a, b]
            else:
                t["qty"] = number(get("qty"))
                t["price"] = number(get("price")) if cols["price"] is not None else number(get("value")) / t["qty"]
                t["charges"] = sum(number(c[j]) for j in cols["charges"] if j < len(c) and c[j].strip() not in ("", "-"))
                if t["qty"] <= 0 or t["price"] < 0 or t["charges"] < 0:
                    raise ValueError
        except (ValueError, ZeroDivisionError):
            errors.append({"line": i, "text": "a bonus or split needs a ratio like 1:1" if kind in ("bonus", "split")
                           else "quantity, price and charges must be numbers, quantity above 0"})
            continue
        out.append(t)
    return out, errors, skipped


if __name__ == "__main__":  # Excel's own XIRR example: 37.34%
    r = xirr([("2008-01-01", -10000), ("2008-03-01", 2750), ("2008-10-30", 4250), ("2009-02-15", 3250), ("2009-04-01", 2750)])
    assert abs(r - 0.373362535) < 1e-6, r
    print("ok", r)
