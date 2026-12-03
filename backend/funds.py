"""Which mutual fund schemes hold your companies: a fund house's monthly portfolio disclosure (SEBI requires every
fund house to publish one a month, a spreadsheet with a sheet per scheme), uploaded by you, read by rules. One reader
for every fund house: on each sheet it finds the header row by its columns (ISIN, instrument, quantity, market value,
% to NAV), the scheme's name from the rows above, the unit of value from the header (lakh or crore), and keeps the
holdings whose ISIN is a company's. The file is the user's own download; nothing is fetched from a fund house.

Companies are matched by ISIN (NSE's published Nifty Total Market list carries it for ~750 companies), else by name."""
import csv
import io
import re
import zipfile

import openpyxl

from backend import sources

ISIN = re.compile(r"^IN[A-Z0-9]{10}$")
MAX_SHEETS, MAX_ROWS = 400, 3000  # a fund house runs up to a few hundred schemes; a scheme a few hundred holdings
COLUMNS = {  # role -> label patterns, on the header row's cells (lower case)
    "isin": r"^isin",
    "name": r"(name of (the )?instrument|instrument|security name|name of (the )?security|company)",
    "industry": r"(industry|rating|sector)",
    "quantity": r"^(quantity|no\.? of shares|shares)",
    "value": r"(market.*value|fair value|value)",
    "pct": r"(% to n\.?a\.?v|% of n\.?a\.?v|% to net assets|% of net assets|% nav|to nav)",
}
MONTH = re.compile(r"(?:as on|as at|for the (?:month|period) ended)\s*([0-9]{1,2}[-/ .](?:[A-Za-z]{3,9}|\d{1,2})[-/ .,]*\d{2,4}|"
                   r"[A-Za-z]{3,9}\s+\d{1,2},?\s*\d{4})", re.I)


def _cell(v):
    return " ".join(str(v).split()) if v is not None else ""


def _header(rows):
    """(row index, {role: column}) of the first row with an ISIN column and a quantity or value column."""
    for i, r in enumerate(rows[:40]):
        cols = {}
        for j, v in enumerate(r):
            t = _cell(v).lower()
            for role, pat in COLUMNS.items():
                if role not in cols and t and re.search(pat, t):
                    cols[role] = j
                    break
        if "isin" in cols and ("quantity" in cols or "value" in cols):
            return i, cols
    return None, None


def _scale(label):
    """Rs crore per unit of the value column: lakh 0.01, crore 1, rupees 1e-7, thousand 1e-4, million 0.1."""
    t = label.lower()
    return (0.01 if re.search(r"lakh|lac", t) else 1.0 if re.search(r"crore|cr\b", t) else 0.1 if "million" in t
            else 1e-4 if "thousand" in t or "'000" in t else 1e-7 if re.search(r"\brs\.?\b|rupees|inr", t) else 0.01)


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    t = _cell(v).replace(",", "").replace("%", "")
    try:
        return float(t)
    except ValueError:
        return None


def read(data, name=""):
    """A portfolio disclosure workbook (bytes) -> {fund_house, month, schemes: [{scheme, holdings: [{isin, name,
    industry, quantity, value_cr, pct_nav}]}], notes}. ValueError when no sheet has holdings by ISIN."""
    if not data[:2] == b"PK":
        raise ValueError("This file isn't an Excel workbook (.xlsx). If it is an old .xls file, open it in Excel and save it as .xlsx.")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, OSError, KeyError, ValueError) as e:
        raise ValueError(f"Couldn't read this workbook ({e}).") from None
    schemes, month, notes = [], None, []
    for ws in wb.worksheets[:MAX_SHEETS]:
        rows = [list(r) for r in ws.iter_rows(max_row=MAX_ROWS, max_col=20, values_only=True)]
        at, cols = _header(rows)
        if at is None:
            continue
        above = [_cell(v) for r in rows[:at] for v in r if isinstance(v, str) and _cell(v)]
        scheme = next((t for t in above if re.search(r"\b(fund|scheme|plan|etf|fof)\b", t, re.I)), ws.title)
        if month is None:
            month = next((m.group(1) for t in above for m in [MONTH.search(t)] if m), None)
        scale = _scale(_cell(rows[at][cols["value"]])) if "value" in cols else 0.01
        got = []
        for r in rows[at + 1:]:
            isin = _cell(r[cols["isin"]] if cols["isin"] < len(r) else "").upper()
            if not ISIN.match(isin):
                continue
            g = lambda role: r[cols[role]] if role in cols and cols[role] < len(r) else None  # noqa: E731
            value, pct = _num(g("value")), _num(g("pct"))
            got.append({"isin": isin, "name": _cell(g("name")), "industry": _cell(g("industry")), "quantity": _num(g("quantity")),
                        "value_cr": None if value is None else round(value * scale, 4), "pct_nav": pct})
        if got:
            # % to NAV as a fraction (0.032) or a percentage (3.2): fractions sum to about 1 over a scheme's holdings
            total = sum(h["pct_nav"] or 0 for h in got)
            if total > 2:
                for h in got:
                    h["pct_nav"] = None if h["pct_nav"] is None else h["pct_nav"] / 100
            schemes.append({"scheme": scheme, "holdings": got})
    if not schemes:
        raise ValueError("No sheet in this file has holdings listed by ISIN. Upload a fund house's monthly portfolio "
                         "disclosure (the spreadsheet with a sheet per scheme).")
    house = re.sub(r"\s+(mutual fund|mf)\b.*$", "", next((s["scheme"] for s in schemes), ""), flags=re.I).split(" ")[0:2]
    return {"file": name, "fund_house": " ".join(house) if house else None, "month": month, "schemes": schemes, "notes": notes}


def isins(c):
    """{ISIN: NSE symbol} from NSE's published Nifty Total Market list (about 750 companies), via the polite client."""
    head = lambda b: b.decode("utf-8-sig", "replace").startswith("Company Name,Industry,Symbol")  # noqa: E731
    raw, _ = c.get(sources.SECTOR_LIST, 24 * 3600, check=head)
    out = {}
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        code, sym = (r.get("ISIN Code") or "").strip().upper(), (r.get("Symbol") or "").strip().upper()
        if ISIN.match(code) and sym:
            out[code] = sym
    return out


def _name(s):
    s = re.sub(r"\b(limited|ltd|the|india|\(india\))\b\.?", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def holders(portfolio, companies, by_isin):
    """For each covered company ({symbol, name}), the schemes in the portfolio that hold it: [{symbol, name, isin,
    schemes: [{scheme, quantity, value_cr, pct_nav}], shares, value_cr}], largest holding first; companies no scheme
    holds are left out."""
    want = {(c.get("symbol") or "").upper(): c for c in companies if c.get("symbol")}
    names = {_name(c.get("name")): c for c in companies if _name(c.get("name"))}
    found = {}
    for sc in portfolio["schemes"]:
        for h in sc["holdings"]:
            if h["isin"][7:9] != "01":
                continue  # not equity shares (a bond or debenture of the same company has another security type)
            sym = by_isin.get(h["isin"])
            c = (want.get(sym) if sym else None) or names.get(_name(h["name"]))
            if not c:
                continue
            key = (c.get("symbol") or c.get("name"))
            f = found.setdefault(key, {"symbol": c.get("symbol"), "name": c.get("name"), "isin": h["isin"], "schemes": []})
            f["schemes"].append({"scheme": sc["scheme"], "quantity": h["quantity"], "value_cr": h["value_cr"], "pct_nav": h["pct_nav"]})
    out = []
    for f in found.values():
        f["schemes"].sort(key=lambda s: -(s["value_cr"] or 0))
        f["shares"] = sum(s["quantity"] or 0 for s in f["schemes"])
        f["value_cr"] = round(sum(s["value_cr"] or 0 for s in f["schemes"]), 2)
        out.append(f)
    return sorted(out, key=lambda f: -f["value_cr"])


def tops(portfolio, n=10):
    """Each scheme's largest holdings by % of NAV: [{scheme, holdings: [{name, isin, industry, pct_nav}]}], at most n
    each (any kind: shares, bonds, cash). The Mutual funds page shows them on the scheme's card."""
    return [{"scheme": sc["scheme"], "holdings": [{k: h[k] for k in ("name", "isin", "industry", "pct_nav")} for h in
             sorted(sc["holdings"], key=lambda h: -(h["pct_nav"] or 0))[:n]]} for sc in portfolio["schemes"]]
