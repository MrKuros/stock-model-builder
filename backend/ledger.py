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
  each sale at the rates for its own date (they changed on 23 July 2024), and this year's gains if every holding were
  sold today. An estimate on the rules in RULES, not tax advice.
- Broker CSVs: a tradebook is read by its header names (date, symbol or ISIN, buy/sell, quantity, price, charges),
  wherever the header sits in the first lines, so one reader covers each broker's file and a typed list alike."""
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
# Indian tax on listed equity shares and equity mutual fund units (securities transaction tax paid). Checked December
# 2026 on the Income Tax Department's site:
# - Income-tax Act 1961, s.111A (short-term: 15% for a transfer before 23 July 2024, 20% on or after) and s.112A
#   (long-term: 10% before, 12.5% on or after, on the year's gains above Rs 1.25 lakh; Rs 1 lakh up to FY2023-24), as
#   amended by the Finance (No. 2) Act 2024 (Act 15 of 2024) from 23-7-2024:
#   https://www.incometaxindia.gov.in/w/section-111a-21 and https://www.incometaxindia.gov.in/w/section-112a-59
# - Income-tax Act 2025 (in force from 1 April 2026) keeps the same rates and limit: s.196 (short-term, 20%) and s.198
#   (long-term, 12.5% above Rs 1,25,000): https://www.incometaxindia.gov.in/w/section-198-76
# - s.112A(2) with s.55(2)(ac): a share bought before 1 February 2018 may count its cost as the higher of what it cost
#   and the lower of its fair market value on 31 January 2018 and the sale value ("grandfathering").
# - Health and education cess: 4% on the tax. Surcharge (on high incomes) is left out.
# Long-term gains on listed shares sold before 1 April 2018 were exempt (the old s.10(38)): rate 0 here.
SWITCH = date(2024, 7, 23)
GRANDFATHER = "2018-02-01"
RULES = {"as_of": SWITCH.isoformat(), "long_months": 12, "stcg_rate": 0.20, "ltcg_rate": 0.125, "ltcg_exempt": 125_000.0,
         "before": {"stcg_rate": 0.15, "ltcg_rate": 0.10, "ltcg_exempt": 100_000.0}, "cess": 0.04, "grandfather": GRANDFATHER}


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
    try:  # a span of 70 years or more (a mistyped year) runs (1 + r) ** t past what a float holds: no rate, not a crash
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
    except (OverflowError, ZeroDivisionError):
        return None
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
             # each reason once, with the holdings it applies to: "an opening holding has no buy date (TITAN, HDFCBANK)"
             "why": None if all_ok else "; ".join(f"{w} ({', '.join(r['symbol'] for r in rows if r['why'] == w)})"
                                                  for w in dict.fromkeys(r["why"] for r in rows if r["why"])),
             "bench_value": tv, "bench_xirr": tx}
    return {"rows": rows, "total": total}


def rates(sold):
    """(short-term rate, long-term rate) for a sale on this day."""
    if sold >= SWITCH:
        return RULES["stcg_rate"], RULES["ltcg_rate"]
    return RULES["before"]["stcg_rate"], RULES["before"]["ltcg_rate"] if sold >= date(2018, 4, 1) else 0.0


def exemption(label):
    """The long-term gains a year that pay no tax: Rs 1.25 lakh from FY2024-25 (the whole year, sales before 23 July
    included), Rs 1 lakh before."""
    return RULES["ltcg_exempt"] if int(label[2:6]) >= 2024 else RULES["before"]["ltcg_exempt"]


def cg_tax(gains, exempt):
    """One financial year's estimate. gains: [(term 'short' or 'long', sale date, gain)]. Losses are set off in the
    order that gives the least tax, as the law allows: a long-term loss only against long-term gains; a short-term loss
    against short-term gains first (their rate is higher), then long-term ones. The exemption comes off the long-term
    gains taxed at the higher rate first. A loss left over could be carried to later years (not used here)."""
    left = {}  # (term, rate) -> gain still taxable
    loss = {"short": 0.0, "long": 0.0}
    for term, sold, g in gains:
        if g < 0:
            loss[term] -= g
        else:
            k = (term, rates(sold)[term == "long"])
            left[k] = left.get(k, 0.0) + g
    order = sorted(left, key=lambda k: -k[1])  # every short-term rate (15%, 20%) is above every long-term one

    def take(amount, terms):
        for k in order:
            if k[0] in terms:
                x = min(amount, left[k])
                left[k] -= x
                amount -= x
        return amount
    loss["long"] = take(loss["long"], ("long",))
    loss["short"] = take(loss["short"], ("short", "long"))
    unused = take(exempt, ("long",))
    tax = sum(v * k[1] for k, v in left.items())
    return {"exempt": exempt, "exempt_used": exempt - unused,
            "taxable_short": sum(v for k, v in left.items() if k[0] == "short"),
            "taxable_long": sum(v for k, v in left.items() if k[0] == "long"),
            "estimate": tax, "cess": tax * RULES["cess"], "total": tax * (1 + RULES["cess"]),
            "loss_left": loss["short"] + loss["long"]}


def grandfather(r, fmv):
    """A share bought before 1 February 2018: cost = the higher of its cost and the lower of its fair market value on
    31 January 2018 and the sale value. fmv: {symbol: Rs a share, in today's share count}; without one the actual
    cost stays (r unchanged)."""
    f = (fmv or {}).get(r["symbol"])
    if not f or not r["bought"] or r["bought"] >= GRANDFATHER or r["gain"] is None:
        return r
    cost = max(r["cost"], min(f * r["qty"], r["proceeds"]))
    return {**r, "cost": cost, "gain": r["proceeds"] - cost}


def year(rows, label, fmv=None):
    """A financial year's sales (rows shaped like book's realised) -> its sums and the estimate. Gains with no buy date
    (opening holdings, unmatched sales) are listed apart as unknown, never estimated."""
    y = {"fy": label, "short": 0.0, "long": 0.0, "unknown": 0.0, "sales": len(rows)}
    known = []
    for r in map(lambda r: grandfather(r, fmv), rows):
        if r["gain"] is None or r["term"] is None:
            y["unknown"] += r["proceeds"] if r["gain"] is None else r["gain"]
        else:
            y[r["term"]] += r["gain"]
            known.append((r["term"], _d(r["sold"]), r["gain"]))
    return {**y, **cg_tax(known, exemption(label))}


def tax(b, fmv=None):
    """Realised gains per financial year, newest first, with the estimate (cg_tax)."""
    years = {}
    for r in b["realised"]:
        years.setdefault(r["fy"], []).append(r)
    return [year(years[k], k, fmv) for k in sorted(years, reverse=True)]


def tax_now(b, prices, today=None, fmv=None):
    """This financial year: the sales so far, and the same with every share still held sold today at `prices` (no
    charges on those). extra = the tax that selling everything today would add, the exemption shared between them.
    old: symbols with shares bought before 1 Feb 2018 and no fair market value given (their actual cost is used)."""
    today = _d(today or date.today())
    label = fy(today)
    done = [r for r in b["realised"] if r["fy"] == label]
    held, unpriced = [], []
    for s, p in b["positions"].items():
        for lot in p["lots"]:
            if lot["qty"] <= 1e-9:
                continue
            if not prices.get(s):
                unpriced.append(s)
                continue
            get = lot["qty"] * prices[s]
            held.append({"symbol": s, "bought": lot["date"], "sold": today.isoformat(), "qty": lot["qty"], "cost": lot["cost"],
                         "proceeds": get, "gain": get - lot["cost"],
                         "term": lot["date"] and ("long" if is_long(_d(lot["date"]), today) else "short")})
    now, both = year(done, label, fmv), year(done + held, label, fmv)
    return {"fy": label, "realised": now, "if_sold": both, "extra": both["total"] - now["total"],
            "unpriced": sorted(set(unpriced)),
            "old": sorted({r["symbol"] for r in done + held if r["bought"] and r["bought"] < GRANDFATHER
                           and not (fmv or {}).get(r["symbol"])})}


def summary(holdings, transactions, prices, today=None, nifty=None, fmv=None):
    """Everything the page shows from the transactions: derived holdings, returns, realised sales, dividends, tax."""
    b = book(holdings, transactions)
    return {"holdings": holdings_of(b), **returns(b, prices, today, nifty), "realised": b["realised"],
            "dividends": b["dividends"], "tax": tax(b, fmv), "tax_now": tax_now(b, prices, today, fmv), "rules": RULES,
            "problems": b["problems"], "undated": b["undated"]}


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
         "%d.%m.%Y", "%d %B %Y", "%b %d, %Y", "%d/%b/%Y", "%d-%B-%Y", "%d %b, %Y")  # Indian day-first; a time after is ignored


def read_date(x):
    s = " ".join(str(x).replace("T", " ").split())
    for cand in dict.fromkeys((s, s[:10], s.split(" ")[0], " ".join(s.split(" ")[:3]).rstrip(","))):
        for f in DATES:
            try:
                return datetime.strptime(cand.title() if "%b" in f or "%B" in f else cand, f).date()
            except ValueError:
                pass
    return None


def head_name(h):
    """A header as its letters, lowercased, without a unit in brackets: 'Price (Rs.)' -> 'price', 'Qty.' -> 'qty'."""
    return re.sub(r"[^a-z]", "", re.sub(r"\(.*?\)|\[.*?\]", "", str(h).lower()))


# a header name (head_name) -> its role; first listed wins, so the trade price is taken before a net rate
# Where each broker's names come from (no broker lists its export's columns on a public help page, so these are the
# closest published sources; checked December 2026):
# - Zerodha Console tradebook, CSV or XLSX (support.zerodha.com/category/console/reports/articles/where-can-i-see-all-
#   the-trades-i-ve-taken-for-a-particular-period). Columns symbol, isin, trade_date, ..., trade_type, quantity,
#   price, order_execution_time as quoted at github.com/ananthakumaran/paisa/discussions/46; the XLSX has the same
#   names title-cased under a few lines of client ID and period (github.com/joyentanuj/portfolio-tracker/pull/42).
# - Groww order history, XLSX (groww.in/help/my-account/ma-others/where-can-i-get-the-transaction-history). Columns
#   Stock name, ISIN, Type, Quantity, Price, Exchange Order Id, Execution date and time as listed by
#   taxone.vyapar.com/help/articles/groww-purchase-excel-sheet-suvit: a company name, not a symbol, so the ISIN is used.
# - Upstox trade report, Excel (upstox.com/help-center/t-249884/); field names from its trade history API
#   (upstox.com/developer/api-documentation/get-historical-trades/): trade_date, transaction_type, symbol, isin,
#   quantity, price, amount, segment (EQ, FO, COM, CD, MF).
# - Dhan has no tradebook download (dhan.co/support/statements-and-ledger/journal-ledger-and-trade-info/how-can-i-
#   download-or-email-my-past-trades/); its trade history API (docs.dhanhq.co/docs-export.md) names transactionType,
#   exchangeSegment (NSE_EQ), customSymbol, tradedQuantity, tradedPrice, isin, exchangeTime and the charges.
# - Motilal Oswal's orders API (invest.motilaloswal.com/OpenApi/Dashboard/API_Documentation/OrdersAPI.html): symbol,
#   instrumenttype, tradeprice, tradeqty, tradevalue, buyorsell (Buy, Sell), tradetime (10/01/2022).
# - ICICI Direct's Breeze API trade list (api.icicidirect.com/breezeapi/documents/index.html): trade_date
#   (05-Feb-2025), stock_code (ICICI's own short code: RELIND for RELIANCE, per icicidirect.com/ilearn/stocks/articles/
#   where-to-manually-find-list-of-stock-codes-for-breeze-api), action (Buy, Sell), quantity, average_cost,
#   exchange_code, product_type, and expiry_date, right and strike_price, empty for shares.
# A row with an ISIN known to NSE's list takes the NSE symbol from it, so ICICI's codes and Groww's company names
# become symbols; with an expiry date it is a future or option, not a share.
ROLES = {
    "date": ("tradedate", "transactiondate", "date", "executiondateandtime", "executiondate", "orderdate", "tradedatetime",
             "exchangetime", "tradetime"),
    "symbol": ("symbol", "tradingsymbol", "stocksymbol", "nsesymbol", "customsymbol", "stockcode", "scripcode", "scripsymbol", "ticker",
               "instrument", "stock", "scrip", "scripname", "securityname", "stockname", "company", "companyname"),
    "type": ("tradetype", "type", "side", "action", "buysell", "buyorsell", "transactiontype", "transaction", "bs"),
    "qty": ("quantity", "qty", "tradedquantity", "tradedqty", "tradeqty", "filledqty", "shares", "noofshares"),
    "price": ("price", "tradeprice", "transactionprice", "tradedprice", "rate", "marketrate", "averageprice", "avgprice",
              "averagecost", "pricepershare", "netrate"),
    "value": ("value", "tradevalue", "amount", "totalvalue", "grossamount", "netamount"),
    "ratio": ("ratio",),
    "status": ("orderstatus", "status"),
    "segment": ("segment", "exchangesegment", "instrumenttype", "producttype"),
    "exchange": ("exchange", "exchangecode"),
    "isin": ("isin", "isincode"),
    "expiry": ("expirydate", "expiry"),
}
CHARGE = re.compile(r"^(charges|brokerage|stt|stamp|gst|servicetax|transaction\w*charges|sebi|exchange.*charges|turnover|fees)")
EXECUTED = ("executed", "complete", "completed", "traded", "success", "successful", "filled")
# a segment or exchange of futures, options, currency, commodities or mutual funds (Zerodha FO, Upstox FO/COM/CD/MF,
# Dhan NSE_FNO), read with _ as a space
NOT_EQUITY = re.compile(r"\b(fo|f&o|fno|fon|fob|nfo|bfo|fut\w*|opt\w*|deriv\w*|cd|cds|bcd|cur\w*|com\w*|mcx|ncdex|mf)\b", re.I)
DERIVATIVE = re.compile(r"(FUT|\d(CE|PE))$")  # a contract, not a share: NIFTY24DECFUT, NIFTY 24DEC 24000 CE
KIND = {"b": "buy", "buy": "buy", "bought": "buy", "purchase": "buy", "s": "sell", "sell": "sell", "sold": "sell",
        "sale": "sell", "dividend": "dividend", "div": "dividend", "bonus": "bonus", "split": "split"}
HEAD_LINES = 40  # some exports put a title, the client and the period above the header


def _cells(line):
    return [x.strip() for x in (line.split("\t") if "\t" in line else next(csv.reader([line])))]


def _symbol(x):
    """'NSE:INFY', 'INFY-EQ', 'INFY.NS' -> 'INFY'."""
    s = re.sub(r"^(NSE|BSE)[:_ ]", "", str(x).strip().upper())
    return re.sub(r"(-(EQ|BE|BZ|BL|SM|ST)|\.(NS|BO)| EQ)$", "", s)


def tradebook(head):
    """The column of each role in a header row, or None when it isn't a list of trades (no date, buy/sell, quantity or
    symbol column)."""
    names = [head_name(h) for h in head]
    cols = {}
    for role, wanted in ROLES.items():
        cols[role] = next((names.index(w) for w in wanted if w in names), None)
    if cols["date"] is None:
        cols["date"] = next((j for j, n in enumerate(names) if "date" in n and not n.startswith(("settle", "expiry"))), None)
    if None in (cols["date"], cols["type"], cols["qty"], cols["symbol"]):
        return None
    cols["charges"] = [j for j, n in enumerate(names) if CHARGE.match(n) and "incl" not in n and j not in cols.values()]
    return cols


def read_trades(text, isins=None):
    """A tradebook pasted or uploaded as CSV -> (transactions, errors [{line, text}], skipped), or None when none of
    its first lines is a tradebook header (then it may be a holdings list). Lines above the header (a title, the
    client, the period) are passed over, and so are blank, total and note lines below it. Rows of orders that didn't
    execute, and futures, options, currency and commodity rows, are skipped and counted. isins: a function giving
    {ISIN: NSE symbol}, asked once when a row has an ISIN; a known ISIN's symbol wins over the symbol column."""
    lines = [(i, line) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    at = next((k for k, (_, line) in enumerate(lines[:HEAD_LINES]) if tradebook(_cells(line))), None)
    if at is None:
        return None
    head = _cells(lines[at][1])
    cols = tradebook(head)
    out, errors, skipped, by_isin = [], [], 0, None
    for i, line in lines[at + 1:]:
        c = _cells(line)
        get = lambda role: c[cols[role]] if cols.get(role) is not None and cols[role] < len(c) else ""  # noqa: E731
        if c == head or not get("type") and not get("date") or sum(map(bool, c)) < 2 or re.match(r"(grand\s*)?totals?\b", c[0], re.I):
            continue  # a repeated header, a total, a note or an empty row: not a trade
        raw = get("symbol")
        if (cols["status"] is not None and get("status").lower() not in EXECUTED
                or NOT_EQUITY.search((get("segment") + " " + get("exchange")).replace("_", " "))
                or DERIVATIVE.search(raw.upper().replace(" ", "")) or read_date(get("expiry"))):
            skipped += 1
            continue
        kind = KIND.get(get("type").lower().strip(" ."))
        d = read_date(get("date"))
        sym, code = _symbol(raw), get("isin").upper()
        if code and isins:
            by_isin = by_isin if by_isin is not None else isins() or {}
            sym = by_isin.get(code, sym)
        if not kind:
            errors.append({"line": i, "text": f"'{get('type')}' isn't buy, sell, dividend, bonus or split"})
            continue
        if not d:
            errors.append({"line": i, "text": f"'{get('date')}' isn't a date (use 2025-04-30 or 30-04-2025)"})
            continue
        if not SYMBOL.fullmatch(sym):
            isin = f" (ISIN {get('isin')})" if get("isin") else ""
            errors.append({"line": i, "text": f"'{raw}'{isin} isn't an NSE symbol (like TCS) or BSE code; change it to the "
                           "company's NSE symbol"})
            continue
        t = {"date": d.isoformat(), "symbol": sym, "type": kind, "qty": 0.0, "price": 0.0, "charges": 0.0, "ratio": None}
        try:
            if kind in ("bonus", "split"):
                a, b = (number(x) for x in get("ratio").split(":"))
                if a <= 0 or b <= 0:
                    raise ValueError
                t["ratio"] = [a, b]
            else:
                t["qty"] = abs(number(get("qty")))  # some exports write a sale's quantity as negative
                t["price"] = number(get("price")) if cols["price"] is not None else abs(number(get("value"))) / t["qty"]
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
