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

read(wb, name) returns what model.parse_export builds from a Data Sheet, (name, dates, rows, market), and notes on usual
lines it found no row for."""
import calendar
import difflib
import hashlib
import itertools
import re
from datetime import date, datetime

from openpyxl.utils import get_column_letter

# A label is lower-cased, "&" made "and", punctuation dropped, spaces collapsed before these patterns run.
# (key, statement, pattern, exclude, how): "first" takes the first matching row; "sum" adds every matching row.
# Several rules for one key are tried in order; the first that matches any row wins.
LINES = [
    ("revenue", "pl", r"^(revenue from operations|net revenue from operations|income from operations|net sales|sales|revenue|turnover|total revenue from operations|operating revenue)\b", r"growth|%|per |other|cost", "first"),
    ("revenue", "pl", r"^(total revenue|total income)\b", r"other|cost", "first"),
    ("cogs", "pl", r"^(cost of goods sold|cogs|cost of sales|cost of revenue)\b", r"%|ratio", "first"),
    ("rm", "pl", r"^(cost of materials? consumed|raw materials? (cost|consumed)|purchases? of stock in trade|purchase of traded goods)", r"%|ratio|per ", "sum"),
    ("inv_change", "pl", r"^(changes? in inventor|increase decrease in inventor|decrease increase in inventor)", r"%|ratio", "first"),
    ("other_income", "pl", r"^other income\b", r"%|ratio", "first"),
    ("other_income", "pl", r"^(investment income|interest income|dividend income|non operating income|gain on sale|profit on sale|finance income)", r"%|ratio", "sum"),
    ("dep", "pl", r"^(dep[a-z]*ation|amorti[sz]ation|d and a\b|da\b|reconciled depreciation)", r"%|ratio|before|sales|margin", "first"),
    ("interest", "pl", r"^(finance costs?|interest expenses?|interest and finance|interest\b|borrowing costs?)", r"%|ratio|income|before|coverage|cover", "first"),
    ("pbt", "pl", r"^(profit before tax|pbt\b|earnings? before tax|ebt\b|profit loss before tax|profit before taxation|pretax income|pre tax income|income before tax)", r"%|ratio|exceptional item and tax|interest", "first"),
    ("tax", "pl", r"^(total tax|tax expenses?|income tax expenses?|provision for tax|tax provision|taxes?\b|income tax\b)", r"%|ratio|rate|before|after|paid|deferred tax liabilit|deferred tax asset", "first"),
    ("tax", "pl", r"^(current tax|deferred tax|mat credit|tax (relating to|of|for) (earlier|prior)|excess short provision)", r"%|liabilit|asset", "sum"),
    ("pat", "pl", r"(attributable to (the )?(owners|equity holders|shareholders) of the (company|parent))", r"%|ratio|non controlling|minority", "first"),
    ("pat", "pl", r"^(profit after tax|pat\b|net profit|earnings? after tax|eat\b|profit for the (year|period)|net income|profit loss for the (year|period))", r"%|ratio|margin|per share|growth", "first"),
    ("dividend", "pl", r"^(dividend amount|proposed dividend|dividend declared|equity dividend|dividend on equity|total dividend)", r"%|ratio|per share|^dividend payout|tax|rate", "first"),  # a bare "Dividend Payout" is the ratio
    ("share_cap", "bs", r"^(equity share capital|share capital|paid up capital|common stock|capital stock|equity capital)\b", r"%|ratio|total share|bonus", "first"),
    ("reserves", "bs", r"^(other equity|reserves and surplus|reserves plus surplus|reserves|retained earnings)\b", r"%|ratio|total reserves", "sum"),
    ("equity_total", "bs", r"^(total shareholders? funds|shareholders? funds|total equity|stockholders equity|shareholders equity|net worth|total stockholders equity)\b", r"%|and liabilit|ratio|minority|non controlling", "first"),
    ("minority", "bs", r"^(minority interests?|non controlling interests?)\b", r"%|ratio|share of|profit", "first"),
    ("borrowings", "bs", r"^(borrowings|long term borrowings|short term borrowings|current borrowings|non current borrowings|long term debt|short term debt|current debt|total debt|debt|loans? from banks|term loans?|lease liab)", r"%|ratio|current maturities|equity", "sum"),
    ("total_liab", "bs", r"^(total equity and liabilities|total liabilities and equity|total liabilities and shareholders|total equity and liability|total sources)", r"%", "first"),
    ("total_assets", "bs", r"^(total assets?|total application)\b", r"%|non current|current assets", "first"),
    # a bare "Total" (the foot of each side of a balance sheet laid out without names): the largest, never a subtotal
    ("total_assets", "bs", r"^total$", r"%", "max"),
    ("net_block", "bs", r"^(propert[a-z]* plant and equipment|net block|net fixed assets?|fixed assets?( net block)?|tangible assets|(other )?intangible assets|right of use|investment property|(net )?(ppe|pp and e)\b)", r"%|ratio|^(other )?intangible assets under development|gross|work in progress|goodwill", "sum"),
    ("cwip", "bs", r"^(capital work in progress|cwip|intangible assets under development)", r"%", "sum"),
    ("investments", "bs", r"^(investments|non current investments|current investments|long term equity investments?|(other )?short term investments|investments? ?in financial assets)\b", r"%|income", "sum"),
    ("receivables", "bs", r"^(trade receivables?|receivables|sundry debtors|debtors|accounts receivable)\b", r"%|days|turnover", "sum"),
    ("inventory", "bs", r"^(inventories|inventory|stock in trade)\b", r"%|days|turnover", "sum"),
    ("cash", "bs", r"^(total )?(cash and cash equivalents|cash plus cash equivalents|cash equivalents|cash and bank|bank balances|other bank balances|cash)\b", r"%|flow|generated|beginning|end of|invest", "sum"),
    ("cfo", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from|inflow from)? ?operating activit(y|ies)|^operating cash flow|^cash flow from continuing operating", r"before|%|margin", "first"),
    ("cfo", "cf", r"^(net )?cash (flow )?from operations\b", r"before|%|margin", "first"),  # "Cash from Operations (CFO)"
    ("cfi", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from)? ?investing( activities)?\b|^investing cash flow", r"%", "first"),
    ("cff", "cf", r"(net )?cash (flow )?(generated )?(from|used in|from used in|used in from)? ?financing( activities)?\b|^financing cash flow", r"%", "first"),
    ("dividend_paid", "cf", r"^dividends?( and dividend distribution tax)? paid|^dividend paid|^dividends? \(?including", r"received|income", "first"),
]
NOT_LINE = r"%|\bratios?\b|\bdays\b|\byoy\b|\bcagr\b"  # an analysis row beside the statement ("Cash ratio", "Debtor days")
EXPENSES = ("cogs", "rm", "dep", "interest", "tax")  # positive in the model, whatever the sheet's sign convention
# The model's required lines; the rest fall back (tax = PBT - PAT, totals from each other, zeros for absent items).
NEED = ("revenue", "pat", "dep")
HEADS = {"pl": r"(income statement|profit and loss|statement of profit|p and l|^pl$)",
         "bs": r"(bal[a-z]*ce sheet|statement of financial position)", "cf": r"(cash ?flow)"}
NOT_STATEMENT = r"(analysis|vertical|horizontal|ratio|common ?siz|dupont|growth|schedule|model|assumption|driver|valuation|dcf|scenario|sensitiv|%)"
UNITS = ((r"\bcrores?\b|\bcr\b", 1.0), (r"\blakhs?\b|\blacs?\b", 0.01), (r"\bmillions?\b|\bmn\b|\bmio\b", 0.1),
         (r"\bbillions?\b|\bbn\b", 100.0), (r"\bthousands?\b|'000|\b000s\b", 1e-4))
FOREIGN = r"(\busd\b|us\$|\$|\beur\b|€|\bgbp\b|£)"
MAX_ROWS, MAX_COLS = 2000, 120  # what is read of each sheet
_MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def norm(label):
    t = str(label).lower().replace("&", " and ").replace("’", "'")
    t = re.sub(r"[^a-z0-9%'$€£ ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r" (ann|annual)$", "", t)  # "Total Rev. Ann." style suffixes


def _month_end(y, m):
    return datetime(y, m, calendar.monthrange(y, m)[1])


def year_of(v, fy_month=3):
    """A header cell -> (year-end date, forecast?) or None. forecast is True / False when the cell says, else None."""
    if isinstance(v, (datetime, date)):
        # a period is its month: 30 or 31 March, or the 1st, are all the year to March (snapped to the month's end)
        return (_month_end(v.year, v.month), None) if 1990 <= v.year <= 2100 else None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (datetime(int(v), fy_month, 31), None) if float(v).is_integer() and 1990 <= v <= 2100 else None
    if not isinstance(v, str):
        return None
    t = re.sub(r"\(?\b(restated|revised|reclassified|regrouped)\b\)?", "", v.strip().lower()).strip()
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
        return (_month_end(y, _MON[m.group(1)]), mark)
    return None


def number(v):
    """A cell's number: floats, "1,234.5", "(1,234)" as -1234; None for blanks, dashes and text. A figure in a cell
    formatted as a date comes back from Excel as a date: it is turned back into the number it holds."""
    if isinstance(v, bool):
        return None
    if isinstance(v, datetime):
        delta = v - datetime(1899, 12, 30)
        return delta.days + delta.seconds / 86400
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
    # statements sit near the top left; a sheet of daily prices or raw data beyond this is never one
    rows = [list(r) for r in ws.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True)]
    blocks, cur, title = [], None, []
    for i, r in enumerate(rows):
        years = _one_per_year(r, {c: y for c, v in enumerate(r) if (y := year_of(v))})
        if len(years) >= 2 and _in_step(years):
            marks = _forecast_marks(rows, i, set(years))
            cols = {c: (d, marks.get(c, f)) for c, (d, f) in years.items()}
            text = " ".join(str(x) for row in [*title[-3:], r] for x in row if isinstance(x, str))
            cur = {"title": ws.title + " " + text, "sheet": ws.title, "cols": cols, "rows": [], "refs": [], "first": min(cols),
                   "scale": next((s for p, s in UNITS if re.search(p, text.lower())), None),
                   "foreign": bool(re.search(FOREIGN, text.lower()))}
            blocks.append(cur)
            title = []
            continue
        at, label = next(((c, v) for c, v in enumerate(r[:(cur["first"] if cur else len(r))])
                          if isinstance(v, str) and len(re.findall(r"[A-Za-z]", v)) >= 2), (None, None))
        if cur and label:
            vals = {c: n for c in cur["cols"] if c < len(r) and (n := number(r[c])) is not None}
            if vals:
                cur["rows"].append((label.strip(), vals))
                cur["refs"].append(f"{get_column_letter(at + 1)}{i + 1}")  # the label's cell, shown on the review
            elif _heading(label):
                # a statement heading inside the sheet: the next rows belong to it, under the same year columns
                cur = {**cur, "title": ws.title + " " + label, "rows": [], "refs": []}
                blocks.append(cur)
        if not cur or not label:
            title.append(r)
    return blocks + _down_blocks(ws.title, rows)


def _in_step(years):
    """Year headers run left to right and end in the same month (one odd column allowed: a year-end change); figures in
    date-formatted cells (a total shown as 2042-11-15) jump about and are no header."""
    ds = [years[c][0] for c in sorted(years)]
    months = [d.month for d in ds]
    same = max(months.count(m) for m in set(months))
    steps = [(b - a).days for a, b in zip(ds, ds[1:])]
    even = all(80 <= x <= 100 for x in steps) or all(170 <= x <= 200 for x in steps)  # quarters or half years
    return all(0 < x <= 3700 for x in steps) and (same >= len(ds) - 1 or even)


def _one_per_year(r, years):
    """One column per year end: where a year appears twice (as first published and restated), the restated column,
    else the later one."""
    by = {}
    for c, (d, f) in years.items():
        restated = bool(re.search(r"restat|revis|reclass|regroup", str(r[c]).lower()))
        if d not in by or restated or not by[d][1]:
            by[d] = (c, restated)
    keep = {c for c, _ in by.values()}
    return {c: y for c, y in years.items() if c in keep}


def _down_blocks(title, rows):
    """Blocks laid out the other way round: the years down the first column, a row of line labels above them."""
    out = []
    for i, r in enumerate(rows):
        labels = [(c, v.strip()) for c, v in enumerate(r) if c and isinstance(v, str) and v.strip() and not year_of(v)]
        if len(labels) < 3:
            continue
        run = []
        for j in range(i + 1, len(rows)):
            y = year_of(rows[j][0]) if rows[j] else None
            if not y:
                break
            run.append((j, y))
        if len(run) < 2:
            continue
        text = title + " " + " ".join(str(x) for row in rows[max(0, i - 3):i] for x in row if isinstance(x, str))
        body = [(lb, {j: n for j, _ in run if c < len(rows[j]) and (n := number(rows[j][c])) is not None}, f"{get_column_letter(c + 1)}{i + 1}")
                for c, lb in labels]
        out.append({"title": text, "sheet": title, "cols": dict(run), "rows": [(lb, v) for lb, v, _ in body if v],
                    "refs": [ref for _, v, ref in body if v], "first": 0,
                    "scale": next((s for p, s in UNITS if re.search(p, text.lower())), None), "foreign": bool(re.search(FOREIGN, text.lower()))})
    return out


def _heading(label):
    """A statement's title ("Balance Sheet", "Statement of Cash Flows"), not a section inside one ("Cash flow from
    operating activities")."""
    n = norm(label)
    return (len(n.split()) <= 7 and any(re.search(p, n) for p in HEADS.values())
            and not re.search(r"activit|from|operating|investing|financing|adjustment|changes", n))


# A bare aggregate whose definition varies (gross or net): left out when the lines it would hold are there (PPE, tangible)
AGGREGATE = {"net_block": (r"^fixed assets?$", r"^(propert[a-z]* plant|tangible assets|(net )?(ppe|pp and e)\b|net block|fixed assets? net block|net fixed)")}


def _parent(rows, hit, key):
    """One row that already holds the others, when there is one: a "Total ..." line, a parent marked expandable (a
    Screener web paste's "Borrowings -"), or a row equal to the sum of the rest. For the net block, the component
    lines (PPE, intangibles) beat an aggregate "Fixed assets" row, whose definition varies (gross or net)."""
    if len(hit) < 2:
        return None
    for h in hit:
        lb = rows[h[0]][0]
        if norm(lb).startswith("total ") or re.search(r"[\xa0 ][-+]\s*$", lb):
            return [h]
    if key in AGGREGATE:
        agg, core = AGGREGATE[key]
        parts = [h for h in hit if not re.search(agg, norm(rows[h[0]][0]))]
        has_core = any(re.search(core, norm(rows[h[0]][0])) for h in parts)
        return parts if has_core and len(parts) < len(hit) else None
    # a row equal to the sum of others holds them ("Cash Financial" + "Cash Equivalents" = "Cash And Cash Equivalents"
    # in a data provider's layout), or repeats one ("Interest Income" and "Interest Income Non Operating"): drop those,
    # and repeat for nested levels
    left = list(hit)
    while (parts := _parts_of(left)):
        left = [x for x in left if all(x is not p for p in parts)]
    return left if len(left) < len(hit) else None


def _parts_of(hit):
    """Rows of hit that add up to (or, one row, equal) another row of it, in every column they share (two or more,
    not all nil); else []."""
    if len(hit) > 12:  # ponytail: 2^11 subsets per row at most; a longer list of one line's rows doesn't occur
        return []
    for h in hit:
        rest = [x for x in hit if x is not h and any(abs(v) > 1e-9 for v in x[1].values())]
        for k in range(len(rest), 0, -1):
            for sub in itertools.combinations(rest, k):
                cols = [c for c in h[1] if all(c in x[1] for x in sub)]
                if len(cols) >= 2 and any(abs(h[1][c]) > 1e-9 for c in cols) and all(
                        abs(h[1][c] - sum(x[1][c] for x in sub)) <= 0.005 * max(1.0, abs(h[1][c])) for c in cols):
                    return list(sub)
    return []


# For a label no rule matched: close spellings of these names (typos such as "Depriciation", "Total Liablity").
CANON = {"pl": {"revenue": ("revenue from operations", "net sales", "sales"), "dep": ("depreciation", "depreciation and amortisation"),
                "interest": ("interest", "finance costs"), "pbt": ("profit before tax", "earnings before tax"),
                "tax": ("tax", "tax expense"), "pat": ("net profit", "profit after tax"), "other_income": ("other income",)},
         "bs": {"share_cap": ("equity share capital", "share capital"), "reserves": ("reserves", "reserves and surplus", "other equity"),
                "borrowings": ("borrowings", "total debt"), "total_liab": ("total liabilities", "total equity and liabilities"),
                "total_assets": ("total assets",), "net_block": ("net block", "property plant and equipment", "fixed assets"),
                "cwip": ("capital work in progress",), "investments": ("investments",), "receivables": ("trade receivables", "receivables"),
                "inventory": ("inventories", "inventory"), "cash": ("cash and bank", "cash and cash equivalents")},
         "cf": {"cfo": ("cash from operating activities",), "cfi": ("cash from investing activities",),
                "cff": ("cash from financing activities",)}}
CLOSE = 0.86  # difflib ratio; "depriciation" ~ "depreciation" 0.92, "total income" ~ "total assets" 0.67


def _match(rows, statement, src=None):
    """{key: {column: value}} for one statement's rows, by LINES, then close spellings (CANON) for keys still missing;
    src, when given, gets {key: ([row indices used], "rule" or "close")}."""
    got, used = {}, set()
    # in a statement whose figures run into thousands, a row of values all under 1 is a ratio whatever its label
    # ("Tax Expense" holding the rate 0.25); a real line that small is under 0.1% of the statement either way
    big = max((abs(x) for _, v in rows for x in v.values()), default=0.0) > 1000
    ratio = lambda v: big and v and all(abs(x) < 1 for x in v.values()) and any(x for x in v.values())  # noqa: E731
    for key, st, pat, excl, how in LINES:
        if st != statement or key in got:
            continue
        hit = [(i, v) for i, (lb, v) in enumerate(rows) if i not in used and re.search(pat, n := norm(lb)) and not re.search(excl, n)
               and not re.search(NOT_LINE, n) and not ratio(v)]
        if not hit:
            continue
        if how == "first":
            hit = hit[:1]
        elif how == "max":
            hit = [max(hit, key=lambda x: sum(abs(v) for v in x[1].values()))]
        else:
            hit = _parent(rows, hit, key) or hit
        used.update(i for i, _ in hit)
        if src is not None:
            src[key] = ([i for i, _ in hit], "rule")
        cols = {c for _, v in hit for c in v}
        got[key] = {c: sum(v.get(c, 0.0) for _, v in hit) for c in cols}
    for key, names in CANON.get(statement, {}).items():
        if key in got:
            continue
        best = max(((difflib.SequenceMatcher(None, norm(lb), nm).ratio(), i) for i, (lb, _) in enumerate(rows) if i not in used
                    and not re.search(r"%|ratio|growth|margin|per share", norm(lb)) for nm in names), default=(0, None))
        if best[0] >= CLOSE:
            used.add(best[1])
            got[key] = dict(rows[best[1]][1])
            if src is not None:
                src[key] = ([best[1]], "close")
    return got


def _pick(blocks, statement, today=None):
    """The block that is this statement: most lines matched; a block named like an analysis / driver sheet loses to
    any other with as many lines; a block named for the statement wins ties."""
    def score(b):
        got = _match(b["rows"], statement)
        base = got.get("revenue" if statement == "pl" else "total_assets", {})
        if len(base) >= 2 and all(abs(v - 1) < 1e-6 or abs(v - 100) < 1e-4 for v in base.values()):
            return (0, False, 0, False)  # a common-size sheet: every line as a share of revenue or of total assets
        n = len(got)
        if not any(f is not True and d <= (today or datetime.now()) for d, f in b["cols"].values()):
            return (0, False, 0, False)  # a forecast-only block (a projected balance sheet) is never the history
        ds = sorted(d for d, _ in b["cols"].values())
        if len(ds) >= 2 and min((y - x).days for x, y in zip(ds, ds[1:])) < 300:
            return (0, False, 0, False)  # quarters or half years, not the annual statements
        t = norm(b["title"])
        view = 1 if "consolidated" in t else -1 if "standalone" in t else 0  # the group's statements when a file has both
        return (n, not re.search(NOT_STATEMENT, t), view, bool(re.search(HEADS[statement], t)))
    best = max(blocks, key=score, default=None)
    return best if best and score(best)[0] >= 2 else None


# The lines the import review shows, by statement. A fix may point a line at a row of another statement (dividends
# from the cash flow's "Dividends paid"). revenue, net profit and depreciation can be repointed, never set absent.
REVIEW = {"revenue": "pl", "cogs": "pl", "other_income": "pl", "dep": "pl", "interest": "pl", "pbt": "pl", "tax": "pl",
          "pat": "pl", "dividend": "pl", "share_cap": "bs", "reserves": "bs", "borrowings": "bs", "net_block": "bs",
          "cwip": "bs", "investments": "bs", "receivables": "bs", "inventory": "bs", "cash": "bs", "total_assets": "bs",
          "cfo": "cf", "cfi": "cf", "cff": "cf"}
SCALES = (1.0, 0.01, 0.1, 100.0, 1e-4, 1e-7)  # to Rs crore from crore, lakh, million, billion, thousand, rupees


def fingerprint(picked):
    """A workbook's layout: the statements' sheets and row labels, not their figures or years, so the next file from
    the same template has the same one. ponytail: exact; a template that gains a row is a new layout."""
    text = "|".join(f"{st}:{b['sheet']}:" + ",".join(norm(lb) for lb, _ in b["rows"]) for st, b in picked.items() if b)
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def _resolve(picked, home, ref, label):
    """(statement, row index) a fix names ("Balance Sheet!A14", "Cash and Cash Equivalents"): the cell, while its label
    still matches; else the first row with that label on that sheet (a row added above moved it). Its own statement is
    looked at first. None when the label is gone."""
    sheet, _, cell = str(ref).rpartition("!")
    n = norm(label)
    order = sorted((st for st in picked if picked[st] and picked[st]["sheet"] == sheet), key=lambda st: st != home)
    for st in order:
        b = picked[st]
        if (j := next((j for j, r in enumerate(b["refs"]) if r == cell and norm(b["rows"][j][0]) == n), None)) is not None:
            return st, j
    for st in order:
        if (j := next((j for j, (lb, _) in enumerate(picked[st]["rows"]) if norm(lb) == n), None)) is not None:
            return st, j
    return None


def read(wb, name=None, today=None, overrides=None, saved=None):
    """A workbook without a Data Sheet -> (name, dates, rows, market) as model.parse_export builds them, notes, and the
    import map the review screen shows (where each line came from, the years used and left out, each statement's unit).

    overrides: the user's fixes for this file, {"lines": {key: {"refs": [{"ref", "label"}]}}, "scale": {statement:
    factor}}; refs [] means the workbook has no such line. saved: fixes kept from earlier files, {fingerprint: fixes},
    used when no overrides are given and this workbook has the same layout."""
    today = today or datetime.now()
    blocks = [b for ws in wb.worksheets for b in _blocks(ws)]
    if not blocks:
        raise ValueError("No sheet has a row of years (FY2024, FY 23-24, 2023-24, Mar-24...) above its figures. "
                         "Upload a workbook with the statements laid out by year, or a financials export with a 'Data Sheet' tab.")
    picked = {st: _pick(blocks, st, today) for st in ("pl", "bs", "cf")}
    missing = [w for st, w in (("pl", "a profit and loss statement"), ("bs", "a balance sheet")) if not picked[st]]
    if missing:
        raise ValueError(f"Couldn't find {' or '.join(missing)} in this workbook: no sheet has rows like revenue, "
                         "profit before tax and net profit, or share capital, reserves and total assets, under a row of years.")
    if any(picked[st]["foreign"] for st in picked if picked[st]):
        raise ValueError("These statements aren't in Indian rupees. The model works in Rs crore; convert the workbook first.")
    fp = fingerprint(picked)
    fixes = overrides if overrides is not None else (saved or {}).get(fp) or {}
    fix_lines = {k: f for k, f in (fixes.get("lines") or {}).items() if k in REVIEW}
    fix_scale = {st: x for st, x in (fixes.get("scale") or {}).items() if picked.get(st) and x in SCALES}
    where, none, stale = {}, set(), []  # the user's rows by line, lines the user says aren't there, fixes whose row is gone
    for key, f in fix_lines.items():
        refs = f.get("refs") or []
        if not refs:
            if key not in NEED:
                none.add(key)
            continue
        hits = [_resolve(picked, REVIEW[key], r.get("ref", ""), r.get("label", "")) for r in refs]
        if None in hits or len({h[0] for h in hits}) > 1:
            stale.append(key)  # the rules' reading stands, and the review says the saved row wasn't found
            continue
        where[key] = (hits[0][0], [j for _, j in hits])
    lines, srcs, scales = {}, {}, {}
    for st, b in picked.items():
        if b:
            scales[st] = (fix_scale[st], "you") if st in fix_scale else (b["scale"], "title") if b["scale"] is not None else (1.0, "assumed")
            scale = scales[st][0]  # crore unless the title (or the user) says otherwise
            src = srcs[st] = {}
            got = _match(b["rows"], st, src)
            for key in none | set(where):
                got.pop(key, None)
                src.pop(key, None)
            for key, (home, idx) in where.items():
                if home == st:
                    got[key] = {c: sum(b["rows"][j][1].get(c, 0.0) for j in idx) for c in {c for j in idx for c in b["rows"][j][1]}}
                    src[key] = (idx, "you")
            # expenses typed as negatives (a common analyst convention): depreciation is never income, so a negative
            # one means every expense line of this statement is shown negative
            flip = st == "pl" and sum(got.get("dep", {}).values()) < 0
            for k, v in got.items():
                f = -1.0 if flip and k in EXPENSES else 1.0
                lines[k] = ({c: x * scale * f for c, x in v.items()}, b["cols"])
    # actual years: in the P&L's columns, not marked as a forecast, ended by today
    pl_cols = picked["pl"]["cols"]
    actual = {c: d for c, (d, f) in pl_cols.items() if f is not True and d <= today}
    by_date = lambda key: {} if key not in lines else {lines[key][1][c][0]: v for c, v in lines[key][0].items() if c in lines[key][1]}  # noqa: E731
    series = {k: by_date(k) for k in lines}
    # a year needs its revenue and a balance sheet with equity in it (a projected column often carries only totals)
    dates = sorted(d for d in actual.values() if d in series.get("revenue", {})
                   and d in series.get("share_cap", {}) | series.get("reserves", {}) | series.get("equity_total", {}))
    lost = [k for k in NEED if not any(d in series.get(k, {}) for d in dates)]
    if not any(d in series.get(k, {}) for k in ("share_cap", "reserves", "equity_total") for d in dates):
        lost.append("share capital and reserves (or total equity)")
    if lost:
        raise ValueError(f"Found the statements but not these lines in them: {', '.join(lost)}. "
                         f"Rows read: {', '.join(lb for lb, _ in (picked['pl']['rows'] + picked['bs']['rows'])[:40])}.")
    if len(dates) < 2:
        raise ValueError("Need at least 2 reported (actual) years with both a P&L and a balance sheet; "
                         "years marked E, F or P, and years not yet ended, are forecasts and are left out.")
    chosen = "dividend" in none or "dividend" in where  # the user said where the dividend is (or that it isn't)
    div_src = {}
    anywhere = {"dividend": {} if chosen else _anywhere(blocks, "dividend", "pl", dates, div_src)}
    rows, worked = [], set()  # worked: lines worked out from others in some year
    for d in dates:
        g = lambda k, default=None: series.get(k, {}).get(d, default)  # noqa: E731
        h = {k: g(k, 0.0) for k in ("revenue", "other_income", "dep", "interest", "share_cap", "reserves", "borrowings",
                                     "net_block", "cwip", "investments", "receivables", "inventory", "cash")}
        h["pat"] = g("pat")
        h["pbt"] = g("pbt") if g("pbt") is not None else (h["pat"] + g("tax", 0.0))
        h["tax"] = g("tax") if g("tax") is not None else h["pbt"] - h["pat"]
        worked |= {k for k in ("pbt", "tax") if g(k) is None}
        h["total_assets"] = g("total_assets") or g("total_liab")
        h["total_liab"] = g("total_liab") or h["total_assets"]
        if (et := g("equity_total")) is not None:
            gap = et - h["share_cap"] - h["reserves"]
            # only the total of shareholders' funds is given, or the reserve rows found miss a part of it (additional
            # paid-in capital, a reserve with its own name); a gap that is the minority interest isn't the owners'
            if g("reserves") is None or (abs(gap) > 0.01 * abs(et) and abs(gap - g("minority", 0.0)) > max(1.0, 0.001 * abs(et))):
                h["reserves"] = et - h["share_cap"]
                worked.add("reserves")
        eq = h["share_cap"] + h["reserves"]
        if h["total_assets"] and abs(h["total_liab"] - h["total_assets"]) > 0.01 * h["total_assets"] and abs(h["total_liab"] + eq - h["total_assets"]) <= 0.01 * h["total_assets"]:
            h["total_liab"] += eq  # "Total liabilities" without equity
        if h["total_assets"] is None:
            h["total_assets"] = h["total_liab"] = h["share_cap"] + h["reserves"] + h["borrowings"]
        h["other_assets"] = h["total_assets"] - h["net_block"] - h["cwip"] - h["investments"]
        h["other_liab"] = h["total_liab"] - h["share_cap"] - h["reserves"] - h["borrowings"]
        div = g("dividend") if g("dividend") is not None else anywhere.get("dividend", {}).get(d)
        # "Total dividend payout" may be negative; dividends paid (cash flow) when nothing declared is given
        h["dividend"] = abs(div) if div is not None else 0.0 if chosen else abs(g("dividend_paid", 0.0))
        for k in ("cfo", "cfi", "cff"):
            h[k] = g(k)
        rm = g("rm")
        h["cogs"] = g("cogs") if g("cogs") is not None else (None if rm is None else rm - (g("inv_change") or 0.0))
        rows.append(h)
    missing = {"borrowings": "No borrowings line in the balance sheet, so debt reads as nil",
               "cash": "No cash line in the balance sheet, so cash reads as nil",
               "cfo": "No cash flow from operating activities, so cash conversion can't be checked",
               "dividend": "No dividend line (declared or paid), so the payout reads as nil"}
    found = lambda k: any(d in series.get(k, {}) for d in dates) or (k == "dividend" and not chosen and (  # noqa: E731
        any(d in series.get("dividend_paid", {}) for d in dates) or set(anywhere["dividend"]) & set(dates)))
    notes = [f"{why}. Check the workbook if that's wrong." for k, why in missing.items() if not found(k) and k not in none]
    notes += [f"{LABELS[k]}: the row chosen for it ({', '.join(repr(r.get('label', '')) for r in fix_lines[k]['refs'])}) isn't in "
              "this workbook, so the usual rules read it." for k in stale]
    imap = _import_map(picked, srcs, scales, dates, today, fp, fixes, overrides is None and bool(fix_lines or fix_scale),
                       stale, none, worked, div_src, series)
    forecast = _forecast(pl_cols, series, dates, today, anywhere["dividend"], chosen)
    return _named(wb) or name or "Company", dates, rows, _market(blocks, dates), notes, imap, forecast


FORECAST = ("revenue", "cogs", "other_income", "dep", "interest", "pbt", "tax", "pat", "dividend", "share_cap", "reserves",
            "borrowings", "net_block", "cwip", "investments", "receivables", "inventory", "cash", "total_assets", "cfo")


def _forecast(pl_cols, series, dates, today, div_elsewhere, chosen):
    """The analyst's forecast years: the P&L's columns marked as a forecast (or not yet ended) after the last reported
    year, a year apart, with revenue. Each year's lines as read (in Rs crore), a line the workbook doesn't forecast
    absent, never nil: {"dates": [...], "lines": [{key: value}]}; None without forecast years."""
    out, last = [], dates[-1]
    for d, f in sorted(pl_cols.values()):
        if d <= last or not (f is True or d > today) or d not in series.get("revenue", {}):
            continue
        if not 330 <= (d - (out[-1][0] if out else last)).days <= 400 or len(out) == 15:
            break  # a gap (a five-year-out terminal column) ends the explicit forecast
        g = lambda k: series.get(k, {}).get(d)  # noqa: E731
        r = {k: g(k) for k in FORECAST if g(k) is not None}
        if "reserves" not in r and g("equity_total") is not None and "share_cap" in r:
            r["reserves"] = g("equity_total") - r["share_cap"]
        if "total_assets" not in r and g("total_liab") is not None:
            r["total_assets"] = g("total_liab")
        if "cogs" not in r and g("rm") is not None:
            r["cogs"] = g("rm") - (g("inv_change") or 0.0)
        div = r.get("dividend", None if chosen else div_elsewhere.get(d, g("dividend_paid")))
        if div is not None:
            r["dividend"] = abs(div)
        out.append((d, r))
    return {"dates": [d for d, _ in out], "lines": [r for _, r in out]} if out else None


# The review's names for the lines (the model's own words elsewhere)
LABELS = {"revenue": "Revenue", "cogs": "Cost of goods sold", "other_income": "Other income", "dep": "Depreciation and amortisation",
          "interest": "Finance costs", "pbt": "Profit before tax", "tax": "Tax", "pat": "Net profit", "dividend": "Dividend",
          "share_cap": "Share capital", "reserves": "Reserves (other equity)", "borrowings": "Borrowings", "net_block": "Net block",
          "cwip": "Capital work in progress", "investments": "Investments", "receivables": "Trade receivables",
          "inventory": "Inventories", "cash": "Cash and bank", "total_assets": "Total assets",
          "cfo": "Cash from operations", "cfi": "Cash from investing", "cff": "Cash from financing"}
WORKED = {"pbt": "Worked out: net profit plus tax", "tax": "Worked out: profit before tax less net profit",
          "reserves": "Worked out: total equity less share capital", "total_assets": "Worked out: the total of equity and liabilities",
          "cogs": "Worked out: materials less the change in inventory", "dividend": "Dividends paid, from the cash flow"}


def _import_map(picked, srcs, scales, dates, today, fp, fixes, applied, stale, none, worked, div_src, series):
    """What the review screen shows: per statement its sheet, unit and rows (values in Rs crore, for the years used);
    the years used and left out, with why; per line where it came from."""
    iso = lambda d: d.date().isoformat()  # noqa: E731
    used = set(dates)
    ref = lambda b, j: {"ref": f"{b['sheet']}!{b['refs'][j]}", "sheet": b["sheet"], "cell": b["refs"][j], "label": b["rows"][j][0]}  # noqa: E731
    years = [{"date": iso(d), "used": d in used, "why": None if d in used else "forecast" if f is True else
              "not ended yet" if d > today else "no balance sheet or revenue for it"}
             for d, f in sorted(picked["pl"]["cols"].values())]
    statements = {}
    for st, b in picked.items():
        if not b:
            statements[st] = None
            continue
        scale, origin = scales[st]
        out = []
        for j, (lb, v) in enumerate(b["rows"]):
            vals = {iso(b["cols"][c][0]): x * scale for c, x in v.items() if c in b["cols"] and b["cols"][c][0] in used}
            if vals:
                out.append({**ref(b, j), "values": vals})
        statements[st] = {"sheet": b["sheet"], "scale": scale, "scale_from": origin, "rows": out}
    lines = []
    for key, home in REVIEW.items():
        hit = next(((st, *srcs[st][key]) for st in ("pl", "bs", "cf") if key in srcs.get(st, {})), None)
        if hit:
            st, idx, how = hit
            refs = [ref(picked[st], j) for j in idx]
            note = "Worked out: total equity less share capital, as the reserve rows miss part of it" if key == "reserves" and key in worked else None
        elif key in none:
            st, refs, how, note = home, [], "you", "Not in this workbook (you said so)"
        elif key == "dividend" and div_src:
            st, refs, how, note = "pl", [ref(div_src["block"], j) for j in div_src["idx"]], "rule", "From another sheet"
        elif key == "dividend" and "dividend_paid" in srcs.get("cf", {}):
            st, (idx, how) = "cf", srcs["cf"]["dividend_paid"]
            refs, note = [ref(picked["cf"], j) for j in idx], WORKED["dividend"]
        else:
            parts = {"cogs": ("rm", "inv_change"), "reserves": ("equity_total",), "total_assets": ("total_liab",)}.get(key, ())
            refs = [ref(picked[home], j) for p in parts for j in srcs.get(home, {}).get(p, ((), ""))[0]]
            got = key in worked or refs or (key == "total_assets" and any(series.get("share_cap", {})))
            st, how, note = home, "worked" if got else "none", WORKED.get(key) if got else "Not found in the workbook"
        lines.append({"key": key, "label": LABELS[key], "statement": st, "refs": refs, "how": how, "note": note,
                      "fixed": key in (fixes.get("lines") or {}) and key not in stale})
    return {"fingerprint": fp, "applied": applied, "fixes": fixes, "stale": stale, "years": years,
            "statements": statements, "lines": lines}

def _named(wb):
    """The company as a title cell names it ("Statement of Profit and Loss of ITC Ltd", "Historical financials —
    Infosys Ltd", a data terminal's "Finance >>Balance Sheet IND (Consolidated)>>Hindustan Unilever Ltd(Curr. in )"):
    the words before "Ltd" / "Limited", from the top rows of each sheet."""
    for ws in wb.worksheets:
        for r in ws.iter_rows(max_row=6, max_col=12, values_only=True):
            for v in r:
                m = isinstance(v, str) and re.search(r"(?:^|\bof |\bfor |[—–:\-] |>)\s*([A-Z][A-Za-z0-9&.'\- ]{1,60}?\s(?:Ltd|LTD|Limited|LIMITED))\b\.?", v.strip())
                if m and not re.search(r"(?i)screener|financials?\b", m.group(1)):
                    return " ".join(re.sub(r"(?i)^.*\b(of|for)\s+", "", m.group(1)).split())  # "... Loss of ITC Ltd"
    return None


def _anywhere(blocks, key, statement, dates, src=None):
    """{date: value} for a line that may sit on any sheet (a dividend schedule), from the first block whose years
    overlap the statements' years and that has the line; src, when given, gets {block, idx} of the rows used."""
    for b in blocks:
        rows = {}
        hit = _match(b["rows"], statement, rows).get(key)
        if hit:
            scale = b["scale"] if b["scale"] is not None else 1.0
            got = {b["cols"][c][0]: x * scale for c, x in hit.items() if c in b["cols"]}
            if set(got) & set(dates):
                if src is not None:
                    src.update(block=b, idx=rows[key][0])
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
