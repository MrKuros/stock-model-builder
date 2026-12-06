"""Add a listed Indian company on the shared site by typing its name or NSE symbol, from published data only:
NSE's list of listed shares (EQUITY_L.csv, a file on NSE's archive, kept a day) to find it, and Yahoo Finance's
annual statements and price (the public endpoints Peers and Market data already read on the shared site) to build it.
No exchange website API is read, and nothing is kept on the server: the model goes to the visitor's browser.

Why not the exchange's own results files (XBRL)? A company's list of them comes only from NSE's website API
(sources.filings), which the shared site must not read. NSE's published feeds (feeds.TOPICS) list only the last few
days' filings, so they can't give a history; the latest results reach a model later through "Results just filed".
Yahoo gives the last four years. Older years come from the visitor's own annual report PDF or Excel export."""
import csv
import io
from datetime import datetime

from fastapi import HTTPException
from pydantic import ValidationError

from backend import feeds, model, server, sources, yahoo

EQUITY_LIST = feeds.NSE_ARCHIVE + "/content/equities/EQUITY_L.csv"
LIST_AGE = 24 * 3600
HEAD = "SYMBOL,NAME OF COMPANY"
UPLOAD = "Upload its annual report PDF or an Excel export below instead."
SOURCE = "Yahoo Finance"
MATCHES = 12


def equities(data):
    """EQUITY_L.csv -> {symbol: {symbol, name, series, listed (ISO date or None), face_value}}."""
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig", "replace")))
    out = {}
    for r in rows:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        sym = r.get("SYMBOL", "").upper()
        if not sources.SYMBOL.fullmatch(sym):
            continue
        listed = sources._date(r.get("DATE OF LISTING"))
        out[sym] = {"symbol": sym, "name": r.get("NAME OF COMPANY") or sym, "series": r.get("SERIES"),
                    "listed": listed.date().isoformat() if listed else None, "face_value": sources._num(r.get("FACE VALUE"))}
    return out


def listing(c):
    """NSE's list of listed shares through the polite client, kept a day (a published file on its archive)."""
    data, _ = c.get(EQUITY_LIST, LIST_AGE, check=lambda b: b.decode("utf-8-sig", "replace").startswith(HEAD))
    return equities(data)


def find(rows, q):
    """[{symbol, name}] matching a name or symbol: the exact symbol first, then names that start with the text, then
    names or symbols that contain it."""
    q = " ".join((q or "").split()).lower()
    if not q:
        return []
    key = feeds._name(q)

    def rank(x):
        name = x["name"].lower()
        return (x["symbol"].lower() != q, not name.startswith(q), not feeds._name(name).startswith(key), x["name"])
    hit = [x for x in rows.values() if q in x["name"].lower() or q in x["symbol"].lower() or (key and key in feeds._name(x["name"]))]
    return [{"symbol": x["symbol"], "name": x["name"]} for x in sorted(hit, key=rank)[:MATCHES]]


def search(c, q):
    """The Add company search box's answer: {results, error}."""
    try:
        return {"results": find(listing(c), q), "error": None}
    except sources.Offline as e:
        return {"results": [], "error": f"NSE’s list of companies couldn’t be read: {e}"}


def _span(labels):
    return labels[0] if len(labels) == 1 else f"{labels[0]} to {labels[-1]}"


def build(c, sym, today=None):
    """A company from Yahoo Finance's annual statements, step by step, as server.fetch_company streams it: {"step"},
    {"note"}, {"company": payload}, {"done"}. The figures go through the reviewed import's checks
    (server.reviewed_company), group (consolidated) basis; source.years says where each year came from. ValueError
    (shown, with the upload path) when Yahoo has too little: fewer than two full years, a bank, NBFC or insurer."""
    if sources.is_code(sym):  # Yahoo names BSE listings by ticker, not by scrip code
        raise sources.NotFound(f"The online app finds a company by its NSE symbol or name, not a BSE scrip code. {UPLOAD}")
    today, row = today or datetime.now(), None
    yield {"step": f"Finding {sym} in NSE’s list of listed companies…"}
    try:
        row = listing(c).get(sym)
    except sources.Offline:
        pass  # the list only adds the name, face value and listing date: Yahoo still knows the share
    tick = yahoo.symbol(sym)
    yield {"step": "Today’s price from Yahoo Finance…"}
    try:
        q = yahoo.quote(tick)
    except yahoo.Unavailable as e:
        if row is None:
            raise sources.NotFound(f"{sym} isn’t in NSE’s list of listed companies, and Yahoo Finance doesn’t know it "
                                   "either. Check the symbol, or type the company’s name.") from None
        raise sources.Offline(f"{e} {UPLOAD}") from None
    name = (row or {}).get("name") or q["name"]
    yield {"step": f"Reading {name}’s annual statements from Yahoo Finance…"}
    try:
        st = yahoo.statements(tick)
    except yahoo.Unavailable as e:
        raise ValueError(f"{e} Banks, NBFCs and insurers report other lines, so they aren’t built this way. {UPLOAD}") from None
    labels = model.labels([datetime.fromisoformat(d) for d in st["dates"]])
    if len(labels) < 2:
        raise ValueError(f"Yahoo Finance has only {labels[0]} of {name}’s statements, too few for a model. {UPLOAD}")
    yield {"step": "Putting the history together…"}
    market = {"price": q["price"], "shares": st["shares"], "face_value": (row or {}).get("face_value")}
    try:
        req = server.FinancialImportRequest(name=name, basis="consolidated", unit="crore", dates=st["dates"], rows=st["rows"],
                                            market={k: v for k, v in market.items() if v})
        payload = server.reviewed_company(req)
    except HTTPException as e:  # a lender, or figures that don't add up
        raise ValueError(f"Yahoo Finance’s figures for {name} don’t fit this model: {e.detail} {UPLOAD}") from None
    except ValidationError as e:
        raise ValueError(f"Yahoo Finance’s figures for {name} don’t fit this model: {e.errors()[0]['msg']} {UPLOAD}") from None
    payload.pop("import_review", None)  # nothing was typed or reviewed: the build's notes say what was read
    notes = [f"{_span(labels)} from {SOURCE}’s annual statements (group figures). They are close to the filed results "
             "but not always the same: cash and investments, and capital work in progress, are often split differently. "
             "Check them on Statements.",
             "Other income is profit before tax beyond operating profit, so EBITDA is operating income plus depreciation. "
             "Borrowings include lease liabilities."]
    if st["zero"]:
        notes.append(f"Yahoo lists no {', '.join(st['zero'])} for some years: read as 0.")
    payload["company"]["source"] = {
        "symbol": sym, "exchange": "NSE",
        "basis": "consolidated", "industry": None, "fetched_at": today.isoformat(timespec="seconds"),
        "price_at": today.isoformat(timespec="seconds"), "years": {y: SOURCE for y in labels},
        "missing": [f"Before {labels[0]}: {SOURCE} gives only the last four years; add an annual report PDF or an "
                    "Excel export for older years"],
        "from": None, "mismatches": [], "notes": notes, "documents": []}
    yield {"note": f"{_span(labels)} came from {SOURCE}. Older years: upload an annual report PDF or an Excel export below."}
    yield {"company": payload}
    yield {"done": True}
