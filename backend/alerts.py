"""Alerts: conditions you set for a company or a watched ticker, checked by rules on data the app already has. No
network and no AI here. The facts come from what a page loaded anyway: the library's prices and fair values, NSE's
end-of-day file (bhavcopy), the exchanges' filing feeds and deal files, the credit ratings and shareholding pages, and,
on your computer, the scheduled checks. Pure functions on plain dicts. The app on your computer keeps the list in
models/alerts.json (beside portfolio.json); the online app keeps it in your browser and sends it here to be checked.

How an alert fires, so it never repeats itself:
- A level (price above a number, RSI below 30, upside above 20%) fires when the condition turns true, once. It fires
  again only after the condition has been false in between (it "re-arms").
- A change (new results, a new red flag, a lower promoter stake) fires when the figure moves from the one seen the
  last time. The first look only notes the figure.
- An event (a filing, a bulk or block deal, a rating downgrade, a big daily move, a golden cross) fires once per
  event, and only for events dated on or after the day you set the alert.

Words used:
- CMP: current market price. Fair value (FV): what the model says a share is worth, in the bear, base or bull case.
- RSI: relative strength index, 0 to 100 (backend/technicals.py). Above 70 the price rose fast lately; below 30 it fell fast.
- Golden cross: the 50-day average price moves above the 200-day average. Death cross: it moves below.
- Bulk deal: one client trading over 0.5% of a company's shares in a day. Block deal: a large trade in a separate window.
- Pledge: promoters' shares given to a lender as security for a loan.
- Ex-date: the first day a share trades without its dividend (or bonus); buy before it to get it.
"""
import math
import re
import secrets
from datetime import datetime, timedelta, timezone

from backend import feeds

SCENARIOS = ("bear", "base", "bull")
MAX = 200  # alerts kept
SEEN = 200  # event ids remembered per alert (enough for a busy feed; the oldest are dropped)
CATEGORIES = {  # a filing's category, read from its subject (NSE) or text (BSE); words, not NSE's fixed codes
    "results": ("Financial results", r"financial result|results? for the (?:quarter|year|period)|audited result|unaudited result"),
    "board": ("Board meetings", r"board meeting"),
    "dividend": ("Dividends and corporate actions", r"dividend|bonus|split|sub-division|buy ?back|rights issue|record date"),
    "rating": ("Credit ratings", r"credit rating"),
    "merger": ("Acquisitions, mergers and sales", r"acqui|merger|amalgamat|demerger|scheme of arrangement|divest|disinvest|slump sale"),
    "people": ("Management and auditor changes", r"resign|appoint|cessation|change in (?:director|management|auditor|key managerial)|auditor"),
    "insider": ("Insider and promoter trades", r"insider|\bsast\b|substantial acquisition|takeover|pledge|encumb"),  # not "regulation 29": LODR board notices
    "any": ("Any filing", r""),
}
# the kind of alert -> (family, needs a number, page that shows the evidence)
KINDS = {
    "price_above": ("level", True, "valuation"), "price_below": ("level", True, "valuation"),
    "fv_above": ("level", False, "valuation"), "fv_below": ("level", False, "valuation"),
    "upside_above": ("level", True, "valuation"),
    "rsi_above": ("level", True, "market"), "rsi_below": ("level", True, "market"),
    "day_move": ("event", True, "market"),
    "golden_cross": ("event", False, "market"), "death_cross": ("event", False, "market"),
    "results": ("change", False, "tracking"), "red_flag": ("change", False, "risks"),
    "promoter_down": ("change", False, "ownership"), "pledge_up": ("change", False, "ownership"),
    "filing": ("event", False, "events"), "rating": ("event", False, "events"), "deal": ("event", False, "/#today-h"),
    "ex_date": ("event", True, "dividends"),
    "promoter_buy": ("event", False, "events"),
    "results_filed": ("event", False, "/#today-h"), "annual_report": ("event", False, "documents"),
}
# the alerts read from NSE's per-topic feeds (feeds.TOPICS, the Today panel's `filings`): kind -> (topics, what it says).
# Results come in two feeds: the older results feed and the integrated filing (SEBI's combined format, from 2025)
TOPIC_ALERTS = {"results_filed": (("results", "integrated"), "filed financial results on NSE"),
                "annual_report": (("annual_report",), "published its annual report on NSE")}
RATING_BAD = re.compile(r"downgrad|lowered|negative|watch with negative|\bRWN\b|credit watch|rating watch", re.I)


def stamp(t=None):
    """A time as the alerts keep it: UTC, ISO, ending in Z, so the server and the browser compare the same way."""
    return (t or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _rs(x):
    return f"Rs {x:,.2f}".replace(".00", "")


def _pct(x):
    return f"{x:+.1f}%".replace("-", "−")


def _day(s):
    try:
        return datetime.fromisoformat(str(s)[:10]).strftime("%-d %b %Y")
    except ValueError:
        return str(s)[:10]


def _list(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else None


# ---------- the rules: each reads one alert's facts; None means the facts it needs aren't in this check ----------

def _level(a, f):
    """(condition, reason) for a level alert."""
    k, n, L = a["kind"], a["name"], _num(a.get("level"))
    p = _num(f.get("price"))
    if k in ("rsi_above", "rsi_below"):
        r = _num(f.get("rsi"))
        if r is None or L is None:
            return None
        side = "above" if k == "rsi_above" else "below"
        return (r > L if side == "above" else r < L), f"{n}'s RSI (14-day) is {r:.0f}, {side} your level of {L:g}."
    if p is None or p <= 0:
        return None
    if k in ("price_above", "price_below"):
        if L is None:
            return None
        side = "above" if k == "price_above" else "below"
        return (p > L if side == "above" else p < L), f"{n} is at {_rs(p)}, {side} your level of {_rs(L)}."
    vals = f.get("values") if isinstance(f.get("values"), dict) else {}
    if k in ("fv_above", "fv_below"):
        s = a.get("scenario") or "base"
        v = _num(vals.get(s))
        if v is None:
            return None
        side = "above" if k == "fv_above" else "below"
        return (p > v if side == "above" else p < v), f"{n}'s price of {_rs(p)} is {side} its {s} fair value of {_rs(v)}."
    if k == "upside_above":
        v = _num(vals.get("base"))
        if v is None or L is None:
            return None
        up = (v / p - 1) * 100
        return up > L, f"{n} has {up:.0f}% upside to its base fair value of {_rs(v)} (price {_rs(p)}), above your {L:g}%."
    return None


def _change(a, f, old):
    """(mark, reason when it moved from old) for a change alert."""
    k, n, L = a["kind"], a["name"], _num(a.get("level")) or 0
    if k == "results":
        r = f.get("results_to")
        if not isinstance(r, str) or not r:
            return None
        return r[:10], (f"{n} filed new results: they now run to {_day(r)}." if old and r[:10] > old else None)
    if k == "red_flag":
        c = _num(f.get("flags"))
        if c is None:
            return None
        return c, (f"{n} has a new red flag: {c:.0f} now, {old:.0f} before." if old is not None and c > old else None)
    rows = _list(f.get("holding"))
    if not rows or not isinstance(rows[0].get("date"), str):
        return None
    now, prev = rows[0], (rows[1] if len(rows) > 1 else {})
    mark = now["date"][:10]
    if not old or mark <= old:
        return mark, None
    q = datetime.fromisoformat(mark).strftime("%b %Y") if re.match(r"\d{4}-\d{2}-\d{2}$", mark) else mark
    if k == "promoter_down":
        b, c = _num(prev.get("promoter")), _num(now.get("promoter"))
        hit = b is not None and c is not None and b - c > L
        return mark, (f"{n}'s promoter stake fell from {b:.2f}% to {c:.2f}% in the {q} shareholding filing." if hit else None)
    pl = lambda r: _num((r.get("pledge") or {}).get("pledged_pct_promoter")) if isinstance(r.get("pledge"), dict) else None  # noqa: E731
    b, c = pl(prev), pl(now)
    hit = c is not None and c > (b or 0) + L
    return mark, (f"{n}'s promoters have pledged {c:.2f}% of their shares, up from {b or 0:.2f}%, in the {q} filing." if hit else None)


def _events(a, f):
    """[(id, date, reason, link)] for an event alert."""
    k, n, L = a["kind"], a["name"], _num(a.get("level"))
    if k == "day_move":
        m = f.get("move") if isinstance(f.get("move"), dict) else None
        c = m and _num(m.get("change"))
        if c is None or L is None or not isinstance(m.get("date"), str):
            return None
        close = _num(m.get("close"))
        at = f" to close at {_rs(close)}" if close else ""
        return [(m["date"], m["date"], f"{n} moved {_pct(c * 100)} on {_day(m['date'])}{at}, more than your {L:g}%.", None)] if abs(c) * 100 > L else []
    if k in ("golden_cross", "death_cross"):
        x = f.get("cross") if isinstance(f.get("cross"), dict) else None
        if not x:
            return None if "cross" not in f else []
        want = k.split("_")[0]
        side = "above" if want == "golden" else "below"
        on = str(x.get("on") or "")
        return [(f"{want}{on}", on, f"{n}'s 50-day average price crossed {side} its 200-day average on {_day(on)} (a {want} cross).", None)] if x.get("kind") == want and on else []
    if k == "filing":
        got = _list(f.get("filings"))
        if got is None:
            return None
        cat = a.get("category") or "any"
        label, rx = CATEGORIES.get(cat, CATEGORIES["any"])
        out = []
        for x in got:
            words = f"{x.get('subject') or ''} {x.get('text') or ''}"
            if re.search(rx, words, re.I):
                what = (x.get("subject") or x.get("text") or "a filing")[:120]
                out.append((x.get("link") or f"{x.get('published')}{what}", str(x.get("published") or ""),
                            f"{n} filed: {what}" + ("" if cat == "any" else f" ({label.lower()})") + ".", x.get("link") or None))
        return out
    if k == "rating":
        got = _list(f.get("ratings"))
        if got is None:
            return None
        return [(f"{x.get('date')}{x.get('text')}", str(x.get("date") or ""), f"{n}'s credit rating: {x.get('text')}.", x.get("url") or None)
                for x in got if x.get("kind") in ("downgrade", "negative outlook", "watch", "filing") and x.get("text")]
    if k == "ex_date":  # level: days ahead. Coverage's calendar and the Dividends page send what's coming
        got = _list(f.get("exdates"))
        if got is None or L is None:
            return None
        return [(f"ex{x.get('ex_date')}{x.get('what')}", str(x.get("ex_date")),
                 f"{n} goes ex on {_day(x.get('ex_date'))}: {x.get('what') or 'a corporate action'}. "
                 "Shares bought on or after that day don't get it.", None)
                for x in got if isinstance(x.get("ex_date"), str) and _num(x.get("days")) is not None and 0 <= x["days"] <= L]
    if k == "promoter_buy":  # a promoter's market purchase in NSE's insider-trade list (the library row's `insider`)
        got = _list(f.get("insider"))
        if got is None:
            return None
        out = []
        for x in got:
            q, v, on = _num(x.get("quantity")), _num(x.get("value")), str(x.get("to") or "")
            if q is None or not on:
                continue
            worth = f" (Rs {v / 1e7:,.2f} crore)" if v else ""
            out.append((f"{on}{x.get('person')}{q:g}", on, f"{n}: {x.get('person') or 'a promoter'} bought {q:,.0f} shares in the "
                        f"market on {_day(on)}{worth}, an insider-trade (SEBI PIT) filing.", x.get("url") or None))
        return out
    if k in TOPIC_ALERTS:
        got = _list(f.get("topics"))
        if got is None:
            return None
        topics, says = TOPIC_ALERTS[k]
        return [(f"{x['topic']}{x.get('published')}{x.get('text')}{x.get('link')}", str(x.get("published") or ""),
                 f"{n} {says}" + (f": {x['text'][:120]}." if x.get("text") else "."), x.get("link") or None)
                for x in got if x.get("topic") in topics]
    if k == "deal":
        got = _list(f.get("deals"))
        if got is None:
            return None
        out = []
        for d in got:
            q, p = _num(d.get("quantity")), _num(d.get("price"))
            if q is None or p is None:
                continue
            side = "bought" if str(d.get("side")).lower().startswith("b") else "sold"
            out.append((f"{d.get('date')}{d.get('kind')}{d.get('client')}{d.get('side')}{q:g}{p:g}", str(d.get("date") or ""),
                        f"{n}: {d.get('kind', 'bulk')} deal on {_day(d.get('date'))}, {d.get('client') or 'a client'} {side} {q:,.0f} shares at {_rs(p)}.", None))
        return out
    return None


def _fire(a, now, reason, link):
    a.update(fired_at=now, reason=reason, link=link or KINDS[a["kind"]][2], count=(a.get("count") or 0) + 1)


def check(alerts, facts, now):
    """Each alert against facts ({key: {price, values, move, rsi, cross, results_to, flags, filings, ratings, deals,
    holding}}, any of them missing); alerts whose facts aren't here are left as they are. Changes the alerts in place
    and returns the ones that fired now."""
    fired = []
    for a in alerts:
        f = facts.get(a.get("key"))
        kind = KINDS.get(a.get("kind"))
        if not isinstance(f, dict) or not kind:
            continue
        st = a.setdefault("state", {})
        if kind[0] == "level":
            got = _level(a, f)
            if got is None:
                continue
            on, reason = got
            if on and not st.get("on"):
                _fire(a, now, reason, None)
                fired.append(a)
            st["on"] = bool(on)  # false re-arms it
        elif kind[0] == "change":
            got = _change(a, f, st.get("mark"))
            if got is None:
                continue
            mark, reason = got
            if reason and "mark" in st:
                _fire(a, now, reason, None)
                fired.append(a)
            st["mark"] = mark
        else:
            got = _events(a, f)
            if got is None:
                continue
            seen, since = list(st.get("seen") or []), str(a.get("created_at") or "")[:10]
            new = [e for e in got if e[0] not in seen and e[1][:10] >= since]
            if new:
                new.sort(key=lambda e: e[1], reverse=True)
                more = f" And {len(new) - 1} more." if len(new) > 1 else ""
                _fire(a, now, new[0][2] + more, new[0][3])
                fired.append(a)
            st["seen"] = (seen + [e[0] for e in got if e[0] not in seen])[-SEEN:]
    return fired


# ---------- facts from what the pages and the scheduled checks have ----------

def key_of(row):
    """An alert's company key: the exchange symbol, else the model's folder name (a company from uploaded statements)."""
    return row.get("symbol") or row.get("ticker") or str(row.get("id") or "").split("/")[0] or None


def from_rows(rows):
    """Library rows (server.list_models or the browser's own) -> facts: CMP, fair values, NSE's daily move, RSI, the
    latest moving-average cross, how far results run, the red-flag count, and the shareholding kept with the model
    (promoter stake and pledge in the latest filing and the one before), so those alerts work from Coverage too."""
    out = {}
    for r in rows or []:
        k = key_of(r) if isinstance(r, dict) else None
        if not k or k in out:  # rows come newest first: the newest version of a company speaks for it
            continue
        t = r.get("technicals") if isinstance(r.get("technicals"), dict) else {}
        e = r.get("eod") if isinstance(r.get("eod"), dict) else {}
        f = {"price": r.get("price"), "values": r.get("values"), "results_to": r.get("results_to"), "flags": r.get("flags")}
        if t:
            f.update(rsi=t.get("rsi"), cross=t.get("cross"))
        if e.get("date"):
            f["move"] = {"date": e["date"], "change": e.get("change_pct"), "close": e.get("close")}
        h = r.get("holding") if isinstance(r.get("holding"), dict) else {}
        if isinstance(h.get("latest"), dict):  # the shareholding kept with the model: the latest filing and the one before
            f["holding"] = [{"date": q.get("date"), "promoter": q.get("promoter"), "pledge": {"pledged_pct_promoter": q.get("pledge")}}
                            for q in (h["latest"], h.get("previous")) if isinstance(q, dict)]
        ins = r.get("insider") if isinstance(r.get("insider"), dict) else {}
        if isinstance(ins.get("buys"), list):  # promoters' market purchases kept from NSE's insider-trade list
            f["insider"] = ins["buys"]
        out[k] = {x: v for x, v in f.items() if v is not None}
    return out


def from_watch(watch):
    """Watched tickers -> {symbol: {price}}."""
    return {w["symbol"]: {"price": w.get("price")} for w in watch or [] if isinstance(w, dict) and w.get("symbol") and w.get("price") is not None}


def from_today(today, rows):
    """The Today panel's feeds (feeds.today) -> filings, deals, rating filings that read as bad news and NSE's topic
    filings (results, annual reports), per company. A filing is a company's by NSE symbol, else by name, as
    feeds.today matched it."""
    names = {feeds._name(r.get("company")): key_of(r) for r in rows or [] if isinstance(r, dict) and key_of(r)}
    syms = {key_of(r) for r in rows or [] if isinstance(r, dict)}
    out = {k: {"filings": [], "deals": [], "ratings": []} for k in syms | set(names.values()) if k}
    for a in _list((today or {}).get("announcements")) or []:
        k = a.get("symbol") if a.get("symbol") in out else names.get(feeds._name(a.get("company")))
        if not k:
            continue
        out[k]["filings"].append(a)
        words = f"{a.get('subject') or ''} {a.get('text') or ''}"
        if a.get("rating") and RATING_BAD.search(words):
            out[k]["ratings"].append({"kind": "filing", "date": a.get("published"), "url": a.get("link"),
                                      "text": f"filing reads as a downgrade or negative outlook: {(a.get('text') or a.get('subject') or '')[:120]}"})
    for d in _list((today or {}).get("deals")) or []:
        if d.get("symbol") in out:
            out[d["symbol"]]["deals"].append(d)
    tops = _list((today or {}).get("filings"))  # NSE's per-topic feeds; missing from an older page
    for k in out if tops is not None else ():
        out[k]["topics"] = []
    for a in tops or []:  # `of`: the covered company's name, as feeds.today matched it
        k = a.get("symbol") if a.get("symbol") in out else names.get(feeds._name(a.get("of") or a.get("company")))
        if k:
            out[k]["topics"].append(a)
    return out


def merge(*parts):
    out = {}
    for p in parts:
        for k, f in p.items():
            out.setdefault(k, {}).update(f)
    return out


# ---------- the list: add, delete, dismiss, snooze, check ----------

def new(spec, now):
    """A new alert from {key, name, slug, kind, level, scenario, category}. ValueError says what's missing."""
    kind = KINDS.get(spec.get("kind"))
    if not kind:
        raise ValueError("Pick what the alert watches for.")
    if kind[1] and _num(spec.get("level")) is None:
        raise ValueError("This alert needs a number.")
    if spec.get("kind") in ("fv_above", "fv_below") and spec.get("scenario") not in SCENARIOS:
        raise ValueError("Pick the bear, base or bull fair value.")
    if spec.get("kind") == "filing" and (spec.get("category") or "any") not in CATEGORIES:
        raise ValueError("Pick a kind of filing.")
    return {"id": secrets.token_hex(6), "key": spec["key"], "name": spec["name"], "slug": spec.get("slug"),
            "kind": spec["kind"], "level": _num(spec.get("level")), "scenario": spec.get("scenario"),
            "category": spec.get("category") if spec.get("kind") == "filing" else None,
            "created_at": now, "state": {}, "fired_at": None, "reason": None, "link": None, "count": 0,
            "dismissed_at": None, "snoozed_until": None}


def apply(alerts, op, now):
    """One change to the list -> (alerts, fired). op: {add: spec} | {delete: id} | {dismiss: id} | {snooze: id, days}
    | {check: facts}. A dismissed alert stays set and fires again at its next crossing; a snoozed one is hidden from
    the triggered list until the time passes."""
    alerts = [dict(a) for a in alerts]
    if op.get("add"):
        if len(alerts) >= MAX:
            raise ValueError(f"You have {MAX} alerts; delete one first.")
        alerts.append(new(op["add"], now))
        return alerts, []
    if op.get("check") is not None:
        return alerts, check(alerts, op["check"], now)
    for k in ("delete", "dismiss", "snooze"):
        if op.get(k):
            a = next((a for a in alerts if a.get("id") == op[k]), None)
            if a is None:
                raise LookupError("No alert with that id; it may have been deleted in another tab.")
            if k == "delete":
                alerts.remove(a)
            elif k == "dismiss":
                a["dismissed_at"], a["snoozed_until"] = now, None
            else:
                days = op.get("days") or 1
                a["snoozed_until"] = stamp(datetime.fromisoformat(now.replace("Z", "+00:00")) + timedelta(days=days))
            return alerts, []
    raise ValueError("Nothing to do.")


def triggered(a, now):
    """Fired, not dismissed since, and not snoozed now: what the Alerts section lists first and the bell counts."""
    f = a.get("fired_at")
    return bool(f) and not (a.get("dismissed_at") and a["dismissed_at"] >= f) and not (a.get("snoozed_until") and a["snoozed_until"] > now)


if __name__ == "__main__":
    t0 = "2026-12-01T10:00:00"
    al = [new({"key": "TCS", "name": "TCS", "kind": "price_above", "level": 100}, t0)]
    assert [x["id"] for x in check(al, {"TCS": {"price": 120}}, t0)] == [al[0]["id"]], "fires when true"
    assert check(al, {"TCS": {"price": 130}}, t0) == [], "once per crossing"
    assert check(al, {"TCS": {"price": 90}}, t0) == [] and check(al, {"TCS": {"price": 110}}, t0), "re-arms below"
    print("alerts self-check ok")
