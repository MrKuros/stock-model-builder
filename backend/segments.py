"""Segment results by rules (no AI): what each business line of a company sold and earned, read from its results XBRL
filings (NSE's list locally; on the online app, files the user adds or links to files on NSE's archive).

Listed companies with more than one business report each "segment" (a business line, like ITC's cigarettes or a bank's
treasury) in their quarterly results: its revenue, its result (profit before interest and tax, here called EBIT), and
the assets and liabilities it uses. In the SEBI results XBRL (Ind AS and banking formats alike) each segment is a member
on a Reportable...Axis (one axis for revenue, one for results, one each for assets and liabilities), and its name is a
DescriptionOfReportableSegment fact filed with the same member. The totals are the same elements with no member.

parse() reads one file into its periods (the quarter, and the year in a March filing). history() puts many files
together: revenue mix, margin (result over revenue), return on capital employed where assets are given, and growth.
Segments renamed between filings are matched by their names (rules below); those that can't be matched are shown
apart, never dropped. Plain dicts; parse() and build() need no network. Money in Rs crore."""
import difflib
import re
from collections import Counter
import time
import xml.etree.ElementTree as ET
from datetime import date

from backend import sources
from backend.model import _iso, _local, _xbrl_scale

YEARS, QUARTERS = 5, 8  # annual and quarterly filings read by default
BUDGET = 40  # seconds of downloading per request (the hosted function stops at 60); what was fetched stays cached
MAX_FILES = 8  # results XBRL files read from one upload or one list of links
_XI = "{http://www.xbrl.org/2003/instance}"

PER_SEGMENT = {"SegmentRevenue": "revenue", "SegmentProfitLossBeforeTaxAndFinanceCosts": "result",
               "SegmentAssets": "assets", "SegmentLiabilities": "liabilities"}
TOTALS = {"SegmentRevenue": "revenue", "InterSegmentRevenue": "inter", "SegmentRevenueFromOperations": "revenue_ops",
          "SegmentProfitLossBeforeTaxAndFinanceCosts": "result", "SegmentFinanceCosts": "finance",
          "OtherUnallocableExpenditureNetOffUnAllocableIncome": "unallocable", "SegmentProfitBeforeTax": "pbt",
          "SegmentAssets": "assets", "NetSegmentAssets": "total_assets", "SegmentLiabilities": "liabilities",
          "NetSegmentLiabilities": "total_liabilities"}
STOCKS = {"assets", "liabilities", "total_assets", "total_liabilities"}  # at the period end; the rest over the period
# a "segment" line that only reconciles the segments to the company total: unallocated items, eliminations, and the
# "Add:" / "Less:" lines some filers put on the segment axis (exceptional items, discontinued operations)
RECONCILING = re.compile(r"^\W*(\(?add\)?\s*/\s*)?(less|add)\b|un-?\s?allocat|unallocable|elimination|inter[- ]?segment|exceptional item|discontinued", re.I)
FOOTNOTE = re.compile(r"\((refer )?(note|notes)?\s*\d+[a-z]?\)|\*+|^[\s\-\u2013\u2022]+", re.I)  # "(refer note 4)", "(1)", "*", "- "
STOP = {"and", "the", "of", "other", "all", "segment", "business", "operation", "activitie"}  # after _norm (no plural s)
COLUMN = re.compile(r"(One|Two|Three|Four|Five|Six)(?=[A-Z])")  # a context id's results-table column (parse())
SIMILAR = 0.8  # name likeness (0-1) above which an older name is the same segment renamed or misspelt


def _root(data):
    if b"\0" in data or re.search(rb"<!(DOCTYPE|ENTITY)", data, re.I):  # as model.parse_xbrl: no DTDs, no UTF-16
        raise ValueError("it isn't a plain XBRL file (UTF-16, or it declares a DTD).")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError(f"it isn't well-formed XML ({e}).") from None
    if _local(root.tag) != "xbrl":
        raise ValueError("it isn't an XBRL instance.")
    return root


def _kind(start, end):
    n = (end - start).days + 1
    return "quarter" if 80 <= n <= 100 else "annual" if 350 <= n <= 380 else None  # half years, nine months: left out


def parse(data):
    """One results XBRL file -> {company, symbol, consolidated, single (the company says it has one segment), periods
    [{kind, start, end, segments [{label, reconciling, revenue, result, assets, liabilities}], totals {...}}] newest
    first, checks [str]}. ValueError when it isn't an XBRL file."""
    root = _root(data)
    ctx, units = {}, {}
    for c in root.iter(_XI + "context"):
        p = c.find(_XI + "period")
        inst = _iso(p.findtext(_XI + "instant")) if p is not None else None
        dims = {}
        for m in c.iter():
            if _local(m.tag) in ("explicitMember", "typedMember"):
                val = (m.text or "") if _local(m.tag) == "explicitMember" else "".join(m.itertext())
                dims[(m.get("dimension") or "").split(":")[-1]] = val.strip().split(":")[-1]
        ctx[c.get("id")] = {"start": None if inst or p is None else _iso(p.findtext(_XI + "startDate")),
                            "end": inst or (_iso(p.findtext(_XI + "endDate")) if p is not None else None),
                            "instant": bool(inst), "dims": dims}
    for u in root.iter(_XI + "unit"):
        units[u.get("id")] = [(m.text or "").strip() for m in u.iter(_XI + "measure")]

    head, facts = {}, []
    for e in root:
        cid = e.get("contextRef")
        if cid is None:
            continue
        c = ctx.setdefault(cid, {"start": None, "end": None, "instant": False, "dims": {}})  # the _WEB files' OneD
        tag, text = _local(e.tag), (e.text or "").strip()
        if tag == "DateOfStartOfReportingPeriod":  # as model.parse_xbrl: the filing's own dates win over <period>
            c["start"] = _iso(text) or c["start"]
        elif tag == "DateOfEndOfReportingPeriod":
            c["end"], c["instant"] = _iso(text) or c["end"], False
        elif tag in ("NameOfTheCompany", "NameOfCompany", "NameOfBank", "Symbol", "NatureOfReportStandaloneConsolidated",
                     "IsCompanyReportingMultisegmentOrSingleSegment", "DateOfStartOfFinancialYear"):
            head.setdefault(tag, text)
        elif tag == "DescriptionOfReportableSegment" or tag in PER_SEGMENT or tag in TOTALS:
            facts.append((tag, cid, text, e.get("unitRef") or ""))

    # The exchanges' files name each context after its column of the results table: One... is the quarter, Four... the
    # year to date. Older files define every Four... segment context with the quarter's dates; only FourD itself
    # carries the right ones (its DateOfStartOfReportingPeriod). So a context takes its column's dates. Some banks'
    # files give FourD an end date only: the year to date then starts with the financial year.
    if (four := ctx.get("FourD")) and four["end"] and not four["start"]:
        four["start"] = _iso(head.get("DateOfStartOfFinancialYear", ""))
    for cid, c in ctx.items():
        col = COLUMN.match(cid or "")
        own = col and ctx.get(col.group(1) + "D")
        if own and own is not c and own["start"] and own["end"]:
            c["end"] = own["end"]
            c["start"] = None if c["instant"] else own["start"]

    nature = head.get("NatureOfReportStandaloneConsolidated", "").lower()
    consolidated = not nature.startswith(("standalone", "non")) if nature else None
    filing_end = max((c["end"] for c in ctx.values() if c["end"] and not c["instant"]), default=None)

    def seg_of(c):
        """(axis, member) of a context's one segment member, or None; contexts of the other basis are skipped."""
        d = dict(c["dims"])
        basis = [d.pop(a) for a, m in list(d.items()) if m in ("ConsolidatedMember", "StandaloneMember", "SeparateMember")]
        if basis and consolidated is not None and (basis[0] == "ConsolidatedMember") != consolidated:
            return False
        if len(d) == 1 and "egment" in (axis := next(iter(d))):
            return axis, d[axis]
        return None if not d else False

    names = {}  # (axis, member) -> the segment's name as filed
    for tag, cid, text, _ in facts:
        if tag == "DescriptionOfReportableSegment" and (s := seg_of(ctx[cid])) and text:
            names[s] = " ".join(FOOTNOTE.sub(" ", text).split()) or " ".join(text.split())
    periods, checks = {}, []

    def period(kind, start, end):
        return periods.setdefault((kind, end), {"kind": kind, "start": start.date().isoformat(), "end": end.date().isoformat(),
                                                "segments": {}, "totals": {}})

    stocks, odd = [], False  # (end, key, label or None, value): attached to every period ending that day, below
    for tag, cid, text, uid in facts:
        if tag == "DescriptionOfReportableSegment":
            continue
        c, s = ctx[cid], seg_of(ctx[cid])
        if s is False or (s is None and tag not in TOTALS) or (s and tag not in PER_SEGMENT):
            continue
        scale = _xbrl_scale(uid, units.get(uid, []))
        try:
            v = float(text) * scale[1] if scale and scale[0] == "money" else None
        except ValueError:
            v = None
        if v is None:
            continue
        key = PER_SEGMENT[tag] if s else TOTALS[tag]
        label = (names.get(s) or _words(s[1])) if s else None
        end = c["end"] or (filing_end if not c["start"] else None)  # an undefined instant (OneI): the filing's date
        if not end:
            continue
        if key in STOCKS:
            stocks.append((end, key, label, round(v, 4)))
            continue
        if not c["start"] or not (kind := _kind(c["start"], end)):
            odd = odd or bool(s)
            continue
        p = period(kind, c["start"], end)
        row = p["segments"].setdefault(label, {}) if label else p["totals"]
        if key in row and abs(row[key] - v) > 0.01:  # two numbers for one line and period: keep the first, say so
            checks.append(f"Two figures for {label or 'the total'} {key} to {end.date()}: Rs {row[key]:,.2f} cr kept, Rs {v:,.2f} cr left out.")
            continue
        row[key] = round(v, 4)
    for end, key, label, v in stocks:
        for (kind, e), p in periods.items():
            if e == end:
                (p["segments"].setdefault(label, {}) if label else p["totals"])[key] = v

    out = []
    for p in sorted(periods.values(), key=lambda p: (p["end"], p["kind"] == "annual"), reverse=True):
        segs = [{"label": k, "reconciling": bool(RECONCILING.search(k)), **dict.fromkeys(("revenue", "result", "assets", "liabilities")), **v}
                for k, v in p["segments"].items()]
        if not segs:
            continue
        name = "the year" if p["kind"] == "annual" else "the quarter"
        for key, word in (("revenue", "revenue"), ("result", "result")):
            got, total = sum(s[key] or 0 for s in segs), p["totals"].get(key)
            if total and abs(got - total) > max(1.0, 0.01 * abs(total)):
                checks.append(f"Segment {word} for {name} to {p['end']} adds up to Rs {got:,.0f} cr; the filing's total is Rs {total:,.0f} cr.")
        out.append({**p, "segments": segs})
    if odd and not out:
        checks.append("Its segment figures are for a period that is neither a quarter nor a year, so they are left out.")
    sym =head.get("Symbol", "").strip().upper()
    return {"company": head.get("NameOfTheCompany") or head.get("NameOfCompany") or head.get("NameOfBank") or None,
            "symbol": sym if sources.SYMBOL.fullmatch(sym) else None, "consolidated": consolidated,
            "single": head.get("IsCompanyReportingMultisegmentOrSingleSegment", "").lower().startswith("single"),
            "end": filing_end and filing_end.date().isoformat(), "periods": out, "checks": checks}


def _words(member):
    """'ReportableSegments3Member' -> 'Reportable segments 3': a segment filed without its name."""
    w = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", member.removesuffix("Member")).split()
    return " ".join([w[0], *(x.lower() for x in w[1:])]) if w else member


# ---------- many filings: one history ----------

def _norm(label):
    """A segment name reduced for matching: lower case, & as 'and', no punctuation, simple plurals dropped."""
    words = re.sub(r"[^a-z0-9]+", " ", label.lower().replace("&", " and ")).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def _tokens(norm):
    return {w for w in norm.split() if w not in STOP}


def _alike(a, b):
    """Normalised names that are the same segment for sure: the same words (leaving out 'and', 'business'...), the
    same letters ('Hi Tech', 'HiTech'), or word for word alike (SIMILAR: 'Fiancial Services' is 'Financial Services';
    never 'Retail Banking' and 'Other Banking', which differ by a whole word)."""
    ta, tb = _tokens(a), _tokens(b)
    if ta and ta == tb or a.replace(" ", "") == b.replace(" ", ""):
        return True
    wa, wb = [w for w in a.split() if w not in STOP], [w for w in b.split() if w not in STOP]
    return bool(wa) and len(wa) == len(wb) and all(difflib.SequenceMatcher(None, x, y).ratio() >= SIMILAR for x, y in zip(wa, wb))


def _within(a, b, others=()):
    """One name's words all inside the other's: likely renamed ('Consumer Business', 'Retail and Consumer Business').
    The words they share must belong to no other name around (`others`), so 'Other Banking' isn't 'Retail Banking';
    and the longer name's extra words must not set another name apart: 'Beauty & Personal Care' was split into
    'Personal Care' and 'Beauty & Wellbeing', so it is neither of them."""
    ta, tb = _tokens(a), _tokens(b)
    if not (ta and tb) or ta == tb or not (ta <= tb or tb <= ta):
        return False
    seen = Counter(w for x in others for w in _tokens(x))
    return bool((ta & tb) - set(seen)) and not {w for w in ta ^ tb if seen[w] == 1}


def _pkey(p):
    return f"{p['kind']}:{p['end']}"


def _year_before(p):
    d = date.fromisoformat(p["end"])
    try:
        return f"{p['kind']}:{d.replace(year=d.year - 1).isoformat()}"
    except ValueError:  # 29 February
        return f"{p['kind']}:{d.replace(year=d.year - 1, day=28).isoformat()}"


def _label(p):
    """'FY2026' for a year to 31 March 2026; 'Q2 FY2027' for the quarter to 30 September 2026."""
    d = date.fromisoformat(p["end"])
    fy = d.year + (d.month > 3)
    return f"FY{fy}" if p["kind"] == "annual" else f"Q{(d.month - 4) % 12 // 3 + 1} FY{fy}"


def build(files):
    """[(source {url | file}, parse() output)], newest filing first -> the page's history. A period filed twice (a
    revised filing) is taken from the first. Segments are matched across periods by name, newest period first:
    the same name (normalised), else a name alike or contained (_same) that isn't already filled in that period.
    A name that matches nothing newer is its own segment; if it isn't in the latest period it's shown as no longer
    reported. Unallocated items and eliminations are kept apart from the segments (reconciling)."""
    periods, checks = {}, []
    for src, f in files:
        for p in f["periods"]:
            periods.setdefault(_pkey(p), {**p, "key": _pkey(p), "label": _label(p), "source": src})
        checks += [f"{src.get('file') or src.get('url')}: {c}" for c in f["checks"]]
    order = sorted(periods.values(), key=lambda p: (p["end"], p["kind"] == "quarter"), reverse=True)

    segs = []  # {key, label, names, reconciling, values {period key: {...}}}
    by_norm = {}
    newest = {_norm(s["label"]) for kind in ("annual", "quarter") for p in order[:1] + [next((q for q in order if q["kind"] == kind), order[0])]
              for s in p["segments"]} if order else set()
    for p in order:
        here = {_norm(s["label"]) for s in p["segments"]}
        hits, near = {}, Counter()  # name -> the older segment it is (sure, or likely); names of this period near each
        for s in p["segments"]:
            n = _norm(s["label"])
            if n in by_norm:
                continue
            pool = [x for x in segs if x["reconciling"] == s["reconciling"] and p["key"] not in x["values"]]
            if len(sure := [x for x in pool if any(_alike(n, m) for m in x["norms"])]) == 1:
                hits[n] = (sure[0], True)
                continue
            likely = [x for x in pool if any(_within(n, m) for m in x["norms"])]
            near.update(id(x) for x in likely)
            if len(likely := [x for x in likely if any(_within(n, m, (here | newest) - {n} - set(x["norms"])) for m in x["norms"])]) == 1:
                hits[n] = (likely[0], False)
        for s in p["segments"]:
            n = _norm(s["label"])
            # two names of one period near one segment ('India - Foods', 'India - Beverages' and 'India Business'):
            # a merger, so it is neither of them
            x, sure = hits.get(n, (None, False))
            seg = by_norm.get(n) or (x if x and (sure or near[id(x)] == 1) else None)
            if seg is None or p["key"] in seg["values"]:
                seg = {"key": f"s{len(segs)}", "label": s["label"], "names": [], "norms": [], "reconciling": s["reconciling"], "values": {}}
                segs.append(seg)
            by_norm.setdefault(n, seg)
            if s["label"] not in seg["names"]:
                seg["names"].append(s["label"])
            if n not in seg["norms"]:
                seg["norms"].append(n)
            seg["values"][p["key"]] = {k: s[k] for k in ("revenue", "result", "assets", "liabilities")}

    for p in order:  # mix, margin, capital employed, return on it, growth on the same period a year before
        k, ago = p["key"], _year_before(p)
        total = sum(v["revenue"] or 0 for x in segs if not x["reconciling"] and (v := x["values"].get(k)))
        for x in segs:
            v = x["values"].get(k)
            if not v:
                continue
            rev, res = v["revenue"], v["result"]
            ce = v["assets"] - v["liabilities"] if v["assets"] is not None and v["liabilities"] is not None else None
            before = (x["values"].get(ago) or {}).get("revenue")
            v.update(margin=res / rev if res is not None and rev else None, capital_employed=ce,
                     roce=res * (4 if p["kind"] == "quarter" else 1) / ce if res is not None and ce and ce > 0 else None,
                     share=rev / total if rev is not None and total and not x["reconciling"] else None,
                     growth=rev / before - 1 if rev is not None and before and before > 0 else None)
    latest = {kind: next((p["key"] for p in order if p["kind"] == kind), None) for kind in ("annual", "quarter")}
    for x in segs:
        del x["norms"]
        x["current"] = [kind for kind, k in latest.items() if k in x["values"]]  # reported in the latest year / quarter
    segs.sort(key=lambda x: (x["reconciling"], not x["current"], -_size(x, latest)))
    return {"periods": [{k: p[k] for k in ("key", "kind", "start", "end", "label", "source", "totals")} for p in order],
            "segments": segs, "latest": latest, "checks": checks,
            "company": next((f["company"] for _, f in files if f["company"]), None),
            "single": bool(files) and all(f["single"] for _, f in files)}


def _size(x, latest):
    """The segment's latest revenue (annual, else quarterly), for ordering largest first."""
    for k in latest.values():
        if k and (v := x["values"].get(k)):
            return v["revenue"] or 0
    return max((v["revenue"] or 0 for v in x["values"].values()), default=0)


# ---------- reading the files: NSE's list (the app on your computer), links, or uploads ----------

NOT_PUBLISHED = ("Segment results are read from NSE's list of results filings in the app on your computer. Here, add "
                 "the company's results XBRL files (downloaded from NSE or BSE), or paste links to them on NSE's archive.")


def links(sym):
    return [{"label": "NSE: financial results", "url": f"{sources.NSE}/companies-listing/corporate-filings-financial-results?symbol={sym}"},
            {"label": "BSE: results", "url": "https://www.bseindia.com/corporates/Comp_Resultsnew.aspx"}]


def _payload(sym, basis, bases, files, published=True, notice=None, error=None, cut=False, problems=()):
    out = build(files)
    out.update(symbol=sym, basis=basis, bases=bases, published=published, notice=notice, error=error, links=links(sym or ""),
               problems=list(problems), files=len(files),
               cut="Stopped downloading to answer in time; load again to continue (what was fetched is kept)." if cut else None)
    return out


def history(c, sym, basis=None, years=YEARS, quarters=QUARTERS, budget=BUDGET, clock=time.monotonic):
    """NSE's results filings for `sym` (consolidated when the company files them, unless basis says otherwise): the
    latest `years` annual and `quarters` quarterly XBRL files, each fetched once and kept for good."""
    try:
        fs = sources.filings(c, sym)
    except sources.NotPublished:  # the online app never calls NSE's data interface
        return _payload(sym, None, [], [], published=False, notice=NOT_PUBLISHED)
    bases = [b for b in ("consolidated", "standalone") if any(f["consolidated"] == (b == "consolidated") for f in fs)]
    basis = basis if basis in bases else bases[0] if bases else None
    pick = [f for f in fs if f["consolidated"] == (basis == "consolidated")]
    pick = [f for f in pick if f["kind"] == "quarter"][:quarters] + [f for f in pick if f["kind"] == "annual"][:years]
    pick.sort(key=lambda f: f["filed"], reverse=True)
    start, error, cut, got, problems = clock(), None, False, [], []
    for f in pick:
        cut = cut or clock() - start > budget
        try:
            data, _ = c.get(f["url"], None, sources.MAX_XBRL, cached=bool(error or cut))
        except sources.Offline as e:
            if not (error or cut or isinstance(e, sources.NotFound)):
                error = str(e)
            continue
        try:
            got.append(({"url": f["url"]}, parse(data)))
        except ValueError as e:
            c.path(f["url"]).unlink(missing_ok=True)  # a block page, not the file: fetched again next time
            problems.append(f"{f['url'].rsplit('/', 1)[-1]}: {e}")
    return _payload(sym, basis, bases, got, error=error, cut=cut, problems=problems)


def read_files(named, sym=None):
    """[(source {file} | {url}, bytes)] the user added or linked -> the same payload, read in memory and never kept.
    Files of both bases are kept to the basis of the most (consolidated on a tie). ValueError names a bad file."""
    got = []
    for src, data in named[:MAX_FILES]:
        try:
            f = parse(data)
        except ValueError as e:
            raise ValueError(f"{src.get('file') or src.get('url')} couldn't be read: {e}") from None
        if not f["periods"] and not f["single"]:
            raise ValueError(f"{src.get('file') or src.get('url')} has no segment results (is it a results filing?).")
        got.append((src, f))
    cons = sum(1 for _, f in got if f["consolidated"]) * 2 >= len(got)
    basis = "consolidated" if cons else "standalone"
    keep = [(s, f) for s, f in got if f["consolidated"] in (None, cons)]
    keep.sort(key=lambda x: x[1]["end"] or "", reverse=True)  # newest period first: a later filing wins
    sym = sym or next((f["symbol"] for _, f in keep if f["symbol"]), None)
    dropped = len(got) - len(keep)
    return _payload(sym, basis, [basis], keep, problems=[f"{dropped} {'file is' if dropped == 1 else 'files are'} "
                                                         f"{'standalone' if cons else 'consolidated'} and left out: the others are {basis}."] if dropped else [])
