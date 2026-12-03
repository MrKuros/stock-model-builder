"""Economy: India's main economic numbers, the latest and about ten years back, for the Economy page and for two
checks on the DCF (today's 10-year government bond yield as the risk-free rate, the latest CPI inflation beside
terminal growth). Read by rules from what MoSPI and RBI publish; fetched when a page asks, kept a few hours, never
stored in bulk.

Sources, and why each may be shown here:
- MoSPI (the Ministry of Statistics), through its open data API at api.mospi.gov.in, the API behind its eSankhyiki
  portal: CPI (consumer prices), WPI (wholesale prices), IIP (factory output) and quarterly GDP growth. The API is
  public: no login or key is needed to read it (an account only lifts the page size, and `limit` up to 100 or 200
  rows does the same), and MoSPI's own MCP server (open source, MIT licence) reads it the same way. Terms: eSankhyiki
  asks that a figure keep its dataset, indicator, unit, period and MoSPI as the source (llms.txt, "Data
  Attribution"); the same series are on data.gov.in under the Government Open Data Licence - India, which allows
  reuse with attribution. Each MoSPI series here names MoSPI and its base year and links to its eSankhyiki page.
- RBI (the Reserve Bank of India): the policy repo rate and the 10-year government bond yield. RBI's copyright
  policy (rbi.org.in, Disclaimer) lets its material be reproduced accurately with RBI acknowledged as the source.
  Read from the home page's "Current Rates" box (today's repo rate, and the yields of the government bonds RBI lists:
  the one closest to ten years from maturity is the 10-year), and from the Handbook of Statistics on the Indian
  Economy (once a year): the table of policy rates (every repo rate change since 2008) and the table of month-end
  yields by years to maturity. Each edition prints about three years of the 10-year yield, so earlier editions are
  read too (the page's year picker, a plain form post) until the history reaches ten years; an edition never
  changes, so each is fetched once and kept. RBI's terms ask for permission before linking to its inner pages, so
  RBI figures are cited by publication and table, not linked.

Left out: FBIL's 10-year par yield (FBIL's site is an app behind a CAPTCHA and its benchmarks are licensed; RBI's
Weekly Statistical Supplement prints it weekly, but RBI's permission to reproduce doesn't cover figures marked as a
third party's, so the months between the latest handbook and today stay empty), CCIL's
yield files (its terms limit reuse), RBI's DBIE database (an app's private interface), and the MoSPI API's item and
state detail (not needed here)."""
import calendar
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from html.parser import HTMLParser

from backend import sources

MOSPI = "https://api.mospi.gov.in/api"
PORTAL = "https://esankhyiki.mospi.gov.in/macroindicators?product={}"
RBI = "https://www.rbi.org.in"
RBI_HOME = RBI + "/home.aspx"
HANDBOOK = RBI + "/Scripts/AnnualPublications.aspx?head=Handbook%20of%20Statistics%20on%20Indian%20Economy"
HOSTS = frozenset({"api.mospi.gov.in", "www.rbi.org.in"})  # an open data API and a central bank's published pages
DATA_AGE, HOME_AGE, BOOK_AGE = 12 * 3600, 3600, 24 * 3600  # MoSPI releases monthly; RBI's rates box daily; the handbook yearly
YEARS = 10  # history shown
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MON3 = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}

# Each MoSPI series: its key, the query for each base year (newest first: a newer base wins where they overlap) and
# how a row gives its value. `limit` is the API's most rows a call (100 for the 2024 CPI, 200 elsewhere): about eight
# years of months. ponytail: one page per base; add a `year` filter when a base outgrows its limit.
MOSPI_SERIES = {
    "cpi": ("cpi", [("2024", "/cpi/getCPIData?Format=JSON&base_year=2024&series=Current&state_code=1&sector_code=3&division_code=0&limit=100"),
                    ("2012", "/cpi/getCPIIndex?Format=JSON&base_year=2012&series=Current&state_code=99&sector_code=3&group_code=0&limit=200")]),
    "wpi": ("wpi", [("2022-23", "/wpi/getWpiRecords?Format=JSON&base_year=2022-23&major_group_code=1000000000&limit=200"),
                    ("2011-12", "/wpi/getWpiRecords?Format=JSON&base_year=2011-12&major_group_code=1000000000&limit=200")]),
    "iip": ("iip", [("2022-23", "/iip/getIIPMonthly?Format=JSON&base_year=2022-23&type=General&limit=200"),
                    ("2011-12", "/iip/getIIPMonthly?Format=JSON&base_year=2011-12&type=General&limit=200")]),
    "gdp": ("nas", [("2022-23", "/nas/getNASData?Format=JSON&base_year=2022-23&series=Current&frequency_code=Quarterly&indicator_code=22&limit=200"),
                    ("2011-12", "/nas/getNASData?Format=JSON&base_year=2011-12&series=Current&frequency_code=Quarterly&indicator_code=22&limit=200")]),
}
ABOUT = {  # key: (name, what it means in one line, how often)
    "cpi": ("CPI inflation", "How fast the prices people pay rose over a year.", "monthly"),
    "wpi": ("WPI inflation", "How fast the prices businesses pay for goods in bulk rose over a year.", "monthly"),
    "iip": ("IIP growth", "How much more factories, mines and power plants made than a year before.", "monthly"),
    "gdp": ("Real GDP growth", "How much more the whole economy produced than a year before, with price rises taken out.", "quarterly"),
    "repo": ("Repo rate", "The rate at which RBI lends to banks overnight; it steers other interest rates.", "when RBI changes it"),
    "gsec10": ("10-year government bond yield", "The return for lending to the Government of India for ten years: the usual risk-free rate in a DCF.", "monthly"),
}
WHAT = {"cpi": "Consumer Price Index, All India, rural and urban combined, general index: change from a year before",
        "wpi": "Wholesale Price Index, all commodities: change from a year before (worked out from the index)",
        "iip": "Index of Industrial Production, general index: change from a year before",
        "gdp": "GDP at constant prices, quarterly: change from the same quarter a year before"}


def month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _rows(data):
    """A MoSPI answer's rows; [] for "No Data Found". ValueError for anything that isn't its JSON."""
    d = json.loads(data)
    if not isinstance(d, dict) or not isinstance(d.get("data", []), list):
        raise ValueError("not MoSPI's data")
    return [r for r in d.get("data") or [] if isinstance(r, dict)]


def _when(r):
    """A row's period end: the month's last day, or the quarter's (financial year "2026-27", quarter "Q2" -> 30 Sep 2026)."""
    if r.get("quarter"):
        fy, q = re.match(r"(\d{4})", str(r.get("year", ""))), re.fullmatch(r"Q([1-4])", str(r["quarter"]).strip())
        if not fy or not q:
            return None
        m = 3 + 3 * int(q.group(1))  # Q1 ends in June
        return month_end(int(fy.group(1)) + (m > 12), (m - 1) % 12 + 1)
    m, y = MONTHS.get(str(r.get("month", "")).strip().lower()), re.fullmatch(r"\d{4}", str(r.get("year", "")).strip())
    return month_end(int(y.group(0)), m) if m and y else None


def mospi_points(key, data):
    """One base year's MoSPI rows -> {period end: % change from a year before}. CPI and IIP print the change; WPI
    prints only the index, so its change is worked out from the same month a year before (same base); GDP's growth
    rows give it at constant prices."""
    out, index = {}, {}
    for r in _rows(data):
        d = _when(r)
        if d is None:
            continue
        if key == "wpi":
            index[d] = _num(r.get("index_value"))
            continue
        v = _num(r.get("inflation") if key == "cpi" else r.get("growth_rate") if key == "iip" else r.get("constant_price"))
        if v is not None:
            out[d] = v
    for d, v in index.items():
        before = index.get(month_end(d.year - 1, d.month))
        if v is not None and before:
            out[d] = round((v / before - 1) * 100, 2)
    return out


def splice(parts):
    """[(base, {date: value})] newest base first -> (points oldest first, [{base, from, to}]): each period from the
    newest base that has it."""
    seen, bases = {}, []
    for base, pts in parts:
        new = sorted(d for d in pts if d not in seen)
        for d in new:
            seen[d] = (pts[d], base)
        if new:
            bases.append({"base": base, "from": new[0].isoformat(), "to": new[-1].isoformat()})
    pts = sorted(seen.items())
    return [{"date": d.isoformat(), "value": v} for d, (v, _) in pts], sorted(bases, key=lambda b: b["from"])


def recent(points, years=YEARS):
    """The last `years` years of points (oldest first)."""
    if not points:
        return []
    last = date.fromisoformat(points[-1]["date"])
    start = date(last.year - years, last.month, 1).isoformat()
    return [p for p in points if p["date"] >= start]


def _label(d, freq):
    d = date.fromisoformat(d)
    if freq == "quarterly":
        fy = d.year if d.month > 3 else d.year - 1
        return f"{calendar.month_abbr[d.month - 2]}–{calendar.month_abbr[d.month]} {d.year} (Q{(d.month - 4) % 12 // 3 + 1} FY{str(fy + 1)[2:]})"
    return f"{calendar.month_abbr[d.month]} {d.year}"


def series(key, points, release, source, link=None, cite=None, latest=None, bases=None):
    """The plain dict the page shows: latest value and its period, the history, and where it comes from."""
    name, meaning, freq = ABOUT[key]
    last = latest or (points[-1] if points else None)
    if last and "period" not in last:
        last = {**last, "period": _label(last["date"], freq)}
    return {"key": key, "name": name, "meaning": meaning, "frequency": freq, "unit": "%", "latest": last,
            "points": recent(points), "release": release, "bases": bases or [], "source": source, "link": link, "cite": cite}


# ---------- RBI ----------

def _text(s):
    s = re.sub(r"(?s)<!--.*?-->|<script.*?</script>|<style.*?</style>", " ", s)  # the rates box keeps old dates in comments
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def home_rates(data):
    """RBI's home page -> {repo, gsec: {bond, yield, date}}: the policy repo rate in the Current Rates box, and of the
    government bonds listed under it, the one maturing closest to ten years after their "as on" date (None for
    either it lacks)."""
    t = _text(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    repo = re.search(r"Policy Repo Rate\s*:\s*(\d+(?:\.\d+)?)\s*%", t)
    on = re.search(r"#\s*as on\s+([A-Z][a-z]+ \d{1,2}, \d{4})", t)
    when = datetime.strptime(on.group(1), "%B %d, %Y").date() if on else None
    bonds = [(m.group(1), int(m.group(2)), float(m.group(3)))
             for m in re.finditer(r"(\d+(?:\.\d+)?% GS (\d{4}))\s*:\s*(\d+(?:\.\d+)?)\s*%", t)]
    gsec = None
    if bonds and when:
        bond, year, y = min(bonds, key=lambda b: abs(b[1] - when.year - 10))
        if abs(year - when.year - 10) <= 1:  # no bond near ten years: no 10-year yield
            gsec = {"bond": bond, "yield": y, "date": when.isoformat()}
    return {"repo": float(repo.group(1)) if repo else None, "gsec": gsec}


class _Table(HTMLParser):
    """Every table row as [(cell text, colspan)]; a nested table's rows come out on their own."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            span = dict(attrs).get("colspan") or "1"
            self.cell = ([], int(span) if span.isdigit() else 1)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[0].append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append((" ".join("".join(self.cell[0]).split()), self.cell[1]))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None


def _table(data):
    p = _Table()
    p.feed(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    return p.rows


def handbook_tables(data):
    """The handbook's list of tables -> {"rates": page, "yields": page}: the policy rates table and the month-end
    yields table, found by title (their numbers change from one edition to the next), and "edition" ("2025-26").
    Missing ones are left out."""
    t = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    ed = re.search(r"Handbook of Statistics on (?:the )?Indian Economy,?\s+(\d{4}-\d{2})", t)
    out = {"edition": ed.group(1)} if ed else {}
    for m in re.finditer(r"href=['\"]?(PublicationsView\.aspx\?id=\d+)['\"]?\s*>\s*Table \d+\s*:\s*([^<]+)<", t):
        title = m.group(2)
        if re.match(r"Major Monetary Policy Rates", title, re.I):
            out.setdefault("rates", f"{RBI}/Scripts/{m.group(1)}")
        elif re.match(r"Month-end Yield of SGL Transactions in Government Dated Securities", title, re.I):
            out.setdefault("yields", f"{RBI}/Scripts/{m.group(1)}")
    return out


def year_form(data, year):
    """The handbook page's own form, set to show the edition published in `year`: what its year list posts when a
    year is clicked (the page's hidden fields, the year and its hidden "btn" button). None if the page has no year."""
    form = {}
    for tag in re.findall(r"<input\b[^>]*>", data.decode("utf-8", "replace") if isinstance(data, bytes) else data):
        a = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        if a.get("name") and (a.get("type") == "hidden" or a.get("id") == "btn"):
            form[html.unescape(a["name"])] = html.unescape(a.get("value", ""))
    return {**form, "hdnYear": str(year)} if "hdnYear" in form else None


def _title(data):
    m = re.search(r"tableheader\"?>\s*<b>\s*(Table \d+\s*:[^<]+)<", data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    return " ".join(html.unescape(m.group(1)).split()).split(" - ")[0].replace(" :", ":") if m else "a handbook table"


def repo_changes(data):
    """The handbook's policy rates table -> [(effective date, repo rate)], oldest first. The repo column is found by
    its heading ("Repo", under the LAF rates heading that spans two columns); "-" means no change that day."""
    rows = _table(data)
    top = next((i for i, r in enumerate(rows) if any(re.match(r"Bank Rate", c, re.I) for c, _ in r)), None)
    if top is None or top + 1 >= len(rows):
        return []
    sub, leaves = iter(rows[top + 1]), []
    for text, span in rows[top]:
        leaves += [next(sub, ("", 1))[0] for _ in range(span)] if span > 1 else [text]
    col = next((i for i, h in enumerate(leaves) if re.fullmatch(r"Repo( Rate)?", h, re.I)), None)
    if col is None:
        return []
    out = []
    for r in rows[top + 2:]:
        cells = [c for c, _ in r]
        d = re.fullmatch(r"(\d{2})-(\d{2})-(\d{4})", cells[0]) if cells else None
        v = _num(cells[col]) if d and len(cells) == len(leaves) else None
        if v is not None:
            out.append((date(int(d.group(3)), int(d.group(2)), int(d.group(1))), v))
    return sorted(out)


def month_ends(changes, until):
    """A rate set on dates -> its value at each month end, from the first change to `until`."""
    if not changes:
        return []
    out, i, (y, m) = [], 0, (changes[0][0].year, changes[0][0].month)
    while month_end(y, m) <= until:
        d = month_end(y, m)
        while i + 1 < len(changes) and changes[i + 1][0] <= d:
            i += 1
        out.append({"date": d.isoformat(), "value": changes[i][1]})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def ten_year(data, maturity="10"):
    """The handbook's month-end yields table -> [{date, value}] for 10 years to maturity, oldest first. The table is
    in blocks, one per financial year ("2025-26"), months across (Apr. to Mar.), years to maturity down."""
    out, months, fy = [], None, None
    for r in _table(data):
        cells = [c for c, _ in r]
        if not cells:
            continue
        mon = [MON3.get(c.rstrip(".").lower()[:3]) for c in cells[1:]]
        if len(mon) == 12 and all(mon):
            months = mon
        elif re.fullmatch(r"\d{4}-\d{2}", cells[0]):
            fy = int(cells[0][:4])
        elif cells[0] == maturity and months and fy and len(cells) == 13:
            for m, c in zip(months, cells[1:]):
                v = _num(c)
                if v is not None:
                    out.append({"date": month_end(fy + (m < 4), m).isoformat(), "value": v})
    return sorted({p["date"]: p for p in out}.values(), key=lambda p: p["date"])


# ---------- fetching ----------

def _get(c, url, age, problems, check=None, form=None):
    try:
        return c.get(url, max_age=age, check=check, form=form)[0]
    except sources.Offline as e:
        problems.append(str(e))
        return None


def _is_mospi(b):
    return b.lstrip()[:1] == b"{"


def fetch_mospi(c):
    """The four MoSPI series (two calls each: the current base year and the one before)."""
    out, problems = [], []
    for key, (product, queries) in MOSPI_SERIES.items():
        parts = []
        for base, q in queries:
            data = _get(c, MOSPI + q, DATA_AGE, problems, _is_mospi)
            try:
                parts.append((base, mospi_points(key, data) if data else {}))
            except ValueError:
                problems.append(f"MoSPI sent something unexpected for {ABOUT[key][0]} (base {base}).")
        pts, bases = splice(parts)
        if not pts:
            problems.append(f"{ABOUT[key][0]}: MoSPI had no figures just now.")
            continue
        out.append(series(key, pts, WHAT[key], "MoSPI", link=PORTAL.format(product), bases=bases))
    return out, problems


def older_editions(c, book, newest, start, problems):
    """Earlier handbook editions' 10-year month ends, newest first, back to `start`: [(edition, points)]. An edition
    prints about three years, so the next one asked for is the one published in the year the history now starts
    (the 2022-23 edition came out in 2023). Editions never change: each is fetched once and kept for good."""
    out, ed, first, failed = [], handbook_tables(book).get("edition"), newest[0]["date"], []
    for _ in range(6):  # ponytail: six editions at most, about eighteen years
        form = year_form(book, int(first[:4]))
        if first <= start or not ed or not form:
            break
        listing = _get(c, HANDBOOK, None, failed, lambda b, ed=ed: (handbook_tables(b).get("edition") or ed) < ed, form)
        url = handbook_tables(listing).get("yields") if listing else None
        page = _get(c, url, None, failed, lambda b: b"Table" in b) if url else None
        pts = ten_year(page) if page else []
        if not pts or pts[0]["date"] >= first:  # nothing older: stop rather than ask again
            break
        ed, first = handbook_tables(listing)["edition"], pts[0]["date"]
        out.append((ed, pts))
    if failed:
        problems.append(f"RBI's older Handbook editions couldn't all be read just now, so the 10-year yield goes back only to {_label(first, 'monthly')}.")
    return out


def fetch_rbi(c, today=None):
    """The repo rate and the 10-year yield: today's from RBI's home page, the history from its handbook."""
    today, problems = today or date.today(), []
    home = _get(c, RBI_HOME, HOME_AGE, problems, lambda b: b"Current" in b)
    now = home_rates(home) if home else {"repo": None, "gsec": None}
    book = _get(c, HANDBOOK, BOOK_AGE, problems, lambda b: b"Handbook" in b)
    pages = handbook_tables(book) if book else {}
    edition = pages.pop("edition", None)
    got = {k: _get(c, url, BOOK_AGE, problems, lambda b: b"Table" in b) for k, url in pages.items()}
    cite = "RBI, Handbook of Statistics on the Indian Economy" + (f" {edition}" if edition else "") + ", {}"
    out = []

    changes = repo_changes(got["rates"]) if got.get("rates") else []
    pts = month_ends(changes, today)
    since = changes[-1][0] if changes else None
    if now["repo"] is not None:
        latest = {"date": today.isoformat(), "value": now["repo"], "period": f"In force on {today.day} {calendar.month_abbr[today.month]} {today.year}"}
        if changes and changes[-1][1] == now["repo"]:
            latest["since"] = since.isoformat()
        elif pts:  # changed since the handbook went to press: today's rate ends the line (the day it changed isn't printed)
            pts.append({"date": today.isoformat(), "value": now["repo"]})
        release = "RBI home page, Current Rates" + (f"; changes from {cite.format(_title(got['rates']))}" if changes else "")
    elif changes:
        latest = {"date": since.isoformat(), "value": changes[-1][1], "period": f"Since {since.day} {calendar.month_abbr[since.month]} {since.year}", "since": since.isoformat()}
        release = cite.format(_title(got["rates"]))
    else:
        latest = None
    if latest:
        out.append(series("repo", pts, "Policy repo rate", "RBI", cite=release, latest=latest))
    else:
        problems.append("RBI's repo rate couldn't be read just now.")

    pts = ten_year(got["yields"]) if got.get("yields") else []
    older = older_editions(c, book, pts, date(today.year - YEARS, today.month, 1).isoformat(), problems) if pts else []
    if older:  # a later edition wins where two overlap (it may revise the last decimal)
        pts = splice([(e, {date.fromisoformat(p["date"]): p["value"] for p in ps}) for e, ps in [(edition, pts)] + older])[0]
    g = now["gsec"]
    if g and (not pts or g["date"] > pts[-1]["date"]):
        pts.append({"date": g["date"], "value": g["yield"]})
    if pts:
        d = date.fromisoformat(pts[-1]["date"])
        latest = {**pts[-1], "period": f"{d.day} {calendar.month_abbr[d.month]} {d.year}"}
        parts = ([f"RBI home page, Current Rates: {g['bond']}, the government bond closest to ten years from maturity"] if g else []) + \
                ([f"month ends from {cite.format(_title(got['yields']))} (10 years to maturity)"
                  + (f", and the same table in the {', '.join(e for e, _ in older)} editions" if older else "")] if got.get("yields") else [])
        out.append(series("gsec10", pts, "Yield on a 10-year Government of India bond", "RBI", cite="; ".join(parts), latest=latest))
    else:
        problems.append("RBI's 10-year government bond yield couldn't be read just now.")
    return out, problems


def fetch(c, today=None):
    """Everything on the Economy page: {series: [...], problems, fetched}. MoSPI and RBI are asked side by side
    (the client keeps one request a second per site); a source that fails leaves its series out with the reason."""
    with ThreadPoolExecutor(2) as pool:
        m, r = pool.submit(fetch_mospi, c), pool.submit(fetch_rbi, c, today)
        (ms, mp), (rs, rp) = m.result(), r.result()
    order = list(ABOUT)
    return {"series": sorted(ms + rs, key=lambda s: order.index(s["key"])), "problems": list(dict.fromkeys(mp + rp)),
            "fetched": datetime.now().isoformat(timespec="seconds")}
