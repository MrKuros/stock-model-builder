"""Reading and judging with a language model, provider-neutral and with no SDK: the shell command in LLM_CMD gets
the prompt on stdin and prints the reply on stdout; without LLM_CMD, a GROQ_API_KEY sends it to Groq's API (the
hosted site). model.py never imports this module. Nothing returned here
becomes a number by itself: callers turn it into a proposal that rules check and the user approves."""
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unicodedata
from collections import Counter
from datetime import date

from backend import pdf_ai
from backend.model import OPINIONS, _cr  # Rs crore with Indian grouping (ai may use model; model never imports ai)

TIMEOUT = 180  # seconds per call
NOT_SET = "Set LLM_CMD to a command that reads a prompt on stdin and prints the reply, then restart."


class LLMError(Exception):
    """The command is missing, failed, timed out, or twice gave no usable JSON. The message is for the user."""


def available():
    return bool(os.environ.get("LLM_CMD", "").strip())


def llm(prompt: str) -> str:
    """One call: run LLM_CMD with the prompt on stdin, return its stdout. Without LLM_CMD but with GROQ_API_KEY,
    one Groq chat call (available() stays LLM_CMD only, so the local app's AI features don't switch on with it)."""
    cmd = os.environ.get("LLM_CMD", "").strip()
    if not cmd and os.environ.get("GROQ_API_KEY"):
        try:
            return pdf_ai.chat([{"role": "user", "content": prompt}])
        except RuntimeError as e:
            raise LLMError(str(e)) from None
    if not cmd:
        raise LLMError(NOT_SET)
    try:
        # ponytail: run in a fresh empty folder, so an agent-like command never starts beside the repo or models/;
        # it doesn't stop absolute paths, so the command itself should have no tools (see the handoff notes)
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(shlex.split(cmd), input=prompt, capture_output=True, text=True, timeout=TIMEOUT, cwd=d)
    except subprocess.TimeoutExpired:
        raise LLMError(f"LLM_CMD gave no reply within {TIMEOUT} seconds.") from None
    except (OSError, ValueError) as e:  # not found, not executable, unbalanced quotes
        raise LLMError(f"Couldn't run LLM_CMD ({e}).") from None
    if r.returncode:
        raise LLMError(f"LLM_CMD exited with code {r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _finite(x):
    """parse_constant / parse_float for replies: NaN, Infinity and 1e999 aren't numbers a page prints (and can't be
    saved or served as JSON)."""
    v = float(x)
    if not math.isfinite(v):
        raise ValueError(f"{x} is not a number")
    return v


def first_json(text):
    """The first JSON object or array in a reply (models wrap JSON in prose or code fences); ValueError if none.
    A reply with NaN or Infinity in it has no usable JSON."""
    dec = json.JSONDecoder(parse_constant=_finite, parse_float=_finite)
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return dec.raw_decode(text, i)[0]
            except (ValueError, RecursionError):  # RecursionError: thousands of nested brackets
                continue
    raise ValueError("no JSON object or array in the reply")


def ask_json(prompt, shape):
    """Ask for JSON only. `shape(value)` returns None when the value is usable, else what's wrong with it. A bad reply
    is retried once with the problem named; a second bad one raises LLMError."""
    ask = prompt + "\n\nReply with the JSON only, no other text."
    why = None
    for _ in range(2):
        reply = llm(ask if why is None else f"{ask}\n\nYour previous reply was not usable: {why}. Try again.")
        try:
            v = first_json(reply)
            why = shape(v)
        except ValueError as e:
            why = str(e)
        if why is None:
            return v
    raise LLMError(f"The model's reply wasn't usable JSON twice ({why}). Try again, or use another LLM_CMD.")


def _mapping_shape(v):
    if not isinstance(v, list):
        return "expected a JSON array"
    for x in v:
        if not (isinstance(x, dict) and isinstance(x.get("tag"), str) and isinstance(x.get("reasoning", ""), str)
                and (x.get("std_key") is None or isinstance(x["std_key"], str))):
            return 'each item must be {"tag": string, "std_key": string or null, "reasoning": string}'
    return None


def propose_mappings(unmapped, keys, filing):
    """[{tag, std_key | None, reasoning}] for a filing's unmapped facts, given the std keys {key: meaning}."""
    lines = "\n".join(f"- {u['tag']} = {u['value']} {u.get('unit') or ''} (context {u['context']})" for u in unmapped)
    known = "\n".join(f"- {k}: {m}" for k, m in keys.items())
    prompt = (
        "You map XBRL facts from an Indian listed company's financial results filing (Ind AS, NSE/BSE results "
        f"taxonomy) to a fixed list of statement lines. The filing is a {filing.get('kind')} to "
        f"{filing.get('period_end')}; amounts are in Rs crore.\n\n"
        f"These facts were not recognised:\n{lines}\n\nThe statement lines (std_key: meaning):\n{known}\n\n"
        f"Lines the filing already reports under their standard tags: {', '.join(filing.get('facts', {})) or 'none'}.\n\n"
        "For each fact, give the std_key it is the same line as, or null when it is a breakdown, a segment, a "
        "subtotal of something else, a ratio, or not one of these lines. Never map a fact to a line the filing "
        "already reports under its standard tag. Give one short sentence of reasoning.\n"
        'Answer as a JSON array: [{"tag": "...", "std_key": "..." or null, "reasoning": "..."}].')
    return ask_json(prompt, _mapping_shape)


# ---------- annual-report PDFs: page text by rules (system pdftotext), shared by one-off notes and later AR notes ----------

PDF_MISSING = "Reading PDFs needs pdftotext (poppler-utils). Install it, then restart."
PDF_TIMEOUT = 120  # seconds per pdftotext run; a 350-page report takes ~2 s


def pdf_available():
    return shutil.which("pdftotext") is not None


def pdf_pages(data: bytes):
    """[(reading-order text, layout text)] per page, from the system pdftotext. Reading order keeps a sentence in
    one piece on multi-column pages (sent to the model); -layout keeps table rows together (quotes are checked
    against both). ValueError with a message for the user when it isn't a readable, text-bearing PDF."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("That isn't a PDF. Attach the annual report as a .pdf file.")
    if not pdf_available():
        raise ValueError(PDF_MISSING)
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "report.pdf")
        with open(src, "wb") as f:
            f.write(data)
        out = []
        for flags in ([], ["-layout"]):
            try:
                r = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", *flags, src, "-"], capture_output=True,
                                   timeout=PDF_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise ValueError(f"pdftotext took over {PDF_TIMEOUT} seconds on that PDF.") from None
            if r.returncode:
                raise ValueError("pdftotext couldn't read that PDF (damaged or password-protected?).")
            pages = r.stdout.decode("utf-8", "replace").split("\f")
            out.append(pages[:-1] if pages and not pages[-1].strip() else pages)  # a form feed ends every page
    raw, lay = out
    if len(raw) != len(lay) or not any(p.strip() for p in raw):
        raise ValueError("No text could be read from that PDF (a scanned report?). Explain from the numbers instead.")
    return list(zip(raw, lay))


_PUNCT = (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-"), ("−", "-"), ("\xad", ""), ("\xa0", " "))


def norm(s):
    """Case, whitespace, curly quotes, dashes and ligatures (NFKC) don't count when matching a quote."""
    s = unicodedata.normalize("NFKC", s)
    for a, b in _PUNCT:  # str.replace: several times faster than str.translate on a long page (Search filings reads every page)
        if a in s:
            s = s.replace(a, b)
    return " ".join(s.split()).lower()


def year_re(end: date):
    """How an Indian annual report writes the financial year ending `end` (31 Mar 2020): 2019-20, FY 2020, FY20,
    March 31, 2020, 31st March, 2020. Matched against norm() text."""
    y, m, d = end.year, end.strftime("%B").lower(), end.day
    return re.compile(rf"\b{y - 1}\s?-\s?(?:{y % 100:02d}|{y})\b|\bfy\s?'?(?:{y}|{y % 100:02d})\b"
                      rf"|\b{d}(?:st|nd|rd|th)?\s{m},?\s{y}\b|\b{m}\s{d}(?:st|nd|rd|th)?,?\s{y}\b")


# words that point at the page explaining each one-off metric (model.ONEOFF keys); "exceptional" counts for all
ONEOFF_WORDS = {"oi_pct": ("other income", "fair value", "impairment", "write-off", "write off", "profit on sale"),
                "tax_rate": ("tax expense", "deferred tax", "effective tax", "tax rate", "minimum alternate tax",
                             "tax credit", "tax holiday"),
                "capex_pct": ("purchase of property, plant", "capital expenditure", "capex", "acquisition",
                              "right-of-use", "amalgamation", "merger", "business combination"),
                "ebitda_margin": ("margin", "impairment", "provision", "write-off", "write off", "one-off")}
COMMON_WORDS = (("exceptional", 3), ("one-time", 3), ("one time", 3), ("one-off", 3), ("non-recurring", 3))
# ponytail: a one-off explanation quotes a sentence (5 words at least); a note item quotes a table row, which can be
# as short as "Bank guarantees 1,234" and must also contain its amount, so 3 words is enough there
MIN_QUOTE_WORDS, MIN_NOTE_WORDS = 5, 3
MAX_PAGES, MAX_PAGE_CHARS = 4, 8000  # ponytail: the 4 best-scoring pages, cut to 8k characters each (~10k tokens)


def pick_pages(pages, metrics, end: date):
    """Rules choose what the model reads: page numbers (1-based) of up to 4 pages that mention exceptional /
    one-time items or the flagged line and the year, best first. A page needs a word hit, not just the year."""
    words = [*COMMON_WORDS, *((w, 2) for k in metrics for w in ONEOFF_WORDS.get(k, ()))]
    yr, scored = year_re(end), []
    for i, (raw, _) in enumerate(pages):
        t = norm(raw)
        hits = sum(min(t.count(w), 5) * wt for w, wt in words)
        if hits:
            scored.append((hits + min(len(yr.findall(t)), 5), -i))
    return [-i + 1 for _, i in sorted(scored, reverse=True)[:MAX_PAGES]]


def mentions_year(pages, end: date):
    """Pages that name the financial year: a report for that year names it on many pages."""
    yr = year_re(end)
    return sum(1 for raw, _ in pages if yr.search(norm(raw)))


def year_counts(pages, end: date):
    """{-1, 0, 1: pages naming the year before, the year, the year after}: a report names its own year most."""
    shift = lambda k: end.replace(year=end.year + k, day=28 if (end.month, end.day) == (2, 29) else end.day)  # noqa: E731
    return {k: mentions_year(pages, shift(k)) for k in (-1, 0, 1)}


def year_check(pages, end: date):
    """Rule: the report is for the year: at least 3 pages name it, and more than name either neighbouring year (the
    FY2021 report names FY2020 on a third of its pages, as comparatives)."""
    n = year_counts(pages, end)
    ok = n[0] >= 3 and n[0] > max(n[-1], n[1])
    k = max((-1, 1), key=lambda k: n[k])
    other = end.replace(year=end.year + k, day=28 if (end.month, end.day) == (2, 29) else end.day)
    detail = f"{n[0]} pages name the year" + (f", {n[k]} the year to {other:%d %b %Y}." if n[k] else ".")
    if not ok:
        detail += (f" Is this the report for the year to {other:%d %b %Y}?" if n[k] >= n[0] and n[k]
                   else " Is this the right year's report?")
    return {"name": "Report for the year", "pass": ok, "detail": detail}


def on_page(quote, texts):
    """The quote occurs in one of a page's texts (normalised), starting and ending on word / number boundaries: a
    quote cut inside a number ("(21,23" of "(21,234.56)", "Rs 5" of "Rs 500") isn't on the page."""
    q = norm(quote or "")
    pat = re.compile(r"(?<![\w.,])" + re.escape(q) + r"(?![\w]|[.,]\d)")
    return bool(q) and any(pat.search(norm(t)) for t in texts)


MIN_ASK_QUOTE_WORDS = 3  # a table row ("Trade receivables 395.38") is a quote; numbers are still checked separately


def on_page_parts(quote, texts):
    """on_page(), where "..." in the quote skips words (a table row's note number and other year): every part between
    them must be on the page."""
    parts = [x for x in re.split(r"\s*(?:\.\.\.|…)\s*", quote or "") if x.strip()]
    return bool(parts) and all(on_page(x, texts) for x in parts)


def sentences(s):
    # ponytail: a full stop followed by a capital starts a sentence; "Ltd. The" counts two, fine for a limit
    return len(re.findall(r"[.!?](?=\s+[A-Z(\"']|\s*$)", s.strip())) or 1


def _note_shape(cited):
    def shape(v):
        if not isinstance(v, dict) or not isinstance(v.get("summary"), str) or not v["summary"].strip():
            return 'expected {"summary": string' + (', "page": number, "quote": string}' if cited else "}")
        if sentences(v["summary"]) > 2 or len(v["summary"]) > 700:
            return "the summary must be at most two sentences"
        if cited and not (isinstance(v.get("page"), int) and isinstance(v.get("quote"), str) and v["quote"].strip()):
            return '"page" must be a page number and "quote" the exact text copied from that page'
        return None
    return shape


def explain_oneoff(year, flags, numbers, pages=None):
    """Words only: why `year` was unusual. With `pages` [(page number, text)] from the annual report the reply is
    {summary, page, quote}, the quote copied from that page; without, {summary} from the numbers alone."""
    what = "\n".join(f"- {f['note']}" for f in flags)
    prompt = (f"An Indian listed company's {year} stood out from its own history:\n{what}\n\n"
              f"Its reported figures (Rs crore):\n{numbers}\n\n")
    if pages:
        text = "\n\n".join(f"=== PAGE {n} ===\n{t[:MAX_PAGE_CHARS]}" for n, t in pages)
        prompt += (f"Pages from its annual report (only these were read):\n{text}\n\n"
                   "Using only these pages, say in at most two sentences (under 80 words) what made the year unusual (an exceptional "
                   "item, an acquisition, a tax change...). Give the page number it is on and a quote of 5 to 40 "
                   "words copied character for character from that page as evidence. If the pages don't explain it, "
                   "say so in the summary and quote the closest relevant sentence.\n"
                   'Answer as a JSON object: {"summary": "...", "page": number, "quote": "..."}.')
    else:
        prompt += ("No filing was read. From these numbers alone, say in at most two sentences (under 80 words) what most likely made "
                   "the year unusual, and say it is a reading of the numbers, not a reported fact.\n"
                   'Answer as a JSON object: {"summary": "..."}.')
    return ask_json(prompt, _note_shape(bool(pages)))


def quote_checks(reply, pages, sent, end: date):
    """Rules on a cited explanation: the page was one the model was given, the quote is on it (normalised), long
    enough to mean something, and the report is for that year. [{name, pass, detail}]."""
    page, quote = reply.get("page"), norm(reply.get("quote") or "")
    on = isinstance(page, int) and 1 <= page <= len(pages) and on_page(quote, pages[page - 1])
    return [
        {"name": "Page was read", "pass": page in sent,
         "detail": f"Page {page} was among the pages sent ({', '.join(map(str, sent))})." if page in sent
         else f"Page {page} wasn't among the pages sent ({', '.join(map(str, sent))})."},
        {"name": "Quote is on the page", "pass": on,
         "detail": f"The quote occurs on page {page}." if on
         else f"The quote doesn't occur on page {page}, so the explanation is rejected."},
        {"name": "Quote long enough", "pass": len(quote.split()) >= MIN_QUOTE_WORDS,
         "detail": f"{len(quote.split())} words (at least {MIN_QUOTE_WORDS})."},
        year_check(pages, end),
    ]


# ---------- annual-report notes (3.3): rules pick the pages per topic, the LLM extracts, rules check every value ----------

# topic: (title, what to extract, words that point at its page (word, weight); a page needs a word of weight >= 3)
TOPICS = {
    "segments": ("Segment revenue", "the revenue from operations of each reportable business segment for the year "
                 "(external revenue; not geographies, not segment results, not the total)",
                 (("segment information", 4), ("operating segment", 3), ("reportable segment", 3),
                  ("segment revenue", 3), ("segment result", 3), ("revenue from operations", 1))),
    "maturity": ("Debt maturity", "the borrowings (and lease liabilities, if the table includes them) falling due in "
                 "each period as at the year end, one item per period (within 1 year, 1-5 years, after 5 years...)",
                 (("contractual maturities", 4), ("maturity profile", 4), ("maturity analysis", 4),
                  ("liquidity risk", 3), ("repayment", 1), ("borrowings", 1), ("lease liabilities", 1))),
    "capex": ("Capex", "from the cash flow statement for the year: purchase of property, plant and equipment "
              "(including capital work in progress) and, if shown on its own line, purchase of intangible assets",
              (("purchase of property, plant", 4), ("acquisition of property, plant", 4),
               ("cash flows from investing activities", 3), ("cash flow from investing activities", 3),
               ("purchase of intangible", 2))),
    "contingent": ("Contingent liabilities", "each contingent liability as at the year end (claims not acknowledged "
                   "as debt, tax demands, guarantees...), not commitments",
                   (("contingent liabilities", 4), ("acknowledged as debt", 4), ("commitments and contingencies", 4),
                    ("contingent liability", 3), ("contingencies", 3), ("guarantees", 1))),
    "related": ("Related-party transactions", "the largest related-party transactions of the year, at most 8: label "
                "each with the party (or group of parties) and the nature, e.g. 'Holding company: dividend paid'",
                (("related party", 3), ("related parties", 3), ("key management personnel", 2),
                 ("transactions with", 1))),
    # 4.3 forensic radar: a share, not money, and words with quotes
    "pledge": ("Promoter pledge", "the share of the promoter and promoter group's shares pledged or otherwise "
               "encumbered at the year end, as a percentage of their own holding: one item (if only a percentage of "
               "total share capital is printed, use it and say so in the label; if the report says no shares are "
               "pledged, give 0 and quote that sentence)",
               (("pledged", 4), ("encumbered", 4), ("promoter group", 3), ("shareholding pattern", 2), ("promoter", 1))),
    # words and citations only (never fed to the engine): lets the note say "profit before exceptional items" with a quote
    "exceptional": ("Exceptional items", "from the consolidated statement of profit and loss for the year: first the "
                    "profit before exceptional items (and tax) as printed, then each exceptional item on its own line",
                    (("exceptional items", 4), ("exceptional item", 4), ("before exceptional", 4),
                     ("statement of profit and loss", 2), ("profit before tax", 1))),
    "auditor": ("Auditor's report", "from the independent auditor's report on the consolidated financial statements: "
                "the audit firm, the kind of opinion and whether the auditor changed this year",
                (("independent auditor", 4), ("basis for opinion", 4), ("qualified opinion", 4), ("true and fair view", 3),
                 ("statutory auditor", 3), ("firm's registration", 3), ("firm registration", 3), ("chartered accountants", 2),
                 ("key audit matters", 2), ("auditor", 1))),
    # a business leaving the group: an approved note takes it out of the forecast's base year (server.moved_out)
    "moved_out": ("Business moved out", "for a business, subsidiary or division the report says was sold, deconsolidated, "
                  "demerged or moved into a joint venture, or is held for sale or shown as a discontinued operation: its "
                  "revenue from operations for the year (an item whose label starts with \"Revenue\") and, if printed, "
                  "its EBITDA or operating profit before depreciation (an item whose label starts with \"EBITDA\"), and, if "
                  "the report prints them for the business at the year end, its net block or property, plant and equipment "
                  "(label starts with \"Net block\"; not its total assets) and its borrowings (label starts with \"Borrowings\"); after the word, name the business and what happened to it, e.g. \"Revenue: XYZ Ltd, moved into a joint venture\"",
                  (("discontinued operation", 4), ("deconsolidat", 4), ("held for sale", 4), ("loss of control", 4),
                   ("demerger", 4), ("slump sale", 4), ("ceased to be a subsidiary", 4), ("disposal of", 3),
                   ("divestment", 3), ("joint venture", 1))),
    # operating numbers in their own units: shown on the Overview with their quotes, never fed to a number
    "kpis": ("Operating numbers", "the operating metrics the report gives for the year, at most 10: headcount, attrition, "
             "order book, constant-currency growth, volumes sold, capacity and its utilisation, stores, customers. Label each "
             "with the metric (e.g. \"Order book\", \"Attrition, last twelve months\") and give each its own unit as "
             "printed (\"employees\", \"%\", \"Rs crore\", \"tonnes\", \"MW\")",
             (("order book", 4), ("attrition", 4), ("headcount", 4), ("constant currency", 4), ("capacity utilisation", 4),
              ("capacity utilization", 4), ("sales volume", 3), ("employees", 2), ("customers", 2), ("tonnes", 2))),
    # a life insurer's embedded value and VNB: no filing has them; an approved note feeds the valuation (insurer.kpis)
    "insurer": ("Embedded value and new business", "for a life insurer, the embedded value (EV) at the year end, "
                "labelled \"Embedded value\", and the value of new business written in the year, labelled \"Value of new "
                "business\", each as printed for the company (Indian EV, not a peer's or a segment's)",
                (("embedded value", 4), ("value of new business", 4), ("vnb margin", 4), ("new business margin", 3),
                 ("vnb", 3), ("annualised premium", 1), ("ape", 1))),
}
MIXED = {"kpis"}  # topics whose items each carry their own unit, kept as printed (no conversion to Rs crore)
SIGNED = {"segments", "moved_out"}  # amounts kept with their sign (a loss-making business moved out has negative EBITDA)
TOPIC_PAGES = 3  # ponytail: the 3 best pages per topic, cut to 8k characters; a missed note means attach + read again
UNITS = {"crore": 1.0, "lakh": 0.01, "million": 0.1, "billion": 100.0, "thousand": 1e-4, "rupees": 1e-7}
# unit words as whole words on norm() text ("cr" must not match "credit", "lac" not "place")
UNIT_RE = {u: re.compile(p) for u, p in {
    "crore": r"\b(?:crores?|cr)\b", "lakh": r"\b(?:lakhs?|lacs?)\b", "million": r"\b(?:millions?|mn)\b",
    "billion": r"\b(?:billions?|bn)\b", "thousand": r"\bthousands?\b|'000\b|\b000s\b"}.items()}
# a table heading that names the unit: "(Rs in lakh)", "(All amounts in ₹ crore)", "Amounts in INR million"; some
# PDFs print the rupee sign as a backtick ("(` crore)", TCS)
UNIT_HEAD = re.compile(r"(?:\brs\.?|₹|`|\binr\b|\brupees\b|\bamounts?\s+(?:are\s+)?in)\s*(?:in\s*)?(?:rs\.?\s*|₹\s*|inr\s*)?"
                       r"(crores?|cr|lakhs?|lacs?|millions?|mn|billions?|bn|thousands?|'000)\b")
HEAD_UNIT = {"cr": "crore", "la": "lakh", "mi": "million", "mn": "million", "bi": "billion", "bn": "billion",
             "th": "thousand", "'0": "thousand"}
TIE = {"segments": 0.02, "maturity": 0.05, "capex": 0.02}  # sums agree with the statements within these


def pick_topic_pages(pages, topic, end: date):
    """Page numbers (1-based) of up to 3 pages for the topic, best first: word hits, then the consolidated notes
    (the export's figures are consolidated) and the year. A page needs a strong word, not just the year."""
    words, yr, scored = TOPICS[topic][2], year_re(end), []
    for i, (raw, _) in enumerate(pages):
        t = norm(raw)
        if not any(w in t for w, wt in words if wt >= 3):
            continue
        hits = sum(min(t.count(w), 5) * wt for w, wt in words)
        group = 3 * ("consolidated" in t) - 3 * ("standalone financial statements" in t or "standalone statement" in t)
        scored.append((hits + group + min(len(yr.findall(t)), 3), -i))
    best = [-i + 1 for _, i in sorted(scored, reverse=True)]
    if topic == "auditor":  # the opinion and the firm sit on different pages: keep a slot for the signature page
        sign = [n for n in best if re.search(r"firm'?s? registration", norm(pages[n - 1][0]))][:1]
        return [*[n for n in best if n not in sign][:TOPIC_PAGES - len(sign)], *sign]
    return best[:TOPIC_PAGES]


PROSE_TOPICS = {"auditor"}  # read in reading order: -layout interleaves a two-column auditor's report mid-sentence


def page_text(page, topic=None):
    """What the model reads of a page: the -layout text (table rows stay on one line), runs of spaces cut to two; a
    prose topic gets the reading-order text instead."""
    return re.sub(r"[ \t]{3,}", "  ", page[0 if topic in PROSE_TOPICS else 1])[:MAX_PAGE_CHARS]


def note_prompt(topic, year, end: date, pages):
    """The prompt for one topic, `pages` [(page number, text)]. Also used, without a call, to show its size."""
    title, what, _ = TOPICS[topic]
    text = "\n\n".join(f"=== PAGE {n} ===\n{t}" for n, t in pages)
    if topic == "auditor":
        return (f"Pages from an Indian listed company's annual report for {year} (the year to {end:%d %B %Y}); only "
                f"these were read:\n{text}\n\n"
                "From the independent auditor's report on the consolidated financial statements (the standalone one if "
                "there is no consolidated one), give: the audit firm's name as printed; the opinion, one of "
                '"unmodified" (a clean true-and-fair opinion), "qualified", "adverse" or "disclaimer"; and whether the '
                "pages say the auditor changed this year (appointed for the first time, resigned or rotated in): true or "
                "false. Back each with a quote copied character for character from its page (3 to 40 words): an item "
                'labelled "Opinion" (the words that state the opinion: "give a true and fair view" for a clean one, the '
                'qualification, adverse or disclaimer words otherwise), one labelled "Auditor" (where the firm is named) and, if it '
                'changed, one labelled "Change". If the pages don\'t show the auditor\'s report, answer {"found": false}.\n'
                'Answer as a JSON object: {"found": true, "auditor": "...", "opinion": "unmodified", "changed": false, '
                '"items": [{"label": "Opinion", "page": 12, "quote": "..."}]}.')
    return (f"Pages from an Indian listed company's annual report for {year} (the year to {end:%d %B %Y}); only "
            f"these were read:\n{text}\n\n"
            f"Extract {what}. Use the consolidated figures when the report has both, and the column for the year to "
            f"{end:%d %B %Y}, not the previous year. For every item give the amount exactly as printed (a number, "
            "in the report's unit), the page number it is on, and a quote copied character for character from that "
            "page that contains the amount (the table row or sentence, 3 to 40 words). "
            + ('The amount is a percentage (12.5 for 12.5%); give the unit "percent". ' if topic == "pledge" else
               'Give each item the unit printed with it ("%", "employees", "Rs crore"...). ' if topic in MIXED else
               'Give the unit the amounts are in: "crore", "lakh", "million", "billion", "thousand" or "rupees". ')
            + "Never convert, add up or estimate; "
            'if the pages don\'t show it, answer {"found": false}.\n'
            + ('Answer as a JSON object: {"found": true, "items": [{"label": "...", "amount": 123.4, "unit": "...", '
               '"page": 12, "quote": "..."}]}.' if topic in MIXED else
               'Answer as a JSON object: {"found": true, "unit": "crore", "items": [{"label": "...", "amount": 123.4, '
               '"page": 12, "quote": "..."}]}.'))


def note_shape(v, topic=None):
    if not isinstance(v, dict) or not isinstance(v.get("found", True), bool):
        return 'expected {"found": true, ...} or {"found": false}'
    if v.get("found") is False:
        return None
    items = v.get("items")
    if not isinstance(items, list) or not items or len(items) > 20:
        return '"items" must be a list of 1 to 20 items'
    if topic == "auditor":
        # ponytail: Indian reports say "unqualified"; a missing "changed" is no claim of a change (checked as a note)
        if isinstance(v.get("opinion"), str):
            v["opinion"] = {"unqualified": "unmodified", "clean": "unmodified"}.get(v["opinion"].strip().lower(), v["opinion"].strip().lower())
        if v.get("changed") is None:
            v["changed"] = False
        if not (isinstance(v.get("auditor"), str) and v["auditor"].strip() and v.get("opinion") in OPINIONS
                and isinstance(v.get("changed"), bool)):
            return f'"auditor" must be the firm, "opinion" one of {", ".join(OPINIONS)}, "changed" true or false'
        if not all(isinstance(x, dict) and isinstance(x.get("label"), str) and isinstance(x.get("page"), int)
                   and isinstance(x.get("quote"), str) for x in items):
            return 'each item must be {"label": string, "page": number, "quote": string}'
        return None
    if topic in MIXED:
        if not all(isinstance(x, dict) and isinstance(x.get("unit"), str) and 0 < len(x["unit"].strip()) <= 30 for x in items):
            return 'each item needs its own "unit" (a short string, as printed)'
    elif v.get("unit") not in (("percent",) if topic == "pledge" else UNITS):
        return '"unit" must be "percent"' if topic == "pledge" else f'"unit" must be one of {", ".join(UNITS)}'
    for x in items:
        if not (isinstance(x, dict) and isinstance(x.get("label"), str) and isinstance(x.get("page"), int)
                and isinstance(x.get("quote"), str) and isinstance(x.get("amount"), (int, float, str))):
            return 'each item must be {"label": string, "amount": number, "page": number, "quote": string}'
    return None


def extract_note(topic, year, end: date, pages):
    """{found, unit, items: [{label, amount, page, quote}]} for the topic from `pages` [(page number, text)]; the
    auditor topic answers {found, auditor, opinion, changed, items: [{label, page, quote}]}."""
    return ask_json(note_prompt(topic, year, end, pages), lambda v: note_shape(v, topic))


def amount(v):
    """A printed amount as a float: 1,64,177 / (34) / -34 / 2,719.50; None when it doesn't parse."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if abs(v) < 1e15 else None
    s = str(v).strip().replace(",", "").replace(" ", "")
    neg = s.startswith("(") and s.endswith(")")
    try:
        x = float(s.strip("()"))
    except ValueError:
        return None
    return (-x if neg else x) if abs(x) < 1e15 else None  # also None for "inf", "1e999" and "nan"


def in_quote(x, quote):
    """The amount, as printed, occurs in the quote (Indian or Western grouping, brackets for negatives)."""
    nums = [amount(n) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", quote)]
    return any(n is not None and abs(n - abs(x)) <= 0.005 + 1e-9 * abs(x) for n in nums)


NUM = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?\)?")


def row_of(quote, layout):
    """A quote that starts with a number may start mid-row, after the current year's column: it gets the amounts
    printed just before it on its -layout line, up to the row's label (a word). A quote that starts with its label
    is the row (before it may be the other column of a two-column page)."""
    t = "\n".join(norm(line) for line in layout.split("\n"))
    m = re.search("[ \n]".join(map(re.escape, norm(quote).split())), t) if norm(quote) else None
    if not m or not re.match(r"[\d(\-]", m.group()):
        return m.group() if m else norm(quote)
    before = t[t.rfind("\n", 0, m.start()) + 1:m.start()]
    return re.search(r"[\d(),.\- ]*$", before).group() + m.group()


def first_amount(row, v):
    """The first amount printed in a table row: bracketed, with a thousands comma, or 3+ digits, so note numbers
    (5, 12, 4.1) and years are skipped; a number equal to `v` counts too. None when there is none."""
    for s in NUM.findall(row):
        n = amount(s)
        if n is None or re.fullmatch(r"(?:19|20)\d\d", s):
            continue
        if "(" in s or "," in s or len(s.lstrip("(-").split(".")[0]) >= 3 or abs(abs(n) - abs(v)) <= 0.005 + 1e-9 * abs(v):
            return n
    return None


def note_checks(topic, reply, pages, sent, end: date, against=None):
    """Rules on an extracted note: every item's page was sent, its quote is on that page, its amount parses and is in
    its quote, the unit is printed on a cited page, the report is for the year, and the sum ties to one of `against`
    [(label, Rs crore)] where the topic has a tie (TIE). Returns (rows in Rs crore, total, checks)."""
    if topic == "auditor":
        return auditor_checks(reply, pages, sent, end)
    unit, items = reply.get("unit"), reply["items"]
    rows, bad_page, bad_quote, short, bad_num, bad_col, col_known = [], [], [], [], [], [], 0
    for x in items:
        page, quote, v = x["page"], norm(x["quote"]), amount(x["amount"])
        valid = 1 <= page <= len(pages)
        if page not in sent:
            bad_page.append(x["label"])
        if not (valid and on_page(quote, pages[page - 1])):
            bad_quote.append(x["label"])
        elif len(quote.split()) < MIN_NOTE_WORDS:
            short.append(x["label"])
        # a pledge of 0 is quoted as words ("no shares are pledged"), not as a number
        nil = topic == "pledge" and v == 0 and re.search(r"\b(?:nil|none|no|not)\b", quote)
        if v is None or not (nil or in_quote(v, x["quote"])) or (topic == "pledge" and not 0 <= v <= 100):
            bad_num.append(x["label"])
        elif topic == "capex":
            # ponytail: Ind AS statements print the current year's column first; a layout that doesn't would fail here
            first = first_amount(row_of(x["quote"], pages[page - 1][1]) if valid else quote, v)
            col_known += first is not None
            if first is not None and abs(abs(first) - abs(v)) > 0.005 + 1e-9 * abs(v):
                bad_col.append(x["label"])
        if v is not None and topic not in SIGNED and topic not in MIXED:
            v = abs(v)  # capex, debt due, claims and transactions are sizes; a cash outflow prints in brackets
        rows.append({"label": x["label"].strip()[:120], "amount": None if v is None else v * (1.0 if topic in MIXED else UNITS.get(unit, 1.0)),
                     "raw": x["amount"], "page": page, "quote": x["quote"].strip()[:400]}
                    | ({"unit": x["unit"].strip()[:30]} if topic in MIXED else {}))
    cited = sorted({x["page"] for x in items if 1 <= x["page"] <= len(pages)})
    text = {p: norm(pages[p - 1][0]) for p in cited}
    heads = {p: {HEAD_UNIT[h[:2]] for h in UNIT_HEAD.findall(text[p])} for p in cited}
    said = set().union(*heads.values())
    # rules settle the unit: a table heading on a cited page wins; with none, the claimed unit must be printed there
    if topic in MIXED:
        unit_seen, why = None, ""
    elif unit == "percent":
        unit_seen = any("%" in t or "percent" in t for t in text.values())
        why = "" if unit_seen else " But no cited page prints a percentage."
    elif said:
        unit_seen = said == {unit}
        why = ("" if unit_seen else f" But cited pages say {' and '.join(sorted(said))} in their headings." if len(said) > 1
               else f" But page {next(p for p in cited if heads[p])} says Rs in {next(iter(said))}.")
    elif unit == "rupees":
        unit_seen = not any(r.search(t) for t in text.values() for r in UNIT_RE.values())
        why = "" if unit_seen else " But a cited page names a larger unit."
    else:
        unit_seen = any(UNIT_RE[unit].search(t) for t in text.values())
        why = "" if unit_seen else f" But no cited page says {unit}."
    n_items = len(items)
    what = lambda bad: ", ".join(bad[:4]) + (f" and {len(bad) - 4} more" if len(bad) > 4 else "")  # noqa: E731
    vals = [r["amount"] for r in rows if r["amount"] is not None]
    # a pledge is one share, not a sum; operating numbers in mixed units have none; a business moved out is its revenue
    total = (max(vals, default=0.0) if unit == "percent" else 0.0 if topic in MIXED
             else (vals or [0.0])[0] if topic == "moved_out" else sum(vals))
    checks = [
        {"name": "Pages were read", "pass": not bad_page,
         "detail": f"Every item cites one of the pages sent ({', '.join(map(str, sent))})." if not bad_page
         else f"{what(bad_page)} cite a page that wasn't sent ({', '.join(map(str, sent))})."},
        {"name": "Quotes are on their pages", "pass": not (bad_quote or short),
         "detail": ("The quote occurs on the cited page." if n_items == 1 else f"All {n_items} quotes occur on the cited pages.")
         if not (bad_quote or short) else " ".join(
             ([f"The quote for {what(bad_quote)} doesn't occur on its page."] if bad_quote else [])
             + ([f"The quote for {what(short)} is under {MIN_NOTE_WORDS} words."] if short else [])) + " So the note is rejected."},
        {"name": "Numbers are in their quotes", "pass": not bad_num,
         "detail": ("The amount parses and appears in its quote." if n_items == 1 else f"All {n_items} amounts parse and appear in their quotes.") if not bad_num
         else f"The amount for {what(bad_num)} doesn't parse or isn't in its quote"
         + (", or isn't between 0 and 100." if topic == "pledge" else ".")},
        {"name": "Unit", "pass": unit_seen,
         "detail": "Each number keeps the unit printed with it; nothing is converted or added up." if topic in MIXED
         else ("A percentage of promoter shares, kept as printed." if unit == "percent"
                    else f"Amounts in {unit}, converted to Rs crore by rules (x {UNITS[unit]:g}).") + why},
        year_check(pages, end),
    ]
    if topic == "capex":
        checks.append({"name": "Current-year column", "pass": False if bad_col else True if col_known else None,
                       "detail": f"{what(bad_col)} isn't the first amount in its row (the current year's column), so "
                       "it may be the previous year's." if bad_col else "Each amount is the first in its row, the "
                       "current year's column." if col_known else "No row shows which column the amount is from."})
    if topic in TIE:
        tol, cands = TIE[topic], [(k, v) for k, v in against or () if v]
        if not cands:
            checks.append({"name": "Ties to the statements", "pass": None,
                           "detail": "No cash-flow capex from an XBRL filing for this year to compare with."
                           if topic == "capex" else "Nothing to compare with for this year."})
        else:
            k, v = min(cands, key=lambda c: abs(total / c[1] - 1))  # the closest (borrowings with or without leases)
            gap = total / v - 1
            checks.append({"name": "Ties to the statements", "pass": abs(gap) <= tol,
                           "detail": f"Sum {_cr(total)} vs {k} {_cr(v)}: {gap:+.1%} (within {tol:.0%} needed)."})
    return rows, total, checks


# what each opinion looks like in the auditor's own words (norm() text); an unmodified one must not read "except for"
OPINION_WORDS = {"unmodified": r"true and fair view", "qualified": r"qualified opinion|except for the (?:effects?|possible)",
                 "adverse": r"adverse opinion|do not give a true and fair view", "disclaimer": r"disclaimer of opinion|do not express an opinion"}
CHANGE_WORDS = r"\bappoint|\bresign|\brotat|\bceased?\b|\bvacat|\breplac"


def auditor_checks(reply, pages, sent, end: date):
    """Rules on the auditor's-report note: pages sent, quotes on their pages, the opinion is what the quotes say, the
    firm is named on a cited page, a claimed change is quoted, the report is for the year. (rows, 0.0, checks)."""
    items, op = reply["items"], reply["opinion"]
    rows = [{"label": x["label"].strip()[:120], "amount": None, "raw": None, "page": x["page"],
             "quote": x["quote"].strip()[:400]} for x in items]
    ok = lambda x: 1 <= x["page"] <= len(pages) and on_page(norm(x["quote"]), pages[x["page"] - 1])  # noqa: E731
    bad_page = [x["label"] for x in items if x["page"] not in sent]
    bad_quote = [x["label"] for x in items if not ok(x) or len(norm(x["quote"]).split()) < MIN_NOTE_WORDS]
    quotes = [norm(x["quote"]) for x in items if ok(x)]
    said = any(re.search(OPINION_WORDS[op], q) for q in quotes) and not (
        op == "unmodified" and any(re.search(OPINION_WORDS["qualified"], q) for q in quotes))
    firm = re.sub(r"[^a-z0-9& ]", " ", norm(reply["auditor"])).split()
    cited = [norm(pages[x["page"] - 1][0]) + " " + norm(pages[x["page"] - 1][1]) for x in items if 1 <= x["page"] <= len(pages)]
    named = bool(firm) and any(all(w in re.sub(r"[^a-z0-9& ]", " ", t).split() for w in firm) for t in cited)
    changed = reply["changed"]
    quoted = any(re.search(CHANGE_WORDS, q) for q in quotes)
    checks = [
        {"name": "Pages were read", "pass": not bad_page,
         "detail": f"Every quote cites one of the pages sent ({', '.join(map(str, sent))})." if not bad_page
         else f"{', '.join(bad_page)} cite a page that wasn't sent."},
        {"name": "Quotes are on their pages", "pass": not bad_quote,
         "detail": "Every quote occurs on its page." if not bad_quote
         else f"The quote for {', '.join(bad_quote)} isn't on its page (or is under {MIN_NOTE_WORDS} words), so the note is rejected."},
        {"name": "Opinion matches the quotes", "pass": said,
         "detail": f"A quote reads as {'an' if op[0] in 'aeiou' else 'a'} {op} opinion." if said
         else f"No quote reads as {'an' if op[0] in 'aeiou' else 'a'} {op} opinion."},
        {"name": "Firm is named", "pass": named,
         "detail": f"{reply['auditor'].strip()[:80]} is printed on a cited page." if named
         else f"{reply['auditor'].strip()[:80]} isn't printed on any cited page."},
        {"name": "Change of auditor", "pass": quoted if changed else None,
         "detail": ("A quote names the appointment or resignation." if quoted else "A change is claimed, but no quote shows it.")
         if changed else "No change claimed; rules can't prove a negative, so this is a note."},
        year_check(pages, end),
    ]
    return rows, 0.0, checks


# ---------- forensic flags explained in words (4.3): rules found the flag; the LLM only says why, with a quote ----------

# words that point at the page explaining each forensic flag (model.forensic keys); a page needs one of them
FLAG_WORDS = {"cash": ("cash generated from operations", "working capital", "trade receivables", "cash flow from operating"),
              "dso": ("trade receivables", "receivables", "credit period", "unbilled", "collection"),
              "dio": ("inventories", "inventory", "stock", "raw materials"),
              "cwip": ("capital work-in-progress", "capital work in progress", "capex", "commissioning", "expansion"),
              "other_income": ("other income", "interest income", "dividend income", "fair value", "exceptional"),
              "tax": ("tax expense", "deferred tax", "effective tax", "tax rate", "minimum alternate tax", "new tax regime"),
              "debt": ("borrowings", "debt", "term loan", "debentures", "repayment"),
              "cover": ("finance costs", "interest", "borrowings"),
              "nwc": ("working capital", "trade receivables", "inventories", "advances"),
              "mscore": ("trade receivables", "revenue recognition", "depreciation", "accruals"),
              "contingent": ("contingent liabilities", "claims not acknowledged"),
              "related": ("related party", "related parties"),
              "pledge": ("pledged", "encumbered", "promoter"),
              "auditor": ("auditor", "audit", "opinion")}
FLAG_WORDS["cash5"] = FLAG_WORDS["cash"]


def pick_flag_pages(pages, key, end: date):
    """Up to 4 pages for a forensic flag, best first: the flag's words (capped 5 hits each), exceptional items, then the
    year. A page needs a word hit, not just the year."""
    words = [*COMMON_WORDS, *((w, 2) for w in FLAG_WORDS.get(key, ()))]
    yr, scored = year_re(end), []
    for i, (raw, _) in enumerate(pages):
        t = norm(raw)
        hits = sum(min(t.count(w), 5) * wt for w, wt in words)
        if hits:
            scored.append((hits + min(len(yr.findall(t)), 5), -i))
    return [-i + 1 for _, i in sorted(scored, reverse=True)[:MAX_PAGES]]


def explain_flag(flag, numbers, pages=None):
    """Words only: why a forensic rule lit, from the annual report's `pages` [(page number, text)] with a quote, or
    from the numbers alone. {summary, page, quote} or {summary}."""
    prompt = (f"A rule check on an Indian listed company's reported figures lit up:\n- {flag['title']}: {flag['detail']}\n"
              f"- Rule: {flag['rule']}\n\nIts reported figures (Rs crore):\n{numbers}\n\n")
    rule = ("Every number you write must appear above or inside your quote, written exactly as it appears there (so quote "
            "the table row or sentence that holds the figures you use, and leave out figures from other rows); don't work "
            "out new ones. Don't say whether to buy or sell.")
    if pages:
        text = "\n\n".join(f"=== PAGE {n} ===\n{t[:MAX_PAGE_CHARS]}" for n, t in pages)
        prompt += (f"Pages from its annual report (only these were read):\n{text}\n\n"
                   "Using only these pages, say in at most two sentences (under 80 words) what explains the flag, or "
                   "that the pages don't. Give the page number and a quote of 5 to 80 words copied character for "
                   "character from that page as evidence; it may run across consecutive table rows, as printed. "
                   f"{rule}\n"
                   'Answer as a JSON object: {"summary": "...", "page": number, "quote": "..."}.')
    else:
        prompt += ("No filing was read. From these numbers alone, say in at most two sentences (under 80 words) what "
                   f"most likely explains the flag, and say it is a reading of the numbers, not a reported fact. {rule}\n"
                   'Answer as a JSON object: {"summary": "..."}.')
    return ask_json(prompt, _note_shape(bool(pages)))


_MON = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
        r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?")
# years, FY labels and dates ("31 March 2026", "March 31, 2026") aren't figures; whole month names only, so "margins
# 45%" or "declined 15%" are still checked; a bare 19xx/20xx is a year only without money around it ("Rs 2045 crore"
# is checked). ponytail: "may 30" still reads as a date
FY_RE = re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MON}|\b{_MON}\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!\s*%),?"
                   r"|\bfy\s?'?(?:19|20)?\d\d(?:\s?-\s?\d\d(?:\d\d)?)?\b"
                   r"|(?<![₹\d.,])(?<!rs )(?<!rs\. )(?<!rs)\b(?:19|20)\d\d(?:\s?-\s?\d\d(?:\d\d)?)?\b(?![.,]\d)"
                   r"(?!\s*(?:cr\b|crores?\b|lakhs?\b|mn\b|bn\b|%|x\b|times\b|per\b))", re.I)
PROSE_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
# a unit after a small whole number makes it a figure ("12%", "5x"), not a count ("5 years")
UNIT_AFTER = re.compile(r"\s*(?:%|per\s?cent\b|pp\b|bps\b|x\b|times\b|crores?\b|cr\b|lakhs?\b|days\b)", re.I)
# figures in words can't be matched to the app's numbers, so they're rejected
NUM_WORDS = re.compile(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
                       r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
                       r"hundred|thousand|lakh|double|half)\b[\s-]*(?:%|per\s?cent\b|percent\b|crores?\b)", re.I)


def unmatched(summary, given, quote=None):
    """The numbers in `summary` that are neither in `given` nor in `quote`, at the precision written (numbers_check)."""
    pool = {n for t in (given, quote or "") for n in (amount(x) for x in PROSE_NUM.findall(FY_RE.sub(" ", t))) if n is not None}
    pool |= {x * 100 for x in pool if abs(x) < 1.5}  # fractions the app passes as 0.2913 ("29%")
    bad = []
    text = FY_RE.sub(" ", re.sub(r"\b(?:pages?|p\.)\s*\d+", " ", summary, flags=re.I))
    for m in PROSE_NUM.finditer(text):
        raw = m.group(0)
        x = amount(raw)
        if x is None or (x == int(x) and x <= 12 and not UNIT_AFTER.match(text, m.end())):
            continue  # ponytail: small counts pass unchecked; "10 years" can't be told from a computed 10
        dp = len(raw.split(".")[1]) if "." in raw else 0
        # ponytail: matches the number, not its unit, so "Rs 3,450 crore" passes against a Rs 3,450 share price
        if not any(abs(round(abs(p), dp) - x) <= 10 ** -dp / 2 + 1e-9 for p in pool):
            bad.append(raw.rstrip(","))
    return bad + [m.group(0) for m in NUM_WORDS.finditer(summary)]


def numbers_check(summary, given, quote=None):
    """Rule: every number in AI prose is one the app gave it (its computed figures and flag text, `given`) or one in the
    cited quote, at the precision written ("29%" matches 0.2913 and 29.13; "1,234" matches 1,234.4). Years and
    financial-year labels and page references ("page 185") pass; so do counts up to 12 without a unit ("5 years", not
    "5%"); figures in words ("fifteen percent") fail. {name, pass, detail}."""
    bad = unmatched(summary, given, quote)
    return {"name": "Numbers match", "pass": not bad,
            "detail": "Every number in the text is one the app computed or one in the quote." if not bad
            else f"{', '.join(bad[:4])} {'is' if len(bad) == 1 else 'are'} neither computed by the app nor in the quote, "
                 "so the explanation is rejected."}


# ---------- drafting assumptions (4.2): rules pick the pages, the LLM proposes every driver, rules check each ----------

KINDS = {"annual": "annual report", "transcript": "earnings-call transcript", "presentation": "investor presentation",
         "statements": "financial statements in the model"}
# words that point at management's view of the years ahead (word, weight); a page needs a word of weight >= 2
ASSUME_WORDS = (("guidance", 3), ("outlook", 3), ("order book", 3), ("going forward", 3), ("next year", 2),
                ("capacity", 2), ("capex", 2), ("capital expenditure", 2), ("expansion", 2), ("margin", 2),
                ("demand", 2), ("pricing", 2), ("price increase", 2), ("utilisation", 2), ("utilization", 2),
                ("target", 2), ("double-digit", 2), ("double digit", 2), ("deal wins", 2), ("pipeline", 2),
                ("payout", 2), ("tax rate", 2), ("deleverag", 2), ("we expect", 2), ("growth", 1), ("expect", 1),
                ("working capital", 1), ("dividend", 1), ("debt", 1), ("net interest margin", 3), ("credit cost", 3),
                ("loan growth", 3), ("cost-to-income", 3), ("capital adequacy", 2), ("cet1", 2))
ASSUME_PAGES, ASSUME_PER_DOC = 8, 2  # ponytail: 8 pages in all (~16k tokens), at least the 2 best of each document


def pick_assume_pages(docs):
    """docs [(doc label, pages)] -> [(doc label, page number)]: the best 2 pages of each document by forward-looking
    words, then the best of the rest up to 8, highest score first."""
    scored = []
    for label, pages in docs:
        mine = []
        for i, (raw, _) in enumerate(pages):
            t = norm(raw)
            if not any(w in t for w, wt in ASSUME_WORDS if wt >= 2):
                continue
            mine.append((sum(min(t.count(w), 5) * wt for w, wt in ASSUME_WORDS), label, i + 1))
        scored.append(sorted(mine, key=lambda x: (-x[0], x[2])))
    first = [x for s in scored for x in s[:ASSUME_PER_DOC]]
    rest = sorted((x for s in scored for x in s[ASSUME_PER_DOC:]), key=lambda x: (-x[0], x[2]))
    return [(lb, n) for _, lb, n in sorted([*first, *rest][:ASSUME_PAGES], key=lambda x: (-x[0], x[2]))]


def _pct_unit(kind):
    return {"pct": "percent (12.5 = 12.5%)", "days": "days", "num": "Rs crore a year"}[kind]


def assume_prompt(name, years, rows, pages):
    """The prompt: each driver's history and rule default (`rows` [{key, label, kind, hist [(year, v)], default}], in
    the reply's units), then the pages [(doc label, title, page number, text)]."""
    table = "\n".join(f"- {r['key']} ({r['label']}; unit {_pct_unit(r['kind'])}): "
                      + ", ".join(f"{y} {v:.1f}" for y, v in r["hist"]) + f"; rule default {r['default']:.1f}" for r in rows)
    text = "\n\n".join(f"=== {lb} ({title}) PAGE {n} ===\n{t[:MAX_PAGE_CHARS]}" for lb, title, n, t in pages)
    bank = any(r["key"] == "nim" for r in rows)
    basis = ("This is a bank/NBFC lender model: NIM means NII divided by average TOTAL assets, not interest-earning assets. "
             "Fee & other income is also divided by average total assets. Credit cost means provisions divided by average advances. "
             "Use a document value only when its quoted denominator matches this definition; otherwise return history. "
             "For credit cost and cost-to-income, lower is the better scenario. CET1 floor is a chosen capital constraint, not a predicted reported ratio. "
             if bank else "")
    example = {"drivers": [{"key": "adv_growth" if bank else "growth", "from": "documents",
                            "base": {"start": 12.0, "end": 10.0}, "bull": {"start": 14.0, "end": 12.0},
                            "bear": {"start": 8.0, "end": None}, "reasoning": "...", "doc": "D1", "page": 12,
                            "quote": "...", "outside_history": None},
                           {"key": "cost_income" if bank else "dso", "from": "history"}]}
    return (basis + f"You set the forecast assumptions for {name}, an Indian listed company, for {years[0]} to {years[1]}. "
            f"Its drivers, each with its reported history and the default a fixed rule gives:\n{table}\n\n"
            f"Pages from its documents (only these were read):\n{text}\n\n"
            "For EVERY driver above give a base, bull and bear case, each {\"start\": first year, \"end\": last year or "
            "null for flat}, in the driver's unit. Use the documents where they speak to a driver (guidance, outlook, "
            "capacity, capex plans, margins, demand, order book, pricing, payout policy): then set \"from\": \"documents\" "
            "and cite one page with a quote of 5 to 80 words copied character for character from it (it may run across "
            "consecutive lines or table rows); quote the sentence or row that holds the figures you rely on. Where the "
            "documents say nothing about a driver, set \"from\": \"history\" and give no values (the rule default is "
            "used). If a base value sits outside the driver's reported range, say why in \"outside_history\", backed "
            "by the quote. Reasoning: one or two sentences; every number in it must be in the driver list above or "
            "inside your quote (a figure from elsewhere on the page is rejected), written as it appears there. "
            "Bear must be no better than base and bull no worse. Don't say whether to buy or sell.\n"
            f"Answer as a JSON object: {json.dumps(example)}.")


def _assume_shape(keys):
    def shape(v):
        if not isinstance(v, dict) or not isinstance(v.get("drivers"), list):
            return 'expected {"drivers": [...]}'
        for x in v["drivers"]:
            if not isinstance(x, dict) or x.get("key") not in keys or x.get("from") not in ("documents", "history"):
                return f'each driver must be {{"key": one of {", ".join(keys)}, "from": "documents" or "history", ...}}'
            if x["from"] == "documents" and not (
                    all(isinstance(x.get(s), dict) and "start" in x[s] for s in ("base", "bull", "bear"))
                    and isinstance(x.get("page"), int) and isinstance(x.get("quote"), str) and isinstance(x.get("doc"), str)):
                return (f'{x["key"]}: a driver from the documents needs "base", "bull" and "bear" objects with "start", '
                        'and "doc", "page" and "quote"')
        return None
    return shape


def draft_assumptions(name, years, rows, pages):
    """{"drivers": [...]} as asked by assume_prompt; values in each driver's own unit (percent for pct drivers)."""
    return ask_json(assume_prompt(name, years, rows, pages), _assume_shape([r["key"] for r in rows]))


# plausible bounds per driver (fractions; days; debt_change is checked against the company's size instead): a value
# outside is a misread or a typo whatever the documents say
BOUNDS = {"growth": (-0.5, 1.0), "ebitda_margin": (-0.5, 0.8), "oi_pct": (0.0, 0.3), "dep_pct": (0.0, 0.5),
          "int_rate": (0.0, 0.3), "tax_rate": (0.0, 0.5), "mi_pct": (-0.5, 0.5), "payout": (0.0, 1.0),
          "capex_pct": (0.0, 1.0), "dso": (0.0, 365.0), "cogs_pct": (0.0, 1.0), "dio": (0.0, 365.0),
          "dpo": (0.0, 365.0), "oca_pct": (0.0, 1.0), "ol_pct": (0.0, 1.0)}
LENDER_BOUNDS = {"adv_growth": (-0.5, 1.0), "nim": (0.0, 0.2), "oi_pct": (0.0, 0.2),
                 "cost_income": (0.0, 1.5), "credit_cost": (-0.1, 0.3), "tax_rate": (0.0, 0.5),
                 "payout": (0.0, 1.0), "adv_assets": (0.01, 1.0), "rwa_density": (0.01, 3.0),
                 "cet1_min": (0.01, 0.5)}
LENDER_DIRECTION = {"adv_growth": 1, "nim": 1, "oi_pct": 1, "cost_income": -1, "credit_cost": -1, "tax_rate": -1}
DEBT_MAX = 1.0  # planned borrowing change a year: at most 1x last year's revenue or borrowings, whichever is larger
HIST_SLACK = {"pct": 0.005, "days": 2.0}  # "inside history" allows half a point or two days past the extremes
# bull is better than base, base than bear: +1 = higher is better, -1 = lower is better; others have no clear direction
DIRECTION = {"growth": 1, "ebitda_margin": 1, "oi_pct": 1, "tax_rate": -1, "int_rate": -1, "dso": -1, "dio": -1, "dpo": 1}
CAPEX_DEP = 0.8  # growing with capex under 80% of depreciation = the net block shrinks while sales rise


def quote_holds(quote, values, kind):
    """A value (engine units) printed in the quote, at the precision the quote writes it: 0.14 in "growth of 14 percent"."""
    nums = [(amount(x), len(x.split(".")[1]) if "." in x else 0) for x in PROSE_NUM.findall(FY_RE.sub(" ", quote))]
    shown = [v * 100 if kind == "pct" else v for v in values if v is not None]
    return any(q is not None and abs(round(v, dp) - q) <= 10 ** -dp / 2 + 1e-9 for q, dp in nums for v in shown)


def assumption_checks(key, kind, value, bad, source, outside, reasoning, ctx):
    """Rules on one AI-drafted driver. value {base, bull, bear: {start, end}} already in the engine's units, `bad` the
    ones that didn't parse ("bull end"); source {page, quote, pages (the cited document's page texts), sent (its pages that were sent)};
    ctx {range: (lo, hi) of the reported history, size (Rs crore), given (the app's numbers as text), project (base
    set -> (first projected year, rows) or None), defaults (the rule defaults, to tell a size the quote never gave)}.
    [{name, pass, detail}]."""
    fmt = (lambda x: f"{x:.1%}") if kind == "pct" else (lambda x: f"{x:,.0f} days") if kind == "days" else (lambda x: f"{_cr(x)}")
    nums = [(s, e, value[s][e]) for s in ("base", "bull", "bear") for e in ("start", "end")]
    page, quote, pages, sent = source["page"], norm(source.get("quote") or ""), source["pages"], source["sent"]
    raw_quote = source.get("quote") or ""
    on = bool(pages) and 1 <= page <= len(pages) and on_page(quote, pages[page - 1])
    long = len(quote.split()) >= MIN_QUOTE_WORDS
    cited = page in sent and on and long
    checks = [{"name": "Quote is on the page", "pass": cited,
               "detail": f"The quote occurs on page {page} of {source['file']}." if cited
               else f"Page {page} of {source['file']} wasn't among the pages sent." if page not in sent
               else f"The quote is under {MIN_QUOTE_WORDS} words." if on
               else f"The quote doesn't occur on page {page} of {source['file']}, so the proposal is rejected."},
              {"name": "Values parse", "pass": not bad,
               "detail": "Every start and end is a number." if not bad else f"{', '.join(bad)} isn't a number."}]
    vals = [v for _, _, v in nums if v is not None]
    if key == "debt_change":
        lim = DEBT_MAX * ctx["size"]
        out = [v for v in vals if abs(v) > lim]
        checks.append({"name": "Plausible", "pass": not out,
                       "detail": f"Within ± {fmt(lim)} a year (the larger of revenue and borrowings)." if not out
                       else f"{fmt(out[0])} is more than the company's revenue or borrowings in a year."})
    else:
        lo, hi = (LENDER_BOUNDS if ctx.get("lender") else BOUNDS)[key]
        out = [v for v in vals if not lo <= v <= hi]
        checks.append({"name": "Plausible", "pass": not out,
                       "detail": f"Inside {fmt(lo)} to {fmt(hi)}." if not out else f"{fmt(out[0])} is outside {fmt(lo)} to {fmt(hi)}."})
    rng = ctx.get("range")
    base = [v for v in (value["base"]["start"], value["base"]["end"]) if v is not None]
    if rng is None or key == "debt_change" or not base:
        checks.append({"name": "Against its history", "pass": None, "detail": "No reported range to compare with."})
    else:
        slack = HIST_SLACK.get(kind, 0.0)
        far = [v for v in base if not rng[0] - slack <= v <= rng[1] + slack]
        why = (outside or "").strip()
        # outside history, the quote itself must print the figure: a cited mood ("demand is strong") can't back 60%.
        # ponytail: worded guidance ("double-digit growth") or a range ("10-12%") can't justify it; type that value in
        holds = quote_holds(raw_quote, base, kind)
        checks.append({"name": "Against its history", "pass": True if not far else bool(why) and cited and holds,
                       "detail": f"Base inside the reported range {fmt(rng[0])} to {fmt(rng[1])}." if not far
                       else f"Base {fmt(far[0])} is outside the reported range {fmt(rng[0])} to {fmt(rng[1])}; "
                       + (f"the cited reason: {why[:200]}" if why and cited and holds
                          else f"the quote doesn't state {fmt(far[0])}, so it fails." if why and cited
                          else "no cited reason given, so it fails.")})
    if ctx.get("lender") and key in ("nim", "oi_pct", "credit_cost"):
        q = norm(raw_quote)
        denominator = (r"\b(?:average|avg)\s+total\s+assets\b" if key != "credit_cost"
                       else r"\b(?:average|avg)\s+(?:gross\s+)?(?:advances|loans?)\b")
        wrong_basis = r"\b(?:interest[ -]?earning assets|ending assets|closing assets)\b" if key != "credit_cost" else r"\b(?:total assets|ending advances|closing advances)\b"
        metric = {"nim": r"\b(?:nim|net interest margin)\b", "oi_pct": r"\b(?:fee|other income)\b",
                  "credit_cost": r"\bcredit cost\b"}[key]
        statements = re.split(r"[;!?\n]|\.(?=\s|$)", q)
        basis = any(re.search(metric, piece) and re.search(denominator, piece) for piece in statements) and not re.search(wrong_basis, q)
        checks.append({"name": "Lender denominator matches", "pass": basis,
                       "detail": "The quote identifies the model's average balance denominator." if basis else
                       "Quote the average total-assets basis (NIM/fee income), or average advances basis (credit cost); a management ratio on another base cannot be used."})
    if ctx.get("lender") and key == "cet1_min":
        floor = bool(re.search(r"\b(?:floor|minimum|target|at least)\b", norm(raw_quote)))
        checks.append({"name": "Capital floor is a policy", "pass": floor,
                       "detail": "The source describes a capital constraint or target." if floor else
                       "A reported capital ratio alone is not a forecast capital floor; quote the policy or target."})
    d = (LENDER_DIRECTION if ctx.get("lender") else DIRECTION).get(key)
    if d is None:
        checks.append({"name": "Bear ≤ base ≤ bull", "pass": None, "detail": "No clear better direction for this driver."})
    else:
        at = lambda s, e: value[s]["end"] if e == "end" and value[s]["end"] is not None else value[s]["start"]  # noqa: E731
        pts = [(at("bear", e), at("base", e), at("bull", e)) for e in ("start", "end")]
        ok = all(None not in p and d * (p[0] - p[1]) <= 1e-9 and d * (p[1] - p[2]) <= 1e-9 for p in pts)
        checks.append({"name": "Bear ≤ base ≤ bull", "pass": ok,
                       "detail": ("Bear no better than base, bull no worse" + (" (lower is better here)." if d < 0 else "."))
                       if ok else "The cases are in the wrong order: bear is better than base, or base than bull."})
    default = (ctx.get("defaults") or {}).get(key)
    step = {"pct": 0.01, "days": 5.0}.get(kind)
    if step and default is not None and not re.search(r"\d", raw_quote) and any(
            v is not None and abs(v - default) > step + 1e-12 for v in (value["base"]["start"], value["base"]["end"])):
        checks.append({"name": "Size from the source", "pass": None,
                       "detail": "Direction only: the quote gives no number; the size of the change is the AI's."})
    checks.append(numbers_check(reasoning, ctx["given"], source.get("quote")))
    checks.append(wording_check(reasoning, outside))
    proj = ctx.get("project")
    if ctx.get("lender") and key == "payout" and not proj and not ctx.get("consistency_pending"):
        checks.append({"name": "Payout vs capital", "pass": False,
                       "detail": "The proposed base set could not be projected, so capital coverage cannot be verified."})
    if key in ("capex_pct", "payout") and proj:
        year, rows = proj
        r0 = rows[0]
        if key == "capex_pct":
            ok = r0["revenue"] <= ctx["revenue"] or r0["capex"] >= CAPEX_DEP * r0["dep"]
            checks.append({"name": "Capex vs depreciation and growth", "pass": ok,
                           "detail": f"{year} capex {_cr(r0['capex'])} against depreciation {_cr(r0['dep'])}"
                           + (" while revenue grows." if r0["revenue"] > ctx["revenue"] else ".")
                           + ("" if ok else f" Under {CAPEX_DEP:.0%} of depreciation: the plant would shrink while sales rise.")})
        elif ctx.get("lender"):
            need = sum(r.get("raised") or 0.0 for r in rows)
            dividends = sum(r.get("dividend") or 0.0 for r in rows)
            ok = need < 0.5 or dividends < 0.5
            checks.append({"name": "Payout vs capital", "pass": ok,
                           "detail": "No dividends alongside required capital issuance in the base case." if ok else
                           f"The base case raises {_cr(need)} to meet its capital floor while paying {_cr(dividends)} dividends; review payout and capital needs."})
        else:
            need = sum(r.get("revolver") or 0.0 for r in rows)
            checks.append({"name": "Payout vs cash", "pass": need < 0.5,
                           "detail": "The base case pays these dividends from its own cash in every year." if need < 0.5
                           else f"The base case has to borrow {_cr(need)} to keep cash above zero with this payout."})
    return checks


# ---------- the research note's words (4.4): the LLM writes from the app's numbers; rules check every number ----------

# recommendation wording the note must never use (SEBI: analysis, not advice). ponytail: a word list, so "sell" in
# "sell more steel" is rejected too; the retry names the word and the model rephrases
FORBIDDEN = re.compile(r"\b(?:buy(?!-?back)|sell(?!-side)|target price|price target|price objective|fair value target"
                       r"|recommend\w*|accumulate|outperform\w*|underperform\w*|overweight|underweight"
                       r"|(?:exit|add to|trim) (?:the|your) (?:stock|position)|hold rating|rated hold)\b", re.I)
# absolute claims about a history that starts at the export's first year
ABSOLUTE = re.compile(r"\b(?:never|always|ever)\b", re.I)


def wording_check(*texts):
    """Rule on any AI words a page shows: no recommendation wording (FORBIDDEN). {name, pass, detail}."""
    m = next((m for t in texts if t for m in [FORBIDDEN.search(t)] if m), None)
    return {"name": "No recommendation wording", "pass": not m,
            "detail": "No buy, sell, target-price or recommend wording." if not m
            else f'It says "{m.group(0)}": this is analysis, not a recommendation, so it is rejected.'}
THESIS_LEN = {"headline": 160, "head": 90, "text": 650, "priced_in": 450, "risk": 350, "trigger": 300, "watch": 200}


def thesis_prompt(name, facts, cites):
    """facts {key: text} (the app's numbers, written as shown); cites {id: {what, file, page, quote}} (approved quotes)."""
    f = "\n".join(f"- {k}: {t}" for k, t in facts.items())
    c = "\n".join(f'- {i}: {x["what"]} {x["file"]}, page {x["page"]}: "{x["quote"]}"' for i, x in cites.items())
    if "lender_model" in facts:
        return _lender_thesis_prompt(name, f, c)
    return (f"You write a short equity research note on {name}, an Indian listed company, in the register of a sell-side "
            "or buy-side analyst. Every number is already computed by the app's rules; your job is to read them and judge "
            "what matters: what CMP implies (reverse DCF) against the base case and track record, what fair value hinges "
            "on, and the risks.\n\n"
            f"FACTS (computed by the app; key: text):\n{f}\n\n"
            "CITATIONS (quotes from documents, each already checked against its page; id: what, file, page, quote):\n"
            f"{c or '(none: no document has been read and approved)'}\n\n"
            "Rules:\n"
            "- Use only these facts and citations. Every number you write must be one of them as written above (you may "
            "round it: 16.63% as 16.6% or 17%), or appear in a quote you cite. Don't work out new numbers: no "
            "differences, ratios, sums or averages of your own.\n"
            "- This is analysis, not a recommendation. Never write buy, sell, target price, price target, recommend, "
            "accumulate, outperform or underperform. Say fair-value range, implied growth, upside or downside to base-case fair value.\n"
            "- The page already shows CMP, the fair-value range and the implied growth. Don't spend a thesis "
            "point restating them: each point makes one judgement an analyst would make (growth, margins, cash, the "
            "balance sheet, what the value hinges on) and backs it with the facts.\n"
            "- Concise, analytical, no hype. Use standard terms as the facts do: CMP, fair value, bear/base/bull case, "
            "revenue growth, CAGR, YoY, EBITDA margin, PAT, FCFF, capex, ROCE, ROE, WACC, terminal growth, terminal value, "
            "EV, net debt/(cash), P/E, EV/EBITDA, pp and bps. Money in Rs cr with Indian grouping (1,64,177), as in the facts.\n"
            "- The history starts at the first year in the facts. Compare the implied growth only with runs of the "
            "same length, and never write never, always or ever: say since that year.\n"
            "- If a fact says the export folds exceptional items into other income, judge profit growth on EBITDA, EBIT or a "
            "cited figure before exceptional items, not on reported net profit.\n"
            "- If the WACC fact says beta or the equity risk premium is the app default, say fair value depends on that "
            "choice, and don't call a WACC break-even within 3 pp of the base far-fetched: WACC is a judgement, not a result.\n"
            "- If the break-even margin or implied growth lies inside the company's own history (the range and seen-before "
            "facts), call it a bet on the cycle or a return to past results, not something the business has never done.\n"
            "- If a citation's description or quote mentions a sale, slump sale, demerger, transfer to a joint venture or "
            "deconsolidation, say which business leaves the base from next year and that the base case still includes it, "
            "unless the moved_out fact says our base already leaves it out.\n"
            "- If there are trk_ and was_ facts, new results came in since the earlier forecast: make one thesis point the "
            "variance (actual vs forecast, and fair value or implied growth before and now), and point what_to_watch at "
            "the next results.\n"
            "- Rank risks by the rule checks: High, then Medium, then Low severity. Mention the auditor only if the opinion is "
            "modified or the auditor changed.\n"
            '- "refs" lists the fact keys or citation ids behind the point, at least one each; every number in a point '
            "must come from its own refs (CMP and the fair values excepted).\n"
            "- The three thesis points make three different judgements; never the same claim twice. Same for the risks.\n\n"
            "Answer as a JSON object:\n"
            '{"headline": "one sentence under 160 characters: implied expectations vs the base case and track record",\n'
            ' "thesis": [exactly 3 of {"head": "a short claim under 90 characters", "text": "2 or 3 sentences under 650 '
            'characters", "refs": ["fact key or citation id"]}],\n'
            ' "priced_in": "under 450 characters: what CMP implies (reverse DCF, break-evens) vs the base case",\n'
            ' "risks": [1 to 4 of {"text": "under 350 characters", "refs": [...]}],\n'
            ' "bull_trigger": "under 300 characters: what would lift fair value toward or past CMP",\n'
            ' "bear_trigger": "under 300 characters: what would lower it",\n'
            ' "what_to_watch": [1 to 4 strings under 200 characters: monitorables for the next results or filings]}')



def _lender_thesis_prompt(name, facts, cites):
    return (f"Write a concise equity research note on {name}, a standalone Indian bank/NBFC. "
            "This is a lender valued by residual income on book equity. Use Ke, RoA, RoE, NIM, credit cost, CET1, "
            "capital issuance, justified P/B and market-implied RoE. Do not describe an FCFF DCF, WACC, EV/EBITDA "
            "or implied revenue growth. Deposits and borrowing are funding/raw material. NIM is on average total assets. "
            "Subsidiaries are not separately valued.\n\n"
            f"FACTS (key: computed text):\n{facts}\n\nCITATIONS (approved page quotes):\n{cites or '(none)'}\n\n"
            "Rules: use only these facts and approved quotations. Every number must appear in the facts or in a quote "
            "you cite, with rounding allowed; never calculate new ratios, differences or sums. Every thesis point and risk "
            "must cite its own supporting fact keys or citation ids in refs; its numbers must come from those refs "
            "(CMP and fair values excepted). If no documents were approved, rely on computed facts and acknowledge that limit. "
            "Compare market-implied RoE with the base steady-state RoE and reported profitability. Discuss loan growth, "
            "asset quality, cost efficiency, capital needs and valuation assumptions as supported by the facts. State that "
            "Ke is a chosen model input. Rank risks High, Medium, Low using the rule checks. Mention auditors only for a "
            "modified opinion or a change. With trk_ and was_ facts, devote one thesis point to the newly reported variance. "
            "Each of the three thesis points must make a different judgement; do not merely repeat CMP or the value range. "
            "Never write buy, sell, target price, recommend, accumulate, outperform, underperform, never, always or ever. "
            "Analysis only. Use standard lender terminology and Rs cr as printed in facts.\n\n"
            'Return JSON: {"headline":"under 160 characters: implied expectations vs base case",'
            '"thesis":[exactly 3 {"head":"under 90 characters","text":"under 650 characters","refs":["fact key or citation id"]}],'
            '"priced_in":"under 450 characters: market-implied RoE vs base and reported returns",'
            '"risks":[1 to 4 {"text":"under 350 characters","refs":["fact key or citation id"]}],'
            '"bull_trigger":"under 300 characters","bear_trigger":"under 300 characters",'
            '"what_to_watch":[1 to 4 strings under 200 characters]}.')


def _points(v, key, n):
    xs = v.get(key)
    return isinstance(xs, list) and n[0] <= len(xs) <= n[1] and all(
        isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip() and isinstance(p.get("refs"), list)
        and (key != "thesis" or isinstance(p.get("head"), str) and p["head"].strip()) for p in xs)


def thesis_shape(v):
    if not isinstance(v, dict):
        return "expected a JSON object"
    for k in ("headline", "priced_in", "bull_trigger", "bear_trigger"):
        if not isinstance(v.get(k), str) or not v[k].strip():
            return f'"{k}" must be a non-empty string'
    if not _points(v, "thesis", (3, 3)):
        return '"thesis" must be exactly 3 objects {"head": string, "text": string, "refs": [...]}'
    if not _points(v, "risks", (1, 4)):
        return '"risks" must be 1 to 4 objects {"text": string, "refs": [...]}'
    w = v.get("what_to_watch")
    if not (isinstance(w, list) and 1 <= len(w) <= 4 and all(isinstance(x, str) and x.strip() for x in w)):
        return '"what_to_watch" must be 1 to 4 strings'
    return None


def write_thesis(prompt, why=None):
    """One reply in thesis_shape; `why` = the rule failures of the previous reply, named so the model can fix them."""
    if why:
        prompt += f"\n\nYour previous note failed these rule checks, so it was rejected. Fix them:\n{why}"
    return ask_json(prompt, thesis_shape)


def thesis_items(v):
    """(where, text, refs or None, length limit) for every piece of prose in a note reply."""
    yield "Headline", v["headline"], None, THESIS_LEN["headline"]
    for i, p in enumerate(v["thesis"], 1):
        yield f"Thesis {i} head", p["head"], p["refs"], THESIS_LEN["head"]
        yield f"Thesis {i}", p["text"], p["refs"], THESIS_LEN["text"]
    yield "Priced in", v["priced_in"], None, THESIS_LEN["priced_in"]
    for i, p in enumerate(v["risks"], 1):
        yield f"Risk {i}", p["text"], p["refs"], THESIS_LEN["risk"]
    yield "Bull trigger", v["bull_trigger"], None, THESIS_LEN["trigger"]
    yield "Bear trigger", v["bear_trigger"], None, THESIS_LEN["trigger"]
    for i, w in enumerate(v["what_to_watch"], 1):
        yield f"Watch {i}", w, None, THESIS_LEN["watch"]


# facts every point may quote besides its own refs: the price and our values, which the page shows at the top
CORE_FACTS = ("price", "value_base", "value_bear", "value_bull", "upside", "gap", "over_bull", "under_bear")
SAME_CLAIM = 0.6  # two points sharing this share of their content words make the same claim
_STOP = set("that this with from their them they have been will would which what when while there than into over under "
            "about more less also only just such some most much very each other ours year years".split())


def _words(text):
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _STOP}


def same_claim(a, b):
    """Two points make the same claim: the same head, or most of their content words shared (Jaccard >= SAME_CLAIM).
    ponytail: word overlap, not meaning; a paraphrase with new words passes, and the retry names any it catches."""
    if " ".join(a.lower().split()) == " ".join(b.lower().split()):
        return True
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= SAME_CLAIM


def merge_repeats(v):
    """The reply with a risk or a watch item that repeats an earlier one merged into it (refs joined, the first's words
    kept). Thesis points aren't merged: there must be three, so a repeat is a failed check and the model is asked again."""
    risks = []
    for p in v["risks"]:
        twin = next((q for q in risks if same_claim(q["text"], p["text"])), None)
        if twin:
            twin["refs"] = [*twin["refs"], *(r for r in p["refs"] if r not in twin["refs"])]
        else:
            risks.append({**p, "refs": list(p["refs"])})
    watch = []
    for w in v["what_to_watch"]:
        if not any(same_claim(x, w) for x in watch):
            watch.append(w)
    return {**v, "risks": risks, "what_to_watch": watch}


def thesis_checks(v, facts, cites, texts):
    """Rules on a note reply. A ref is a fact key, a citation id, or {file, page, quote}; texts(file, page) gives that
    page's texts ([] = no such page, None = the document's text isn't on this machine). Every number in a point with
    refs must be in one of its own facts, the core facts (price and our values, CORE_FACTS) or a quote it cites; items
    without refs (headline, priced in, triggers, watch) may use any fact or citation. No two thesis points make the same
    claim (same_claim). [{name, pass, detail}]."""
    given, every = "\n".join(facts.values()), " ".join(c["quote"] for c in cites.values())
    core = "\n".join(facts[k] for k in CORE_FACTS if k in facts)
    approved = {(c["file"], c["page"], c["quote"]) for c in cites.values()}
    bad = {k: [] for k in ("Numbers match", "Sources exist", "Quotes on page", "No recommendation wording",
                           "No never or always", "No repeated points", "Length")}
    pts = v["thesis"]
    for i in range(len(pts)):
        for j in range(i):
            if same_claim(pts[i]["head"], pts[j]["head"]) or same_claim(pts[i]["text"], pts[j]["text"]):
                bad["No repeated points"].append(f"Thesis {i + 1} makes the same claim as thesis {j + 1}; make a different judgement")
    gone = set()
    for where, text, refs, lim in thesis_items(v):
        if len(text) > lim:
            bad["Length"].append(f"{where} is {len(text)} characters (limit {lim})")
        if m := FORBIDDEN.search(text):
            bad["No recommendation wording"].append(f'{where} says "{m.group(0)}"')
        if m := ABSOLUTE.search(text):
            bad["No never or always"].append(f'{where} says "{m.group(0)}"')
        quotes, head = [every] if refs is None else [], where.endswith("head")  # a head shares its point's refs
        for r in refs or []:
            if isinstance(r, str) and r in facts:
                continue
            c = cites.get(r) if isinstance(r, str) else r if isinstance(r, dict) else None
            if not (isinstance(c, dict) and isinstance(c.get("quote"), str) and isinstance(c.get("page"), int)
                    and isinstance(c.get("file"), str)):
                if not head:
                    bad["Sources exist"].append(f"{where}: {json.dumps(r)[:40]} is neither a fact key nor a citation")
                continue
            t = texts(c["file"], c["page"])
            if t is None:  # text gone: only a quote approved earlier (and checked then) still counts
                if (c["file"], c["page"], c["quote"]) not in approved:
                    if not head:
                        bad["Quotes on page"].append(f"{where}: the text of {c['file']} isn't on this machine; only "
                                                     "approved quotes can be cited")
                    continue
                gone.add(c["file"])
            elif not head and not on_page(c["quote"], t):
                bad["Quotes on page"].append(f'{where}: the quote "{c["quote"][:50]}" isn\'t on page {c["page"]} of {c["file"]}')
            quotes.append(c["quote"])
        if refs is not None and not refs and not head:
            bad["Sources exist"].append(f"{where} cites nothing")
        own = given if refs is None else "\n".join([core, *(facts[r] for r in refs if isinstance(r, str) and r in facts)])
        if xs := unmatched(text, own, " ".join(quotes)):
            bad["Numbers match"].append(f"{where}: {', '.join(xs[:3])}")
    ok = {"Numbers match": "Every number is one the app computed (in the point's own facts) or one in a cited quote.",
          "No repeated points": "Each thesis point makes its own claim; repeated risks were merged.",
          "Sources exist": "Every reference is a computed fact or an approved citation.",
          "Quotes on page": "Every cited quote occurs on its page.",
          "No recommendation wording": "No buy, sell, target-price or recommend wording.",
          "No never or always": "No never, always or ever: the history starts at the export's first year.",
          "Length": "Every part is within its length limit."}
    why = {"Numbers match": " (not in the point's own facts, CMP and the fair values, or a quote it cites: add the fact "
                            "key to its refs)",
           "No never or always": " (the data starts at the export's first year; say since that year)"}
    out = [{"name": k, "pass": not xs, "detail": ok[k] if not xs else "; ".join(xs[:5]) + why.get(k, "") + "."}
           for k, xs in bad.items()]
    if gone and not bad["Quotes on page"]:
        out = [{"name": c["name"], "pass": None, "detail": f"The text of {', '.join(sorted(gone))} isn't on this machine "
                "any more; those quotes were checked when approved."} if c["name"] == "Quotes on page" else c for c in out]
    return out


# ---------- peers (5.2): rules list the candidates; the model picks by business mix; rules check every pick ----------

PEER_PICKS = (4, 8)
PEER_REASON = 160  # characters: one line
BASES = {"segments": "its annual report’s segments and NSE’s classification",
         "classification": "NSE’s industry classification only"}


def _size(x):
    return "size unknown" if x.get("size") is None else f"{x['size']:.2f}x its market cap"


def peers_prompt(own, cands, segments):
    seg = (f"Its business segments, from its annual report (a note you approved, {segments['year']}): "
           f"{'; '.join(segments['names'])}.\n" if segments else "")
    lines = "\n".join(f"{x['symbol']} | {x['name']} | {x.get('basic_industry') or x.get('industry') or 'not given'} | "
                      f"{_size(x)}" for x in cands)
    return (f"Pick listed peers for comparing {own['name']} (NSE: {own['symbol']}) in an analyst's table.\n"
            f"NSE classifies it as: sector {own.get('sector') or 'not given'}; industry {own.get('industry') or 'not given'}; "
            f"basic industry {own.get('basic_industry') or 'not given'}.\n{seg}"
            f"Candidates, from NSE's list of companies in the same sector (symbol | name | basic industry | size):\n{lines}\n\n"
            f"Pick the {PEER_PICKS[0]} to {PEER_PICKS[1]} candidates whose business mix is most like {own['name']}'s: what "
            "they sell, to whom, and how they earn. A closer business beats a closer size. Use only symbols from the list, "
            "exactly as written. For each, one plain line (at most 140 characters, no figures, not advice: never the words "
            "buy or sell) saying why, and the basis you relied on: \"segments\" if the reason rests on the segments above, "
            "else \"classification\".\n"
            'JSON: {"picks": [{"symbol": "ABC", "reason": "...", "basis": "classification"}]}')


def _peers_shape(v):
    picks = v.get("picks") if isinstance(v, dict) else None
    if not isinstance(picks, list) or not picks:
        return 'expected {"picks": [...]} with at least one pick'
    if not all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("symbol", "reason", "basis")) for x in picks):
        return "each pick needs symbol, reason and basis as strings"
    return None


def pick_peers(own, cands, segments=None):
    """The model's picks as given: {"picks": [{symbol, reason, basis}]} (checked by peer_checks, never used as is)."""
    return ask_json(peers_prompt(own, cands, segments), _peers_shape)


def peer_checks(reply, own, cands, segments=None):
    """Every pick checked by rules: on the candidate list (no invented ticker), not the company itself, NSE data
    there (a quote with price and share count), the basis it claims was sent, one plain line. Returns the picks
    [{symbol, name, reason, basis, checks, pass}] (repeats dropped) and the proposal's own check (how many passed)."""
    by = {x["symbol"]: x for x in cands}
    picks, seen = [], set()
    for x in reply["picks"]:
        sym = x["symbol"].strip().upper()[:24]
        if sym in seen:
            continue
        seen.add(sym)
        c, reason, basis = by.get(sym), " ".join(x["reason"].split()), x["basis"].strip().lower()
        w = wording_check(reason)
        line_ok = 0 < len(reason) <= PEER_REASON and w["pass"]
        checks = [
            {"name": "On the candidate list", "pass": c is not None,
             "detail": f"Listed on NSE in {c['sector']}: {c['why']}." if c else
             f"{sym} isn't one of the {len(cands)} candidates rules found, so it is rejected (no invented tickers)."},
            {"name": "Not the company itself", "pass": sym != own["symbol"],
             "detail": "A different company." if sym != own["symbol"] else "That's the company being compared."},
            {"name": "Data available", "pass": bool(c and c.get("price") and c.get("shares")),
             "detail": "NSE quotes its price and share count; its results are read when you compare." if c and c.get("price")
             and c.get("shares") else "No NSE price or share count, so no multiples."},
            {"name": "Source stated", "pass": basis in BASES and (basis != "segments" or bool(segments)),
             "detail": f"From {BASES[basis]}." if basis in BASES and (basis != "segments" or segments)
             else f'It cites "{basis[:30]}", which it wasn’t given.'},
            {"name": "One plain line", "pass": line_ok, "detail": "One line, no recommendation wording." if line_ok
             else "No reason given." if not reason else f"{len(reason)} characters; at most {PEER_REASON}."
             if len(reason) > PEER_REASON else w["detail"]},
        ]
        picks.append({"symbol": sym, "name": c["name"] if c else sym, "reason": reason[:300], "basis": basis[:30],
                      "checks": checks, "pass": all(k["pass"] for k in checks)})
    ok = sum(p["pass"] for p in picks)
    lo, hi = min(PEER_PICKS[0], len(cands)), PEER_PICKS[1]
    count = {"name": f"{PEER_PICKS[0]} to {PEER_PICKS[1]} peers", "pass": lo <= ok <= hi,
             "detail": f"{ok} pick{'' if ok == 1 else 's'} passed every rule" + (
                 "." if lo <= ok <= hi else f"; tick {lo - ok} more yourself." if ok < lo
                 else f"; only the first {hi} are ticked.")}
    return picks, count


# ---------- asking the filings (6.4): rules find the pages (BM25), the LLM answers only from them, rules check ----------

ASK_PAGES = 6  # pages listed as search hits
ASK_AI_PAGES, ASK_CHARS = 4, 12_000  # what one answer reads: the 4 best pages, 12k characters in all (~3.5k tokens, within
# a free Groq tier's 8k tokens a minute); each page cut to the run of lines that holds most of the question's terms
ASK_LEN = 900  # characters in an answer: four sentences or so
BM25_K1, BM25_B = 1.5, 0.75
_ASK_STOP = _STOP | set("how why the and for are was were has had does did its our you your any all can could should "
                        "company companies management mention mentions mentioned what's give tell said says about".split())


# ponytail: a hand-kept list of analyst synonyms, applied to the question only; not stemming or embeddings
SYNONYMS = {"headcount": ("employee",), "workforce": ("employee",), "staff": ("employee",), "attrition": ("turnover",),
            "tcv": ("deal", "order"), "capex": ("expenditure",), "guidance": ("outlook",), "sale": ("revenue",),
            "topline": ("revenue",), "debt": ("borrowing",), "earning": ("profit",), "pat": ("profit",)}


def question_terms(question):
    """terms() of a question, with SYNONYMS added (a 'headcount' question finds the page that says 'Employees')."""
    q = terms(question)
    return q + [x for w in q for x in SYNONYMS.get(w, ())]


_WORD, _JOIN = re.compile(r"[a-z0-9]+(?:[&-][a-z0-9]+)*"), re.compile("[&-]")


def terms(text):
    """Search terms: lower-case words and numbers (norm), stop words out, a plural's trailing s dropped. A joined word
    counts whole and as its parts ("lithium-ion" is found by "lithium", "lithium-ion" and "ion").
    ponytail: no stemming past plurals; "margins" finds "margin" but "expanding" doesn't find "expansion"."""
    out = []
    for whole in _WORD.findall(norm(text)):
        for w in (whole, *_JOIN.split(whole)) if "-" in whole or "&" in whole else (whole,):
            if w in _ASK_STOP or (len(w) < 3 and not w.isdigit()):
                continue
            out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def page_terms(text):
    """(how many search terms a page holds, {term: count}): what bm25() reads of a page."""
    ws = terms(text)
    return len(ws), Counter(ws)


def bm25(rows, q, k=ASK_PAGES):
    """rows [(key, length, counts)] as page_terms() gives them -> [(score, key)], best first (ties by key), at most k
    (None: all). The one ranking both Ask the filings (one company) and Search filings (every company) use. A page
    must hold at least one of the terms q."""
    n = len(rows)
    if not n or not q:
        return []
    avg = sum(r[1] for r in rows) / n or 1.0
    tfs = [{w: c for w in q if (c := r[2].get(w))} for r in rows]
    df = {w: sum(1 for tf in tfs if w in tf) for w in q}
    idf = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in q}
    scored = []
    for (key, ln, _), tf in zip(rows, tfs):
        if tf:
            s = sum(idf[w] * c * (BM25_K1 + 1) / (c + BM25_K1 * (1 - BM25_B + BM25_B * ln / avg)) for w, c in tf.items())
            scored.append((round(s, 3), key))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored if k is None else scored[:k]


def search_pages(docs, question, k=ASK_PAGES):
    """docs [(label, pages)] -> [(score, label, page number)], best first: BM25 over every page of every document."""
    rows = [((lb, i + 1), *page_terms(raw)) for lb, pages in docs for i, (raw, _) in enumerate(pages)]
    return [(s, lb, p) for s, (lb, p) in bm25(rows, set(question_terms(question)), k)]


def window(text, question, share):
    """The part of a page worth sending: spaces collapsed, then (when still longer than `share` characters) the run of
    whole lines that holds most of the question's terms. Quotes from it are on the full page too."""
    text = re.sub(r"[ \t]+", " ", text)
    if len(text) <= share:
        return text
    q = set(question_terms(question))
    lines = text.splitlines(keepends=True)
    hits = [len(q & set(terms(x))) for x in lines]
    best, at, i, size, score = -1, 0, 0, 0, 0
    for j, x in enumerate(lines):
        size, score = size + len(x), score + hits[j]
        while size > share and i < j:
            size, score, i = size - len(lines[i]), score - hits[i], i + 1
        if score > best:
            best, at = score, i
    out, size = [], 0
    for x in lines[at:]:
        if size + len(x) > share:
            break
        out.append(x)
        size += len(x)
    return "".join(out) or text[:share]


def snippet(text, question, width=260):
    """The line of a page holding most of the question's terms, with its neighbours, cut to `width` characters."""
    q = set(question_terms(question))
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines:
        return ""
    best = max(range(len(lines)), key=lambda i: (len(q & set(terms(lines[i]))), -i))
    s = " ".join(" ".join(lines[max(0, best - 1):best + 2]).split())
    return s if len(s) <= width else s[:width].rsplit(" ", 1)[0] + " …"


def ask_prompt(name, question, pages, drivers=(), why=None, across=False):
    """pages [(doc label, title, page number, text)]; drivers [(key, label, unit)] an answer may give a figure for.
    across: the pages come from several companies (Search filings), each title naming its company."""
    text = "\n\n".join(f"=== {lb} ({title}) PAGE {n} ===\n{t[:MAX_PAGE_CHARS]}" for lb, title, n, t in pages)
    drv = ""
    if drivers:
        drv = ("\nIf management itself (not an analyst asking on a call) gives a figure for one of these forecast drivers for the years ahead, add it "
               "as \"driver\": {\"key\": ..., \"value\": number in the driver's unit, \"citation\": index (0-based) of the "
               "citation whose quote prints that figure}; otherwise \"driver\": null. Drivers: "
               + "; ".join(f"{k} ({lb}, unit {_pct_unit(kind)})" for k, lb, kind in drivers) + ".")
    return ((f"An equity analyst asks about the Indian listed companies they follow: {question}\n\n"
             f"Pages from their filings, each headed by its company (only these were read):\n{text}\n\n" if across else
             f"An equity analyst asks about {name}, an Indian listed company: {question}\n\n"
             f"Pages from its filings (only these were read):\n{text}\n\n") +
            "Answer from these pages only, in a sell-side analyst's register: at most four sentences, under 140 words, "
            "the direct answer first." + (" Name the company each point is about." if across else "") + " Write every figure exactly as it is printed on a page you cite (same number, same "
            "unit); don't convert or compute. Cite every page you rely on, each with a quote of 3 to 60 words copied "
            "character for character from that page (from a table, the row's label and figures as printed; '...' may skip columns between them). If the pages don't answer the question, set \"answer\" to null "
            "and \"citations\" to []. Set \"complete\" to false when the pages answer only part of the question (say "
            "which part they don't), else true. Don't say whether to buy or sell." + drv + "\n"
            'Answer as a JSON object: {"answer": "...", "complete": true, "citations": [{"doc": "D1", "page": 12, '
            '"quote": "..."}], "driver": null}.' + (f"\n\nYour previous answer failed these checks:\n{why}\nAnswer again." if why else ""))


def _ask_shape(v):
    if not isinstance(v, dict) or not (v.get("answer") is None or isinstance(v.get("answer"), str)):
        return 'expected {"answer": string or null, "citations": [...], "driver": null or {...}}'
    cs = v.get("citations")
    if not isinstance(cs, list) or not all(isinstance(c, dict) and isinstance(c.get("doc"), str) and isinstance(c.get("page"), int)
                                           and isinstance(c.get("quote"), str) for c in cs):
        return 'each citation must be {"doc": "D1", "page": number, "quote": string}'
    if isinstance(v.get("answer"), str) and v["answer"].strip() and not cs:
        return "an answer needs at least one citation"
    if not isinstance(v.get("complete", True), bool):
        return '"complete" must be true or false'
    d = v.get("driver")
    if d is not None and not (isinstance(d, dict) and isinstance(d.get("key"), str) and isinstance(d.get("value"), (int, float))
                              and not isinstance(d.get("value"), bool) and isinstance(d.get("citation"), int)):
        return '"driver" must be null or {"key": string, "value": number, "citation": index}'
    return None


def ask_filings(prompt):
    """{answer, citations [{doc, page, quote}], driver} as asked by ask_prompt (checked by ask_checks, never used as is)."""
    return ask_json(prompt, _ask_shape)


def ask_checks(reply, docs, sent):
    """Rules on an answer: every citation is a page that was sent, its quote is on that page and long enough, every
    number in the answer is printed on a cited page (numbers_check's rules), no recommendation wording, a length
    limit. docs {label: pages}; sent {label: [page numbers]}. [{name, pass, detail}]."""
    answer, cites = (reply.get("answer") or "").strip(), reply.get("citations") or []
    bad_page = [f"{c['doc']} p.{c['page']}" for c in cites if c["page"] not in sent.get(c["doc"], [])]
    off = [f"{c['doc']} p.{c['page']}" for c in cites if c["page"] in sent.get(c["doc"], [])
           and not on_page_parts(c["quote"], docs[c["doc"]][c["page"] - 1])]
    short = [f"{c['doc']} p.{c['page']}" for c in cites if len(norm(c["quote"]).split()) < MIN_ASK_QUOTE_WORDS]
    cited = " ".join(t for c in cites if c["page"] in sent.get(c["doc"], []) for t in docs[c["doc"]][c["page"] - 1])
    bad = unmatched(answer, cited)
    w = wording_check(answer)
    return [
        {"name": "Pages were read", "pass": bool(cites) and not bad_page,
         "detail": f"{len(cites)} citation{'s' * (len(cites) != 1)}, each on a page that was sent." if cites and not bad_page
         else "No citation given." if not cites else f"{', '.join(bad_page[:3])} wasn't among the pages sent."},
        {"name": "Quotes are on the pages", "pass": not off and not short,
         "detail": "Every quote occurs on its page." if not off and not short
         else f"The quote for {', '.join(off[:3])} doesn't occur on that page." if off
         else f"The quote for {', '.join(short[:3])} is under {MIN_ASK_QUOTE_WORDS} words."},
        {"name": "Numbers on cited pages", "pass": not bad,
         "detail": "Every number in the answer is printed on a cited page." if not bad
         else f"{', '.join(bad[:4])} {'is' if len(bad) == 1 else 'are'} not printed on any cited page."},
        {"name": "Length", "pass": len(answer) <= ASK_LEN, "detail": f"{len(answer)} characters (at most {ASK_LEN})."},
        w,
    ]
