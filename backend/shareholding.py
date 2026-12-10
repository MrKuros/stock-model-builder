"""Shareholding pattern by rules (no AI): NSE's list of quarterly filings (promoter and public %, each filing's XBRL)
and each quarter's shareholding XBRL read into categories (promoter, FPI, mutual funds, ...), named holders above 1%
and promoter pledge, then three fixed rules. Plain dicts; parse() and rules() need no network.

The XBRL (SEBI's format, BSE's in-bse-shp taxonomy) puts each category in a context with one CategoryOfShareholdersAxis
member, and each named holder in a context on a DetailsOf...SharesHeldBy<category>Axis (numbers in the instant context,
name in a duration twin). Taxonomies 2019, 2022 and 2025 are read alike: members are matched by name, and every %
is the holding's NumberOfShares over the ShareholdingPatternMember total, so the 2025 file's fractions (0.7177) and
the earlier files' percentages (71.77) come out the same."""
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

from backend import sources
from backend.model import _local

LIST = sources.NSE + "/api/corporate-share-holdings-master?index=equities&symbol={}"
QUARTERS = 8  # filings read by default (two years); more on request ("Load all quarters")
BUDGET = 40  # seconds of downloading per request: the hosted function stops at 60; what was fetched stays cached
MAX_FILES = 8  # shareholding XBRL files read from one upload
PROMOTER_DROP, INSTITUTION_DROP = 2.0, 3.0  # percentage points over four quarters (the rules below)

# key, label, what it holds (the page shows these words)
CATEGORIES = [
    ("promoter", "Promoter & promoter group", "Promoters and their promoter group, Indian and foreign"),
    ("fpi", "FPIs", "Foreign portfolio investors, category I and II"),
    ("mf", "Mutual funds", "Mutual funds and UTI"),
    ("insurance", "Insurance companies", "Insurance companies, LIC among them"),
    ("banks", "Banks & FIs", "Banks and other financial institutions"),
    ("other_dii", "Other DIIs", "AIFs, provident and pension funds, venture capital funds, NBFCs, domestic sovereign "
                                "wealth funds and other domestic institutions"),
    ("retail", "Retail", "Resident individuals, holding up to and above Rs 2 lakh of nominal share capital"),
    ("corporate", "Corporate bodies", "Bodies corporate outside the promoter group"),
    ("others", "Others", "The rest: NRIs, foreign companies and FDI, government, directors and KMP, IEPF, trusts, "
                         "clearing members, and shares under depository receipts or employee trusts"),
]
KEYS = [k for k, _, _ in CATEGORIES]
LABEL = {k: label for k, label, _ in CATEGORIES}

_MEMBERS = {  # CategoryOfShareholdersAxis member (lower case, no "Member") -> category; parents are never listed
    "shareholdingofpromoterandpromotergroup": "promoter",
    "mutualfundsoruti": "mf",
    "insurancecompanies": "insurance",
    "banks": "banks", "financialinstitutionorbanks": "banks", "otherfinancialinstitutions": "banks",
    "venturecapitalfunds": "other_dii", "alternativeinvestmentfunds": "other_dii", "providentfundsorpensionfunds": "other_dii",
    "assetreconstructioncompanies": "other_dii", "sovereignwealthfundsdomestic": "other_dii",
    "nbfcsregisteredwithrbi": "other_dii", "otherinstitutionsdomestic": "other_dii", "otherinstitutions": "other_dii",
    "bodiescorporate": "corporate",
}
# holder axes of the promoter table (Table II); every other holder axis is a public category
PROMOTER_AXES = {"othersindianshareholders", "otherforeignshareholders", "individualsorhuf", "individualsorhinduundividedfamily",
                 "nonresidentindividualsorforeignindividuals", "foreigngovernment", "foreigninstitutions",
                 "foreignportfolioinvestor", "centralgovernmentorstategovernments", "indianfinancialinstitutionsorbanks"}
HOLDER_AXIS = re.compile(r"Details(?:Of)?SharesHeldBy(\w+)Axis")


def _kind(name):
    """A category member or holder axis name -> category key, or None (an aggregate, or one counted in Others)."""
    m = name.lower().removesuffix("member")
    if m.startswith("institutionsforeignportfolioinvestor"):  # CategoryOne/Two, the 2022 file's "Catergory", or one
        return "fpi"
    if "individualshareholdersholdingnominalsharecapital" in m:  # up to / in excess of Rs 2 lakh
        return "retail"
    return _MEMBERS.get(m)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _words(camel):
    """'ForeignCompanies' -> 'Foreign companies' (a holder axis this module has no label for)."""
    w = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", camel).split()
    return " ".join([w[0], *(x.lower() for x in w[1:])]) if w else camel


def _root(data):
    if b"\0" in data or re.search(rb"<!(DOCTYPE|ENTITY)", data, re.I):  # as model.parse_xbrl: no DTDs, no UTF-16
        raise ValueError("Not a shareholding XBRL file.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError(f"Not a well-formed XML file ({e}).") from None
    if _local(root.tag) != "xbrl":
        raise ValueError("Not an XBRL instance.")
    return root


def parse(data):
    """One quarter's shareholding XBRL -> {total_shares, shares {category: % of shares}, public, non_public, holders
    [{name, category, promoter, pct, shares}] (named, at least 1%), pledge {...} | None}."""
    root = _root(data)
    dims, facts = {}, {}
    for e in root:
        tag = _local(e.tag)
        if tag == "context":
            d = {}
            for m in e.iter():
                t = _local(m.tag)
                if t in ("explicitMember", "typedMember"):
                    val = (m.text or "") if t == "explicitMember" else "".join(m.itertext())
                    d[(m.get("dimension") or "").split(":")[-1]] = val.split(":")[-1].strip()
            dims[e.get("id")] = d
        elif e.get("contextRef"):
            facts.setdefault(e.get("contextRef"), {})[tag] = (e.text or "").strip()
    cats, rows, main = {}, {}, {}
    for cid, d in dims.items():
        f = facts.get(cid, {})
        if not d:
            main.update(f)
        elif len(d) == 1:
            (axis, member), = d.items()
            if axis == "CategoryOfShareholdersAxis":
                cats[member.removesuffix("Member")] = f
            elif m := HOLDER_AXIS.fullmatch(axis):  # numbers and name sit in two contexts with one member
                rows.setdefault((m.group(1), member), {}).update(f)
    total = _num(cats.get("ShareholdingPattern", {}).get("NumberOfShares"))
    if not total:
        raise ValueError("The filing has no total number of shares (ShareholdingPatternMember).")
    pct = lambda f: (n / total * 100) if (n := _num(f.get("NumberOfShares"))) is not None else None  # noqa: E731

    shares = dict.fromkeys(KEYS, 0.0)
    for member, f in cats.items():
        if (k := _kind(member)) and (p := pct(f)) is not None:
            shares[k] += p
    is_cat = lambda f: next((v for k, v in f.items() if k.startswith("WhetherACategoryOrMoreThan")), "").lower() == "category"  # noqa: E731
    if not any(_kind(m) == "corporate" for m in cats):  # 2019 format: bodies corporate is a row under "any other"
        shares["corporate"] = sum(pct(f) or 0 for (axis, _), f in rows.items() if axis == "OtherNonInstitutions" and is_cat(f)
                                  and "bodies corporate" in f.get("CategoryOfOtherNonInstitutions", "").lower())
    shares["others"] = 100 - sum(v for k, v in shares.items() if k != "others")

    holders = []
    for (axis, _), f in rows.items():
        name = " ".join(f.get("NameOfTheShareholder", "").split())
        p = pct(f)
        if not name.strip("*") or is_cat(f) or p is None or p < 1:
            continue
        promoter = axis.lower() in PROMOTER_AXES
        other = f.get("CategoryOfOtherNonInstitutions") or f.get("CategoryOfOtherInstitutions") or ""
        category = "Promoter group" if promoter else LABEL[k] if (k := _kind(axis)) else other.strip() or _words(axis)
        holders.append({"name": name, "category": category, "promoter": promoter, "pct": round(p, 2),
                        "shares": int(_num(f.get("NumberOfShares")))})
    holders.sort(key=lambda h: -h["pct"])

    prom = cats.get("ShareholdingOfPromoterAndPromoterGroup", {})
    sym = main.get("Symbol", "").strip().upper()
    return {"as_of": main.get("DateOfReport", "")[:10] or None, "symbol": sym if sources.SYMBOL.fullmatch(sym) else None,
            "total_shares": int(total), "shares": {k: round(v, 2) for k, v in shares.items()},
            "public": round(pct(cats.get("PublicShareholding", {})) or 0, 2),
            "non_public": round(pct(cats.get("SharesHeldByNonPromoterNonPublicShareholders", {})) or 0, 2),
            "holders": holders, "pledge": _pledge(prom, main, _num(prom.get("NumberOfShares")), total)}


def _pledge(f, main, held, total):
    """Promoter shares pledged and encumbered (pledge, non-disposal undertakings and other encumbrances), as % of the
    promoter holding and of all shares; None when the filing gives neither. Filings before the 2025 format give
    pledged and otherwise encumbered as one number (combined)."""
    n = lambda k: _num(f.get(k))  # noqa: E731
    flag = lambda k: {"true": True, "false": False}.get(main.get(k, "").lower())  # noqa: E731
    combined = n("PledgedOrEncumberedNumberOfShares")
    parts = {"ndu": n("NumberOfSharesEncumberedUnderNonDisposalUndertaking"), "other": n("NumberOfSharesEncumberedUnderOtherEncumbrances")}
    if combined is not None:
        pledged = encumbered = combined
    else:
        said = [flag("WhetherAnySharesHeldByPromotersAreEncumbered" + w) for w in ("UnderPledged", "UnderNonDisposalUndertaking", "OtherThanByWayOfPledgeOrNDU")]
        pledged, encumbered = n("NumberOfSharesEncumberedUnderPledged"), n("NumberOfSharesEncumbered")
        if pledged is None and said[0] is False:  # "no pledge" is said, not a zero filed
            pledged = 0.0
        if encumbered is None and said and all(s is False for s in said):
            encumbered = 0.0
    if pledged is None and encumbered is None:
        return None
    of = lambda x, base: round(x / base * 100, 2) if x is not None and base else None  # noqa: E731
    return {"combined": combined is not None, "pledged_shares": None if pledged is None else int(pledged),
            "encumbered_shares": None if encumbered is None else int(encumbered),
            "pledged_pct_promoter": of(pledged, held), "pledged_pct_total": of(pledged, total),
            "encumbered_pct_promoter": of(encumbered, held), "encumbered_pct_total": of(encumbered, total),
            "ndu_pct_promoter": of(parts["ndu"], held), "other_pct_promoter": of(parts["other"], held)}


# ---------- NSE ----------

def _quarter_end(d):
    return d.month in (3, 6, 9, 12) and (d + timedelta(days=1)).day == 1


def filings(c, sym):
    """[{date, filed, promoter, public, xbrl, revised}] newest first, one per quarter end. Off-cycle filings (a
    buyback's, say) are left out: the rules compare quarter with quarter. Quarters before 2018 have no XBRL."""
    d, _ = c.json(LIST.format(urllib.parse.quote(sym)))
    out, seen = [], set()
    for x in d if isinstance(d, list) else []:
        end = sources._date(x.get("date"))
        if not end or not _quarter_end(end) or end in seen:  # the list is newest first: a revision comes first
            continue
        seen.add(end)
        url = x.get("xbrl")
        filed = sources._date(x.get("submissionDate"))
        out.append({"date": end.date().isoformat(), "filed": filed and filed.date().isoformat(),
                    "promoter": _num(x.get("pr_and_prgrp")), "public": _num(x.get("public_val")),
                    "xbrl": url if sources.allowed(url) and url.lower().endswith(".xml") else None,
                    "revised": str(x.get("revisedData") or "N").upper() not in ("N", "-", "")})
    return sorted(out, key=lambda r: r["date"], reverse=True)


def history(c, sym, quarters=QUARTERS, budget=BUDGET, clock=time.monotonic):
    """The page's payload. The newest `quarters` filings are fetched (a file once fetched is kept for good); older
    ones are read only if already kept. NSE refusing part-way stops the fetching, and what is kept is still shown."""
    try:
        rows = filings(c, sym)
    except sources.Offline as e:
        # The hosted site never calls the exchanges' data interfaces (sources.SITE_API): no list, so no XBRL links.
        # ponytail: getattr until sources.NotPublished reaches this branch; then plain sources.NotPublished
        if isinstance(e, getattr(sources, "NotPublished", ())):
            return {**report(sym, []), "published": False, "notice": NOT_PUBLISHED}
        raise
    start, error, cut = clock(), None, False
    for i, r in enumerate(rows):
        r["read"] = False
        if not r["xbrl"]:
            continue
        cut = cut or (i < quarters and clock() - start > budget)  # out of time: the rest come from the cache only
        online = i < quarters and error is None and not cut
        try:
            data, _ = c.get(r["xbrl"], None, sources.MAX_XBRL, cached=not online)
        except sources.Offline as e:
            if online and not isinstance(e, sources.NotFound):
                error = str(e)
            continue
        try:
            r.update(parse(data), read=True)
        except ValueError as e:
            r["problem"] = str(e)
    return report(sym, rows, error, cut, quarters)


NOT_PUBLISHED = ("Shareholding history is read in the app on your computer. On the online app, open the filings on NSE "
                 "or BSE, or add shareholding XBRL files you downloaded there and they are read here.")


def links(sym):
    """The company's shareholding filings on the exchanges' own pages (BSE's asks for the company by name or code)."""
    return [{"label": "NSE: shareholding pattern",
             "url": f"{sources.NSE}/companies-listing/corporate-filings-shareholding-pattern?symbol={urllib.parse.quote(sym or '')}"},
            {"label": "BSE: shareholding pattern", "url": "https://www.bseindia.com/corporates/Sharehold_Searchnew.aspx"}]


def uploaded(files, sym=None):
    """[(file name, bytes)] of shareholding XBRL the visitor downloaded -> the same payload, read in memory and
    never kept. ValueError (naming the file) for one that isn't a shareholding filing."""
    rows = {}
    for name, data in files[:MAX_FILES]:
        try:
            r = parse(data)
            if not r["as_of"]:
                raise ValueError("it gives no date of report.")
        except ValueError as e:
            raise ValueError(f"{name} isn’t a shareholding XBRL filing: {e}") from None
        sym = sym or r["symbol"]
        rows[r["as_of"]] = {"date": r["as_of"], "filed": None, "promoter": r["shares"]["promoter"], "xbrl": None,
                            "file": name, "revised": False, "read": True, **r}
    return report(sym or "", sorted(rows.values(), key=lambda r: r["date"], reverse=True))


def report(sym, rows, error=None, cut=False, quarters=QUARTERS):
    """rows (filings(), each read one with parse()'s fields) -> the payload: categories, quarters (without their
    holders), the latest's change against a year earlier, holders against the previous filing, and the rules."""
    latest = rows[0] if rows else None
    ago = _year_ago(rows)
    change = None
    if latest and latest.get("read") and ago and ago.get("read"):
        change = {k: round(latest["shares"][k] - ago["shares"][k], 2) for k in KEYS}
    missing = sum(1 for i, r in enumerate(rows) if r["xbrl"] and not r["read"] and i < quarters)
    older = sum(1 for i, r in enumerate(rows) if r["xbrl"] and not r["read"] and i >= quarters)
    out = {"symbol": sym, "source": LIST.format(urllib.parse.quote(sym)), "categories": [{"key": k, "label": label, "hint": hint} for k, label, hint in CATEGORIES],
           "quarters": [{k: v for k, v in r.items() if k != "holders"} for r in rows],
           "year_ago": ago and ago["date"], "change": change, "holders": holders(rows), "rules": rules(rows),
           "read": sum(1 for r in rows if r["read"]), "with_xbrl": sum(1 for r in rows if r["xbrl"]),
           "missing": missing, "older": older, "error": error,
           "cut": "Stopped downloading to answer in time; load again to continue (what was fetched is kept)." if cut else None,
           "links": links(sym), "published": True, "notice": None, "snapshot": snapshot(sym, rows)}
    return out


HELD = ("promoter", "fpi", "dii", "mf", "retail", "pledge")  # what the library keeps per quarter (snapshot)
DII = ("mf", "insurance", "banks", "other_dii")  # domestic institutions, as the Ownership page adds them up


def _brief(r):
    """One quarter in brief: promoter, FPI, DII, MF and retail % of all shares, and pledge as % of the promoter
    holding. A quarter whose XBRL wasn't read has only NSE's promoter % from the list; None without even that."""
    s, p = r.get("shares") if r.get("read") else None, r.get("pledge")
    promoter = s["promoter"] if s else r.get("promoter")
    if promoter is None:
        return None
    return {"date": r["date"], "promoter": promoter, "fpi": s and s["fpi"], "dii": s and round(sum(s[k] for k in DII), 2),
            "mf": s and s["mf"], "retail": s and s["retail"], "pledge": p.get("pledged_pct_promoter") if p else None}


def snapshot(sym, rows, now=None):
    """What the library keeps of a read (the company's model doc, server.keep_holding): the latest quarter, the one
    before it (for the alerts) and the same quarter a year earlier, each in brief, the change over that year in
    percentage points, where it was read from and when. None without a latest promoter %."""
    latest = _brief(rows[0]) if rows else None
    if not latest:
        return None
    ago = _year_ago(rows)
    ago = ago and _brief(ago)
    src = rows[0].get("xbrl") or (links(sym)[0]["url"] if sym else None)
    return {"latest": latest, "previous": _brief(rows[1]) if len(rows) > 1 else None, "year_ago": ago,
            "change": change(latest, ago), "source": src, "read_at": (now or datetime.now()).isoformat(timespec="seconds")}


def change(latest, ago):
    """Each figure's change over the year, in percentage points; None without the year-earlier quarter."""
    return ago and {k: None if latest.get(k) is None or ago.get(k) is None else round(latest[k] - ago[k], 2) for k in HELD}


FILED_BY = 25  # days after a quarter end by which its shareholding filing is in (SEBI asks for it within 21)


def due(snap, today):
    """Whether the scheduled checks should read a company's shareholding again: never read, or a newer quarter's
    filing should be out (FILED_BY days after its end) and it wasn't read since then. So at most once a quarter."""
    if not snap:
        return True
    end = date(today.year, (today.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)  # the last quarter end
    if (today - end).days < FILED_BY:
        end = date(end.year, (end.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)  # the one before is the newest filed
    try:
        have, read = snap["latest"]["date"], snap["read_at"][:10]
    except (KeyError, TypeError):
        return True
    return have < end.isoformat() and read < (end + timedelta(days=FILED_BY)).isoformat()


def _year_ago(rows):
    """The filing for the same quarter end a year before the latest (quarter ends fall on the same day every year)."""
    want = rows and f"{int(rows[0]['date'][:4]) - 1}{rows[0]['date'][4:]}"
    return next((r for r in rows if r["date"] == want), None)


def _key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("limited", "ltd"))


def holders(rows):
    """Holders of at least 1% in the latest filing, each with its % in the previous filing where both name it; and
    those named before but not now (fell below 1% or sold). {date, previous, rows [{name, category, promoter, pct,
    previous, change}]}; None when the latest filing wasn't read."""
    if not rows or not rows[0].get("read"):
        return None
    prev = rows[1] if len(rows) > 1 and rows[1].get("read") else None
    # A holder can be named more than once in one filing (separate accounts). Each name's accounts are paired across
    # the two filings largest with largest, so one account is never compared with another's holding.
    def by_name(hs):
        out = {}
        for h in hs:
            out.setdefault(_key(h["name"]), []).append(h)
        return {k: sorted(v, key=lambda h: -(h["pct"] or 0)) for k, v in out.items()}
    before, now = by_name(prev["holders"]) if prev else {}, by_name(rows[0]["holders"])
    pair = {id(h): (before.get(k) or [])[i] if i < len(before.get(k) or []) else None for k, hs in now.items() for i, h in enumerate(hs)}
    out = [{**h, "previous": (b := pair[id(h)]) and b["pct"], "change": b and round(h["pct"] - b["pct"], 2)} for h in rows[0]["holders"]]
    gone = [{**h, "pct": None, "previous": h["pct"], "change": None} for k, hs in before.items() for h in hs[len(now.get(k, [])):]]
    return {"date": rows[0]["date"], "previous": prev and prev["date"], "rows": out + gone}


def _pp(d):
    return f"{d:+.2f}".replace("-", "−") + " pp"  # a true minus, as the page prints


def _q(d):
    return date.fromisoformat(d).strftime("%b %Y")


def rules(rows):
    """Three fixed rules, each {key, title, rule (its threshold in words), status flagged | clear | not_tested,
    detail (the numbers behind it)}."""
    latest = rows[0] if rows else None
    ago, prev = _year_ago(rows), (rows[1] if len(rows) > 1 else None)
    out = []

    rule = f"Flagged when the promoter and promoter group stake fell by more than {PROMOTER_DROP:g} percentage points over four quarters."
    a, b = ago and ago["promoter"], latest and latest["promoter"]
    if a is None or b is None:
        out.append({"key": "promoter", "title": "Promoter stake falling", "rule": rule, "status": "not_tested",
                    "detail": "Needs the filing of the same quarter a year before the latest."})
    else:
        d = round(b - a, 2)
        out.append({"key": "promoter", "title": "Promoter stake falling", "rule": rule, "status": "flagged" if d < -PROMOTER_DROP else "clear",
                    "detail": f"{a:.2f}% at {_q(ago['date'])}, {b:.2f}% at {_q(latest['date'])}: {_pp(d)}.", "change": d})

    rule = ("Flagged when any promoter shares are pledged or otherwise encumbered in the latest filing, or the pledged "
            "share of the promoter holding rose from the filing before.")
    p = latest and latest.get("pledge")
    if not p:
        out.append({"key": "pledge", "title": "Promoter pledge", "rule": rule, "status": "not_tested",
                    "detail": "The latest filing's pledge figures weren't read." if latest else "No filing."})
    else:
        q = prev and prev.get("pledge")
        now, then = p["pledged_pct_promoter"], q and q["pledged_pct_promoter"]
        rising = now is not None and then is not None and now > then
        any_ = (p["pledged_shares"] or 0) > 0 or (p["encumbered_shares"] or 0) > 0
        what = "pledged or otherwise encumbered" if p["combined"] else "pledged"
        words = [f"{now or 0:.2f}% of the promoter holding {what} at {_q(latest['date'])}"]
        if not p["combined"] and (p["encumbered_pct_promoter"] or 0) > (now or 0):
            words.append(f"{p['encumbered_pct_promoter']:.2f}% encumbered in all (pledge, non-disposal undertakings and other encumbrances)")
        if then is not None:
            words.append(f"{then:.2f}% at {_q(prev['date'])}")
        out.append({"key": "pledge", "title": "Promoter pledge", "rule": rule, "status": "flagged" if any_ or rising else "clear",
                    "detail": "; ".join(words) + "."})

    rule = f"Flagged when FPIs and mutual funds together hold more than {INSTITUTION_DROP:g} percentage points less than four quarters before."
    if not (latest and latest.get("read") and ago and ago.get("read")):
        out.append({"key": "institutions", "title": "FPIs and mutual funds selling", "rule": rule, "status": "not_tested",
                    "detail": "Needs the latest filing and the one a year before it read in full."})
    else:
        a, b = (round(r["shares"]["fpi"] + r["shares"]["mf"], 2) for r in (ago, latest))
        d = round(b - a, 2)
        out.append({"key": "institutions", "title": "FPIs and mutual funds selling", "rule": rule,
                    "status": "flagged" if d < -INSTITUTION_DROP else "clear",
                    "detail": f"FPI + MF {a:.2f}% at {_q(ago['date'])}, {b:.2f}% at {_q(latest['date'])}: {_pp(d)}.", "change": d})
    return out
