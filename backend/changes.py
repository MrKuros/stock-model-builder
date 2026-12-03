"""What changed: two of a company's documents of one kind side by side (this year's annual report against last year's,
this quarter's call transcript against the last one), by rules only.

Where the text comes from: the page text of documents the user attached (the local app keeps it under models/_reports;
the hosted site's browser keeps its own copy and sends it for one comparison, never kept). Nothing is fetched here.

The rules:
1. Split each document into sections by headings. An annual report: its Management Discussion and Analysis (MD&A),
   and inside it Risks and concerns, Outlook, Segment review, Capex, Order book and Guidance. A call transcript: the
   opening remarks and the questions and answers. An investor presentation: the whole deck.
2. Cut the sections into sentences. Page headers and footers that repeat on many pages are left out.
3. Match each sentence with the most similar one in the other document (difflib on words, with the numbers hidden).
   Unmatched in the newer document = new; unmatched in the older one = dropped; matched with different numbers =
   numbers changed; matched but worded differently = reworded. Years and dates never count as a changed number,
   since they move every year.
4. Mark risk words (litigation, pledge, default, impairment, delay...) and anything new under Risks and concerns.

The optional AI summary (summarize) reads only the differences found here and must quote the page it cites.
"""
import difflib
import itertools
import re

from backend import ai

MDA, RISKS, OUTLOOK, SEGMENTS, CAPEX, ORDERS, GUIDANCE = (
    "MD&A", "Risks and concerns", "Outlook", "Segment review", "Capex", "Order book", "Guidance")
OPENING, QA, DECK = "Opening remarks", "Questions and answers", "Presentation"
KINDS = ("new", "dropped", "numbers", "reworded")
END = "end"  # a heading after MD&A: corporate governance, board's report, BRSR, auditor's report

TAIL = r"(?: \S+){0,4}"  # a heading may run on a few words ("Outlook for financial year 2026-27")
HEADS = [(lb, re.compile(p)) for lb, p in (
    # the MD&A title alone ("... is presented in" is a sentence about it, not its heading)
    (MDA, r"management'?s? discussion(?: (?:and|&)(?: analysis)?)?(?: report)?"),
    (RISKS, rf"(?:key |principal |major )?risks?(?: factors| (?:and|&) concerns)?{TAIL}(?: \S+){{0,2}}|threats{TAIL}"
            rf"|opportunities (?:and|&) threats{TAIL}"
            r"|(?:\S+ ){0,4}risks?"),  # "Legal and Regulatory Risk"
    (OUTLOOK, rf"(?:the |future |business )?outlook{TAIL}|way forward|the road ahead|looking ahead"),
    (SEGMENTS, rf"segment(?:[- ]?wise|al)? (?:review|performance|results|analysis|overview){TAIL}"
               rf"|(?:business|operating) segments?{TAIL}|review of (?:operations|businesses){TAIL}"),
    (CAPEX, rf"capital expenditure{TAIL}|capex{TAIL}|capacity (?:expansion|addition)s?{TAIL}"),
    (ORDERS, rf"order (?:book|backlog|inflows?){TAIL}"),
    (GUIDANCE, rf"guidance{TAIL}"),
    # subheadings of MD&A that belong to none of the above: their text is MD&A again
    ("", rf"(?:industry|economic|business|company) (?:overview|structure|scenario){TAIL}|(?:global|indian) economy{TAIL}"
         rf"|financial (?:performance|review|highlights){TAIL}|internal (?:financial )?controls?{TAIL}"
         rf"|human (?:resources?|capital){TAIL}|cautionary statement|key financial ratios{TAIL}"),
    (END, r"(?:report on )?corporate governance(?: report)?|board'?s'? report|directors'? report"
          rf"|business responsibility{TAIL}|independent auditors?'?s?'? report{TAIL}|notice of (?:the )?annual general meeting"),
)]
NUMBERING = re.compile(r"^(?:\(?(?:\d{1,2}(?:\.\d{1,2})?|[ivx]{1,4}|[a-z])[.)]\s+)", re.I)
MAX_PAGES = 40  # ponytail: MD&A runs at most this many pages from its heading; a missed end heading stops here
# the moderator opening the questions; "we'll open the floor for Q&A later" in the opening remarks doesn't count
QA_START = re.compile(r"question[- ](?:and|&)[- ]answers? session|q\s?&\s?a session|first question (?:is |comes )?from"
                      r"|(?:take|have) (?:the|our) first question", re.I)
CALL_START = re.compile(r"^\s*moderator\s*:|ladies and gentlemen", re.I)
FILLER = re.compile(r"\b(?:next|first|following|last) question\b|\bline of\b", re.I)  # who asks next, not what is said
BULLET = re.compile(r"\t|[•●▪◦■►]")
SPLIT = re.compile(r"(?<=[.!?])[\"'”’)]?\s+(?=[A-Z“\"'‘(])")
ABBREV = re.compile(r"\b(?:Mr|Ms|Mrs|Dr|No|Nos|Rs|Ltd|Pvt|Co|Inc|vs|St|Sr|Jr|approx|viz|e\.g|i\.e)\.$", re.I)
MIN_WORDS, MAX_CHARS = 6, 900  # a sentence has 6 words at least; longer runs are tables or glued text, cut
MATCH = 0.7  # word similarity (numbers hidden) at which two sentences are one statement, reworded or not
SAME = 0.9  # ... and at which the wording is the same (small edits don't count as reworded)
NEAR = 0.45  # share of words in common below which two sentences aren't compared at all (speed)
MAX_ITEMS = 1000  # ponytail: unrelated documents would list thousands; past this plain new and dropped sentences go first

RISK = re.compile(r"\b(litigations?|lawsuits?|legal proceedings?|disputes?|arbitrations?|pledged?|pledges|defaults?|defaulted"
                  r"|impairments?|impaired|delays?|delayed|penalt(?:y|ies)|fraud|show[- ]cause|investigations?|write[- ]?offs?"
                  r"|written off|downgraded?|downgrades|going concern|insolvency|non[- ]compliance|cyber[- ]?(?:attacks?|security)"
                  r"|disruptions?|shortages?|headwinds?|slowdown|strikes?)\b", re.I)
# in a call's questions and answers only what carries a figure, a risk word or a forward-looking word is listed
FORWARD = re.compile(r"\b(?:guid\w*|expect\w*|target\w*|outlook|plan\w*|going forward|next (?:year|quarter)|capex"
                     r"|capacity|margins?|order (?:book|inflow)s?)\b", re.I)
# not figures: quarter names, page references, ordinals ("93rd AGM"); years and dates go by ai.FY_RE
NOT_FIGURES = re.compile(r"\d{4}\.\d\d\.\d\d|\d{1,2}:\d\d(?::\d\d)?|\b(?:quarter|q|h|half)\s?-?[1-4]\b|\bpages? \d+(?: (?:and|to|-) \d+)?|\b\d+(?:st|nd|rd|th)\b", re.I)
TOKEN = re.compile(r"[a-z]+|\d+(?:[.,]\d+)*%?")


def heading(line):
    """A short line that is a heading we know: its section label ("" = MD&A again, END = MD&A is over), else None."""
    s = NUMBERING.sub("", line.strip()).strip().rstrip(":").strip()
    if not s or len(s) > 70 or not s[0].isupper() or s[-1] in ".,;":
        return None
    t = ai.norm(s).replace("’", "'")
    lb = next((lb for lb, p in HEADS if p.fullmatch(t)), None)
    if lb is None and s.isupper() and len(re.findall(r"[A-Z]{2,}", s)) >= 2:  # another top heading ("JEWELLERY DIVISION"): MD&A again
        return ""
    return lb


def _repeated(pages):
    """Lines that repeat on 3 pages or more once digits are dropped: running headers, footers and page numbers."""
    seen = {}
    for i, text in enumerate(pages):
        for k in {re.sub(r"[\d\s]+", " ", ai.norm(x)).strip() for x in text.splitlines() if len(x.strip()) <= 80}:
            seen.setdefault(k, set()).add(i)
    return {k for k, v in seen.items() if len(v) >= 3}


def sections(pages, kind="annual"):
    """[(label, page, line)] in reading order for the lines inside a section we track. pages: each page's text."""
    rep = _repeated(pages)
    lines = [(n, x) for n, text in enumerate(pages, 1) for x in text.splitlines() if x.strip()]
    text = lambda x: x if re.sub(r"[\d\s]+", " ", ai.norm(x)).strip() not in rep else None  # noqa: E731
    if kind == "transcript":
        out, label = [], OPENING
        # the exchange filing's covering letter comes before the call itself: skipped when the call's start is found
        first = next((k for k, (_, x) in enumerate(lines) if CALL_START.search(x)), 0)
        for n, x in lines[first:]:
            m = QA_START.search(x) if label == OPENING else None
            if m:  # the sentence that opens the questions starts them
                out.append((OPENING, n, x[:m.start()]))
                label, x = QA, x[m.start():]
            if text(x):
                out.append((label, n, x))
        return out
    if kind != "annual":
        return [(DECK, n, x) for n, x in lines if text(x)]
    out, label, start = [], None, 0
    for n, x in lines:
        h = heading(x)
        if h == MDA and label is None:
            label, start = MDA, n
        elif label is not None and (h == END or n - start >= MAX_PAGES):
            out.append((label, n, "•"))  # the section ends here: its last sentence never runs on into a later one
            label = None
        elif label is not None and h is not None and h != MDA:
            label = h or MDA
            out.append((label, n, "•"))  # a heading ends the sentence before it
        elif label is not None and h is None and text(x):
            out.append((label, n, x))
    return out


def sentences(lines):
    """[{section, page, text}] from sections(): each run of lines under one heading joined across pages, cut at full
    stops and bullets. A sentence sits on the page it starts on."""
    out = []
    for label, run in itertools.groupby(lines, key=lambda x: x[0]):
        buf, marks = "", []
        for _, n, x in run:
            marks.append((len(buf), n))
            buf += x.strip().replace("\x07", "") + " "  # pdftotext leaves \x07 in words ("T\x07he")
        cuts = {0, len(buf)} | {i for m in BULLET.finditer(buf) for i in m.span()}
        cuts |= {m.start() for m in SPLIT.finditer(buf) if not ABBREV.search(buf[max(0, m.start() - 8):m.start()])}
        cuts = sorted(cuts)
        for a, b in zip(cuts, cuts[1:]):
            s = " ".join(buf[a:b].split())
            a += len(buf[a:b]) - len(buf[a:b].lstrip())  # where its first word is
            if len(re.findall(r"[A-Za-z]{2,}", s)) >= MIN_WORDS:
                out.append({"section": label, "page": next(n for p, n in reversed(marks) if p <= a), "text": s[:MAX_CHARS]})
    return out


def _tokens(s):
    return TOKEN.findall(NOT_FIGURES.sub(" ", ai.FY_RE.sub(" ", ai.norm(s))))


def _mask(s):
    """(words with numbers hidden, the numbers): years, dates, quarter names and page references are neither."""
    toks = _tokens(s)
    return [("#" if w[0].isdigit() else w) for w in toks], [w.replace(",", "") for w in toks if w[0].isdigit()]


def _changes(a, b):
    """The numbers that moved from sentence a to sentence b: [[old, new]] (None where one side has no number)."""
    ta, tb = _tokens(a), _tokens(b)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        na, nb = [w for w in ta[i1:i2] if w[0].isdigit()], [w for w in tb[j1:j2] if w[0].isdigit()]
        if op != "equal":
            out += [[na[k] if k < len(na) else None, nb[k] if k < len(nb) else None] for k in range(max(len(na), len(nb)))]
    return out


def word_diff(a, b):
    """The two sentences as runs of words: [[op, old words, new words]], op equal | replace | delete | insert."""
    wa, wb = a.split(), b.split()
    return [[op, " ".join(wa[i1:i2]), " ".join(wb[j1:j2])]
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes()]


def risk_words(s):
    return list(dict.fromkeys(m.group(0).lower() for m in RISK.finditer(s)))


def compare(old_pages, new_pages, kind="annual"):
    """Every difference between two documents of one kind: {sections [{label, old, new, old_pages, new_pages}],
    items [{kind new|dropped|numbers|reworded, section, old {page, text}|None, new {...}|None, changes [[a, b]],
    diff (numbers and reworded: word_diff), risk [words]}], counts, cut, matched}. old_pages / new_pages: each page's text."""
    olds, news = (sentences(sections(p, kind)) for p in (old_pages, new_pages))
    for xs in (olds, news):  # a sentence printed twice in one document counts once; who asks next is no statement
        seen = set()
        xs[:] = [x for x in xs if not (x["section"] == QA and FILLER.search(x["text"]))
                 and not (k := ai.norm(x["text"])) in seen and not seen.add(k)]
    for x in olds + news:
        x["words"], x["nums"] = _mask(x["text"])
        x["set"] = set(x["words"])
    pairs, by_words = [], {}
    for j, o in enumerate(olds):
        by_words.setdefault(tuple(o["words"]), []).append(j)
    for i, n in enumerate(news):
        exact = by_words.get(tuple(n["words"]))
        if exact:  # same words: the numbers decide
            pairs += [(1.0 + (olds[j]["nums"] == n["nums"]) + 0.01 * (olds[j]["section"] == n["section"]), 1.0, i, j) for j in exact]
            continue
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq2(n["words"])
        for j, o in enumerate(olds):
            a, b = o["set"], n["set"]
            if len(a & b) < NEAR * len(a | b):
                continue
            sm.set_seq1(o["words"])
            if sm.real_quick_ratio() >= MATCH and sm.quick_ratio() >= MATCH and (r := sm.ratio()) >= MATCH:
                pairs.append((r + 0.01 * (o["section"] == n["section"]), r, i, j))
    used_new, used_old, items = {}, set(), []
    for _, r, i, j in sorted(pairs, reverse=True):
        if i not in used_new and j not in used_old:
            used_new[i] = (j, r)
            used_old.add(j)
    side = lambda x: {"page": x["page"], "text": x["text"]}  # noqa: E731
    order = {lb: k for k, lb in enumerate((MDA, RISKS, OUTLOOK, GUIDANCE, SEGMENTS, CAPEX, ORDERS, OPENING, QA, DECK))}
    said = lambda x: x["nums"] or RISK.search(x["text"]) or FORWARD.search(x["text"])  # noqa: E731
    for i, n in enumerate(news):
        j, r = used_new.get(i, (None, 0))
        if j is None and n["section"] == QA and not said(n):
            continue
        if j is None:
            risk = risk_words(n["text"]) + (["new under Risks and concerns"] if n["section"] == RISKS else [])
            items.append({"kind": "new", "section": n["section"], "old": None, "new": side(n), "changes": [], "risk": risk})
            continue
        o = olds[j]
        ch = _changes(o["text"], n["text"]) if o["nums"] != n["nums"] else []
        if ch or r < SAME:
            items.append({"kind": "numbers" if ch else "reworded", "section": n["section"], "old": side(o), "new": side(n),
                          "changes": ch, "diff": word_diff(o["text"], n["text"]), "risk": risk_words(n["text"])})
    for j, o in enumerate(olds):
        if j not in used_old and (o["section"] != QA or said(o)):
            items.append({"kind": "dropped", "section": o["section"], "old": side(o), "new": None, "changes": [],
                          "risk": risk_words(o["text"])})
    items.sort(key=lambda x: (order.get(x["section"], 99), (x["new"] or x["old"])["page"], x["kind"] == "dropped"))
    counts = {k: sum(x["kind"] == k for x in items) for k in KINDS}
    counts["risk"] = sum(bool(x["risk"]) for x in items)
    secs = []
    for lb in sorted({x["section"] for x in olds + news}, key=lambda lb: order.get(lb, 99)):
        o, n = [x["page"] for x in olds if x["section"] == lb], [x["page"] for x in news if x["section"] == lb]
        secs.append({"label": lb, "old": len(o), "new": len(n), "old_pages": [min(o), max(o)] if o else None,
                     "new_pages": [min(n), max(n)] if n else None,
                     "items": sum(x["section"] == lb for x in items)})
    keep = sorted(sorted(range(len(items)), key=lambda i: (not items[i]["risk"] and items[i]["kind"] in ("new", "dropped"), i))[:MAX_ITEMS])
    return {"sections": secs, "items": [items[i] for i in keep], "counts": counts, "cut": len(items) > MAX_ITEMS,
            "matched": len(used_new)}


# ---------- the optional AI summary: from the differences only, each point quoting its page ----------

SUMMARY_ITEMS = 40  # differences sent: risk ones first, then changed numbers, new, dropped
SUMMARY_POINTS = 6
POINT_LEN = 300


def summary_prompt(name, label_old, label_new, items, why=None):
    rows = "\n".join(f"[{k}] {x['kind'].upper()} ({x['section']})"
                     + (f" OLD p.{x['old']['page']}: {x['old']['text']}" if x["old"] else "")
                     + (f" NEW p.{x['new']['page']}: {x['new']['text']}" if x["new"] else "") for k, x in enumerate(items))
    return (f"An equity analyst compares two documents of {name}, an Indian listed company: OLD = {label_old}, NEW = "
            f"{label_new}. Rules found these differences (NEW = only in the new document, DROPPED = only in the old one, "
            f"NUMBERS = the same sentence with different figures):\n{rows}\n\n"
            f"Write at most {SUMMARY_POINTS} short points on what changed that matters to an investor: new risks, dropped "
            "promises or targets, changed guidance or figures. Use only the differences above. Each point is one sentence "
            f"under {POINT_LEN} characters, cites one difference by its number and which side (\"old\" or \"new\"), and "
            "quotes 5 to 40 words copied character for character from that side's sentence. Write every figure exactly "
            "as printed. Don't say whether to buy or sell.\n"
            'Answer as a JSON object: {"points": [{"text": "...", "item": 0, "side": "new", "quote": "..."}]}.'
            + (f"\n\nYour previous answer failed these checks:\n{why}\nAnswer again." if why else ""))


def _summary_shape(v):
    ps = v.get("points") if isinstance(v, dict) else None
    if not isinstance(ps, list) or not all(isinstance(p, dict) and isinstance(p.get("text"), str) and isinstance(p.get("item"), int)
                                           and p.get("side") in ("old", "new") and isinstance(p.get("quote"), str) for p in ps):
        return 'expected {"points": [{"text": string, "item": number, "side": "old" or "new", "quote": string}]}'
    return None


def point_checks(p, items, old_pages, new_pages):
    """Rules on one summary point: it cites a difference that was sent, its quote is on that side's page (as Ask the
    filings checks), its numbers are printed in the cited difference, no recommendation wording, one short sentence."""
    x = items[p["item"]] if 0 <= p["item"] < len(items) else None
    at = x and x[p["side"]]
    page = at and (old_pages if p["side"] == "old" else new_pages)[at["page"] - 1]
    on = bool(page) and len(ai.norm(p["quote"]).split()) >= 5 and ai.on_page_parts(p["quote"], [page.replace("\x07", "")])
    both = " ".join(x[k]["text"] for k in ("old", "new") if x[k]) if at else ""  # "rose to 1,292 from 1,235" names both
    bad = ai.unmatched(p["text"], both, p["quote"] if on else None) if at else []
    return [
        {"name": "Cites a difference", "pass": bool(at),
         "detail": f"Difference {p['item']} ({p['side']} document)." if at else "It cites a difference that wasn't sent, or a side it doesn't have."},
        {"name": "Quote is on the page", "pass": on,
         "detail": f"The quote occurs on page {at['page']}." if on else "The quote doesn't occur on the cited page as written (or is under 5 words)."},
        {"name": "Numbers are printed", "pass": not bad,
         "detail": "Every number is in the cited difference." if not bad else f"{', '.join(bad[:3])} isn't in the cited difference."},
        ai.wording_check(p["text"]),
        {"name": "Length", "pass": len(p["text"]) <= POINT_LEN, "detail": f"{len(p['text'])} characters (at most {POINT_LEN})."},
    ]


def summarize(name, result, label_old, label_new, old_pages, new_pages):
    """{points [{text, side, page, quote, item}], dropped, rounds}: the AI writes from the differences only; rules check
    every point; one retry fed what failed; points that still fail are left out (dropped counts them)."""
    items = sorted(result["items"], key=lambda x: (not x["risk"], ("numbers", "new", "dropped", "reworded").index(x["kind"])))[:SUMMARY_ITEMS]
    if not items:
        return {"points": [], "dropped": 0, "rounds": 0}
    why, good, rounds, bad = None, [], 0, 0
    for rounds in (1, 2):
        v = ai.ask_json(summary_prompt(name, label_old, label_new, items, why), _summary_shape)
        checked = [(p, point_checks(p, items, old_pages, new_pages)) for p in v["points"][:SUMMARY_POINTS]]
        good = [p for p, cs in checked if all(c["pass"] for c in cs)]
        failed = [(p, c) for p, cs in checked for c in cs if not c["pass"]]
        bad = len(checked) - len(good)
        if not failed:
            break
        why = "\n".join(f"- point \"{p['text'][:80]}\": {c['name']}: {c['detail']}" for p, c in failed[:8])
    pts = [{"text": p["text"].strip(), "side": p["side"], "item": p["item"], "page": items[p["item"]][p["side"]]["page"],
            "quote": p["quote"].strip(), "section": items[p["item"]]["section"], "kind": items[p["item"]]["kind"]} for p in good]
    return {"points": pts, "dropped": bad, "rounds": rounds}
