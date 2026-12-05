"""Read-only tables for Excel's "Get Data > From Web": a saved model's statements and the library list.

Where the data comes from: only the models saved in the local library (server.MODELS), the same numbers the app and
its Excel export show. Reported years are the filed figures; forecast years are the model's own projection for the
case it is set to. Nothing is fetched from the internet here.

Two shapes:
- CSV in "long" form: one row per line and year, with fixed column names. Excel's Power Query remembers column names,
  so a wide table (one column per year) would break on refresh once a new year arrives. Long form never does.
- HTML in "wide" form (one column per year), for Excel's older web query files (.iqy), which just copy the table.
"""
import csv
import html
import io
import math

from backend import lender, model

# url name -> (title, LAYOUT sections); the same names as the Statements page's tabs (web/src/route.ts STATEMENTS)
STATEMENTS = {
    "profit-and-loss": ("Profit and loss", ("PROFIT & LOSS",)),
    "balance-sheet": ("Balance sheet", ("BALANCE SHEET",)),
    "cash-flow": ("Cash flow", ("CASH FLOW",)),
    # drivers as they were (history) and as assumed (forecast), then the return ratios, as the Excel export's sheets
    "ratios": ("Ratios", ("ASSUMPTIONS", "RATIOS")),
    "quarters": ("Quarterly results", ()),
}
LENDER_RATIOS = ("ASSUMPTIONS", "RATIOS", "CAPITAL", "ASSET QUALITY (reported)")
UNITS = {"num": "Rs crore", "chk": "Rs crore", "pct": "fraction (0.15 = 15%)", "x": "times", "days": "days"}
HEAD = ("company", "table", "line", "key", "unit", "period", "period_end", "type", "value")  # never change: Excel's saved steps read these
LIBRARY = ("company", "slug", "symbol", "industry", "cmp", "fair_value_bear", "fair_value_base", "fair_value_bull",
           "upside_base", "pe", "ev_ebitda", "pb", "results_to", "revenue", "ebitda", "pat", "roe", "roce",
           "net_debt_ebitda", "saved_at")


def _num(v):
    return round(v, 4) if isinstance(v, (int, float)) and math.isfinite(v) else None


def _lines(sections, lender_):
    """(label, key, kind) of LAYOUT under the given section heads, in order."""
    out, at = [], None
    for label, key, kind in (lender.LAYOUT if lender_ else model.LAYOUT):
        if kind == "head":
            at = label
        elif key and at in sections:
            out.append((label, key, kind))
    return out


def statement(co, inputs, proj, name, case="base"):
    """{title, periods: [(label, iso end, type)], lines: [(label, key, kind, [value per period])]} for one table.
    co: the upgraded company (ModelDoc.args()); inputs: the case's per-year drivers (model.expand); proj: its
    projection. None when the company has no such table (a lender's cash flow, no quarters)."""
    is_lender = co.get("kind") == "lender"
    title, sections = STATEMENTS[name]
    if name == "quarters":
        q = co.get("quarters")
        if not q or not q.get("dates"):
            return None
        rows, periods = q["rows"], [(f"{d:%b %Y}", d.date().isoformat(), "reported") for d in q["dates"]]
        if is_lender:
            return {"title": title, "periods": periods,
                    "lines": [(label, key, kind, rows.get(key) or [None] * len(periods)) for label, key, kind in lender.Q_LAYOUT]}
        opm = [(o / s if o is not None and s else None) for o, s in zip(rows["op_profit"], rows["sales"])]
        return {"title": title, "periods": [(f"{d:%b %Y}", d.date().isoformat(), "reported") for d in q["dates"]],
                "lines": [(label, key, "pct" if key == "opm" else "num", opm if key == "opm" else rows[key])
                          for label, key in model.Q_LAYOUT]}
    if is_lender and name == "cash-flow":
        return None
    if is_lender and name == "ratios":
        sections = LENDER_RATIOS
    hist, drivers = co["hist"], {k for k, *_ in (lender.DRIVERS if is_lender else model.DRIVERS)}
    past = (lender if is_lender else model).ratios(hist)  # drivers as they were in the reported years
    word = f"forecast ({case} case)"
    periods = ([(y + "A", d.date().isoformat(), "reported") for y, d in zip(model.labels(co["dates"]), co["dates"])]
               + [(model.fy(d, True), d.date().isoformat(), word) for d in model.projected_dates(co, len(proj))])
    lines = []
    for label, key, kind in _lines(sections, is_lender):
        if key in drivers:
            vals = [r.get(key) for r in past] + list(inputs[key])
        else:
            vals = [r.get(key) for r in hist] + [r.get(key) for r in proj]
        lines.append((label, key, kind, vals))
    return {"title": title, "periods": periods, "lines": lines}


def csv_text(rows, head):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(head)
    w.writerows(rows)
    return "﻿" + buf.getvalue()  # the byte-order mark tells Excel the file is UTF-8


def long_rows(company, name, t):
    """A statement() as CSV rows under HEAD."""
    return [[company, name, label, key, UNITS[kind], p, end, typ, _num(v)]
            for label, key, kind, vals in t["lines"] for (p, end, typ), v in zip(t["periods"], vals)]


def library_rows(models):
    """server.latest_models() rows -> CSV rows under LIBRARY: price, the three fair values and the last reported year's
    key figures."""
    out = []
    for m in sorted(models, key=lambda m: m["company"].lower()):  # by name, so rows keep their place on refresh
        v, mult, lines = m.get("values") or {}, m.get("multiples") or {}, (m.get("history") or {}).get("lines") or {}
        last = lambda k: (lines.get(k) or [None])[-1]  # noqa: E731
        price, base = m.get("price"), v.get("base")
        out.append([m["company"], m["id"].split("/")[0], m.get("symbol"), m.get("industry"), _num(price),
                    _num(v.get("bear")), _num(base), _num(v.get("bull")),
                    _num(base / price - 1) if base and price else None,
                    _num(mult.get("pe")), _num(mult.get("ev_ebitda")), _num(mult.get("pb")), m.get("results_to"),
                    *(_num(last(k)) for k in ("revenue", "ebitda", "pat", "roe", "roce", "nd_ebitda")), m.get("saved_at")])
    return out


def html_table(title, head, rows):
    """A plain HTML page with one table: what an Excel web query (.iqy) copies into a sheet."""
    e = lambda x: "" if x is None else html.escape(str(x))  # noqa: E731
    body = "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>\n" for r in rows)
    return (f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{e(title)}</title></head><body>"
            f"<table><thead><tr>{''.join(f'<th>{e(h)}</th>' for h in head)}</tr></thead>\n<tbody>\n{body}</tbody></table>"
            "</body></html>")


def wide(t):
    """A statement() as (head, rows), one column per period, for html_table()."""
    head = ["Line", *(p for p, _, _ in t["periods"])]
    return head, [[label, *(_num(v) for v in vals)] for label, _, _, vals in t["lines"]]


def iqy(url):
    """An Excel web query file: opening it in Excel loads the HTML table at url; Data > Refresh All reloads it."""
    return f"WEB\r\n1\r\n{url}\r\n\r\nSelection=AllTables\r\nFormatting=None\r\nDisableDateRecognition=True\r\n"
