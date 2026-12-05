"""What the exchanges and regulators publish today, for the companies you cover: the exchanges' announcement feeds
(NSE's RSS, BSE's XML), NSE's per-topic feeds (results, annual reports, board meetings, corporate actions and more),
NSE's daily bulk and block deal files, and SEBI's and RBI's press-release feeds. Only files
and feeds published for download or syndication: on the hosted site too (sources.SITE_API). Each item keeps its link
to the original; nothing is kept beyond the client's short cache, so no archive of exchange data builds up.

Not read: newspapers' and Google News' feeds (no licence to show them in an app), PIB (its feed answers in Hindi)."""
import csv
import io
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from backend import ratings, sources

NSE_ARCHIVE = "https://nsearchives.nseindia.in"
NSE_RSS = NSE_ARCHIVE + "/content/RSS/Online_announcements.xml"
DEALS = {"bulk": NSE_ARCHIVE + "/content/equities/bulk.csv", "block": NSE_ARCHIVE + "/content/equities/block.csv"}
BSE_RSS = "https://www.bseindia.com/data/xml/announcements.xml"
# NSE's own feeds of insider-trade (PIT), takeover-limit (SAST Regulation 29) and pledge (SAST Regulation 31) filings:
# most of these never reach the announcements feed above
DISCLOSURES = {"pit": NSE_ARCHIVE + "/content/RSS/InsiderTrading.xml", "sast": NSE_ARCHIVE + "/content/RSS/Sast_Regulation29.xml",
               "pledge": NSE_ARCHIVE + "/content/RSS/Sast_Regulation31.xml"}
# NSE's per-topic feeds (listed on nseindia.in/static/rss-feed): what each company just filed, by kind. Credit ratings
# and insider, takeover and pledge filings come from the feeds above
TOPICS = {t: f"{NSE_ARCHIVE}/content/RSS/{f}.xml" for t, f in (
    ("results", "Financial_Results"), ("annual_report", "Annual_Reports"), ("board_meeting", "Board_Meetings"),
    ("corporate_action", "Corporate_action"), ("shareholding", "Shareholding_Pattern"), ("voting", "Voting_Results"),
    ("related_party", "Related_Party_Trans"), ("buyback", "Daily_Buyback"), ("deviation", "Statement_Of_Deviation"),
    ("pledge_reason", "Sast_ReasonForEncumbrance"), ("integrated", "Integrated_Filing_Financials"))}
# "integrated": results in SEBI's combined format (integrated filing), each item linked to its XBRL file, which the app
# reads to update a model. A browser sends that link back, so results_xbrl lets through only these files
XBRL_HOSTS = frozenset({"nsearchives.nseindia.in", "nsearchives.nseindia.com"})
XBRL_PATH = re.compile(r"/corporate/xbrl/[A-Za-z0-9_-]{1,150}\.xml")
BASIS_LOOKUPS = 8  # integrated filings one call labels group or company only (the feed holds the last day or two)
RECENT_DAYS = 30 # some topic feeds stopped updating long ago: older items there aren't news
REGULATORS = {"SEBI": "https://www.sebi.gov.in/sebirss.xml", "RBI": "https://www.rbi.org.in/pressreleases_rss.xml"}
REG_HOSTS = frozenset({"www.sebi.gov.in", "www.rbi.org.in"})
FEED_AGE = 15 * 60  # seconds a feed stays fresh: the exchanges' own feeds say 5 to 60 minutes
NSE_DEALS_PAGE = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"  # their history, linked out


def _name(s):
    """A company name for matching: lower case, no "Limited"/"Ltd", punctuation or spaces."""
    s = re.sub(r"\b(limited|ltd|the)\b\.?", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def _when(s, *fmts):
    s = (s or "").strip()
    for f in fmts:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def _root(data):
    return ET.fromstring(data.lstrip(b"\xef\xbb\xbf").strip())


def _items(data):
    """RSS <item>s as dicts of their child elements' text."""
    return [{c.tag: (c.text or "").strip() for c in it} for it in _root(data).iter("item")]


def _symbol(link):
    """The NSE symbol a filing's file name starts with (REDTAPE_03122026105558_NSE.pdf), or that an annual report's
    carries (AR_32268_VIKASECO_2025_2026_...pdf). Files under /xbrl/ are named by their kind (RPT_1723713_...), not by
    the company."""
    if "/xbrl/" in link:
        return None
    f = urllib.parse.urlsplit(link).path.rsplit("/", 1)[-1]
    m = re.match(r"(?:SME_)?AR_\d+_([A-Z0-9&-]{1,20})_\d{4}_\d{4}", f) or re.match(r"([A-Z0-9&-]{1,20})_\d{8}", f)
    return m.group(1) if m else None


NSE_TIMES = ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y %H:%M.%S", "%Y-%m-%d %H:%M:%S")  # the layouts NSE's feeds use


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html or "").split())


def nse_announcements(data):
    """NSE's announcements RSS -> [{company, symbol, subject, text, link, published, exchange}]. The title is the
    company; the symbol, when the link is a filing PDF, starts its file name (REDTAPE_03122026105558_NSE.pdf)."""
    out = []
    for it in _items(data):
        link, desc = it.get("link", ""), it.get("description", "")
        m = re.match(r"([A-Z0-9&-]{1,20})_\d{8}", urllib.parse.urlsplit(link).path.rsplit("/", 1)[-1])
        subject = desc.split("|SUBJECT:", 1)[1].strip() if "|SUBJECT:" in desc else ""
        out.append({"company": it.get("title", ""), "symbol": m.group(1) if m else None, "subject": subject,
                    "text": desc.split("|SUBJECT:", 1)[0].strip(), "link": link, "exchange": "NSE",
                    "published": (d.isoformat() if (d := _when(it.get("pubDate"), "%d-%b-%Y %H:%M:%S")) else None)})
    return out


WHO = {"pit": "Filed by", "sast": "Acquirer", "pledge": "Promoter"}  # the feeds' shouted labels, in plain words


def nse_disclosures(data, kind):
    """One of NSE's DISCLOSURES feeds -> announcements as nse_announcements gives them, with kinds: [kind]. The title is
    the company, the description the person ("NAME OF PROMOTER(S) OR PACS WITH HIM : ..."), the link a filing zip whose
    name may start with the symbol (EMAMILTD_11262026115342.zip)."""
    out = []
    for it in _items(data):
        link = it.get("link", "")
        d = _when(it.get("pubDate"), *NSE_TIMES)
        out.append({"company": it.get("title", ""), "symbol": _symbol(link), "subject": "",
                    "text": f"{WHO[kind]}: {who}" if (who := re.sub(r"^[^:]*:\s*", "", it.get("description", ""))) else "",
                    "link": link, "exchange": "NSE", "published": d.isoformat() if d else None, "kinds": [kind]})
    return out


BARE = {"RELATING TO", "AUDITED/UNAUDITED", "CONSOLIDATED/NON-CONSOLIDATED", "PURPOSE", "SUBJECT"}  # the value says it all
SKIP = {"SERIES", "FACE VALUE", "CUMULATIVE/NON-CUMULATIVE", "IND AS/ NON IND AS", "PERIOD", "AS ON DATE",
        "BOOK CLOSURE START DATE", "BOOK CLOSURE END DATE"}  # codes, or a date said again elsewhere


def _detail(desc):
    """A topic feed's "KEY:value |KEY : value" description in short words: "First Quarter · Unaudited · Period ended
    30-Jun-2024"."""
    out = []
    for part in desc.split("|"):
        k, _, v = part.partition(":")
        k, v = " ".join(k.split()).upper(), v.strip()
        if v and v != "-" and k not in SKIP:
            out.append(v if k in BARE else f"Promoter: {v}" if "PROMOTER" in k else f"{k.capitalize()} {v}")
    return " · ".join(out)


def nse_topic(data, topic):
    """One of NSE's TOPICS feeds -> [{topic, company, symbol, text, link, published, exchange}]. The title is the
    company, sometimes with more after " - " ("... Limited - Ex-Date: 09-Dec-2026"); the description "KEY : value"
    parts, or plain values whose first names the feed ("Integrated Filing- Financials|Revision|EPS Discrepancy": the
    rest is kept, "Revision · EPS Discrepancy"); the link the filing, or empty (then the feed's own page on NSE); pubDate in one of NSE_TIMES, or empty
    (then the date and time in the file name, ..._04122026192542.pdf)."""
    home = (_root(data).findtext("channel/link") or "").strip()
    out = []
    for it in _items(data):
        title, link = " ".join(it.get("title", "").split()), it.get("link", "")
        m = re.match(r"(.*?)\s+-\s+(\w[\w -]*:.*)$", title)  # "Company - Ex-Date: 09-Dec-2026"
        d = _when(it.get("pubDate"), *NSE_TIMES) or ((s := re.search(r"_(\d{14})[_.]", link)) and _when(s.group(1), "%d%m%Y%H%M%S"))
        desc = it.get("description", "")
        what = _detail(desc) if ":" in desc else " · ".join(p.strip() for p in desc.split("|")[1:] if p.strip())
        out.append({"topic": topic, "company": m.group(1) if m else title, "symbol": _symbol(link), "exchange": "NSE",
                    "text": " · ".join(x for x in (m and _detail(m.group(2)), what) if x),
                    "link": link or home, "published": d.isoformat() if d else None})
    return out


def results_xbrl(url):
    """A results XBRL link from the integrated-filing feed, checked before anything is fetched (a browser sends it):
    https, NSE's archive host, one file under /corporate/xbrl/, nothing more (no port, login, query or odd
    characters). -> the link to fetch, or ValueError."""
    u = urllib.parse.urlsplit((url or "").strip())
    try:
        port = u.port
    except ValueError:  # a port that isn't a number
        port = -1
    if (u.scheme != "https" or u.hostname not in XBRL_HOSTS or port is not None or "@" in u.netloc
            or u.query or u.fragment or not XBRL_PATH.fullmatch(u.path)):
        raise ValueError("Only a results file on NSE's archive (https://nsearchives.nseindia.in/corporate/xbrl/…xml) "
                         "can be read this way.")
    return f"https://{u.hostname}{u.path}"


# The feed lists a company's group (consolidated) and company-only (standalone) results alike, and says nothing of
# which is which. The file says it in one fact that comes after its list of periods, 15 to 75 KB in. So only the
# start of the file is read, a part at a time (the .in archive host answers a Range request; the .com one sends it all).
BASIS_PART, BASIS_PARTS = 64 << 10, 4
BASIS_FACT = re.compile(rb"NatureOfReportStandaloneConsolidated[^>]*>\s*([A-Za-z -]+)<")
_BASIS = {}  # link -> True (consolidated) or False (standalone): a filed document never changes


def basis(c, url):
    """Is this integrated filing group (consolidated, True) or company only (standalone, False)? None when it can't be
    told. Read from the client's cached copy of the whole file when there is one, else from the start of the file
    with ranged requests through the polite client; remembered for good."""
    if url in _BASIS:
        return _BASIS[url]
    try:
        url = results_xbrl(url)
    except ValueError:
        return None
    p, data = c.path(url), b""
    if p.is_file():
        data = p.read_bytes()
    else:
        part = url.replace("nsearchives.nseindia.com/", "nsearchives.nseindia.in/")
        for i in range(BASIS_PARTS):
            meta = {}
            try:
                got = c.fetch(part, sources.MAX_XBRL, headers={"Range": f"bytes={i * BASIS_PART}-{(i + 1) * BASIS_PART - 1}"}, meta=meta)
            except sources.Offline:
                return None  # not remembered: asked again next time
            r = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", meta.get("range") or "")
            if r and int(r[1]) != len(data):
                return None  # not the part asked for
            data += got
            if not r or BASIS_FACT.search(data) or len(data) >= int(r[2]):
                break  # the whole file came (no Content-Range), the fact is in, or the file ended
    m = BASIS_FACT.search(data)
    if len(_BASIS) > 5000:  # ponytail: forget everything now and then rather than track ages
        _BASIS.clear()
    _BASIS[url] = v = (not m[1].strip().lower().startswith((b"standalone", b"non"))) if m else None
    return v


def results_of(nse, company):
    """The integrated-filing feed's items for one covered company ({symbol, name, code?}), newest first, the first
    BASIS_LOOKUPS with `consolidated` (basis), and the reason when the feed couldn't be read (else None)."""
    ours, _ = matcher([company])
    got, why = _get(nse, TOPICS["integrated"], nse_topic, "integrated")
    items = sorted((a for a in got if ours(a)), key=lambda a: a["published"] or "", reverse=True)
    for a in items[:BASIS_LOOKUPS]:
        a["consolidated"] = basis(nse, a["link"])
    return items, why


def bse_announcements(data):
    """BSE's announcements XML -> the same shape; its title is "Company (scripcode)"."""
    out = []
    for it in _items(data):
        title = it.get("title", "")
        m = re.match(r"(.*?)\s*\((\d{6})\)\s*$", title)
        out.append({"company": m.group(1) if m else title, "symbol": None, "code": m.group(2) if m else it.get("scripcode"),
                    "subject": "", "text": _text(it.get("description")), "link": it.get("link", ""), "exchange": "BSE",
                    "published": (d.isoformat() if (d := _when(it.get("pubDate"), "%d-%b-%Y %H:%M:%S", "%a, %d %b %Y %H:%M:%S %z", "%d %b %Y %H:%M:%S",
                                                                "%a, %d %b %Y %H:%M:%S GMT")) else None)})
    return out


def deals(data, kind):
    """NSE's daily bulk.csv / block.csv -> [{kind, date, symbol, company, client, side, quantity, price}]."""
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig", "replace")))
    out = []
    for r in rows:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        try:
            qty, price = float(r["Quantity Traded"].replace(",", "")), float(r["Trade Price / Wght. Avg. Price"].replace(",", ""))
        except (KeyError, ValueError):
            continue
        d = _when(r.get("Date"), "%d-%b-%Y")
        out.append({"kind": kind, "date": d.date().isoformat() if d else None, "symbol": r.get("Symbol"),
                    "company": r.get("Security Name"), "client": r.get("Client Name"), "side": r.get("Buy/Sell", "").title(),
                    "quantity": qty, "price": price, "value_cr": round(qty * price / 1e7, 2)})
    return out


def regulator_news(data, source):
    """SEBI's or RBI's press-release feed -> [{source, title, link, published}]; RBI's descriptions are tables."""
    out = []
    for it in _items(data):
        d = _when(re.sub(r"\s*\+\d{4}$", "", it.get("pubDate", "")), "%d %b, %Y", "%d %b %Y %H:%M:%S", "%a, %d %b %Y %H:%M:%S")
        out.append({"source": source, "title": _text(it.get("title")), "link": it.get("link", ""),
                    "published": d.isoformat() if d else None})
    return out


def _get(c, url, parse, *args):
    """A feed through the polite client, parsed; [] and the reason when it can't be had."""
    try:
        data, _ = c.get(url, max_age=FEED_AGE)
        return parse(data, *args), None
    except sources.Offline as e:
        return [], str(e)
    except (ET.ParseError, UnicodeDecodeError, csv.Error):
        return [], f"{urllib.parse.urlsplit(url).hostname} sent something that isn't a feed. Try again later."


def matcher(companies):
    """(whose filing is this?, their NSE symbols): the covered company a filing belongs to (None if none), by NSE
    symbol, BSE scrip code or company name."""
    by = {}
    for x in companies:
        for k in (("s", (x.get("symbol") or "").upper()), ("c", str(x.get("code") or "")), ("n", _name(x.get("name")))):
            if k[1]:
                by.setdefault(k, x)

    def ours(a):
        return by.get(("s", (a.get("symbol") or "").upper())) or by.get(("c", str(a.get("code") or ""))) or by.get(("n", _name(a.get("company"))))
    return ours, {k[1] for k in by if k[0] == "s"}


def today(nse, bse, reg, companies, now=None):
    """Today's filings, large deals and regulator news. companies: [{symbol, name, code?}] you cover; a filing or deal
    is theirs by NSE symbol, BSE scrip code or company name. -> {announcements, filings, deals, regulators, problems,
    links}. filings: what NSE's TOPICS feeds list for them from the last RECENT_DAYS days (or undated), newest first,
    each with `of`, the name of the covered company it belongs to."""
    ours, syms = matcher(companies)
    problems = []

    ann = []
    for url, parse, c in ((NSE_RSS, nse_announcements, nse), (BSE_RSS, bse_announcements, bse)):
        got, why = _get(c, url, parse)
        if why:
            problems.append(why)
        ann += [a for a in got if ours(a)]
    since = ((now or datetime.now()) - timedelta(days=RECENT_DAYS)).isoformat()
    filed = {}
    for topic, url in TOPICS.items():  # one after another: the client asks NSE once a second anyway
        got, why = _get(nse, url, nse_topic, topic)
        if why:
            problems.append(why)
        for a in got:  # the feeds repeat some items: each kept once
            if (x := ours(a)) and (a["published"] or since) >= since:
                filed.setdefault((topic, a["company"], a["text"], a["link"], a["published"]), {**a, "of": x.get("name")})
    for a in [a for a in filed.values() if a["topic"] == "integrated"][:BASIS_LOOKUPS]:
        a["consolidated"] = basis(nse, a["link"])
    big = []
    for kind, url in DEALS.items():
        got, why = _get(nse, url, deals, kind)
        if why:
            problems.append(why)
        big += [d for d in got if d["symbol"] and d["symbol"].upper() in syms]
    news = []
    for src, url in REGULATORS.items():
        got, why = _get(reg, url, regulator_news, src)
        if why:
            problems.append(why)
        news += got[:8]
    for a in ann:  # a credit-rating filing is tagged and listed first: an upgrade or downgrade moves the debt's price
        a["rating"] = ratings.is_rating(a["subject"], a["text"])
    ann.sort(key=lambda a: a["published"] or "", reverse=True)
    ann.sort(key=lambda a: not a["rating"])
    news.sort(key=lambda a: a["published"] or "", reverse=True)
    return {"announcements": ann, "filings": sorted(filed.values(), key=lambda a: a["published"] or "", reverse=True), "deals": sorted(big, key=lambda d: -d["value_cr"]), "regulators": news,
            "problems": list(dict.fromkeys(problems)),
            "links": {"deals_history": NSE_DEALS_PAGE, "nse_feed": NSE_RSS, "bse_feed": BSE_RSS}}
