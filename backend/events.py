"""Events & disclosures for one NSE symbol, by rules (no AI): corporate actions (dividends, bonuses, splits, rights,
buybacks) read from NSE's free text, board meetings, announcements, insider trades (SEBI PIT) and substantial
acquisitions (SAST Reg 29). Fetched through sources.Client (polite, cached; a stale copy when NSE refuses); the
parsers are pure and return plain dicts with ISO dates. Every row keeps NSE's own text and filing link beside what was
read from it; text no rule reads stays visible, never dropped. Where the exchanges' data interfaces aren't read (the
shared site, sources.SITE_API off), their published feeds (NSE's RSS, BSE's XML) and links to the exchange instead."""
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from backend import sources
from backend.sources import BSE_HOSTS, HOSTS, NSE, Offline, allowed

ACTIONS_FROM = "01-01-2005"  # NSE's corporate-actions history starts here
AHEAD = 180  # days ahead asked for: announced ex-dates and board meetings still to come
MEETINGS_YEARS, NEWS_YEARS, PIT_YEARS = 2, 2, 2  # NEWS_YEARS = sources.documents' window: the same URL, one cache entry
IST = timezone(timedelta(hours=5, minutes=30))  # NSE's times are Indian time, without a zone


def _date(s, *fmts):
    s = " ".join(str(s or "").split()).title()
    for f in fmts or ("%d-%b-%Y",):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    return None


def _num(v):
    """NSE's numbers come as text ("566000", "258430977.5", "-"); None when there's no number."""
    try:
        x = float(str(v).replace(",", "").strip())
    except ValueError:
        return None
    return x if x == x and abs(x) != float("inf") else None


def _iso(d):
    return d.date().isoformat() if d else None


def _link(url, hosts=HOSTS):
    return url if isinstance(url, str) and allowed(url, hosts) else None


# ---------- corporate actions: NSE's subject line read by rules ----------

AMOUNT = r"(?:(?:rs|re)\.?\s*-?\s*(?P<rs>\d+(?:\.\d+)?)|(?P<pct>\d+(?:\.\d+)?)\s*%|(?P<n>\d+(?:\.\d+)?)\s*(?:/-\s*)?per\s*(?:equity\s*)?sh)"
DIVIDEND = re.compile(r"(?P<label>(?:(?:\d(?:st|nd|rd|th)|first|second|third|fourth)\s*)?"
                      r"(?:int(?:erim)?\.?|final|fin\.?|spl\.?|special)?\s*)div(?:idend)?\b\.?(?:[^%/\d]|/-)*?" + AMOUNT)
# a second dividend joined by "+" or "&" without the word: "Div- Int Re.1+Spl Rs.1.25"
DIV_JOINED = re.compile(r"[+&]\s*(?P<label>spl\.?|special|int(?:erim)?\.?|final|fin\.?)\s*[-:]?\s*" + AMOUNT)
BONUS = re.compile(r"\bbon(?:us)?\.?\s*(?:issue\s*)?[-:]?\s*(?P<a>\d+)\s*:\s*(?P<b>\d+)")
SPLIT = re.compile(r"(?:split|sub-?\s*division|\bfv\s*spl\b).*?(?:rs|re)\.?\s*(?P<a>\d+(?:\.\d+)?).*?(?:rs|re)\.?\s*(?P<b>\d+(?:\.\d+)?)")
RIGHTS = re.compile(r"\brights?\b\s*(?:issue\s*)?(?:of\s*)?[-:]?\s*(?P<a>\d+)\s*:\s*(?P<b>\d+)"
                    r"(?:[^@]*@\s*(?P<prem>premium\s*(?:of\s*)?)?(?:rs|re)\.?\s*(?P<rs>\d+(?:\.\d+)?))?")
BUYBACK = re.compile(r"\bbuy\s*-?\s*back\b(?:[^@]*@\s*(?:rs|re)\.?\s*(?P<rs>\d+(?:\.\d+)?))?")
MEETING = re.compile(r"\b(agm|annual general meeting|egm|extra ?ordinary general meeting)\b")
ORDINAL = {"2nd": "Second ", "second": "Second ", "3rd": "Third ", "third": "Third ", "4th": "Fourth ", "fourth": "Fourth ",
           "1st": "First ", "first": "First "}


def _dividend_kind(label):
    w = label.replace(".", " ").split()
    head = "Special" if {"spl", "special"} & set(w) else "Interim" if {"int", "interim"} & set(w) else \
        "Final" if {"final", "fin"} & set(w) else ""
    nth = next((ORDINAL[x] for x in w if x in ORDINAL), "") if head == "Interim" else ""
    return (nth + head.lower() + " dividend").capitalize() if head else "Dividend"


def read_action(text):
    """[{type, label, amount (Rs a share), pct (of face value), ratio, from_fv, to_fv, price}] read from one NSE subject
    line, in the order they appear; [] when no rule reads it. Each item keeps only what the text states: a dividend
    given as a percentage stays a percentage (NSE's row has today's face value, not the one paid on)."""
    t = " ".join(str(text or "").lower().split())
    found = []
    for m in [*DIVIDEND.finditer(t), *DIV_JOINED.finditer(t)]:
        rs = m["rs"] or m["n"]
        found.append((m.start(), {"type": "dividend", "label": _dividend_kind(m["label"]),
                                  "amount": float(rs) if rs else None, "pct": float(m["pct"]) if m["pct"] else None}))
    for m in BONUS.finditer(t):
        found.append((m.start(), {"type": "bonus", "label": "Bonus", "ratio": f"{m['a']}:{m['b']}"}))
    for m in SPLIT.finditer(t):
        found.append((m.start(), {"type": "split", "label": "Split", "from_fv": float(m["a"]), "to_fv": float(m["b"])}))
    for m in RIGHTS.finditer(t):
        found.append((m.start(), {"type": "rights", "label": "Rights", "ratio": f"{m['a']}:{m['b']}",
                                  "price": float(m["rs"]) if m["rs"] else None, "premium": bool(m["prem"])}))
    for m in BUYBACK.finditer(t):
        found.append((m.start(), {"type": "buyback", "label": "Buyback", "price": float(m["rs"]) if m["rs"] else None}))
    if not found:  # a meeting with nothing else: said as such, not "not read"
        for m in MEETING.finditer(t):
            found.append((m.start(), {"type": "meeting", "label": "AGM" if m[1].startswith(("agm", "annual")) else "EGM"}))
            break
    return [x for _, x in sorted(found, key=lambda f: f[0])]


def actions(rows, today):
    """NSE's corporate-action rows as [{ex_date, record_date, book_closure, text, items, upcoming, face_value}]:
    upcoming (ex-date today or later) first, soonest first, then history newest first."""
    out = []
    for x in rows if isinstance(rows, list) else []:
        if not isinstance(x, dict):
            continue
        ex, rec = _date(x.get("exDate")), _date(x.get("recDate"))
        bc = [_iso(_date(x.get("bcStartDate"))), _iso(_date(x.get("bcEndDate")))]
        text = " ".join(str(x.get("subject") or "").split())
        out.append({"ex_date": _iso(ex), "record_date": _iso(rec), "book_closure": bc if all(bc) else None,
                    "text": text, "items": read_action(text), "face_value": _num(x.get("faceVal")), "source": "NSE", "url": None,
                    "upcoming": bool(ex and ex.date() >= today.date())})
    return _order(out, "ex_date")


# ---------- board meetings ----------

GENERIC = re.compile(r"^board meeting intimation$|has informed the exchange", re.I)
INFORMED = re.compile(r"^.{0,200}?has informed the exchange\s*(?:about|regarding|that|of)?\s*[:,-]?\s*", re.I)


def meetings(rows, today):
    """[{date, purpose, detail, url, upcoming}], one per meeting date: NSE lists a meeting twice (the signed intimation
    and its XBRL copy), so the rows of a date are read as one. Upcoming first, soonest first; then newest first."""
    by = {}
    for x in rows if isinstance(rows, list) else []:
        d = _date(x.get("bm_date")) if isinstance(x, dict) else None
        if d:
            by.setdefault(d, []).append(x)
    out = []
    for d, xs in by.items():
        purposes = [" ".join(str(x.get("bm_purpose") or "").split()) for x in xs]
        purpose = next((p for p in purposes if p and not GENERIC.search(p)), "Board meeting")
        detail = max((INFORMED.sub("", " ".join(str(x.get("bm_desc") or "").split())) for x in xs), key=len, default="")
        links = [u for u in (_link(x.get("attachment")) for x in xs) if u]
        url = next((u for u in links if u.lower().endswith(".pdf")), links[0] if links else None)
        out.append({"date": _iso(d), "purpose": purpose, "detail": detail if detail != purpose else "", "url": url,
                    "upcoming": d.date() >= today.date()})
    return _order(out, "date")


# ---------- announcements ----------

def announcements(rows, since=None):
    """[{date (ISO date-time, Indian time), category, subject, url, new}], newest first. new: filed after `since` (the
    model's last review, a naive Indian-time datetime). The subject drops NSE's "X has informed the Exchange about"."""
    out = []
    for x in rows if isinstance(rows, list) else []:
        d = _date(x.get("an_dt"), "%d-%b-%Y %H:%M:%S", "%d-%b-%Y") if isinstance(x, dict) else None
        if not d:
            continue
        text = " ".join(str(x.get("attchmntText") or "").split())
        subject = INFORMED.sub("", text) or text
        out.append({"date": d.isoformat(timespec="minutes"), "category": " ".join(str(x.get("desc") or "Other").split()),
                    "subject": subject[:1].upper() + subject[1:], "url": _link(x.get("attchmntFile")), "source": "NSE",
                    "new": bool(since and d > since)})
    return sorted(out, key=lambda r: r["date"], reverse=True)


# ---------- insider trades (SEBI PIT) and substantial acquisitions (SAST Reg 29) ----------

def insider(rows):
    """[{person, category, type (Buy, Sell, Pledge...), quantity, value (Rs), before, before_pct, after, after_pct,
    from, to, reported, mode, security, url}], newest trade first; NSE's exact repeats dropped."""
    out, seen = [], set()
    for x in rows if isinstance(rows, list) else []:
        if not isinstance(x, dict):
            continue
        r = {"person": " ".join(str(x.get("acqName") or "").split()), "category": x.get("personCategory") or None,
             "type": x.get("tdpTransactionType") or None, "quantity": _num(x.get("secAcq")), "value": _num(x.get("secVal")),
             "before": _num(x.get("befAcqSharesNo")), "before_pct": _num(x.get("befAcqSharesPer")),
             "after": _num(x.get("afterAcqSharesNo")), "after_pct": _num(x.get("afterAcqSharesPer")),
             "from": _iso(_date(x.get("acqfromDt"))), "to": _iso(_date(x.get("acqtoDt"))),
             "reported": _iso(_date(str(x.get("date") or "")[:11])), "mode": x.get("acqMode") or None,
             "security": x.get("secType") or None, "url": _link(x.get("xbrl"))}
        key = tuple(r.values())
        if key not in seen:
            seen.add(key)
            out.append(r)
    return sorted(out, key=lambda r: r["to"] or r["reported"] or "", reverse=True)


def promoter_summary(rows, today, days=365):
    """Net promoter buying (+) or selling (-) in the last `days` by trade date, from the PIT rows whose category names
    a promoter (Promoters, Promoter Group): {bought, sold, net (Rs), shares_net, trades, since}. Pledges, gifts and other
    types that are not a buy or a sell are left out."""
    since = (today - timedelta(days=days)).date().isoformat()
    s = {"bought": 0.0, "sold": 0.0, "shares_net": 0.0, "trades": 0, "since": since}
    for r in rows:
        kind = (r["type"] or "").lower()
        day = r["to"] or r["reported"] or ""
        if "promoter" in (r["category"] or "").lower() and since <= day <= today.date().isoformat() and kind in ("buy", "sell"):
            sign = 1 if kind == "buy" else -1
            s["bought" if sign > 0 else "sold"] += r["value"] or 0
            s["shares_net"] += sign * (r["quantity"] or 0)
            s["trades"] += 1
    s["net"] = s["bought"] - s["sold"]
    return s


def sast(rows):
    """[{person, promoter, type (Acquisition, Sale...), quantity, pct, before, before_pct, after, after_pct, from, to,
    reported, mode, regulation, url}], newest first. NSE gives the holding after; before = after less the change."""
    out = []
    for x in rows if isinstance(rows, list) else []:
        if not isinstance(x, dict):
            continue
        acq, sold = _num(x.get("noOfShareAcq")) or 0, _num(x.get("noOfShareSale")) or 0
        acq_p, sold_p = _num(x.get("totAcqShare")) or 0, _num(x.get("totSaleShare")) or 0
        after, after_p = _num(x.get("noOfShareAft")), _num(x.get("totAftShare"))
        span = [_date(s.strip(), "%d-%b-%Y") for s in str(x.get("acquirerDate") or "").split(" to ")]
        moved = acq or sold
        out.append({"person": " ".join(str(x.get("acquirerName") or "").split()), "promoter": x.get("promoterType") == "Y",
                    "type": x.get("acqSaleType") or None, "quantity": moved or None, "pct": (acq_p or sold_p) if moved else None,
                    "before": after - acq + sold if after is not None and moved else None,
                    "before_pct": round(after_p - acq_p + sold_p, 4) if after_p is not None and moved else None,
                    "after": after, "after_pct": after_p, "from": _iso(span[0]), "to": _iso(span[-1]),
                    "reported": _iso(_date(str(x.get("timestamp") or "")[:11])), "mode": x.get("acquisitionMode") or None,
                    "regulation": x.get("regType") or None, "url": _link(x.get("attachement"))})
    return sorted(out, key=lambda r: r["to"] or r["reported"] or "", reverse=True)


# ---------- published feeds: what the shared site reads (the exchanges' own files, never their data interfaces) ----------

NSE_RSS = "https://nsearchives.nseindia.in/content/RSS/Online_announcements.xml"  # the latest announcements, all companies
BSE_NEWS = "https://www.bseindia.com/data/xml/announcements.xml"  # the same from BSE, keyed by scrip code
BSE_ACTIONS = "https://www.bseindia.com/data/XML/CorpActionFeed.aspx"  # corporate actions going ex today
FEED_AGE = 15 * 60  # a feed is read again after this: a short-lived copy of one file, never a store of filings


def _norm(name):
    """A company name for matching across feeds: 'Indian Oil Corporation Ltd (530965)' = 'Indian Oil Corporation
    Limited' (server._norm's rule, less a trailing scrip code)."""
    name = re.sub(r"\(\d+\)\s*$", "", str(name or ""))
    return re.sub(r"\b(limited|ltd|the|india|co|company)\b|[^a-z0-9]", "", name.lower())


def _items(data):
    """An RSS feed's <item>s as {child tag: text}; [] for anything that isn't a plain feed (no DTDs or entities)."""
    if not data or b"<!DOCTYPE" in data[:4096].upper() or b"<!ENTITY" in data.upper():
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    return [{c.tag: " ".join((c.text or "").split()) for c in it} for it in root.iter("item")]


def _is_feed(data):
    return b"<rss" in data[:1024]


def _cap(s):
    return s[:1].upper() + s[1:]


def nse_feed(data, sym, name=None, since=None):
    """announcements()' rows from NSE's RSS of the latest announcements: this company's, by its symbol at the start of
    the filing's file name (IOC_03122026...pdf) or by its name. The category is the description's "|SUBJECT:" part."""
    want, out = _norm(name), []
    for x in _items(data):
        url = _link(x.get("link"))
        mine = bool(url) and url.rsplit("/", 1)[-1].upper().startswith(sym.upper() + "_")
        d = _date(x.get("pubDate"), "%d-%b-%Y %H:%M:%S")
        if d and (mine or (want and _norm(x.get("title")) == want)):
            text, _, cat = (x.get("description") or "").partition("|SUBJECT:")
            subject = INFORMED.sub("", text.strip()) or text.strip()
            out.append({"date": d.isoformat(timespec="minutes"), "category": cat.strip() or "Announcement",
                        "subject": _cap(subject), "url": url, "new": bool(since and d > since), "source": "NSE"})
    return out


def bse_feed(data, name, since=None):
    """announcements()' rows from BSE's feed of the latest announcements, matched by company name. BSE repeats a
    filing under each of a company's scrip codes (its bonds too): one row per filing."""
    want, out, seen = _norm(name), [], set()
    for x in _items(data) if want else []:
        url = _link(x.get("link"), BSE_HOSTS)
        d = _date(x.get("pubDate"), "%d-%b-%Y %H:%M:%S")
        key = url or x.get("description")
        if d and _norm(x.get("title")) == want and key not in seen:
            seen.add(key)
            out.append({"date": d.isoformat(timespec="minutes"), "category": "Announcement", "subject": _cap(x.get("description") or ""),
                        "url": url, "new": bool(since and d > since), "source": "BSE"})
    return out


def bse_actions(data, name, today):
    """actions()' rows from BSE's corporate-actions feed (actions going ex today): this company's equity ones, matched
    by name. Its PURPOSE is read by the same rules as NSE's text, and kept beside them."""
    want, out = _norm(name), []
    for x in _items(data) if want else []:
        m = re.match(r"(.*?)\s*\(\d+\)\s*-\s*EX Date\s*:\s*(.+)$", x.get("title") or "", re.I)
        f = {k.strip().upper(): v.strip() for k, _, v in (p.partition(":") for p in (x.get("description") or "").split("|"))}
        if not m or _norm(m[1]) != want or "EQUITY" not in f.get("SEGMENT", "").upper():
            continue
        ex, rec = _date(m[2], "%d %b, %Y"), _date(f.get("RD DATE"), "%d %b, %Y")
        bc = [_iso(_date(f.get("BC START DATE"), "%d %b, %Y")), _iso(_date(f.get("BC END DATE"), "%d %b, %Y"))]
        text = f.get("PURPOSE", "")
        out.append({"ex_date": _iso(ex), "record_date": _iso(rec), "book_closure": bc if all(bc) else None, "text": text,
                    "items": read_action(text), "face_value": None, "source": "BSE", "url": _link(x.get("link"), BSE_HOSTS),
                    "upcoming": bool(ex and ex.date() >= today.date())})
    return out


# ---------- fetching: one request per list, each list on its own so one refusal leaves the rest ----------

NOT_PUBLISHED = getattr(sources, "NotPublished", ())  # raised on the shared site for an exchange's data interface
PAGES = {"actions": "corporate-filings-actions", "meetings": "corporate-filings-board-meetings",
         "announcements": "corporate-filings-announcements", "insider": "corporate-filings-insider-trading"}
WHAT = {"actions": "Corporate actions", "meetings": "Board meetings", "announcements": "Announcements",
        "insider": "Insider trades", "sast": "Substantial-acquisition disclosures"}
FEEDS = {"actions": "BSE’s published feed of corporate actions going ex today",
         "announcements": "NSE’s and BSE’s published feeds of the latest announcements"}


def links(sym, k):
    """Where a list can be read by hand: NSE's filings page for it, the company's NSE page, and BSE's list where it
    has one."""
    q = urllib.parse.quote(sym)
    out = [{"label": f"{WHAT[k]} on NSE", "url": f"{NSE}/companies-listing/{PAGES[k]}?symbol={q}"}] if k in PAGES else []
    out.append({"label": f"{sym} on NSE", "url": f"{NSE}/get-quotes/equity?symbol={q}"})
    if k in ("actions", "announcements"):
        out.append({"label": "BSE’s list", "url": "https://www.bseindia.com/corporates/" + ("corporates_act.html" if k == "actions" else "ann.html")})
    return out


def _note(k, sym):
    """A list the shared site doesn't read in full: said plainly, with where to read it. Never an error."""
    have = f" Shown here: only {FEEDS[k]}." if k in FEEDS else ""
    return {"rows": [], "error": None, "at": None, "links": links(sym, k),
            "note": f"{WHAT[k]} in full come from NSE’s data service, which this shared site doesn’t read.{have} "
                    "The app on your computer lists them in full; or read them on the exchange."}


def _at(age):
    return (datetime.now(IST) - timedelta(seconds=age or 0)).isoformat(timespec="seconds")


def _naive_ist(since):
    if since and since.tzinfo:
        return since.astimezone(IST).replace(tzinfo=None)
    return since


def _order(rows, key):
    """Upcoming first, soonest first; then the rest newest first."""
    up = sorted((r for r in rows if r["upcoming"]), key=lambda r: r[key] or "")
    return up + sorted((r for r in rows if not r["upcoming"]), key=lambda r: r[key] or "", reverse=True)


def actions_url(sym, today):
    """NSE's corporate actions for a symbol, asked on `today` (the cache keeps one copy per day asked; the Portfolio
    page looks for it)."""
    q = urllib.parse.quote(sym)
    return f"{NSE}/api/corporates-corporateActions?index=equities&symbol={q}&from_date={ACTIONS_FROM}&to_date={today + timedelta(days=AHEAD):%d-%m-%Y}"


def _back(today, years):
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 29 February
        return today.replace(year=today.year - years, day=28)


def meetings_url(sym, today):
    """NSE's board meetings for a symbol, asked on `today` (one cached copy per day asked, as actions_url; Coverage's
    calendar looks for it)."""
    q = urllib.parse.quote(sym)
    return f"{NSE}/api/corporate-board-meetings?index=equities&symbol={q}&from_date={_back(today, MEETINGS_YEARS):%d-%m-%Y}&to_date={today + timedelta(days=AHEAD):%d-%m-%Y}"


def pit_url(sym, today):
    """NSE's insider trades (SEBI PIT) for a symbol, the last PIT_YEARS to `today`: one cache entry per day asked (the
    Insiders & deals page reads the newest one kept)."""
    return f"{NSE}/api/corporates-pit?index=equities&symbol={urllib.parse.quote(sym)}&from_date={_back(today, PIT_YEARS):%d-%m-%Y}&to_date={today:%d-%m-%Y}"


def sast_url(sym):
    """NSE's substantial-acquisition disclosures (SAST Reg 29) for a symbol: all of them, one cache entry."""
    return f"{NSE}/api/corporate-sast-reg29?index=equities&symbol={urllib.parse.quote(sym)}"


def fetch(c, sym, since=None, today=None, bse=None, name=None, site_api=None):
    """Everything on the page for an NSE symbol: {symbol, since, site_api, actions, meetings, announcements, insider,
    sast}, each {rows, error (plain words, or None), at (when the exchange answered, ISO)}; insider also has `summary`.
    `since`: the model's last review, for "new since your review".
    The shared site (sources.SITE_API False) never asks NSE's data interface: a list there carries a `note` and `links`
    to read it on the exchange, and announcements and today's corporate actions come from the published feeds (NSE's
    RSS, BSE's XML; `bse` is BSE's client, `name` the company's name to match them by)."""
    today = today or datetime.now(IST).replace(tzinfo=None)
    site_api = getattr(sources, "SITE_API", True) if site_api is None else site_api
    q = urllib.parse.quote(sym)
    urls = {
        "actions": actions_url(sym, today),
        "meetings": meetings_url(sym, today),
        "announcements": f"{NSE}/api/corporate-announcements?index=equities&symbol={q}&from_date={_back(today, NEWS_YEARS):%d-%m-%Y}&to_date={today:%d-%m-%Y}",
        "insider": pit_url(sym, today),
        "sast": sast_url(sym),
    }
    since = _naive_ist(since)
    read = {"actions": lambda d: actions(d, today), "meetings": lambda d: meetings(d, today),
            "announcements": lambda d: announcements(d, since),
            "insider": lambda d: insider(d.get("data") if isinstance(d, dict) else d),
            "sast": lambda d: sast(d.get("data") if isinstance(d, dict) else d)}
    out = {"symbol": sym, "since": since.isoformat(timespec="minutes") if since else None, "site_api": site_api}
    for k, url in urls.items():
        if not site_api:
            out[k] = _note(k, sym)
            continue
        try:
            d, age = c.json(url)
            out[k] = {"rows": read[k](d), "error": None, "at": _at(age)}
        except NOT_PUBLISHED:
            out[k] = _note(k, sym)
        except Offline as e:
            out[k] = {"rows": [], "error": str(e), "at": None}
    # where NSE's data interface isn't read: what the published feeds carry
    feeds = {"announcements": [(c, NSE_RSS, lambda b: nse_feed(b, sym, name, since))]
             + ([(bse, BSE_NEWS, lambda b: bse_feed(b, name, since))] if bse and name else []),
             "actions": [(bse, BSE_ACTIONS, lambda b: _order(bse_actions(b, name, today), "ex_date"))] if bse and name else []}
    for k, srcs in feeds.items():
        if not out[k].get("note"):
            continue
        errors = []
        for client, url, parse in srcs:
            try:
                data, age = client.get(url, FEED_AGE, check=_is_feed)
                out[k]["rows"] += parse(data)
                out[k]["at"] = _at(age)
            except Offline as e:
                errors.append(str(e))
        out[k]["error"] = " ".join(errors) or None
        if k == "announcements":  # NSE's and BSE's together, newest first
            out[k]["rows"].sort(key=lambda r: r["date"], reverse=True)
    out["insider"]["summary"] = promoter_summary(out["insider"]["rows"], today)
    return out


