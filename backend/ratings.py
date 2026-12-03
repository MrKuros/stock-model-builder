"""Credit ratings of a listed company, by rules (no AI). A listed company must tell the exchange about every rating action
on its loans and debt (SEBI's listing rules, Regulation 30). This module finds those filings among its announcements,
opens each filing's letter (a PDF on the exchange's archive) and reads, line by line: the rating agency (CRISIL, ICRA,
CARE, India Ratings, Acuite, Brickwork, Infomerics), the instrument (bank loans, debentures, commercial paper...), the
rating ("CRISIL AA+", "[ICRA]A1+"), the outlook, and the action (assigned, reaffirmed, upgraded...), with the page.

Where the data comes from: on the app on your computer, NSE's list of the company's announcements (the same request
as events.fetch's, one cache entry); on the shared site (sources.SITE_API off), only NSE's and BSE's published feeds
of the latest announcements. The letters are files the exchanges publish (nsearchives.nseindia.in, bseindia.com), read
on demand through the polite client and linked. Nothing from the rating agencies' own sites is fetched or kept.
The shared site has no PDF reader (pdftotext): there the visitor's browser reads each letter's pages (pdf.js, laid out
like pdftotext) and sends their text back to read_filing, the same rules. The letter comes from the visitor's own file,
or from the exchange's archive, passed through as it is fetched and never kept (letter_file).

A rating scale has an order, so a move is an upgrade or a downgrade: long-term AAA (safest) > AA+ > AA > ... > D
(in default); short-term A1+ > A1 > ... > A4 > D. BBB- and A3 are the lowest "investment grade" ratings."""
import re
import urllib.parse
from datetime import datetime, timedelta

from backend import ai, events, sources
from backend.sources import BSE_HOSTS, HOSTS, NSE, Offline, allowed

LONG = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
        "C+", "C", "C-", "D"]
SHORT = ["A1+", "A1", "A2+", "A2", "A3+", "A3", "A4+", "A4", "D"]
LOWEST_GOOD = {"long": LONG.index("BBB-"), "short": SHORT.index("A3")}  # investment grade down to these
AGENCIES = {"crisil": "CRISIL", "icra": "ICRA", "care": "CARE", "ind": "India Ratings", "acuite": "Acuite",
            "acuité": "Acuite", "bwr": "Brickwork", "ivr": "Infomerics"}
MAX_LETTERS = 12  # filings opened per request, newest first; one a second the first time, then from the cache
MAX_LETTER = 20 << 20  # a letter with the agency's rationale attached runs to a few MB
PASS_MAX = 4 << 20  # a letter passed on to a visitor's browser: the hosted functions answer at most 4.5 MB
# The published letters a visitor may have fetched: NSE's archive, and BSE's filing attachments (AttachLive for the
# latest, AttachHis for older ones). Never the exchanges' websites themselves.
LETTER_HOSTS = frozenset({"nsearchives.nseindia.in", "nsearchives.nseindia.com", "www.bseindia.com"})
NO_READER = "This server has no PDF reader; your browser opens the letter instead."

# A rating as the letters print it: the agency's prefix, then the grade: "CRISIL AA+/Stable", "[ICRA] 'AA'",
# "CARE A1+ (A One Plus)", "IND AAA", "ACUITE AA-", "BWR A1+", "IVR AA". The grade must be upper case and stand alone,
# so "Ind AS" (the accounting standards) is never a rating.
_AG = r"(?<![A-Za-z])(?P<ag>CRISIL|Crisil|\[ICRA\]|ICRA|CARE|IND|Ind|ACUITE|Acuite|ACUITÉ|BWR|IVR)"
_GRADE = r"(?P<g>A[1-4]\+?|AAA|AA[+-]?|BBB[+-]?|BB[+-]?|A[+-]?|B[+-]?|C[+-]?|D)(?![A-Za-z0-9+])"
TOKEN = re.compile(_AG + r"[ \t‘’'\"“”]*" + _GRADE)
# a table cell that ends with the agency's name, its grade on the line below ("IND A-/Stable/ IND" over "BBB+/Stable")
CELL_END = re.compile(_AG + r"[ \t‘’'\"“”]*(?= {2,}|$)")
GRADE = re.compile(r"[‘'\"“]?" + _GRADE)
FROM = re.compile(r"\b(?:from|was|existing|erstwhile|earlier|previous(?:ly)?)\b[\s:‘’'\"“”(]*$", re.I)
TO = re.compile(r"\b(?:upgrad|downgrad|revis|lower|rais)\w*\s+to\b", re.I)  # "[ICRA] 'AA'  Upgraded to ...": the old one
# a table's column heads: "Existing Rating", "Revised Credit Rating", or the word alone ("Existing      Revised")
COL_WAS = re.compile(r"\b(?:previous|existing|erstwhile|earlier|old)(?:\s+(?:credit\s+)?rating\b|(?= {3,}|$))", re.I)
COL_NOW = re.compile(r"\b(?:current|revised|new|present)(?:\s+(?:credit\s+)?rating\b|(?= {3,}|$))", re.I)
NOT_NOW = re.compile(r"(?:removed\s+from|\boff|resolv\w*|out\s+of)\s+(?:the\s+)?$", re.I)  # "removed from Rating Watch"
FOR = re.compile(r"[\s/;:,’'”)]*(?:(?:stable|positive|negative|developing)\b[\s,;)]*)?(?:outlook\s*)?(?:for|on|of)\b", re.I)
OUTLOOK = re.compile(r"\b(stable|positive|negative|developing)\b", re.I)
WATCH = re.compile(r"(?<!off )(?:rating|credit)\s+watch\s+(?:with\s+)?(negative|positive|developing)", re.I)
RW = re.compile(r"\bRW([NPD])I?\b")  # CARE's and Infomerics' short forms: (RWN), /RWNI = rating watch, negative
WATCH_WORD = {"N": "negative", "P": "positive", "D": "developing"}
ACTIONS = [("upgraded", r"upgrad|raised"), ("downgraded", r"downgrad|lowered"), ("withdrawn", r"withdr[ae]w"),
           ("placed on watch", r"placed\s+(?:on|under)\s+(?:rating\s+|credit\s+)?watch"),
           ("reaffirmed", r"re-?\s?affirm|\baffirm|retain|maintain"), ("assigned", r"assign|\bnew\b"),
           ("revised", r"revis")]
INSTRUMENTS = [  # what a rating is for, read from the words beside it; the bank-loan rule last (its words are common)
    ("Commercial paper", r"commercial\s*paper|\bpaper\b|\bcp\b"),
    ("Non-convertible debentures", r"debenture|\bncds?\b|non[\s-]*convertible|\bmld\b|market\s*linked"),
    ("Certificates of deposit", r"certificate"),
    ("Fixed deposits", r"fixed\s*deposit|\bfds?\b|deposit\s*programme"),
    ("Bonds", r"\bbonds?\b|tier\s*(?:i|ii|1|2)\b|perpetual|subordinat"),
    ("Short-term debt", r"short[\s-]*term\s*(?:debt|instrument|borrowing)"),
    ("Issuer rating", r"issuer|corporate\s*(?:credit|family)"),
    ("bank facilities", r"\bbank|facilit|term\s*loan|working\s*capital|cash\s*credit|letter\s*of\s*credit|\bfund\b"),
]
# An agency's own document attached after the company's letter (a rationale or press release): its rating history
# and the other companies it names are not this company's current ratings. Only its summary table is read.
AGENCY_PAGE = re.compile(r"key rating drivers|analytical approach|rating history|detailed rationale|research update|"
                         r"rating sensitivities|summary of rating action|^\s*(?:press release|rating rationale)\s*$", re.I | re.M)
# an agency document's first page carries its date at the top ("September 25, 2026 | Mumbai", "Sep 02, 2026")
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATED = re.compile(rf"\b(?:\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH},?\s+|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+)\d{{4}}\b", re.I)
COMPANY = re.compile(r"[A-Z][\w&.,'’() -]{2,80}?\b(?:Limited|Ltd)\b")
# a rating split over two lines of prose ("...rating of CARE" / "AAA/Stable"): joined before reading
SPLIT = re.compile(r"(CRISIL|Crisil|\[ICRA\]|ICRA|CARE|IND|ACUITE|BWR|IVR)[ \t]*\n[ \t]*"
                   r"(?=[‘'\"“]?(?:A[1-4]|AAA|AA|BBB|BB|A|B|C|D)(?![A-Za-z0-9]))")
SPELLED = re.compile(r"(?<=[A-Z\]] )A One( Plus)?\b")
# an agency's page of what each symbol means ("IVR AAA  Securities with this rating are considered..."): not ratings
SCALE_PAGE = re.compile(r"with this rating are considered|rating symbols? and definitions|rating scale", re.I)
ABROAD = re.compile(r"S&P|Standard\s*&\s*Poor|Moody|Fitch Ratings", re.I)  # international scales: not read here
# the heading that ends an agency document's summary table: a line of its own ("Rationale", "Analytical Approach")
SUMMARY_END = re.compile(r"^[ \t]*(?:rationale|detailed rationale|rating action rationale|rationale and key rating drivers|"
                         r"key rating drivers|analytical approach)[ \t]*$", re.I | re.M)
RATING_FILING = re.compile(r"credit\s*rating", re.I)  # NSE's categories: Credit Rating, Credit Rating- New / Revision
NOT_CREDIT = re.compile(r"\besg\b|sustainab|environmental,? social|monitoring agency", re.I)


def scale(g):
    """'long' (AAA...D) or 'short' (A1+...A4, D) for a grade."""
    return "short" if re.match(r"A[1-4]", g) else "long"


def rank(g, sc=None):
    """A grade's place on its scale, 0 = the best (AAA, A1+); None if it isn't on it."""
    order = SHORT if (sc or scale(g)) == "short" else LONG
    return order.index(g) if g in order else None


def investment_grade(g, sc=None):
    sc = sc or scale(g)
    r = rank(g, sc)
    return r is not None and r <= LOWEST_GOOD[sc]


def compare(new, old):
    """'upgraded', 'downgraded' or None (the same grade, or different scales)."""
    if not old or scale(new) != scale(old):
        return None
    a, b = rank(new), rank(old)
    return None if a is None or b is None or a == b else "upgraded" if a < b else "downgraded"


def is_rating(category, subject=""):
    """Is this filing a credit rating (not an ESG rating, which companies file under the same category)?"""
    text = f"{category or ''} {subject or ''}"
    return bool(RATING_FILING.search(text)) and not NOT_CREDIT.search(text)


def _instrument(window, sc):
    """The instrument named in the text parts beside a rating, nearest first; by the scale when none is named."""
    for i, part in enumerate(window):
        low = part.lower()
        best = max(((m.end(), name) for name, rx in INSTRUMENTS for m in re.finditer(rx, low)), default=None)
        if best:
            name = best[1]
            return f"{'Long' if sc == 'long' else 'Short'}-term bank facilities" if name == "bank facilities" else name
        if i == 0 and re.search(r"(?:long|short)[\s-]*term\s+rating", low):
            break  # its own row says "Long Term Rating": not the instrument of the row above
    return f"{'Long' if sc == 'long' else 'Short'}-term rating"


def _action(texts):
    for t in texts:
        for name, rx in ACTIONS:
            if re.search(rx, t, re.I):
                return name
    return None


def _join_cells(lines):
    """A table cell that ends with the agency's name and has the grade on the line below, at the same place, is read
    as one rating: the grade moves up beside the name (over the spaces after it) and leaves the line below."""
    lines = list(lines)
    for i in range(len(lines) - 1):
        for m in CELL_END.finditer(lines[i]):
            p, nxt = m.start(), lines[i + 1]
            g = next((x for x in GRADE.finditer(nxt) if abs(x.start() - p) <= 4 and (x.start() == 0 or nxt[x.start() - 1] == " ")), None)
            if not g:
                continue
            end = nxt.find("  ", g.start())
            end = len(nxt) if end < 0 else end
            cell, rest = nxt[g.start():end], lines[i][m.end():]
            room = len(rest) - len(rest.lstrip(" "))
            lines[i] = lines[i][:m.end()] + " " + cell + (rest[len(cell) + 1:] if room > len(cell) + 1 else "  " + rest.lstrip(" "))
            lines[i + 1] = nxt[:g.start()] + " " * (end - g.start()) + nxt[end:]
            break  # one join a line: the columns after it moved
    return lines


def _cell(line, x):
    """The table cell of a layout line that starts near column x: up to the next gap of three spaces."""
    s = max(0, x - 6)  # a cell's lines are centred or ragged: it may start a little left of the rating
    while 0 < s < len(line) and line[s - 1] != " ":
        s += 1  # not from the middle of the word to its left
    seg = line[s:]
    body = seg.lstrip(" ")
    if len(seg) - len(body) > 10:
        return ""  # nothing at that place: the next words belong to another column
    return body[:m.start()] if (m := re.search(r" {3,}", body)) else body


def read_page(text, page, summary_only=False):
    """[{agency, grade, scale, instrument, outlook, watch, action, previous (bool), col, line, page}] for every rating
    printed on one page of layout text (pdftotext -layout: a table's row stays on one line, its columns in place)."""
    if summary_only:
        m = SUMMARY_END.search(text)
        text = text[:m.start()] if m else text
    # "IVR A One Plus" is A1+ written out: the short form, padded so the columns after it stay in place
    text = SPELLED.sub(lambda m: ("A1+" if m[1] else "A1").ljust(len(m[0])), text)
    lines = _join_cells(SPLIT.sub(r"\1 ", text).splitlines())
    out = []
    for i, line in enumerate(lines):
        found = list(TOKEN.finditer(line))
        for j, m in enumerate(found):
            ag, g = AGENCIES[m["ag"].strip("[]").lower()], m["g"]
            sc = scale(g)
            x = m.start()
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            right = line[m.end():found[j + 1].start() if j + 1 < len(found) else None]
            below = [_cell(lines[k], x) for k in range(i + 1, min(i + 6, len(lines)))]  # the cell under it
            above = _cell(lines[i - 1], x) if i else ""  # "Reaffirmed at" over a revised rating
            wrap = nxt[:60] if len(line.rstrip()) - m.end() < 25 and "   " not in line.strip() else ""  # prose goes on
            left = line[:x]
            # the words just before it, from the cell above when it starts its line ("upgraded from" / "[ICRA]AA")
            above_cells = [lines[k][max(0, x - 2):].rstrip() for k in (i - 1, i - 2) if k >= 0]
            starts_cell = not left.strip() or left.endswith("  ")
            before = left + " " + (next((s for s in above_cells if s), "") if starts_cell else "")
            if summary_only and not any(re.search(rx, left + " " + nxt[:x].lower(), re.I) for _, rx in INSTRUMENTS):
                continue  # in an agency's document only its summary table's rows (an instrument beside the rating)
            # where the instrument is named: in a table row, its own cell or the one under it (a label over two
            # lines); in prose, the words before, or after it ("Crisil AA+/Stable for its subordinated debt")
            table = re.search(r"\S {3,}\S", line.strip())
            window = [left, nxt[:x] if table else right if FOR.match(right) else "",
                      lines[i - 1] if i else "", lines[i - 2] if i > 1 else ""]
            tail = f"{right} {wrap}"
            o = OUTLOOK.search(tail) if sc == "long" else None
            near = " ".join([right, *below, wrap])
            w = WATCH.search(near)
            w = None if w and NOT_NOW.search(near[:w.start()]) else w
            rw = RW.match(right.lstrip(" /;(")) if not w else None
            out.append({"agency": ag, "grade": g, "scale": sc, "instrument": _instrument(window, sc),
                        "outlook": o[1].capitalize() if o else None,
                        "watch": w[1].lower() if w else WATCH_WORD[rw[1]] if rw else None,
                        "action": _action([right, above, *below[:1], left, line]),
                        "previous": bool(FROM.search(before[-50:]) or TO.search(right)), "col": x, "line": i, "page": page})
    # Two ratings of one agency and scale side by side, neither marked: an earlier and a current column. The earlier
    # is the left one, unless the table's header puts "Current Rating" left of "Previous Rating". A rating alone on
    # its row under such a header is in the column it sits nearer.
    cols = _columns(lines)
    was_left = not cols or cols[1] < cols[2]
    pairs = [(a, b) for a, b in zip(out, out[1:]) if (a["line"], a["agency"], a["scale"]) == (b["line"], b["agency"], b["scale"])
             and not a["previous"] and not b["previous"]]
    for a, b in pairs:
        (a if was_left else b)["previous"] = True
    if cols:
        paired = [t for p in pairs for t in p]
        was = [t["col"] for t in paired if t["previous"]] or [cols[1]]
        now = [t["col"] for t in paired if not t["previous"]] or [cols[2]]
        wx, nx = sum(was) / len(was), sum(now) / len(now)
        for t in out:
            row = lines[t["line"]]
            if t not in paired and t["line"] > cols[0] and (not row[:t["col"]].strip() or re.search(r"\S {3,}\S", row.strip())):
                t["previous"] = t["previous"] or abs(t["col"] - wx) < abs(t["col"] - nx)
    return out


def _columns(lines):
    """(header line, column of the earlier ratings, column of the current ones) for a table headed "Existing Rating" /
    "Previous Rating" and "Revised Rating" / "Current Rating" (the second word may sit on a line next to the first),
    in either order; None when the page has no such table."""
    for i, line in enumerate(lines):
        p = COL_WAS.search(line)
        if p:
            for k in range(max(0, i - 1), min(len(lines), i + 3)):
                n = COL_NOW.search(lines[k])
                if n:
                    return max(i, k), p.start(), n.start()
    return None


def _page_kinds(pages, name=None):
    """Which pages to read, and whether for a summary table only: the company's own letter (and an agency's letter
    sent with it) in full, up to the first page of an agency's document; after that only the first page of each
    agency document (dated at its top), for its summary table, unless it heads another company's name (a subsidiary)."""
    plan, seen = [], False
    want = events._norm(name) if name else ""
    for n, text in enumerate(pages, 1):
        agency = bool(AGENCY_PAGE.search(text) or SUMMARY_END.search(text))
        head = "\n".join([x for x in text.splitlines() if x.strip()][:6])
        names = [events._norm(x) for x in COMPANY.findall(head)]
        other = bool(want and names and not any(x and (x in want or want in x) for x in names))
        if SCALE_PAGE.search(text):
            continue  # what each symbol means: not a rating (and it doesn't end the company's letter)
        if not seen and not agency:
            plan.append((n, False))
        elif any(len(x.strip()) <= 60 and DATED.search(x) for x in head.splitlines()[:4]) and not other:
            plan.append((n, True))
        seen = seen or agency
    return plan


def read_letter(pages, subject="", name=None):
    """The ratings one filing states: [{agency, instrument, rating, grade, scale, outlook, watch, action, previous,
    page}], one per agency and instrument. pages: the layout text of each page; subject: the filing's own text (page 0).
    Where an instrument shows two grades (an "existing" and a "revised" column, "upgraded from X to Y"), the one marked
    as before, or else the left one, is the previous rating, and the move is read from the scale."""
    tokens = read_page(subject, 0)
    for n, summary in _page_kinds(pages, name):
        tokens += read_page(pages[n - 1], n, summary)
    letter = " ".join([subject, *(pages[:1] or [])])
    groups = {}
    for t in tokens:
        groups.setdefault((t["agency"], t["instrument"], t["scale"]), []).append(t)
    read = []
    for (ag, ins, sc), ts in groups.items():
        now = [t for t in ts if not t["previous"]]
        if not now:
            continue  # only an earlier rating read for it (the new one split over lines): nothing current to say
        cur = max(now, key=lambda t: (t["page"] > 0, t["col"], t["page"], t["line"]))  # the letter over the subject line
        before = [t for t in ts if t["grade"] != cur["grade"]]
        prev = (next((t for t in before if t["previous"]), None) or (before[0] if before else None))
        moved = compare(cur["grade"], prev["grade"]) if prev else None
        says = {w for w in ("upgraded", "downgraded") if re.search(w[:-2], letter, re.I)}
        if moved and says and moved not in says:  # the columns were read the wrong way round: the letter's words win
            cur, prev = prev, cur
            moved = compare(cur["grade"], prev["grade"])
        seen = [t for t in now if t["grade"] == cur["grade"]]
        cited = min((t["page"] for t in seen if t["page"]), default=None)  # the first page that prints it
        action = moved or next((t["action"] for t in seen if t["action"] in ("withdrawn", "placed on watch")), None) \
            or next((t["action"] for t in seen if t["action"]), None) or _action([letter])
        outlook = next((t["outlook"] for t in seen if t["outlook"]), None)
        watch = next((t["watch"] for t in seen if t["watch"]), None)
        read.append({"agency": ag, "instrument": ins, "grade": cur["grade"], "scale": sc, "outlook": outlook,
                     "watch": watch, "action": action, "previous": prev["grade"] if prev else None, "page": cited})
    # a rating with no instrument named ("Long Term Rating", the subject line), when the filing names instruments for
    # that agency and scale, is one of theirs: what it says (the earlier grade, the outlook) fills their gaps
    generic = {(r["agency"], r["scale"], r["grade"]): r for r in read if r["instrument"].endswith("-term rating")}
    named = {(r["agency"], r["scale"]) for r in read if not r["instrument"].endswith("-term rating")}
    out = []
    for r in read:
        if r["instrument"].endswith("-term rating"):
            if (r["agency"], r["scale"]) in named:
                continue
        elif (g := generic.get((r["agency"], r["scale"], r["grade"]))):
            r = {**r, **{k: g[k] for k in ("previous", "outlook", "watch") if not r[k] and g[k]}}
            r["action"] = compare(r["grade"], r["previous"]) or r["action"] or g["action"]
        if r["watch"] and r["action"] in (None, "revised"):
            r = {**r, "action": "placed on watch"}
        out.append({**r, "rating": f"{'IND' if r['agency'] == 'India Ratings' else r['agency']} {r['grade']}"
                                   + (f"/{r['outlook']}" if r["outlook"] else "")})
    return sorted(out, key=lambda r: (r["agency"], r["scale"], r["instrument"]))


# ---------- across filings: the latest rating per agency and instrument, the history, and the risk signal ----------

def signals(current, today, days=365):
    """The ratings that light the Risks check: a downgrade in the last `days`, a negative outlook, a watch with
    negative implications, or a rating below investment grade. [{kind, text, ...rating}]."""
    since = (today - timedelta(days=days)).date().isoformat()
    out = []
    for r in current:
        why = []
        if r["action"] == "downgraded" and (r["date"] or "") >= since:
            why.append(("downgrade", f"downgraded{f' from {r['previous']}' if r['previous'] else ''}"))
        if r["outlook"] == "Negative":
            why.append(("negative outlook", "negative outlook"))
        if r["watch"] == "negative":
            why.append(("watch", "on watch with negative implications"))
        if not investment_grade(r["grade"], r["scale"]) and r["action"] != "withdrawn":
            why.append(("below investment grade", "below investment grade (lower than BBB-)" if r["scale"] == "long"
                        else "below investment grade (lower than A3)"))
        for kind, text in why:
            out.append({**r, "kind": kind, "text": f"{r['agency']} {r['instrument'].lower()} {r['rating']}: {text}"})
    return out


def summarize(filings, today):
    """{current: the latest rating per agency and instrument, history: every rating read, newest first, signals}.
    A move against the same agency's earlier filing is read from the scale when the letter doesn't say it."""
    hist = []
    for f in sorted(filings, key=lambda f: f["date"]):
        for r in f["ratings"]:
            hist.append({**r, "date": f["date"][:10], "url": f["url"], "source": f["source"], "read": f.get("read")})
    last = {}
    for r in hist:
        k = (r["agency"], r["instrument"])
        before = last.get(k)
        if before and not r["previous"] and before["grade"] != r["grade"]:
            r["previous"] = before["grade"]
            r["action"] = compare(r["grade"], before["grade"]) or r["action"]
        last[k] = r
    current = sorted(last.values(), key=lambda r: (r["agency"], r["scale"], r["instrument"]))
    return {"current": current, "history": hist[::-1], "signals": signals(current, today)}


# ---------- fetching ----------

def links(sym):
    """Where the filings can be read by hand: the company's announcements on NSE, and BSE's list."""
    q = urllib.parse.quote(sym)
    return [{"label": "Announcements on NSE", "url": f"{NSE}/companies-listing/corporate-filings-announcements?symbol={q}"},
            {"label": "BSE’s announcements", "url": "https://www.bseindia.com/corporates/ann.html"}]


def letter_link(url):
    """Is this a filing's PDF on an exchange's archive: NSE's nsearchives host, or BSE's filing attachments?"""
    u = urllib.parse.urlsplit(url or "")
    return bool(allowed(url, LETTER_HOSTS) and u.path.lower().endswith(".pdf") and ".." not in u.path and not u.query
                and (u.hostname.startswith("nsearchives.") or u.path.startswith("/xml-data/corpfiling/")))


def letter_file(c, url, limit=PASS_MAX):
    """A filing's PDF for the visitor's browser to read: fetched now and passed on, never kept (Client.fetch skips the
    cache). Offline with the reason in plain words."""
    if not letter_link(url):
        raise Offline("Only a filing’s PDF on NSE’s archive (nsearchives.nseindia.in) or BSE’s filing attachments "
                      "(www.bseindia.com/xml-data/corpfiling/) is opened.")
    data = c.fetch(url, limit)
    if not data.startswith(b"%PDF-"):
        raise Offline("The exchange sent a page instead of the PDF; open the filing on the exchange.")
    return data


def letter(c, url):
    """(layout text of each page, None), or ([], the reason in plain words) when the letter can't be had or read.
    The PDF is the exchange's published file, kept in the client's cache like any filing."""
    if not ai.pdf_available():
        return [], NO_READER
    try:
        data, _ = c.get(url, None, limit=MAX_LETTER, check=lambda b: b.startswith(b"%PDF-"))
        return [lay for _, lay in ai.pdf_pages(data)], None
    except (Offline, ValueError) as e:  # refused, too big, or a scanned letter with no text
        return [], str(e)


def _back(today, years):
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 29 February
        return today.replace(year=today.year - years, day=28)


def fetch(c, sym, bse=None, name=None, today=None, site_api=None):
    """{symbol, site_api, filings: [{date, category, subject, url, source, ratings, note}], current, history, signals,
    error, note, links, at}. The app on your computer reads NSE's list of the company's announcements for the last two
    years (events.fetch's request: the same cache entry); the shared site (sources.SITE_API off) reads only NSE's and
    BSE's published feeds of the latest announcements, and says so. Each rating filing's letter is opened, newest first
    (MAX_LETTERS of them); `name` matches the feeds and tells this company's pages from a subsidiary's."""
    today = today or datetime.now(events.IST).replace(tzinfo=None)
    site_api = getattr(sources, "SITE_API", True) if site_api is None else site_api
    out = {"symbol": sym, "site_api": site_api, "filings": [], "error": None, "note": None, "links": links(sym), "at": None}
    rows, errors = [], []
    if site_api:
        url = (f"{NSE}/api/corporate-announcements?index=equities&symbol={urllib.parse.quote(sym)}"
               f"&from_date={_back(today, events.NEWS_YEARS):%d-%m-%Y}&to_date={today:%d-%m-%Y}")
        try:
            d, age = c.json(url)
            rows, out["at"] = events.announcements(d), events._at(age)
        except Offline as e:
            errors.append(str(e))
    else:
        out["note"] = ("This shared site reads only the exchanges’ published feeds of the latest announcements, so a rating "
                       "shows here only on the day it is filed. The app on your computer reads two years of filings; or "
                       "read them on the exchange.")
        feeds = [(c, events.NSE_RSS, lambda b: events.nse_feed(b, sym, name))]
        feeds += [(bse, events.BSE_NEWS, lambda b: events.bse_feed(b, name))] if bse and name else []
        for client, feed, parse in feeds:
            try:
                data, age = client.get(feed, events.FEED_AGE, check=events._is_feed)
                rows += parse(data)
                out["at"] = events._at(age)
            except Offline as e:
                errors.append(str(e))
    out["error"] = " ".join(errors) or None
    picked = sorted((r for r in rows if is_rating(r["category"], r["subject"])), key=lambda r: r["date"], reverse=True)
    for i, r in enumerate(picked):
        pages, why = [], None
        bse_file = r["source"] == "BSE"
        if i >= MAX_LETTERS:
            why = f"Only the latest {MAX_LETTERS} letters are opened; read from the filing’s own text."
        elif r["url"] and allowed(r["url"], BSE_HOSTS if bse_file else HOSTS) and r["url"].lower().endswith(".pdf"):
            pages, why = letter(bse if bse_file and bse else c, r["url"])
        elif r["url"]:
            why = "The filing isn’t a PDF; read from its own text."
        f = read_filing(r, pages, name, why)
        if f:
            f["browser"] = why == NO_READER and letter_link(r["url"])  # the visitor's browser can read it instead
            out["filings"].append(f)
    return {**out, **summarize(out["filings"], today)}


def read_filing(r, pages, name=None, why=None, read="letter"):
    """{date, category, subject, url, source, ratings, note, read} for one rating filing r, or None for an ESG score
    filed under "Credit Rating". pages: its letter's layout text, from pdftotext here or from the visitor's browser
    (pdf.js); [] reads the filing's own title only. read says where the letter was read: "letter" (on this server),
    "browser" (the exchange's file, in the visitor's browser) or "upload" (the visitor's own file); "title" when none was."""
    if NOT_CREDIT.search(" ".join(pages[:1])) and not TOKEN.search(" ".join(pages[:2])):
        return None  # an ESG score filed under "Credit Rating": not a credit rating
    got = read_letter(pages, r["subject"], name)
    if not got and not why:
        why = ("A rating by an international agency (S&P, Moody’s or Fitch): its scale isn’t read here. Open the filing."
               if ABROAD.search(" ".join([r["subject"], *pages[:2]])) else "No rating read from this filing; open it to read it.")
    return {"date": r["date"], "category": r["category"], "subject": r["subject"], "url": r["url"], "source": r["source"],
            "ratings": got, "note": why, "read": read if pages else "title"}


def read_pages(filings, name=None, today=None):
    """{filings, current, history, signals} for filings whose letters the visitor's browser read: [{date, category,
    subject, url, source, pages (or None: the title only), read, note}], read and summed up by the same rules as fetch.
    ponytail: a filing sent without pages is read from its title, so this suits the shared site, where the server never
    reads a letter itself; the app on your computer reads them in fetch."""
    today = today or datetime.now(events.IST).replace(tzinfo=None)
    out = [f for r in filings if (f := read_filing(r, r.get("pages") or [], name, r.get("note"), r.get("read") or "browser"))]
    return {"filings": out, **summarize(out, today)}

