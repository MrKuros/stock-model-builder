"""Board & management by rules (no AI): who sits on the board and its committees, the key managerial personnel (KMP:
the managing director or CEO, the CFO and the company secretary), the statutory auditor, a timeline of appointments
and exits, and four fixed rules. Plain dicts; the parsers and rules() need no network.

Where each part comes from (all the company's own filings with the exchange, as XBRL files on NSE's archive):
- The board and committees: the latest quarterly corporate governance report (SEBI LODR Regulation 27; from 2025 it is
  part of the "Integrated Filing - Governance"). Names, DIN, category, chair, committee roles and board meetings; the
  company secretary and the CFO sign it. The file also holds each director's PAN and date of birth: never read.
- Changes: every "Change in Directors/KMP/SMP/Auditor/RTA" disclosure (Regulation 30) of the last three years: who,
  which role, appointed or left, when and why. A resignation's own file may come as a zip with the XBRL inside.
- The statutory auditor: named in the latest results filing (AuditorsFirmName).
The app on the user's computer finds these files through NSE's lists (sources.Client: polite, cached; a file is kept
once fetched). The hosted site (sources.SITE_API False) reads no exchange list: the visitor adds the XBRL files they
downloaded, read in memory and never kept."""
import html
import io
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta

from backend import sources
from backend.model import _local

NSE = sources.NSE
GOV_LIST = NSE + "/api/integrated-filing-results?index=equities&symbol={}&type=Integrated%20Filing-%20Governance"
CG_LIST = NSE + "/api/corporate-governance-master?index=equities&symbol={}"  # the report before 2025
FIN_LIST = NSE + "/api/integrated-filing-results?index=equities&symbol={}&type=Integrated%20Filing-%20Financials"  # = sources.filings'
CHANGES_LIST = NSE + "/api/XBRL-announcements?index=equities&symbol={}&type=announcements&from_date={:%d-%m-%Y}&to_date={:%d-%m-%Y}"
YEARS = 3  # the timeline and the rules look back this far
BUDGET = 40  # seconds of downloading per request (the hosted function stops at 60); what was fetched stays cached
MAX_FILES = 40  # XBRL files read from one upload
MAX_XML = 2 << 20  # one XML inside a zip; a change filing is about 10 KB
PAIR = timedelta(minutes=10)  # a resignation's zip filed this close to an XML filing repeats that filing

WOMEN = {"ms", "mrs", "miss", "smt", "ms.", "mrs.", "smt."}
CFO = re.compile(r"\bcfo\b|chief financial officer", re.I)
MD = re.compile(r"\bmanaging director\b|\bmd\b|chief executive|\bceo\b", re.I)
NOT_MD = re.compile(r"deputy|assistant|vice|subsidiar", re.I)
CS = re.compile(r"company secretary|compliance officer", re.I)
EXITS = ("resigned", "left", "retired", "term ended")


# ---------- reading an XBRL file ----------

def _root(data):
    if b"\0" in data or re.search(rb"<!(DOCTYPE|ENTITY)", data, re.I):  # as model.parse_xbrl: no DTDs, no UTF-16
        raise ValueError("Not an XBRL file.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError(f"Not a well-formed XML file ({e}).") from None
    if _local(root.tag) != "xbrl":
        raise ValueError("Not an XBRL instance.")
    return root


def _read(data):
    """(main facts, {(axis, member): facts}): facts without a dimension, and those of each one-dimension member (its
    duration and instant contexts merged). Text is single-spaced."""
    root = _root(data)
    dims, facts = {}, {}
    for e in root:
        if _local(e.tag) == "context":
            dims[e.get("id")] = [((m.get("dimension") or "").split(":")[-1], "".join(m.itertext()).strip().split(":")[-1])
                                 for m in e.iter() if _local(m.tag) in ("explicitMember", "typedMember")]
        elif e.get("contextRef"):
            facts.setdefault(e.get("contextRef"), {})[_local(e.tag)] = " ".join((e.text or "").split())
    main, groups = {}, {}
    for cid, f in facts.items():
        d = dims.get(cid) or []  # the exchange's _WEB files use contexts (OneI) they never define: main facts
        if not d:
            main.update(f)
        elif len(d) == 1:
            groups.setdefault(d[0], {}).update(f)
    return main, groups


def _iso(s):
    """'2026-09-30', '30-09-2028' or '30-SEP-2026' -> ISO date, or None."""
    s = (s or "").strip()
    for f in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            return datetime.strptime(s.title() if "%b" in f else s, f).date().isoformat()
        except ValueError:
            pass
    return None


def _yes(v):
    return {"true": True, "yes": True, "false": False, "no": False}.get((v or "").strip().lower())


def _name(s):
    """A name as filed; one run together ('MadhavAnchan', an older format's habit) gets its spaces back."""
    s = " ".join((s or "").split())
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s) if s and " " not in s else s


def _key(name):
    return re.sub(r"[^a-z]", "", (name or "").lower())


# ---------- the governance report: board, committees, who signs ----------

def board(data):
    """One corporate governance report (Reg 27 XBRL, the 2025 integrated format or the one before) -> {as_of, symbol,
    isin, bse_code, name, directors [{name, din, woman, category, independent, executive, roles, chair, appointed,
    committees [{name, position}]}], committees [{name, members [{name, din, category, position}]}], people [{name,
    designation}] (who signed), meetings [dates in the quarter], said {...} (the company's own yes/no statements)}.
    Directors not active at the quarter's end are left out."""
    main, groups = _read(data)
    if not any(axis == "CompositionOfBoardOfDirectorsAxis" for axis, _ in groups):
        raise ValueError("it has no board of directors (not a corporate governance report).")
    directors, committees, meetings, people = {}, {}, [], []
    for (axis, member), f in sorted(groups.items(), key=lambda g: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", g[0][1])]):
        if axis == "CompositionOfBoardOfDirectorsAxis":
            status = f.get("CurrentStatusDirector", "Active")
            if status.lower() != "active" or not f.get("NameOftheDirector"):
                continue
            one = f.get("PositionOfDirectorInBoardOne", "")
            roles = [v for n in ("Two", "Three", "Four", "Five") if (v := f.get("PositionOfDirectorInBoard" + n))
                     and v.lower() not in ("not applicable", "na")]
            low = re.sub(r"[\s-]+", "", one.lower())  # "Non - Executive Non -Independent Director" as filed
            d = {"name": _name(f["NameOftheDirector"]), "din": f.get("DirectorIdentificationNumberOfDirector") or None,
                 "woman": f.get("Title", "").strip().lower() in WOMEN, "category": one or None,
                 "independent": "independent" in low and "nonindependent" not in low,
                 "executive": low.startswith("executive"), "roles": roles,
                 "chair": any(r.lower().startswith("chair") for r in roles),
                 "promoter_chair": any(r.lower().startswith("chair") and "promoter" in r.lower() for r in roles),
                 "appointed": _iso(f.get("DateOfAppointmentOfDirector")), "committees": []}
            directors[d["din"] or _key(d["name"])] = d
        elif axis == "CompositionOfCommitteesAxis" and f.get("NameOfCommittee") and f.get("NameOfCommitteeMembers"):
            m = {"name": _name(f["NameOfCommitteeMembers"]), "din": f.get("DirectorIdentificationNumberOfDirector") or None,
                 "category": f.get("PositionOfDirectorInCommitteeOne") or None,
                 "position": f.get("PositionOfDirectorInCommitteeTwo") or "Member"}
            committees.setdefault(f["NameOfCommittee"].strip(), []).append(m)
        elif axis == "MeetingOfBoardOfDirectorsAxis":
            if d := _iso(f.get("DatesOfMeetingIfAnyInTheRelevantQuarter")):
                meetings.append(d)
    for c, ms in committees.items():
        for m in ms:
            d = directors.get(m["din"]) or directors.get(_key(m["name"]))
            if d:
                d["committees"].append({"name": _cap(c), "position": m["position"]})
            elif m["category"]:  # a CFO or an employee on a committee: not a director
                people.append({"name": m["name"], "designation": m["category"]})
    for n, des in (("NameOfSignatory", "DesignationOfPerson"), ("AdditionalDisclosureNameOfSignatory", "AdditionalDisclosureDesignation"),
                   ("NameOfSignatoryForQuartelyAffirmations", "DesignationOfPersonForQuartelyAffirmations"),
                   ("NameOfSignatoryForHalfYearlyAffirmations", "DesignationOfPersonForHalfYearlyAffirmations")):
        if main.get(n) and main.get(des):
            people.append({"name": _name(main[n]), "designation": main[des]})
    sym = main.get("Symbol", "").strip().upper()
    return {"as_of": _iso(main.get("DateOfEndOfReportingPeriod") or main.get("DateOfReport")),
            "symbol": sym if sources.SYMBOL.fullmatch(sym) else None, "isin": main.get("ISIN") or None,
            "bse_code": main.get("ScripCode") or None, "name": main.get("NameOfTheCompany") or None,
            "directors": list(directors.values()),
            "committees": [{"name": _cap(c), "members": ms} for c, ms in committees.items()],
            "people": list({(p["name"], p["designation"]): p for p in people}.values()), "meetings": sorted(set(meetings)),
            "said": {"regular_chair": _yes(main.get("WhetherTheListedEntityHasARegularChairperson")),
                     "chair_related_to_md": _yes(main.get("WhetherChairpersonIsRelatedToMDOrCEO")),
                     "board_as_per_sebi": _yes(main.get("TheCompositionOfBoardOfDirectorsIsInTermsOfSebiRegulations2015"))}}


def _cap(s):
    return s[:1].upper() + s[1:]


# ---------- change disclosures: appointments and exits ----------

def _action(text):
    """What happened, in a few fixed words, from the filing's own type of change."""
    t = text.lower()
    for words, action in (("resign", "resigned"), ("retire|superannuat", "retired"), ("complet|tenure|expir", "term ended"),
                          ("re-?appoint|continuation", "reappointed"), ("appoint", "appointed"),
                          ("designation|additional charge|redesignat", "role changed"),
                          ("cessation|ceas|remov|disqualif|death|vacat|withdraw", "left")):
        if re.search(words, t):
            return action
    return "other"


def _kind(role, category=""):
    """The role in one word: auditor, independent director, cfo, md_ceo, cs, director, kmp, smp, rta, other."""
    r = f"{role} {category}".lower()
    flat = re.sub(r"[\s-]+", "", r)  # "Non - Executive Non -Independent Director" as filed
    if "auditor" in r:
        return "auditor" if "statutory" in r else "other auditor"
    if "independent" in flat and "nonindependent" not in flat:
        return "independent director"
    if CFO.search(role):
        return "cfo"
    if MD.search(role) and not NOT_MD.search(role):
        return "md_ceo"
    if CS.search(role):
        return "cs"
    if "director" in r:
        return "director"
    if "registrar" in r or "share transfer" in r or "rta" in r.split():
        return "rta"
    return "kmp" if "key managerial" in r else "smp" if "senior management" in r else "other"


def changes(data):
    """One change disclosure (the 2023, 2026 and auditor/director resignation layouts) -> {symbol, listed (the listed
    company itself, not a subsidiary), entity, rows [{date, name, role, kind, action, type, reason, appointed,
    term_end}]}. A resignation's detail joins the change it explains (same name); on its own it is a row."""
    main, groups = _read(data)
    rows, extra = [], []
    for (axis, _), f in groups.items():
        eff = next((v for k, v in f.items() if k.startswith("EffectiveDate")), None)
        if axis == "ChangeInManagementAxis":
            name = f.get("NameOfDesignatedPerson") or f.get("NameOfThePersonOrAuditorOrAuditFirmOrRTA")
            role = f.get("DesignationOfDesignatedPerson") or f.get("Designation") or ""
            typ = " – ".join(x for x in (f.get("TypeOfChange") or f.get("ReasonOfChange"), f.get("CategoryOfCessation")) if x)
            if name:
                rows.append({"date": _iso(eff), "name": _name(name), "role": role or f.get("CategoryForChange") or "",
                             "kind": _kind(role, f.get("CategoryForChange", "")), "action": _action(typ), "type": typ,
                             "reason": None, "appointed": None, "term_end": None})
        elif axis.startswith("ResignationOf") and axis.endswith("Axis"):
            auditor = "StatutoryAuditor" in axis
            name = (f.get("NameOfTheStatutoryAuditorOrFirm") or f.get("NameOfDirector")
                    or f.get("NameOfTheDirectorOrKeyManagerialPersonnelOrSeniorManagementPersonnelOrComplianceOfficer"))
            role = ("Statutory auditor" if auditor else "Independent director" if "IndependentDirector" in axis
                    else f.get("DesignationOfDirectorOrKeyManagerialPersonnelOrSeniorManagementPersonnelOrComplianceOfficer", ""))
            if name:
                extra.append({"date": _iso(eff), "name": _name(name), "role": role, "kind": _kind(role), "action": "resigned",
                              "type": "Resignation",
                              "reason": f.get("DetailedReasonForResignation") or f.get("ReasonOfResignationInBrief") or None,
                              "appointed": _iso(f.get("DateOnWhichTheStatutoryAuditorWasAppointed")),
                              "term_end": _iso(f.get("DateOnWhichTheTermOfTheStatutoryAuditorWasScheduledToExpire"))})
    for x in extra:
        r = next((r for r in rows if _key(r["name"]) == _key(x["name"]) and r["action"] in EXITS), None)
        if r:
            r.update({k: x[k] for k in ("reason", "appointed", "term_end") if x[k]}, action="resigned", date=r["date"] or x["date"])
        else:
            rows.append(x)
    if not rows:
        raise ValueError("it has no change in directors, KMP or auditor.")
    listed = _yes(main.get("WhetherDisclosureFiledForListedEntity"))
    sym = (main.get("NSESymbol") or "").strip().upper()
    return {"symbol": sym if sources.SYMBOL.fullmatch(sym) else None, "listed": listed is not False,
            "entity": None if listed is not False else main.get("NameOfEntityForWhichTheDisclosureIsFiled") or "a subsidiary",
            "rows": rows}


AUDITOR = re.compile(rb"<[\w.-]+:AuditorsFirmName\b[^>]*>([^<]+)<")


def auditors(data):
    """The audit firms named in a results XBRL file (joint auditors are several), as filed."""
    return list(dict.fromkeys(_name(html.unescape(m.decode("utf-8", "replace"))) for m in AUDITOR.findall(data)))


def _xmls(data, name="file"):
    """A downloaded file as XML documents: itself, or the .xml files inside a zip (the exchange packs a resignation's
    XBRL with its letter). ValueError for a zip without XML."""
    if data[:4] != b"PK\x03\x04":
        return [data]
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        out = [z.open(i).read(MAX_XML + 1) for i in z.infolist() if i.filename.lower().endswith(".xml") and i.file_size <= MAX_XML]
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:  # damaged, or encrypted
        raise ValueError(f"{name} is a zip that couldn't be opened ({e}).") from None
    out = [x for x in out if len(x) <= MAX_XML]
    if not out:
        raise ValueError(f"{name} is a zip without an XBRL file inside.")
    return out


# ---------- NSE: the lists, then each file ----------

def _rows(d):
    return d.get("data") if isinstance(d, dict) else d if isinstance(d, list) else []


def _link(url):
    return url if isinstance(url, str) and sources.allowed(url) else None


def governance_filings(c, sym):
    """[{date (quarter end), filed, xbrl, page}] newest first: the integrated governance filings (2025 on), else the
    corporate governance reports before them."""
    q = urllib.parse.quote(sym)
    for url, end, filed, page in ((GOV_LIST, "qe_Date", "broadcast_Date", "ixbrl"), (CG_LIST, "date", "submissionDate", None)):
        d, _ = c.json(url.format(q))
        out = [{"date": _iso(x.get(end)), "filed": _iso(x.get(filed)), "xbrl": _link(x.get("xbrl")), "page": _link(x.get(page)) if page else None}
               for x in _rows(d) if isinstance(x, dict)]
        out = sorted((r for r in out if r["date"] and r["xbrl"] and r["xbrl"].lower().endswith(".xml")), key=lambda r: (r["date"], r["filed"] or ""), reverse=True)
        if out:
            return out
    return []


def change_filings(c, sym, today):
    """[{filed (ISO date-time), subject, url (the XBRL or zip), page (NSE's readable copy)}] of the last YEARS, newest
    first. A resignation's zip filed within minutes of an XML filing is the same news twice: dropped."""
    d, _ = c.json(CHANGES_LIST.format(urllib.parse.quote(sym), _years_back(today, YEARS), today))
    out = []
    for x in _rows(d):
        if not isinstance(x, dict):
            continue
        t = sources._date(x.get("broadcastDateTime"), "%d-%b-%Y %H:%M:%S")
        url = _link(x.get("attachment"))
        if t and url and url.lower().endswith((".xml", ".zip")):
            out.append({"filed": t.isoformat(timespec="minutes"), "subject": " ".join(str(x.get("subject") or "").split()),
                        "url": url, "page": _link(x.get("ixbrl")), "revised": str(x.get("typeOfAnn") or "").lower() == "revision", "_t": t})
    xml_times = [r["_t"] for r in out if r["url"].lower().endswith(".xml")]
    out = [r for r in out if not (r["url"].lower().endswith(".zip") and any(abs(r["_t"] - t) <= PAIR for t in xml_times))]
    for r in out:
        del r["_t"]
    return sorted(out, key=lambda r: r["filed"], reverse=True)


def _years_back(today, n):
    try:
        return today.replace(year=today.year - n)
    except ValueError:  # 29 February
        return today.replace(year=today.year - n, day=28)


def fetch(c, sym, today=None, budget=BUDGET, clock=time.monotonic):
    """The page's payload for an NSE symbol. Each part fetches on its own, so one refusal leaves the rest; files are
    fetched newest first until NSE refuses or the time budget is spent, after which only kept copies are read."""
    today = today or date.today()
    start, state = clock(), {"error": None, "cut": False}

    def get(url, limit=sources.MAX_XBRL):
        online = state["error"] is None and not state["cut"]
        if online and clock() - start > budget:
            state["cut"], online = True, False
        try:
            return c.get(url, None, limit, cached=not online)[0]
        except sources.Offline as e:
            if online and not isinstance(e, sources.NotFound):
                state["error"] = str(e)
            return None

    gov = filing = None
    try:
        rows = governance_filings(c, sym)
    except sources.NotPublished:
        return {**report(sym, today=today), "published": False, "notice": NOT_PUBLISHED}
    except sources.Offline as e:
        rows, state["error"] = [], str(e)
    if rows and (data := get(rows[0]["xbrl"])):
        try:
            gov, filing = board(data), rows[0]
        except ValueError as e:
            filing = {**rows[0], "problem": str(e)}

    found, read = [], None
    try:
        lst = change_filings(c, sym, today)
        read = 0
    except sources.Offline as e:
        lst, state["error"] = [], state["error"] or str(e)
    for f in lst:
        data = get(f["url"])
        if data is None:
            continue
        read += 1
        for x in _xmls_quiet(data):
            try:
                ch = changes(x)
            except ValueError:
                continue
            found.append({**ch, "filed": f["filed"], "url": f["page"] or f["url"]})

    audit = None
    try:
        d, _ = c.json(FIN_LIST.format(urllib.parse.quote(sym)))
        fin = sorted(((e, u) for x in _rows(d) if isinstance(x, dict) and (e := _iso(x.get("qe_Date"))) and (u := _link(x.get("xbrl")))
                      and u.lower().endswith(".xml")), reverse=True)
        # the newest results; a quarter's unaudited results may not name the auditor, the year's audited ones do
        for end, url in dict.fromkeys(fin[:1] + [f for f in fin if f[0][5:7] == "03"][:1]):
            if (data := get(url)) and (names := auditors(data)):
                audit = {"names": names, "as_of": end, "url": url}
                break
    except sources.Offline:
        pass

    facts = {}
    try:
        q = sources.quote(c, sym)
        facts = {"industry": q.get("industry"), "listed": _iso(q.get("listed"))}
    except sources.Offline:
        pass
    out = report(sym, gov, filing, found, audit, today, facts, read, len(lst))
    out.update(error=state["error"], cut=CUT if state["cut"] else None)
    return out


def _xmls_quiet(data):
    try:
        return _xmls(data)
    except ValueError:
        return []


CUT = "Stopped downloading to answer in time; load again to read the rest (what was fetched is kept)."
NOT_PUBLISHED = ("Board and management filings are read in the app on your computer. On the online app, add the "
                 "governance and change XBRL files you downloaded from NSE, and they are read here.")


def links(sym):
    """The company's filings on NSE's own pages: the governance reports and the change disclosures."""
    q = urllib.parse.quote(sym or "")
    return [{"label": "NSE: integrated filing (governance)", "url": f"{NSE}/companies-listing/corporate-integrated-filing?symbol={q}"},
            {"label": "NSE: change in directors, KMP and auditor (XBRL)", "url": f"{NSE}/companies-listing/corporate-filings-announcements-xbrl"},
            {"label": "NSE: announcements", "url": f"{NSE}/companies-listing/corporate-filings-announcements?symbol={q}"}]


def uploaded(files, sym=None, today=None):
    """[(file name, bytes)] the visitor downloaded (governance XBRL, change XBRL or its zip, a results XBRL) -> the
    same payload, read in memory and never kept. ValueError naming a file that is none of these."""
    today = today or date.today()
    gov = filing = audit = None
    found = []
    for name, data in files[:MAX_FILES]:
        for x in _xmls(data, name):
            try:
                if b"CompositionOfBoardOfDirectors" in x:
                    b = board(x)
                    if not gov or (b["as_of"] or "") > (gov["as_of"] or ""):
                        gov, filing = b, {"date": b["as_of"], "filed": None, "xbrl": None, "page": None, "file": name}
                elif names := auditors(x):
                    audit = {"names": names, "as_of": None, "url": None, "file": name}
                else:
                    found.append({**changes(x), "filed": None, "url": None, "file": name})
            except ValueError as e:
                raise ValueError(f"{name} isn’t a governance, change or results XBRL filing: {e}") from None
        sym = sym or (gov or {}).get("symbol") or next((f["symbol"] for f in found if f["symbol"]), None)
    return report(sym or "", gov, filing, found, audit, today, {}, len(found) if found else None, len(found))


# ---------- the payload ----------

def report(sym, gov=None, filing=None, found=(), audit=None, today=None, facts=None, read=None, listed=0):
    """Everything on the page. `found`: parsed change filings ({listed, entity, rows, filed, url}); read = None when
    the change filings weren't read at all (so the rules on them are not tested)."""
    today = today or date.today()
    timeline, seen = [], set()
    for f in found:
        for r in f["rows"]:
            k = (_key(r["name"]), r["kind"], r["action"], r["date"], f["listed"])
            if k in seen:  # a revision, or the zip and the XML of one filing
                continue
            seen.add(k)
            timeline.append({**r, "listed": f["listed"], "entity": f["entity"], "filed": f.get("filed"), "url": f.get("url"), "file": f.get("file")})
    timeline.sort(key=lambda r: (r["date"] or (r["filed"] or "")[:10], r["filed"] or ""), reverse=True)
    out = {"symbol": sym, "published": True, "notice": None, "error": None, "cut": None, "links": links(sym),
           "filing": filing, "company": None, "board": None, "summary": None, "committees": [], "kmp": None,
           "auditor": audit, "changes": timeline, "changes_read": read, "changes_listed": listed, "since": _years_back(today, YEARS).isoformat(),
           "rules": []}
    if gov:
        ds = gov["directors"]
        ind = sum(d["independent"] for d in ds)
        chair = next((d for d in ds if d["chair"]), None)
        out["company"] = {"name": gov["name"], "isin": gov["isin"], "bse_code": gov["bse_code"], **(facts or {})}
        out["board"] = ds
        out["committees"] = gov["committees"]
        out["summary"] = {"directors": len(ds), "independent": ind, "independent_pct": round(ind / len(ds) * 100, 1) if ds else None,
                          "women": sum(d["woman"] for d in ds), "executive": sum(d["executive"] for d in ds),
                          "chair": chair and chair["name"], "chair_executive": bool(chair and chair["executive"]),
                          "chair_promoter": bool(chair and chair["promoter_chair"]), "meetings": gov["meetings"], "said": gov["said"],
                          "as_of": gov["as_of"]}
    elif facts:
        out["company"] = facts
    out["kmp"] = kmp(gov, timeline, today)
    out["rules"] = rules(out, today)
    return out


def kmp(gov, timeline, today):
    """The managing director or CEO (from the board's roles), and the CFO and the company secretary: the latest one
    the change filings appointed (unless they left since), else who signed the governance report as such. Each
    {name, source} (source in plain words); name None when the last one left."""
    people = gov["people"] if gov else []
    out = {"md_ceo": [{"name": d["name"], "source": "Director’s role in the governance report"}
                      for d in (gov or {}).get("directors", []) if any(MD.search(r) and not NOT_MD.search(r) for r in d["roles"])]}
    for k, rx in (("cfo", CFO), ("cs", CS)):
        signed = next((p for p in people if rx.search(p["designation"])), None)
        last = next((r for r in timeline if r["listed"] and r["kind"] == k and r["date"] and r["date"] <= today.isoformat()), None)
        if last and last["action"] not in EXITS:
            out[k] = {"name": last["name"], "source": f"{_cap(last['action'])} {_d(last['date'])} (change filing)"}
        elif signed and not (last and _key(last["name"]) == _key(signed["name"])):
            out[k] = {"name": signed["name"], "source": f"Signed the governance report as {signed['designation']}"}
        else:
            out[k] = {"name": None, "source": f"{last['name']} {last['action']} {_d(last['date'])}; no successor filed" if last else "Not named in the filings read"}
    return out


def _d(iso):
    d = iso and date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}" if d else "an undated day"


def _cite(r):
    return {"label": f"{r['name']}, {r['role'] or r['kind']}, {r['action']} {_d(r['date'])}", "url": r["url"]}


def rules(p, today):
    """Four fixed rules, each {key, title, rule, status flagged | clear | not_tested, detail, filings [{label, url}]}."""
    since = _years_back(today, YEARS).isoformat()
    mine = [r for r in p["changes"] if r["listed"] and (r["date"] or (r["filed"] or "")[:10]) >= since]
    read = p["changes_read"] is not None
    out = []

    rule = (f"Flagged when the company’s statutory auditor resigned in the last {YEARS} years. An auditor normally serves "
            "a five-year term; one that leaves early may have disagreed over the accounts.")
    gone = [r for r in mine if r["kind"] == "auditor" and r["action"] == "resigned"]
    subs = [r for r in p["changes"] if not r["listed"] and r["kind"] == "auditor" and r["action"] == "resigned"]
    if not read:
        out.append(_rule("auditor", "Auditor resigned mid-term", rule, "not_tested", "Needs the company’s change disclosures."))
    else:
        words = [f"{r['name']} resigned on {_d(r['date'])}" + (f", with its term to run to {_d(r['term_end'])}" if r["term_end"] else "")
                 + (f". Reason given: {r['reason'].rstrip('.')}" if r["reason"] else "") for r in gone]
        note = f" A subsidiary’s auditor resigned too ({', '.join(sorted({r['entity'] or 'a subsidiary' for r in subs}))}); not counted." if subs else ""
        out.append(_rule("auditor", "Auditor resigned mid-term", rule, "flagged" if gone else "clear",
                         ("; ".join(words) + "." if gone else f"No statutory auditor resignation filed since {_d(since)}.") + note,
                         [_cite(r) for r in gone + subs]))

    rule = f"Flagged when the CFO, or the managing director or CEO, changed more than once in the last {YEARS} years."
    if not read:
        out.append(_rule("churn", "CFO or MD/CEO changing often", rule, "not_tested", "Needs the company’s change disclosures."))
    else:
        parts, cites, hit = [], [], False
        for kind, label in (("cfo", "CFO"), ("md_ceo", "MD/CEO")):
            rs = [r for r in mine if r["kind"] == kind]
            n = max(sum(r["action"] in EXITS for r in rs), sum(r["action"] in ("appointed", "role changed") for r in rs))
            hit = hit or n > 1
            parts.append(f"{label}: {n} change{'' if n == 1 else 's'}")
            cites += [_cite(r) for r in rs if r["action"] in EXITS + ("appointed", "role changed")]
        out.append(_rule("churn", "CFO or MD/CEO changing often", rule, "flagged" if hit else "clear",
                         f"Since {_d(since)}: " + "; ".join(parts) + ".", cites))

    rule = (f"Flagged when an independent director resigned before the end of their term in the last {YEARS} years. "
            "Independent directors guard minority shareholders; one leaving early can signal a dispute.")
    if not read:
        out.append(_rule("independent", "Independent directors resigning", rule, "not_tested", "Needs the company’s change disclosures."))
    else:
        gone = [r for r in mine if r["kind"] == "independent director" and r["action"] == "resigned"]
        out.append(_rule("independent", "Independent directors resigning", rule, "flagged" if gone else "clear",
                         "; ".join(f"{r['name']} resigned on {_d(r['date'])}" + (f" ({r['reason'].rstrip('.')})" if r["reason"] else "") for r in gone) + "."
                         if gone else f"No independent director resigned since {_d(since)}.", [_cite(r) for r in gone]))

    rule = ("SEBI’s rule (LODR Regulation 17): at least half the board must be independent when the chairperson is an "
            "executive director, is a promoter or related to one, or there is no regular chairperson; otherwise one third. "
            "Flagged when the board has fewer.")
    s = p["summary"]
    if not s or not s["directors"]:
        out.append(_rule("board", "Board independence", rule, "not_tested", "Needs the latest corporate governance report."))
    else:
        half = s["chair_executive"] or s["chair_promoter"] or not s["chair"] or s["said"]["regular_chair"] is False
        need = 50.0 if half else 100 / 3
        why = ("the chairperson is an executive director" if s["chair_executive"] else "the chairperson is a promoter or related to one"
               if s["chair_promoter"] else "there is no regular chairperson" if half else "the chairperson is a non-executive director")
        out.append(_rule("board", "Board independence", rule, "flagged" if s["independent_pct"] < need - 1e-9 else "clear",
                         f"{s['independent']} of {s['directors']} directors independent ({s['independent_pct']:g}%) at {_d(s['as_of'])}; "
                         f"{why}, so at least {'half' if half else 'one third'} must be.",
                         [{"label": "Corporate governance report", "url": (p["filing"] or {}).get("page") or (p["filing"] or {}).get("xbrl")}]))
    return out


def _rule(key, title, rule, status, detail, filings=()):
    return {"key": key, "title": title, "rule": rule, "status": status, "detail": detail,
            "filings": [f for f in filings if f.get("url")]}
