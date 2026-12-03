"""IPOs: the companies about to sell shares to the public, from SEBI's own lists of offer documents, read by rules.

A company files three documents on the way to listing, and SEBI publishes each on its website:
- the draft red herring prospectus (DRHP): the first draft, for SEBI's comments (an "UDRHP" is an updated draft);
- the red herring prospectus (RHP), filed with the Registrar of Companies before bidding opens: the price and the
  number of shares are still blank;
- the prospectus: the final document, with the issue price fixed.

The source is SEBI's three public listing pages (Filings > Public Issues), first page of each only (the newest 25 of
each kind): later pages need a form post to SEBI's search, which isn't a published page. Each item links to SEBI's
document page, where the PDF is; links open in a new window (SEBI's linking policy: link freely, never frame its
pages). The lists are kept an hour, the PDFs never: the local app downloads one on request, reads its text and lets go
of it. The hosted site reads the lists only; there the visitor uploads the PDF they download from SEBI."""
import html
import re
import urllib.parse
from datetime import datetime
from html.parser import HTMLParser

from backend import ai, feeds, sources

SEBI = "https://www.sebi.gov.in"
LISTING = SEBI + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid={}"
STAGES = {"drhp": 10, "rhp": 11, "prospectus": 12}  # SEBI's sub-menu number of each list
ORDER = list(STAGES)  # a company's stage is the furthest list it appears in
LIST_AGE = 3600  # seconds a list stays fresh: SEBI adds a few documents a day
DOC_PAGE = re.compile(r"https://www\.sebi\.gov\.in/filings/public-issues/[a-z]{3}-\d{4}/[a-z0-9-]+_\d+\.html")
PDF = re.compile(r"https://www\.sebi\.gov\.in/sebi_data/(?:attachdocs|commondocs)/[A-Za-z0-9%()._ /-]+?\.pdf", re.I)
# Company name, then the document: "Zetwerk Manufacturing Businesses Limited : Addendum to RHP",
# "Chartered Speed Limited_Addendum to the DRHP", "Sagar Defence Engineering Limited -UDRHP- I".
TITLE = re.compile(r"^(.*\b(?:limited|ltd\.?|llp|trust|invit|reit))\s*[-–—:_|]*\s*(.*)$", re.I)
SPLIT = re.compile(r"^(.*?)\s*(?:\s[-–—:_|]\s*|[-–—:_|]\s+|_)\s*([^-–—:_|]*)$")
BAND = re.compile(r"price band\D{0,40}?(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)", re.I)


class _Rows(HTMLParser):
    """The listing table's rows: [(date text, the title link's href, its title attribute)]."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.row = {"cells": [], "href": None, "title": None}
        elif tag == "td" and self.row is not None:
            self.cell = []
        elif tag == "a" and self.row is not None and self.row["href"] is None and a.get("title"):
            self.row["href"], self.row["title"] = a.get("href"), a["title"]

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.row is not None and self.cell is not None:
            self.row["cells"].append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row["href"]:
                self.rows.append((self.row["cells"][0] if self.row["cells"] else "", self.row["href"], self.row["title"]))
            self.row = None


def split_title(title):
    """"Company – document" -> (company, document); the document is "" when the title names only the company."""
    t = " ".join(html.unescape(re.split(r"<br\s*/?>", title or "", maxsplit=1, flags=re.I)[0]).split())
    m = TITLE.match(t) or SPLIT.match(t)
    if not m:
        return t, ""
    return m.group(1).strip(" -–:_"), m.group(2).strip(" -–:_")


def listing(data, stage):
    """One SEBI listing page -> [{company, document, stage, date, link, band}], in the page's order (newest first).
    `band` is the price band when the title prints it ("Addendum to RHP and Price Band of Rs 100 to Rs 105")."""
    p = _Rows()
    p.feed(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    out = []
    for when, href, title in p.rows:
        link = urllib.parse.urljoin(SEBI + "/", href or "")
        if not DOC_PAGE.fullmatch(link):
            continue  # only SEBI's own document pages are ever linked
        company, doc = split_title(title)
        d = feeds._when(when, "%b %d, %Y")
        band = BAND.search(doc)
        out.append({"company": company, "document": doc or stage.upper(), "stage": stage,
                    "date": d.date().isoformat() if d else None, "link": link,
                    "band": [float(band.group(1)), float(band.group(2))] if band else None})
    return out


def pipeline(docs):
    """Documents from the three lists -> one entry per company, newest first: {company, stage (the furthest list it
    is in), latest, band, documents (newest first), model}. `model` is the document to build a model from: the
    furthest one along (a prospectus prints the price), never an addendum or notice (a few pages of changes)."""
    by = {}
    for d in docs:
        key = feeds._name(d["company"]) or d["company"].lower()
        by.setdefault(key, []).append(d)
    out = []
    for ds in by.values():
        ds.sort(key=lambda d: (d["date"] or "", ORDER.index(d["stage"])), reverse=True)
        out.append({"company": ds[0]["company"], "stage": max((d["stage"] for d in ds), key=ORDER.index),
                    "latest": ds[0]["date"], "band": next((d["band"] for d in ds if d["band"]), None), "documents": ds,
                    "model": next((d["link"] for d in sorted(ds, key=lambda d: (ORDER.index(d["stage"]), d["date"] or ""), reverse=True)
                                   if not re.match(r"addendum|notice|corrigendum|public announcement", d["document"], re.I)), None)})
    return sorted(out, key=lambda c: c["latest"] or "", reverse=True)


def fetch(c):
    """The IPO pipeline from SEBI's three lists (one polite request each, kept an hour). A list SEBI doesn't answer
    is left out with the reason in `problems`; the rest still show."""
    docs, problems = [], []
    for stage, n in STAGES.items():
        try:
            data, _ = c.get(LISTING.format(n), max_age=LIST_AGE, check=lambda b: b"sample_1" in b)
            got = listing(data, stage)
            if not got:
                problems.append(f"SEBI's {stage.upper() if stage != 'prospectus' else 'prospectus'} list had no documents we could read.")
            docs += got
        except sources.Offline as e:
            problems.append(str(e))
    return {"companies": pipeline(docs), "problems": list(dict.fromkeys(problems)),
            "links": {stage: LISTING.format(n) for stage, n in STAGES.items()},
            "fetched": datetime.now().isoformat(timespec="seconds")}


def pdf_link(data):
    """SEBI's document page -> its PDF: the viewer frame's file (…/web/?file=https://www.sebi.gov.in/sebi_data/
    attachdocs/….pdf), or the first PDF it links. None when it has none."""
    text = html.unescape(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    m = re.search(r"[?&]file=(" + PDF.pattern + ")", text, re.I) or PDF.search(text)
    return (m.group(1) if m.lastindex else m.group(0)).replace(" ", "%20") if m else None


def document(c, page):
    """The offer document behind a SEBI document page, as page text for the statement reader (the local app only).
    The PDF is downloaded once, read with pdftotext and not kept. ValueError for a link that isn't SEBI's."""
    if not DOC_PAGE.fullmatch(page or ""):
        raise ValueError("That isn't a SEBI public-issue document page.")
    data, _ = c.get(page, max_age=LIST_AGE)
    pdf = pdf_link(data)
    if not pdf:
        raise ValueError("SEBI's page for this document has no PDF to read. Open it on SEBI's site.")
    raw = c.fetch(pdf, sources.MAX_PDF)  # not cached: an offer document is read, never stored
    pages = ai.pdf_pages(raw)
    # the -layout text keeps table rows on one line; long runs of spaces carry nothing for the reader
    return {"pdf": pdf, "file": urllib.parse.unquote(pdf.rsplit("/", 1)[-1]),
            "pages": [re.sub(r" {4,}", "   ", lay) for _, lay in pages]}
