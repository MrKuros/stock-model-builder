"""Mutual fund NAVs by rules (no AI), from the text files AMFI (the Association of Mutual Funds in India) publishes for
investors: today's NAV of every scheme (NAVAll.txt) and its NAV history report (all fund houses, or one, for a date
range). A scheme's NAV (net asset value) is the value of one unit: what the fund owns, less what it owes, divided by
the units out. Returns over 1 month to 5 years come from the NAV on the same day that many months back; the category
median from every scheme of the same category, plan and option on the same days; the benchmark from NSE's published
daily index closes (ind_close_all, nsearchives). Plain dicts; parse(), search() and the maths need no network.

AMFI's terms of use allow its site's data for personal, non-commercial use, without republishing it or storing a
significant part of it. So: only the app on the user's own computer reads it (sources.SITE_API), a few files per
scheme a second apart, each kept a few days at most (prune()); the hosted site doesn't fetch AMFI at all and links
to AMFI's home page (its linking policy allows links to the home page only)."""
import csv
import functools
import io
import json
import math
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from backend import sources
from backend.bands import PERIODS, _back

AMFI = "https://portal.amfiindia.com"
NAV_ALL = AMFI + "/spages/NAVAll.txt"
# frmdt = todt: one day's NAVs; without mf every fund house (~1 MB), with mf one fund house (~30-100 KB)
HISTORY = AMFI + "/DownloadNAVHistoryReport_Po.aspx?{mf}tp={tp}&frmdt={day}&todt={day}"
HOUSES = "https://www.amfiindia.com/net-asset-value/nav-history"  # its fund house list carries the ids (mfId)
HOME = "https://www.amfiindia.com/"  # the only page AMFI's linking policy lets other sites link to
HOSTS = frozenset({"portal.amfiindia.com", "www.amfiindia.com"})
INDEX_DAY = "https://nsearchives.nseindia.in/content/indices/ind_close_all_{:%d%m%Y}.csv"
NAV_AGE, HOUSE_AGE = 4 * 3600, 7 * 24 * 3600  # seconds today's NAV file and the fund house list stay fresh
KEEP = 3 * 24 * 3600  # seconds any AMFI file is kept: a short cache, never a copy of AMFI's data
MAX_FILE = 8 << 20  # all fund houses' NAVs for one day run to about 1.1 MB
TRIES = 4  # weekdays tried back from a date when it was a holiday
YEARS = (1, 3, 5)  # NAV chart spans: one point a month
ISIN = re.compile(r"^INF[A-Z0-9]{9}$")  # mutual fund units' ISINs start INF
NOT_HERE = ("AMFI's terms allow its NAV files for personal use only, so the online app doesn't read them. "
            "Run the app on your computer for NAVs and returns, or look the scheme up on amfiindia.com.")


def _guard():
    if not sources.SITE_API:
        raise sources.NotPublished(NOT_HERE)


def client(cache):
    """AMFI's polite client: one request a second, its own cache folder, no home page first."""
    return sources.Client(cache, HOSTS, None, name="AMFI", api={"Accept": "text/plain, text/html;q=0.9, */*;q=0.8"})


def prune(c, keep=KEEP, now=None):
    """Delete AMFI files kept longer than `keep` seconds: the cache stays a few days of files, never an archive."""
    now = now or time.time()
    for p in c.cache.glob("*.bin") if c.cache.is_dir() else ():
        if now - p.stat().st_mtime > keep:
            p.unlink(missing_ok=True)


# ---------- the files, read ----------

def _is_nav(data):
    return data.lstrip(b"\xef\xbb\xbf")[:11] == b"Scheme Code"


def _col(h):
    """A header cell as a role: 'ISIN Div Payout/ ISIN Growth' -> isin, 'NAV Name' -> name, ..."""
    h = " ".join(h.lower().split())
    for role, pat in (("code", r"^scheme code"), ("isin2", r"reinvest"), ("isin", r"isin"), ("name", r"name"),
                      ("plan", r"^plan"), ("option", r"^option"), ("nav", r"net asset value|^nav$"), ("date", r"^date")):
        if re.search(pat, h):
            return role
    return None


def _plan(plan, name):
    t = f"{plan} {name}".lower()
    return "Direct" if re.search(r"\bdirect\b", t) else "Regular" if re.search(r"\bregular\b|\bretail\b", t) else None


def _option(option, name):
    """Growth (gains stay in the NAV), IDCW (income distribution cum capital withdrawal: payouts taken from the NAV,
    once called dividend) or Bonus; the option column first, else the scheme's name."""
    for t in (option, name):
        t = (t or "").lower()
        if re.search(r"idcw|dividend|income distribution|payout|reinvest", t):
            return "IDCW"
        if "growth" in t:
            return "Growth"
        if "bonus" in t:
            return "Bonus"
    return None


def _section(line):
    """'Open Ended Schemes(Equity Scheme - Large Cap Fund)' -> ('Open Ended', 'Equity Scheme - Large Cap Fund'), else None."""
    m = re.match(r"^(.*?)\s*schemes?\s*\(\s*(.*?)\s*\)\s*$", line, re.I)
    if not m:
        return None
    cat = re.sub(r"\bSchemes\b", "Scheme", " ".join(m.group(2).split()))  # 'Equity Schemes - ...' = 'Equity Scheme - ...'
    return m.group(1).strip().title(), cat


def _day(s):
    try:
        return datetime.strptime(s.strip(), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None


@functools.lru_cache(maxsize=16)
def parse(data):
    """NAVAll.txt or a NAV history report (bytes) -> [{code, name, house, type, category, plan, option, option_text,
    isin, isin_reinvest, nav, date}]. Columns are found by their headers, so the older six-column NAVAll (plan and
    option inside the name) reads too. Section lines between the rows name the scheme type and category, then the
    fund house. A NAV of 0 or text is None. Cached: the same bytes parse once (callers must not change the rows)."""
    lines = data.decode("utf-8-sig", "replace").splitlines()
    if not lines or not _is_nav(lines[0].encode()):
        raise ValueError("This isn't an AMFI NAV file: its first line should start with 'Scheme Code'.")
    cols = {}
    for i, h in enumerate(lines[0].split(";")):
        if (r := _col(h)) and r not in cols:
            cols[r] = i
    if not {"code", "name", "nav", "date"} <= set(cols):
        raise ValueError("This AMFI file has columns this app doesn't know.")
    rows, kind, cat, house = [], None, None, None
    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        if ";" not in line:
            if s := _section(line):
                (kind, cat), house = s, None
            else:
                house = line
            continue
        f = line.split(";")
        g = lambda r: f[cols[r]].strip() if r in cols and cols[r] < len(f) else ""  # noqa: E731
        try:
            nav = float(g("nav"))
        except ValueError:
            nav = None
        name, isin, isin2 = g("name"), g("isin").upper(), g("isin2").upper()
        if not g("code").isdigit() or not name:
            continue
        rows.append({"code": g("code"), "name": name, "house": house, "type": kind, "category": cat,
                     "plan": _plan(g("plan"), name), "option": _option(g("option"), name), "option_text": g("option") or None,
                     "isin": isin if ISIN.match(isin) else None, "isin_reinvest": isin2 if ISIN.match(isin2) else None,
                     "nav": nav if nav and nav > 0 else None, "date": _day(g("date"))})
    return rows


@functools.lru_cache(maxsize=64)
def _navs(data):
    """{code: nav} of one day's history report."""
    return {r["code"]: r["nav"] for r in parse(data) if r["nav"]}


def houses(html):
    """{normalised fund house name: AMFI's fund house id} from the NAV history page's fund house list."""
    text = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
    out = {}
    for mid, name in re.findall(r'mfId\\?"\s*:\s*\\?"(\d+)\\?"\s*,\s*\\?"mfName\\?"\s*:\s*\\?"(.*?)\\?"', text):
        name = re.sub(r"\\+u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), name)
        out[_house(name)] = mid
    return out


def _house(name):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\bmutual\s*fund\b|\bmf\b", "", (name or "").lower()))


def _words(s):
    return re.sub(r"[^a-z0-9& ]", " ", (s or "").lower()).split()


def search(rows, q, limit=25):
    """Schemes matching a name (every word, in the scheme or fund house name), a scheme code or an ISIN: live ones
    first (a NAV in the last fortnight), then Direct before Regular, Growth before IDCW."""
    q = (q or "").strip()
    if not q:
        return []
    if ISIN.match(q.upper()) or q.isdigit():
        hit = [r for r in rows if q.upper() in (r["isin"], r["isin_reinvest"], r["code"])]
    else:
        want = _words(q)
        hit = [r for r in rows if all(w in _words(f"{r['name']} {r['house']}") for w in want)
               or all(any(x.startswith(w) for x in _words(f"{r['name']} {r['house']}")) for w in want)]
    last = max((r["date"] or "" for r in rows), default="")
    fresh = (date.fromisoformat(last) - timedelta(days=14)).isoformat() if last else ""
    hit.sort(key=lambda r: ((r["date"] or "") < fresh, r["plan"] != "Direct", r["option"] != "Growth", r["name"].lower()))
    return hit[:limit]


def _index_day(data):
    """NSE's daily index closes (ind_close_all) -> {lower-case index name: (name, close)}."""
    out = {}
    for r in csv.DictReader(io.StringIO(data.decode("utf-8-sig", "replace"))):
        name = (r.get("Index Name") or "").strip()
        try:
            out[name.lower()] = (name, float(r.get("Closing Index Value") or ""))
        except ValueError:
            continue
    return out


def benchmark(s, names):
    """The NSE index to set beside a scheme: the longest index name its own name carries (an index fund or ETF),
    else by its equity category (large cap: Nifty 100; large & mid: LargeMidcap 250; mid: Midcap 150; small:
    Smallcap 250; any other equity: Nifty 500); None for debt, hybrid and the rest. `names` are lower case."""
    flat = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())  # noqa: E731
    own = flat(s["name"])
    hits = [n for n in names if (f := flat(n)) and re.search(re.escape(f) + r"(?!\d)", own)]
    if hits:
        return max(hits, key=lambda n: len(flat(n)))
    c = (s["category"] or "").lower()
    if "equity scheme" not in c and "elss" not in c:
        return None
    pick = ("nifty largemidcap 250" if "large & mid" in c else "nifty 100" if "large cap" in c
            else "nifty midcap 150" if "mid cap" in c else "nifty smallcap 250" if "small cap" in c else "nifty 500")
    return pick if pick in names else None


# ---------- the maths (no network) ----------

def change(a, b, days):
    """(return, annualised): the simple return under a year, else CAGR (compound annual growth rate: the steady yearly
    rate that turns a into b over that time)."""
    if not a or not b:
        return None, False
    if days < 360:
        return b / a - 1, False
    return (b / a) ** (365 / days) - 1, True


def risk(dates, navs, months):
    """From monthly NAV points (oldest first; months[i] = months before the last point): volatility (the yearly
    standard deviation of the monthly returns: how much the NAV swings), the largest fall from a peak (max drawdown,
    with its peak and trough dates) and every rolling 1-year return (each point against the one 12 months before)."""
    pts = [(d, v, k) for d, v, k in zip(dates, navs, months) if v]
    out = {"volatility": None, "drawdown": None, "rolling": []}
    if len(pts) >= 7:
        logs = [math.log(b[1] / a[1]) for a, b in zip(pts, pts[1:])]
        out["volatility"] = statistics.stdev(logs) * math.sqrt(12)
    if len(pts) >= 2:
        peak, worst = pts[0], (0.0, None, None)
        for p in pts:
            if p[1] > peak[1]:
                peak = p
            if p[1] / peak[1] - 1 < worst[0]:
                worst = (p[1] / peak[1] - 1, peak[0], p[0])
        out["drawdown"] = {"depth": worst[0], "peak": worst[1], "trough": worst[2]}
    by = {k: v for _, v, k in pts}
    out["rolling"] = [{"date": d, "ret": v / by[k + 12] - 1} for d, v, k in pts if k + 12 in by]
    return out


def _median_rank(own, others):
    xs = sorted(x for x in others if x is not None)
    if not xs:
        return None, 0, None
    rank = 1 + sum(x > own for x in xs) if own is not None else None
    return statistics.median(xs), len(xs), rank


# ---------- fetching (the local app only) ----------

def _weekday(d):
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _file(c, url, d):
    """One AMFI file: today's or the last few days' kept a few hours (NAVs come in late), older days as long as kept."""
    fresh = (date.today() - d).days < 4
    return c.get(url, NAV_AGE if fresh else None, limit=MAX_FILE, check=_is_nav)[0]


def day(c, d, tp=1, mf=None):
    """{code: nav} on day d: every fund house (mf None) or one."""
    return _navs(_file(c, HISTORY.format(mf=f"mf={mf}&" if mf else "", tp=tp, day=f"{d:%d-%b-%Y}"), d))


def on_or_before(c, code, open_, target, tp=1, mf=None):
    """(date, nav) of a scheme on the last weekday on or before target. Equity schemes have no NAV on a market
    holiday (liquid funds do): a day when none of `open_` (equity schemes' codes) has one was a holiday, so the day
    before is tried, up to TRIES days. A working day without the scheme's NAV: it didn't exist yet."""
    d = _weekday(target)
    for _ in range(TRIES):
        navs = day(c, d, tp, mf)
        if code in navs:
            return d.isoformat(), navs[code]
        if any(p in navs for p in open_):
            return None
        d = _weekday(d - timedelta(days=1))
    return None


def _tp(s):
    return 2 if (s["type"] or "").startswith("Close") else 3 if (s["type"] or "").startswith("Interval") else 1


def _index_file(nse, target):
    """(date, closes) from NSE's daily index file on the last trading day on or before target (none on holidays)."""
    d = _weekday(target)
    for _ in range(TRIES):
        try:
            return d.isoformat(), _index_day(nse.get(INDEX_DAY.format(d), None, limit=1 << 20)[0])
        except sources.NotFound:
            d = _weekday(d - timedelta(days=1))
    return None, {}


def _bench(nse, s, end, months):
    """The scheme's benchmark index (its name as NSE writes it) and a job reading its close `k` months back for each
    k in months, in a second thread: NSE is another site, read at its own one-a-second pace beside AMFI."""
    if nse is None:
        return None, None
    try:
        names = _index_file(nse, end)[1]
    except sources.Offline:
        return None, None
    key = benchmark(s, set(names))
    if not key:
        return None, None

    def closes():
        out = {}
        for k in months:
            d, got = _index_file(nse, _back(end, k))
            out[k] = (d, got[key][1]) if key in got else None
        return out
    pool = ThreadPoolExecutor(1)
    job = pool.submit(closes)
    pool.shutdown(wait=False)  # the job runs on; result() waits for it
    return names[key][0], job


def _closes(job):
    try:
        return job.result() if job else {}
    except sources.Offline:
        return {}


def _equity(rows, s, house=False):
    """Codes of the equity schemes alive beside s (every fund house's, or its own): one with a NAV marks a working day."""
    return [r["code"] for r in rows if (r["category"] or "").startswith("Equity") and r["date"] == s["date"]
            and (not house or r["house"] == s["house"])]


def _same(r, s):
    """Peers for the category median: same category, plan and option, a NAV in the last fortnight."""
    return (r["category"] == s["category"] and r["plan"] == s["plan"] and r["option"] == s["option"] and r["nav"]
            and r["date"] and s["date"] and r["date"] >= (date.fromisoformat(s["date"]) - timedelta(days=14)).isoformat())


def today_rows(c):
    """Today's NAV of every scheme (NAVAll.txt, kept four hours) and the file's age in seconds."""
    _guard()
    prune(c)
    data, age = c.get(NAV_ALL, NAV_AGE, limit=MAX_FILE, check=_is_nav)
    return parse(data), age


def house_id(c, s):
    """AMFI's id for the scheme's fund house (from its NAV history page, kept a week), or None."""
    data, _ = c.get(HOUSES, HOUSE_AGE, limit=4 << 20, check=lambda b: b"mfId" in b)
    return houses(data).get(_house(s["house"]))


def _launch(c, s, open_, after, before):
    """The scheme's first NAV between `after` (a working day it had none) and `before` (its earliest NAV found),
    by halving the gap on its fund house's daily files (about a dozen small files for five years)."""
    mf = house_id(c, s)
    if not mf:
        return None
    lo, hi = date.fromisoformat(after), date.fromisoformat(before[0])
    first = before
    for _ in range(12):
        if (hi - lo).days <= 1:
            break
        mid = lo + (hi - lo) / 2
        got = on_or_before(c, s["code"], open_, mid, _tp(s), mf)
        if got and got[0] > lo.isoformat():
            first, hi = got, date.fromisoformat(got[0])
        else:
            lo = mid
    return first


def returns(c, rows, code, nse=None):
    """One scheme: its details, NAV, returns over 1M-5Y (CAGR from 1 year) beside its benchmark index and its
    category median and rank, and since launch when it launched within five years. Reads every fund house's NAVs on
    the six start days (one file a day for all schemes, so the median costs nothing more)."""
    _guard()
    s = next((r for r in rows if r["code"] == code), None)
    if s is None:
        raise sources.NotFound(f"AMFI's NAV file has no scheme with code {code}.")
    if not (s["nav"] and s["date"]):
        return {**s, "returns": [], "since_launch": None, "benchmark": None, "error": "AMFI has no current NAV for this scheme."}
    end, tp = date.fromisoformat(s["date"]), _tp(s)
    same = [r for r in rows if _same(r, s) and r["code"] != code]
    error = None
    bench, job = _bench(nse, s, end, [0] + [m for _, m in PERIODS])
    out, earliest, missing = [], None, None
    for label, months in PERIODS:
        target = _back(end, months)
        try:
            got = on_or_before(c, code, _equity(rows, s), target, tp)
            navs = day(c, date.fromisoformat(got[0]), tp) if got else {}
        except sources.Offline as e:
            error = str(e)
            break
        row = {"period": label, "months": months, "from": got and got[0], "start_nav": got and got[1],
               "ret": None, "annualised": months >= 12, "index_ret": None, "median": None, "peers": 0, "rank": None}
        if got:
            earliest = got
            days = (end - date.fromisoformat(got[0])).days
            row["ret"], row["annualised"] = change(got[1], s["nav"], days)
            mine = [change(navs.get(r["code"]), r["nav"], days)[0] for r in same]
            row["median"], row["peers"], row["rank"] = _median_rank(row["ret"], mine)
        elif missing is None:
            missing = target.isoformat()
        out.append(row)
    idx = _closes(job)
    if now := idx.get(0):
        for row in out:
            then = idx.get(row["months"])
            if then and row["ret"] is not None:
                row["index_ret"] = change(then[1], now[1], (date.fromisoformat(now[0]) - date.fromisoformat(then[0])).days)[0]
    since = None
    if earliest and missing and not error:
        try:
            first = _launch(c, s, _equity(rows, s, house=True), missing, earliest)
        except sources.Offline as e:
            first, error = None, str(e)
        if first:
            r, ann = change(first[1], s["nav"], (end - date.fromisoformat(first[0])).days)
            since = {"date": first[0], "nav": first[1], "ret": r, "annualised": ann}
    return {**s, "returns": out, "since_launch": since, "benchmark": bench, "error": error,
            "peers_note": f"{len(same) + 1} schemes in this category with the same plan and option"}


def series(c, rows, code, years=1, nse=None):
    """Monthly NAV points over 1, 3 or 5 years (its fund house's daily files, one a month), the benchmark index on
    the same days, and the risk numbers from them."""
    _guard()
    s = next((r for r in rows if r["code"] == code), None)
    if s is None or not s["date"]:
        raise sources.NotFound(f"AMFI's NAV file has no current NAV for scheme {code}.")
    mf = house_id(c, s)
    if not mf:
        raise sources.Offline(f"AMFI's NAV history page doesn't list {s['house']}.")
    end, tp = date.fromisoformat(s["date"]), _tp(s)
    open_ = _equity(rows, s, house=True)
    months = range(12 * years, 0, -1)
    bench, job = _bench(nse, s, end, [*months, 0])
    pts, error = [], None
    for k in months:
        try:
            got = on_or_before(c, code, open_, _back(end, k), tp, mf)
        except sources.Offline as e:
            error = str(e)
            break
        pts.append((k, got))
    pts.append((0, (s["date"], s["nav"])))
    idx = _closes(job)
    pts = [(k, g) for k, g in pts if g]
    dates, navs, ks = [g[0] for _, g in pts], [g[1] for _, g in pts], [k for k, _ in pts]
    index = [(idx.get(k) or (None, None))[1] for k in ks]
    return {"code": code, "years": years, "dates": dates, "nav": navs, "index": index, "benchmark": bench,
            **risk(dates, navs, ks), "error": error}


if __name__ == "__main__":  # a live look at one scheme (the network): python -m backend.mfnav 'parag parikh flexi'
    import sys
    import tempfile
    from pathlib import Path
    tmp = Path(tempfile.gettempdir()) / "mfnav-check"
    c = client(tmp / "amfi")
    rows, _ = today_rows(c)
    hits = search(rows, " ".join(sys.argv[1:]) or "parag parikh flexi cap")
    print(json.dumps(hits[:3], indent=1))
    if hits:
        nse = sources.Client(tmp / "nse")
        print(json.dumps(returns(c, rows, hits[0]["code"], nse), indent=1))
