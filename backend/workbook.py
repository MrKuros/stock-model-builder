"""Read an analyst's own workbook: statements laid out by year on sheets of any name ("Income Statement",
"Balance Sheet", "Cash Flow Statement", or all three on one sheet), labels in the analyst's own words, actual and
forecast years side by side. Rules only, no AI:

- a statement is the sheet (or the block of a sheet under a heading) whose rows match the most of that statement's
  lines; analysis sheets (vertical / horizontal / ratio / common-size, driver models, schedules) only win when nothing
  else has the lines;
- years come from a header row ("FY 14-15 A", "FY2015", "2014-15", "Mar-15", dates, 2015); a year marked E / F / P
  (or under a Forecast / Projected heading), or one not yet ended, is a forecast and is left out;
- the unit comes from the sheet's title ("INR in Crores", "Rs lakh", "in millions"...); other currencies are refused;
- each label is matched to one of the model's lines by LINES below, in order; lines split over rows (non-current and
  current borrowings, cash and bank balances) are added up.

read(wb, name) returns what model.parse_export builds from a Data Sheet: (name, dates, rows, market)."""
import re
from datetime import date, datetime

# A label is lower-cased, "&" made "and", punctuation dropped, spaces collapsed before these patterns run.
# (key, statement, pattern, exclude, how): "first" takes the first matching row; "sum" adds every matching row.
# Several rules for one key are tried in order; the first that matches any row wins.
LINES = [
    ("revenue", "pl", r"^(revenue from operations|net revenue from operations|income from operations|net sales|sales|revenue|turnover|total revenue from operations)\b", r"growth|%|per |other|cost", "first"),
    ("revenue", "pl", r"^(total revenue|total income)\b", r"other|cost", "first"),
    ("cogs", "pl", r"^(cost of goods sold|cogs|cost of sales|cost of revenue)\b", r"%|ratio", "first"),
    ("rm", "pl", r"^(cost of materials? consumed|raw materials? (cost|consumed)|purchases? of stock in trade|purchase of traded goods)", r"%|ratio|per ", "sum"),
    ("inv_change", "pl", r"^(changes? in inventor|increase decrease in inventor|decrease increase in inventor)", r"%|ratio", "first"),
    ("other_income", "pl", r"^other income\b", r"%|ratio", "first"),
    ("other_income", "pl", r"^(investment income|interest income|dividend income|non operating income|gain on sale|profit on sale|finance income)", r"%|ratio", "sum"),
    ("dep", "pl", r"^(depreciation|amortisation|amortization|d and a\b|da\b)", r"%|ratio|before", "first"),
    ("interest", "pl", r"^(finance costs?|interest expenses?|interest and finance|interest\b|borrowing costs?)", r"%|ratio|income|before|coverage|cover", "first"),
    ("pbt", "pl", r"^(profit before tax|pbt\b|earnings? before tax|ebt\b|profit loss before tax|profit before taxation)", r"%|ratio|exceptional item and tax|interest", "first"),
    ("tax", "pl", r"^(total tax|tax expenses?|income tax expenses?|provision for tax|taxes?\b|income tax\b)", r"%|ratio|rate|before|after|paid|deferred tax liabilit|deferred tax asset", "first"),
    ("pat", "pl", r"(attributable to (the )?(owners|equity holders|shareholders) of the (company|parent))", r"%|ratio|non controlling|minority", "first"),
    ("pat", "pl", r"^(profit after tax|pat\b|net profit|earnings? after tax|eat\b|profit for the (year|period)|net income|profit loss for the (year|period))", r"%|ratio|margin|per share|growth", "first"),
    ("dividend", "pl", r"^(dividend amount|proposed dividend|dividend declared|equity dividend|dividend on equity|total dividend)", r"%|ratio|per share|payout|tax|rate", "first"),
    ("share_cap", "bs", r"^(equity share capital|share capital|paid up capital)\b", r"%|ratio", "first"),
    ("reserves", "bs", r"^(other equity|reserves and surplus|reserves|retained earnings)\b", r"%|ratio", "first"),
    ("borrowings", "bs", r"^(borrowings|long term borrowings|short term borrowings|long term debt|short term debt|total debt|debt|loans? from banks|term loans?|lease liabilit)", r"%|ratio|current maturities|equity", "sum"),
    ("total_liab", "bs", r"^(total equity and liabilities|total liabilities and equity|total liabilities and shareholders|total equity and liability|total sources)", r"%", "first"),
    ("total_assets", "bs", r"^(total assets|total application)", r"%|non current|current assets", "first"),
    ("net_block", "bs", r"^(property plant and equipment|net block|fixed assets|tangible assets|intangible assets|right of use|investment property)", r"%|ratio|^intangible assets under development|gross|work in progress", "sum"),
    ("cwip", "bs", r"^(capital work in progress|cwip|intangible assets under development)", r"%", "sum"),
    ("investments", "bs", r"^(investments|non current investments|current investments)\b", r"%|income", "sum"),
    ("receivables", "bs", r"^(trade receivables|receivables|sundry debtors|debtors)\b", r"%|days|turnover", "sum"),
    ("inventory", "bs", r"^(inventories|inventory|stock in trade)\b", r"%|days|turnover", "sum"),
    ("cash", "bs", r"^(cash and cash equivalents|cash and bank|bank balances|other bank balances|cash)\b", r"%|flow|generated|beginning|end of", "sum"),
    ("cfo", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from|inflow from)? ?operating activities", r"before|%", "first"),
    ("cfi", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from)? ?investing activities", r"%", "first"),
    ("cff", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from)? ?financing activities", r"%", "first"),
    ("dividend_paid", "cf", r"^dividends?( and dividend distribution tax)? paid|^dividend paid|^dividends? \(?including", r"received|income", "first"),
]
# The model's required lines; the rest fall back (tax = PBT - PAT, totals from each other, zeros for absent items).
NEED = ("revenue", "pat", "dep", "share_cap", "reserves")
HEADS = {"pl": r"(income statement|profit and loss|statement of profit|p and l|^pl$)",
         "bs": r"(balance sheet|statement of financial position)", "cf": r"(cash ?flow)"}
NOT_STATEMENT = r"(analysis|vertical|horizontal|ratio|common size|growth|schedule|model|assumption|driver|valuation|dcf|scenario|sensitiv|%)"
UNITS = ((r"\bcrores?\b|\bcr\b", 1.0), (r"\blakhs?\b|\blacs?\b", 0.01), (r"\bmillions?\b|\bmn\b|\bmio\b", 0.1),
         (r"\bbillions?\b|\bbn\b", 100.0), (r"\bthousands?\b|'000|\b000s\b", 1e-4))
FOREIGN = r"(\busd\b|us\$|\$|\beur\b|€|\bgbp\b|£)"
_MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def norm(label):
    t = str(label).lower().replace("&", " and ").replace("’", "'")
    t = re.sub(r"[^a-z0-9%'$€£ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def year_of(v, fy_month=3):
    """A header cell -> (year-end date, forecast?) or None. forecast is True / False when the cell says, else None."""
    if isinstance(v, (datetime, date)):
        d = v if isinstance(v, datetime) else datetime(v.year, v.month, v.day)
        return (d, None) if 1990 <= d.year <= 2100 else None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (datetime(int(v), fy_month, 31), None) if float(v).is_integer() and 1990 <= v <= 2100 else None
    if not isinstance(v, str):
        return None
    t = v.strip().lower()
    mark = None
    m = re.search(r"(?:\s|\b|(?<=\d))(a|act|actual|audited|e|est|estimate|f|fcst|forecast|p|proj|projected|b|budget|bud)\s*$", t)
    if m:
        mark = m.group(1)[0] != "a"
        t = t[:m.start()].strip()
    t = re.sub(r"^(fy|fye|year|yr)\s*'?", "", t).strip()
    m = re.fullmatch(r"(\d{2}|\d{4})\s*[-/–]\s*(\d{2}|\d{4})", t)  # 14-15, 2014-15, 2014-2015
    if m:
        a, b = m.groups()
        end = int(b) if len(b) == 4 else (int(a[:2]) * 100 + int(b) if len(a) == 4 else 2000 + int(b))
        return (datetime(end, fy_month, 31), mark) if 1990 <= end <= 2100 else None
    m = re.fullmatch(r"'?(\d{2}|\d{4})", t)  # 2015, FY15, FY'15
    if m and (len(m.group(1)) == 4 or v.strip().lower().startswith(("fy", "year"))):
        y = int(m.group(1)) if len(m.group(1)) == 4 else 2000 + int(m.group(1))
        return (datetime(y, fy_month, 31), mark) if 1990 <= y <= 2100 else None
    m = re.fullmatch(r"([a-z]{3})[a-z]*[\s\-/']*(\d{2}|\d{4})", t)  # Mar-15, March 2015
    if m and m.group(1) in _MON:
        y = int(m.group(2)) if len(m.group(2)) == 4 else 2000 + int(m.group(2))
        mo = _MON[m.group(1)]
        return (datetime(y, mo, 30 if mo in (4, 6, 9, 11) else 28 if mo == 2 else 31), mark)
    return None


def number(v):
    """A cell's number: floats, "1,234.5", "(1,234)" as -1234; None for blanks, dashes and text."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip().replace(",", "")
        neg = t.startswith("(") and t.endswith(")")
        t = t.strip("()").strip()
        try:
            return -float(t) if neg else float(t)
        except ValueError:
            return None
    return None


def _forecast_marks(rows, hr, cols):
    """Forecast flags from a row just above or below the header: "Actual" / "Forecast" spans (merged cells hold the
    word in their first column only, so it carries right until the next word)."""
    out = {}
    for r in (hr - 1, hr + 1, hr - 2):
        if not 0 <= r < len(rows):
            continue
        cur, seen = None, False
        for c in range(min(cols), max(cols) + 1):
            v = rows[r][c] if c < len(rows[r]) else None
            if isinstance(v, str) and v.strip():
                w = v.strip().lower()
                if re.match(r"(actual|audited|historical|reported|a$)", w):
                    cur, seen = False, True
                elif re.match(r"(forecast|projected|projection|estimate|estimated|budget|e$|f$|p$)", w):
                    cur, seen = True, True
            if c in cols and cur is not None:
                out[c] = cur
        if seen:
            return out
    return out


def _blocks(ws):
    """A sheet -> blocks: [{title, kind_hint, scale, foreign, cols {column: (date, forecast)}, rows [(label, {column: value})]}]
    A block starts at a header row of years; a heading row ("Balance Sheet") inside a sheet starts a new block."""
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    blocks, cur, title = [], None, []
    for i, r in enumerate(rows):
        years = {c: y for c, v in enumerate(r) if (y := year_of(v))}
        if len(years) >= 2 and len({y[0] for y in years.values()}) == len(years):
            marks = _forecast_marks(rows, i, set(years))
            cols = {c: (d, marks.get(c, f)) for c, (d, f) in years.items()}
            text = " ".join(str(x) for row in [*title[-3:], r] for x in row if isinstance(x, str))
            cur = {"title": ws.title + " " + text, "cols": cols, "rows": [], "first": min(cols),
                   "scale": next((s for p, s in UNITS if re.search(p, text.lower())), None),
                   "foreign": bool(re.search(FOREIGN, text.lower()))}
            blocks.append(cur)
            title = []
            continue
        label = next((v for v in r[:(cur["first"] if cur else len(r))] if isinstance(v, str) and v.strip()), None)
        if cur and label:
            vals = {c: n for c in cur["cols"] if c < len(r) and (n := number(r[c])) is not None}
            if vals:
                cur["rows"].append((label.strip(), vals))
            elif _heading(label):
                # a statement heading inside the sheet: the next rows belong to it, under the same year columns
                cur = {**cur, "title": ws.title + " " + label, "rows": []}
                blocks.append(cur)
        if not cur or not label:
            title.append(r)
    return blocks


def _heading(label):
    """A statement's title ("Balance Sheet", "Statement of Cash Flows"), not a section inside one ("Cash flow from
    operating activities")."""
    n = norm(label)
    return (len(n.split()) <= 7 and any(re.search(p, n) for p in HEADS.values())
            and not re.search(r"activit|from|operating|investing|financing|adjustment|changes", n))


def _match(rows, statement):
    """{key: {column: value}} for one statement's rows, by LINES."""
    got, used = {}, set()
    for key, st, pat, excl, how in LINES:
        if st != statement or key in got:
            continue
        hit = [(i, v) for i, (lb, v) in enumerate(rows) if i not in used and re.search(pat, n := norm(lb)) and not re.search(excl, n)]
        if not hit:
            continue
        hit = hit[:1] if how == "first" else hit
        used.update(i for i, _ in hit)
        cols = {c for _, v in hit for c in v}
        got[key] = {c: sum(v.get(c, 0.0) for _, v in hit) for c in cols}
    return got


def _pick(blocks, statement):
    """The block that is this statement: most lines matched; a block named like an analysis / driver sheet loses to
    any other with as many lines; a block named for the statement wins ties."""
    def score(b):
        n = len(_match(b["rows"], statement))
        t = norm(b["title"])
        return (n, not re.search(NOT_STATEMENT, t), bool(re.search(HEADS[statement], t)))
    best = max(blocks, key=score, default=None)
    return best if best and score(best)[0] >= 2 else None


def read(wb, name=None, today=None):
    """A workbook without a Data Sheet -> (name, dates, rows, market) as model.parse_export builds them."""
    today = today or datetime.now()
    blocks = [b for ws in wb.worksheets for b in _blocks(ws)]
    if not blocks:
        raise ValueError("No sheet has a row of years (FY2024, FY 23-24, 2023-24, Mar-24...) above its figures. "
                         "Upload a workbook with the statements laid out by year, or a financials export with a 'Data Sheet' tab.")
    picked = {st: _pick(blocks, st) for st in ("pl", "bs", "cf")}
    missing = [w for st, w in (("pl", "a profit and loss statement"), ("bs", "a balance sheet")) if not picked[st]]
    if missing:
        raise ValueError(f"Couldn't find {' or '.join(missing)} in this workbook: no sheet has rows like revenue, "
                         "profit before tax and net profit, or share capital, reserves and total assets, under a row of years.")
    if any(picked[st]["foreign"] for st in picked if picked[st]):
        raise ValueError("These statements aren't in Indian rupees. The model works in Rs crore; convert the workbook first.")
    lines = {}
    for st, b in picked.items():
        if b:
            scale = b["scale"] if b["scale"] is not None else 1.0  # crore unless the title says otherwise
            for k, v in _match(b["rows"], st).items():
                lines[k] = ({c: x * scale for c, x in v.items()}, b["cols"])
    # actual years: in the P&L's columns, not marked as a forecast, ended by today
    pl_cols = picked["pl"]["cols"]
    actual = {c: d for c, (d, f) in pl_cols.items() if f is not True and d <= today}
    by_date = lambda key: {} if key not in lines else {lines[key][1][c][0]: v for c, v in lines[key][0].items() if c in lines[key][1]}  # noqa: E731
    series = {k: by_date(k) for k in lines}
    dates = sorted(d for d in actual.values() if d in series.get("revenue", {}) and d in series.get("total_assets", {}) | series.get("total_liab", {}) | series.get("share_cap", {}))
    lost = [k for k in NEED if not any(d in series.get(k, {}) for d in dates)]
    if lost:
        raise ValueError(f"Found the statements but not these lines in them: {', '.join(lost)}. "
                         f"Rows read: {', '.join(lb for lb, _ in (picked['pl']['rows'] + picked['bs']['rows'])[:40])}.")
    if len(dates) < 2:
        raise ValueError("Need at least 2 reported (actual) years with both a P&L and a balance sheet; "
                         "years marked E, F or P, and years not yet ended, are forecasts and are left out.")
    anywhere = {"dividend": _anywhere(blocks, "dividend", "pl", dates)}
    rows = []
    for d in dates:
        g = lambda k, default=None: series.get(k, {}).get(d, default)  # noqa: E731
        h = {k: g(k, 0.0) for k in ("revenue", "other_income", "dep", "interest", "share_cap", "reserves", "borrowings",
                                     "net_block", "cwip", "investments", "receivables", "inventory", "cash")}
        h["pat"] = g("pat")
        h["pbt"] = g("pbt") if g("pbt") is not None else (h["pat"] + g("tax", 0.0))
        h["tax"] = g("tax") if g("tax") is not None else h["pbt"] - h["pat"]
        h["total_assets"] = g("total_assets") or g("total_liab")
        h["total_liab"] = g("total_liab") or h["total_assets"]
        if h["total_assets"] is None:
            h["total_assets"] = h["total_liab"] = h["share_cap"] + h["reserves"] + h["borrowings"]
        h["other_assets"] = h["total_assets"] - h["net_block"] - h["cwip"] - h["investments"]
        h["other_liab"] = h["total_liab"] - h["share_cap"] - h["reserves"] - h["borrowings"]
        div = g("dividend") if g("dividend") is not None else anywhere.get("dividend", {}).get(d)
        h["dividend"] = div if div is not None else abs(g("dividend_paid", 0.0))
        for k in ("cfo", "cfi", "cff"):
            h[k] = g(k)
        rm = g("rm")
        h["cogs"] = g("cogs") if g("cogs") is not None else (None if rm is None else rm - (g("inv_change") or 0.0))
        rows.append(h)
    return (name or "Company"), dates, rows, _market(blocks, dates)


def _anywhere(blocks, key, statement, dates):
    """{date: value} for a line that may sit on any sheet (a dividend schedule), from the first block whose years
    overlap the statements' years and that has the line."""
    for b in blocks:
        hit = _match(b["rows"], statement).get(key)
        if hit:
            scale = b["scale"] if b["scale"] is not None else 1.0
            got = {b["cols"][c][0]: x * scale for c, x in hit.items() if c in b["cols"]}
            if set(got) & set(dates):
                return got
    return {}


def _market(blocks, dates):
    """Share count by year ("Number of shares outstanding", in crore; a count in shares is converted) and a price,
    wherever a sheet has them; the model's market fields otherwise empty."""
    shares, price = {}, None
    for b in blocks:
        for lb, v in b["rows"]:
            n = norm(lb)
            if not shares and re.search(r"(number of|no of|outstanding|weighted average).*(shares|equity shares)", n) and not re.search(r"per share|%|value", n):
                got = {b["cols"][c][0]: x / 1e7 if x > 1e5 else x for c, x in v.items()}
                shares = got if set(got) & set(dates) else {}  # a block on other dates (a DCF's) isn't the share count
            if price is None and re.search(r"^(current market price|cmp|current price|market price|share price)\b", n):
                price = next(iter(v.values()))
    sh = [shares.get(d) for d in dates]
    return {"price": price, "shares": next((x for x in reversed(sh) if x), None), "price_hist": [None] * len(dates),
            "shares_hist": sh, "face_value": None}
