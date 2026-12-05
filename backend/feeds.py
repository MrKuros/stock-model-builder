"""What the exchanges and regulators publish today, for the companies you cover: the exchanges' announcement feeds
(NSE's RSS, BSE's XML), NSE's daily bulk and block deal files, and SEBI's and RBI's press-release feeds. Only files
and feeds published for download or syndication: on the hosted site too (sources.SITE_API). Each item keeps its link
to the original; nothing is kept beyond the client's short cache, so no archive of exchange data builds up.

Not read: newspapers' and Google News' feeds (no licence to show them in an app), PIB (its feed answers in Hindi)."""
import csv
import io
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime

from backend import ratings, sources

NSE_ARCHIVE = "https://nsearchives.nseindia.in"
NSE_RSS = NSE_ARCHIVE + "/content/RSS/Online_announcements.xml"
DEALS = {"bulk": NSE_ARCHIVE + "/content/equities/bulk.csv", "block": NSE_ARCHIVE + "/content/equities/block.csv"}
BSE_RSS = "https://www.bseindia.com/data/xml/announcements.xml"
# NSE's own feeds of insider-trade (PIT), takeover-limit (SAST Regulation 29) and pledge (SAST Regulation 31) filings:
# most of these never reach the announcements feed above
DISCLOSURES = {"pit": NSE_ARCHIVE + "/content/RSS/InsiderTrading.xml", "sast": NSE_ARCHIVE + "/content/RSS/Sast_Regulation29.xml",
               "pledge": NSE_ARCHIVE + "/content/RSS/Sast_Regulation31.xml"}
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


def _items(data):
    """RSS <item>s as dicts of their child elements' text."""
    root = ET.fromstring(data.lstrip(b"\xef\xbb\xbf").strip())
    return [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]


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
        m = re.match(r"([A-Z0-9&-]{1,20})_\d{8}", urllib.parse.urlsplit(link).path.rsplit("/", 1)[-1])
        d = _when(it.get("pubDate"), "%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M")
        out.append({"company": it.get("title", ""), "symbol": m.group(1) if m else None, "subject": "",
                    "text": f"{WHO[kind]}: {who}" if (who := re.sub(r"^[^:]*:\s*", "", it.get("description", ""))) else "",
                    "link": link, "exchange": "NSE", "published": d.isoformat() if d else None, "kinds": [kind]})
    return out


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
    """(is this filing one of theirs?, their NSE symbols): by NSE symbol, BSE scrip code or company name."""
    syms = {(x.get("symbol") or "").upper() for x in companies} - {""}
    codes = {str(x.get("code")) for x in companies if x.get("code")}
    names = {_name(x.get("name")) for x in companies} - {""}

    def ours(a):
        return bool((a.get("symbol") and a["symbol"].upper() in syms) or (a.get("code") and a["code"] in codes) or _name(a.get("company")) in names)
    return ours, syms


def today(nse, bse, reg, companies):
    """Today's filings, large deals and regulator news. companies: [{symbol, name, code?}] you cover; a filing or deal
    is theirs by NSE symbol, BSE scrip code or company name. -> {announcements, deals, regulators, problems, links}."""
    ours, syms = matcher(companies)
    problems = []

    ann = []
    for url, parse, c in ((NSE_RSS, nse_announcements, nse), (BSE_RSS, bse_announcements, bse)):
        got, why = _get(c, url, parse)
        if why:
            problems.append(why)
        ann += [a for a in got if ours(a)]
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
    return {"announcements": ann, "deals": sorted(big, key=lambda d: -d["value_cr"]), "regulators": news,
            "problems": list(dict.fromkeys(problems)),
            "links": {"deals_history": NSE_DEALS_PAGE, "nse_feed": NSE_RSS, "bse_feed": BSE_RSS}}
