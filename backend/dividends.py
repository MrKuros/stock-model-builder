"""Dividends, by rules (no AI): dividend per share (DPS) by year, the share of profit paid out (payout), the yield at
each year end and today, DPS growth (CAGR), whether free cash flow covers the dividend, and every dividend the company
declared with its ex-date and record date. Pure functions on plain dicts.

Where the numbers come from:
- The model's own statements: dividends paid in the year (cash flow), net profit (PAT), free cash flow, and the share
  count (the export's adjusted share count, else share capital / today's face value).
- The company's corporate actions on NSE (events.py, read by the app on your computer and cached): bonus issues and
  splits, to put every year's DPS in today's shares, and each dividend declared, by ex-date. The shared site doesn't
  read NSE's lists, so there a DPS is adjusted only where the export's share count already is.
- Prices: the export's year-end prices, else the daily prices saved with the model (closes adjusted for splits and
  bonuses, so in today's shares too).

Words used:
- Ex-date: the first day a share trades without its dividend. Buy before it to get the dividend.
- Record date: the day the company checks who its shareholders are.
- Bonus issue: free new shares (1:1 = one new share for each held). Split: one share cut into several (face value
  Rs 10 to Rs 2 = five for one). Neither changes what the company is worth, but each cuts what one share holds, so an
  old DPS is divided by them to compare with today's.
- Payout: dividends / net profit. Yield: DPS / share price. Free cash flow (FCF): cash from operations less capex.
"""
import math
import statistics
from bisect import bisect_right
from datetime import date, timedelta


def _pos(x):
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def _num(x):
    return x if isinstance(x, (int, float)) and math.isfinite(x) else None


def _day(x):
    return str(x)[:10]


def _ratio(a, b):
    return a / b if _num(a) is not None and _pos(b) else None


def cagr(a, b, k):
    """Compound yearly growth from a to b over k years; None unless both are above zero."""
    return (b / a) ** (1 / k) - 1 if _pos(a) and _pos(b) and k > 0 else None


def factors(rows):
    """[(ex_date, factor, kind)] from events.actions rows, oldest first: a bonus a:b gives (a + b) / b shares for each
    one held; a split from face value F to f gives F / f. NSE listing one action twice counts it once."""
    out = set()
    for r in rows or []:
        ex = r.get("ex_date")
        for i in (r.get("items") or []) if ex else []:
            if i.get("type") == "bonus":
                try:
                    a, b = (float(x) for x in str(i.get("ratio")).split(":"))
                except ValueError:
                    continue
                if a > 0 and b > 0:
                    out.add((ex, (a + b) / b, "bonus"))
            elif i.get("type") == "split" and _pos(i.get("from_fv")) and _pos(i.get("to_fv")):
                out.add((ex, i["from_fv"] / i["to_fv"], "split"))
    return sorted(out)


def _since(fs, day, kinds=("bonus", "split"), same_day=False):
    """The product of the factors after `day` (and on it, with same_day: a dividend going ex with a bonus on the same
    day is paid on the shares held before the bonus)."""
    p = 1.0
    for ex, f, k in fs:
        if k in kinds and (ex > day or (same_day and ex == day)):
            p *= f
    return p


def _face_value(market, rows):
    """Today's face value: the export's, else NSE's (its corporate-action rows carry today's face value)."""
    fv = (market or {}).get("face_value")
    return fv if _pos(fv) else next((r["face_value"] for r in rows or [] if _pos(r.get("face_value"))), None)


def shares(hist, dates, market, rows=()):
    """Shares (crore) at each year end, in today's shares: the export's adjusted count where it has one; else share
    capital / today's face value (a split is then already counted, since today's face value is the split one), times
    the bonus issues that went ex after the year end. None where neither is known."""
    sh = (market or {}).get("shares_hist") or []
    fv, fs = _face_value(market, rows), factors(rows)
    out = []
    for i, h in enumerate(hist):
        s = sh[i] if i < len(sh) else None
        cap = h.get("share_cap")
        out.append(s if _pos(s) else cap / fv * _since(fs, _day(dates[i]), ("bonus",)) if _pos(cap) and fv else None)
    return out


def declared(rows, fv=None):
    """Each dividend NSE lists, as listed (upcoming first, then newest first): {ex_date, record_date, label, amount
    (Rs a share, as declared), adjusted (Rs a share in today's shares), upcoming, text}. A dividend given as a % of face
    value is turned into rupees at the face value of its day: today's, times the splits since. None where it can't be."""
    fs = factors(rows)
    out = []
    for r in rows or []:
        ex = r.get("ex_date")
        for i in (r.get("items") or []) if ex else []:
            if i.get("type") != "dividend":
                continue
            amt = i.get("amount")
            if amt is None and _num(i.get("pct")) is not None and _pos(fv):
                amt = round(i["pct"] / 100 * fv * _since(fs, ex, ("split",), same_day=True), 4)
            out.append({"ex_date": ex, "record_date": r.get("record_date"), "label": i.get("label") or "Dividend",
                        "amount": amt, "pct": i.get("pct"), "upcoming": bool(r.get("upcoming")), "text": r.get("text"),
                        "adjusted": amt / _since(fs, ex, same_day=True) if amt is not None else None})
    return out


def price_at(series, day, within=10):
    """The last close on or before `day`, no more than `within` days before it (a year end on a holiday); else None."""
    if not series:
        return None
    ds = [_day(d) for d in series.get("dates") or []]
    i = bisect_right(ds, day) - 1
    if i < 0 or (date.fromisoformat(day) - date.fromisoformat(ds[i])).days > within:
        return None
    c = series["close"][i]
    return c if _pos(c) else None


def analyse(hist, dates, labels, market, rows=(), price=None, prices=None):
    """Everything the Dividends page shows: {years: [{year, end, dividend, pat, payout, shares, dps, declared, price,
    yield, fcf, cover}], declared, adjustments, summary}. `rows`: events.actions rows ([] when not read); `price`: CMP;
    `prices`: the daily prices saved with the model ({dates, close})."""
    market = market or {}
    ends = [_day(d) for d in dates]
    n = shares(hist, dates, market, rows)
    dec = declared(rows, _face_value(market, rows))
    ph = market.get("price_hist") or []
    have_rows = bool(rows)
    years = []
    for i, h in enumerate(hist):
        div, pat = _num(h.get("dividend")), _num(h.get("pat"))
        div = abs(div) if div is not None else None  # paid out: a cash-flow line can carry the minus sign
        start = ends[i - 1] if i else (date.fromisoformat(ends[i]) - timedelta(days=365)).isoformat()
        got = [x["adjusted"] for x in dec if x["adjusted"] is not None and start < x["ex_date"] <= ends[i]]
        px = ph[i] if i < len(ph) and _pos(ph[i]) else price_at(prices, ends[i])
        fcf = _num(h.get("fcf"))
        if fcf is None and _num(h.get("cfo")) is not None and _num(h.get("capex")) is not None:
            fcf = h["cfo"] - h["capex"]
        dps = _ratio(div, n[i])
        years.append({"year": labels[i], "end": ends[i], "dividend": div, "pat": pat,
                      "payout": div / pat if div is not None and _pos(pat) else None, "shares": n[i], "dps": dps,
                      # NSE's list starts in 2005: a year it covers without a dividend paid none
                      "declared": sum(got) if got or (have_rows and ends[i] >= "2006-03-31") else None,
                      "price": px, "yield": _ratio(dps, px), "fcf": fcf, "cover": _ratio(fcf, div) if div else None})
    return {"years": years, "declared": dec, "adjustments": [{"ex_date": ex, "factor": f, "kind": k} for ex, f, k in factors(rows)],
            "summary": summary(years, price, market.get("shares"))}


def streak(divs):
    """Years in a row, ending with the latest, with a dividend paid (above zero)."""
    k = 0
    for d in reversed(divs):
        if not _pos(d):
            break
        k += 1
    return k


def summary(years, price=None, shares_now=None):
    """{payout (median of the last five years), payout_last, dps_last, yield_now, yield_low, yield_high (last ten
    year ends), cagr5, cagr10, streak, cover5 (five years' FCF / dividends), shares_now}."""
    dps = [y["dps"] for y in years]
    last = len(years) - 1
    pays = [y["payout"] for y in years[-5:] if y["payout"] is not None]
    ys = [y["yield"] for y in years[-10:] if y["yield"] is not None]
    five = years[-5:]
    fcf5 = [y["fcf"] for y in five]
    div5 = [y["dividend"] for y in five]
    covered = len(five) == 5 and None not in fcf5 and None not in div5 and sum(div5) > 0
    return {"payout": statistics.median(pays) if pays else None, "payout_last": years[-1]["payout"] if years else None,
            "dps_last": dps[-1] if years else None, "yield_now": _ratio(dps[-1], price) if years else None,
            "yield_low": min(ys) if ys else None, "yield_high": max(ys) if ys else None, "yield_years": len(ys),
            **{f"cagr{k}": cagr(dps[last - k], dps[last], k) if last - k >= 0 else None for k in (5, 10)},
            "streak": streak([y["dividend"] for y in years]),
            "cover5": sum(fcf5) / sum(div5) if covered else None,
            "shares_now": shares_now if _pos(shares_now) else (years[-1]["shares"] if years else None)}


def _say(i):
    """One corporate action in a few words: "Interim dividend Rs 12 a share", "Bonus 1:1"."""
    t = i.get("type")
    if t == "dividend":
        amt = f" Rs {i['amount']:g} a share" if _num(i.get("amount")) is not None else f" {i['pct']:g}% of face value" if _num(i.get("pct")) is not None else ""
        return (i.get("label") or "Dividend") + amt
    if t in ("bonus", "rights"):
        return f"{i.get('label')} {i.get('ratio')}"
    if t == "split":
        return f"Split, face value Rs {i['from_fv']:g} to Rs {i['to_fv']:g}"
    return i.get("label") or ""


def coming(actions, meetings, today, days, who):
    """A company's ex-dates and board meetings from today to `days` ahead, for Coverage's calendar: [{date, days (from
    today), kind ("ex" or "meeting"), what, record_date, url, ...who}]. actions and meetings: events.actions /
    events.meetings (or events.bse_actions) rows."""
    t, end = today.date(), (today + timedelta(days=days)).date()
    out = []
    for r in actions or []:
        d = date.fromisoformat(r["ex_date"]) if r.get("ex_date") else None
        if d and t <= d <= end:
            out.append({**who, "date": r["ex_date"], "days": (d - t).days, "kind": "ex", "record_date": r.get("record_date"),
                        "what": "; ".join(filter(None, map(_say, r.get("items") or []))) or r.get("text") or "Corporate action",
                        "dividend": any(i.get("type") == "dividend" for i in r.get("items") or []), "url": r.get("url")})
    for m in meetings or []:
        d = date.fromisoformat(m["date"]) if m.get("date") else None
        if d and t <= d <= end:
            out.append({**who, "date": m["date"], "days": (d - t).days, "kind": "meeting", "record_date": None,
                        "what": m.get("purpose") or "Board meeting", "dividend": "dividend" in str(m.get("purpose")).lower() + str(m.get("detail")).lower(),
                        "url": m.get("url")})
    return out


if __name__ == "__main__":
    rows = [{"ex_date": "2018-05-31", "items": [{"type": "bonus", "ratio": "1:1"}, {"type": "dividend", "amount": 29.0}]}]
    assert factors(rows) == [("2018-05-31", 2.0, "bonus")]
    assert declared(rows)[0]["adjusted"] == 14.5, "paid on the shares before the same-day bonus"
    assert shares([{"share_cap": 191.0}, {"share_cap": 375.0}], ["2018-03-31", "2019-03-31"], {"face_value": 1.0}, rows) == [382.0, 375.0]
    print("dividends self-check ok")
