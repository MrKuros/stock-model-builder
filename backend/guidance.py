"""Cited annual management guidance. Observations never become forecast inputs.

Numbers are recorded only after source checks, then scored only against an exact
annual period, reporting basis, metric and unit. Unknowns remain unscored.
"""
import hashlib
import json
import math
import re
from datetime import date, datetime

from backend import ai
from backend import lender
from backend import model

INDUSTRIAL = (("revenue", "Revenue", "Rs cr"), ("ebitda", "EBITDA", "Rs cr"),
              ("pat", "PAT", "Rs cr"), ("growth", "Revenue growth", "%"),
              ("ebitda_margin", "EBITDA margin", "%"))
LENDER = (("advances", "Advances", "Rs cr"), ("nii", "NII", "Rs cr"),
          ("ppop", "PPOP", "Rs cr"), ("provisions", "Provisions", "Rs cr"),
          ("pat", "PAT", "Rs cr"), ("adv_growth", "Loan growth", "%"),
          ("nim", "NIM on average total assets", "%"),
          ("credit_cost", "Credit cost", "%"), ("cost_income", "Cost-to-income", "%"))
# A phrase must name the selected measure, not merely contain its number.
WORDS = {"revenue": r"\b(revenue|sales)\b", "ebitda": r"\bebitda\b", "pat": r"\b(pat|profit after tax|net profit)\b",
         "growth": r"\b(revenue|sales)\b.*\bgrow", "ebitda_margin": r"\bebitda\b.*\bmargin",
         "advances": r"\b(advances|loan book)\b", "nii": r"\b(nii|net interest income)\b",
         "ppop": r"\b(ppop|pre.provision operating profit)\b", "provisions": r"\bprovisions?\b",
         "adv_growth": r"\b(advances|loans?|loan book)\b.*\bgrow", "nim": r"\b(nim|net interest margin)\b",
         "credit_cost": r"\bcredit costs?\b", "cost_income": r"\bcost.to.income\b"}
NUMBER = re.compile(r"(?<![\w.])(?:-?\d[\d,]*(?:\.\d+)?|\(\d[\d,]*(?:\.\d+)?\))(?![\w.])")


def metrics(company):
    return [{"key": key, "label": label, "unit": unit} for key, label, unit in
            (LENDER if company.get("kind") == "lender" else INDUSTRIAL)] + [{"key": "kpi", "label": "Operating KPI (exact label)", "unit": ""}]


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _date(x):
    try:
        return date.fromisoformat(x) if isinstance(x, str) else None
    except ValueError:
        return None


def _number_in_quote(value, quote):
    # Preserve signs, unlike an absolute-value numeric match; never infer a range from a different figure.
    for token in NUMBER.findall(quote):
        try:
            number = float(token.replace(",", "").strip("()")) * (-1 if token.startswith("(") else 1)
        except ValueError:
            continue
        if math.isclose(value, number, rel_tol=1e-9, abs_tol=1e-9):
            return True
    return False


def _shape(raw, company=None):
    if not isinstance(raw, dict):
        raise ValueError("Guidance must be an object.")
    text = lambda key: str(raw.get(key) or "").strip()
    item = {key: text(key) for key in ("metric", "label", "unit", "year", "target_end", "issued_on", "basis", "criterion", "report", "quote")}
    item["page"] = raw.get("page")
    item["lower"], item["upper"] = raw.get("lower"), raw.get("upper")
    if not item["label"] or len(item["label"]) > 120 or not item["unit"] or len(item["unit"]) > 40:
        raise ValueError("A metric label and its printed unit are required.")
    if not 12 <= len(item["quote"]) <= 2000:
        raise ValueError("Quote 12–2,000 characters of the guidance, including its year, measure, unit and bound(s).")
    if not re.fullmatch(r"[0-9a-f]{12}", item["report"]) or not isinstance(item["page"], int) or isinstance(item["page"], bool) or item["page"] < 1:
        raise ValueError("An attached report and a positive page number are required.")
    target, issued = _date(item["target_end"]), _date(item["issued_on"])
    if not target or not issued or item["year"] != f"FY{target.year}" or issued > target:
        raise ValueError("Use an exact annual target date, its FY year, and an issue date on or before the target end.")
    if item["basis"] not in ("consolidated", "standalone"):
        raise ValueError("Choose consolidated or standalone guidance; reporting bases are never mixed.")
    if item["criterion"] not in ("at_least", "at_most", "range"):
        raise ValueError("Choose at least, at most, or within a range.")
    required = {"at_least": ("lower",), "at_most": ("upper",), "range": ("lower", "upper")}[item["criterion"]]
    if any(not _finite(item[key]) for key in required):
        raise ValueError("Every required bound must be a finite number in the printed unit.")
    for key in ("lower", "upper"):
        if key not in required:
            item[key] = None
    if item["criterion"] == "range" and item["lower"] > item["upper"]:
        raise ValueError("The lower bound must not exceed the upper bound.")
    known = {m["key"]: m for m in metrics(company or {})}
    if item["metric"] not in known:
        raise ValueError("That metric is not supported for this company template.")
    if item["metric"] != "kpi" and item["unit"] != known[item["metric"]]["unit"]:
        raise ValueError(f"{known[item['metric']]['label']} must use {known[item['metric']]['unit']}; units are never inferred or converted.")
    return item


def check(raw, reports, page_loader, company=None):
    """Check a proposed observation against the source. Returning it does not save or approve it."""
    checks = []
    def add(name, ok, detail):
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
    try:
        item = _shape(raw, company)
    except (ValueError, TypeError) as exc:
        add("Guidance fields", False, str(exc))
        return {"entry": None, "checks": checks, "status": "rejected"}
    report = next((r for r in reports if r.get("id") == item["report"]), None)
    add("Attached source", report is not None, "The source must be attached to this model.")
    pages = []
    if report:
        try:
            pages = page_loader(report)
        except Exception as exc:
            # Source failures are a failed check, never permission to accept an unverified quote.
            add("Source text available", False, f"Cannot verify the source text: {str(exc)[:200]}")
    page = item["page"]
    text = pages[page - 1][0] if page <= len(pages) else ""
    add("Exact page quote", bool(text) and ai.on_page(item["quote"], [text]), "The exact quoted words must occur on the selected saved page.")
    quote = " ".join(item["quote"].split())
    named = lambda clause: item["label"].casefold() in clause.casefold() if item["metric"] == "kpi" else bool(re.search(WORDS[item["metric"]], clause, re.I))
    clauses = [c.strip() for c in re.split(r";|(?<=[.!?])\s+(?=[A-Z])", quote) if named(c)]
    claim = clauses[0] if len(clauses) == 1 else ""
    add("Single guidance statement", len(clauses) == 1,
        "Quote one statement naming this metric, target year, bound(s), unit and inclusive comparison; other metrics' criteria cannot supply it.")
    target = _date(item["target_end"])
    year = target.year
    year_pattern = rf"\b(?:FY\s*[-']?\s*(?:{year}|{str(year)[-2:]})|{year - 1}\s*[-–/]\s*(?:{year}|{str(year)[-2:]}))\b"
    add("Target year in quote", bool(re.search(year_pattern, claim, re.I)), "The quoted guidance must explicitly identify the target financial year.")
    add("Metric in quote", bool(claim), "The quote must name the selected metric; matching a number alone is insufficient.")
    add("Reporting basis in quote", bool(re.search(rf"\b{item['basis']}\b", claim, re.I)) and not bool(re.search(rf"\b{'standalone' if item['basis'] == 'consolidated' else 'consolidated'}\b", claim, re.I)),
        "Include the source's consolidated or standalone basis in the quoted passage; it is never inferred from a number.")
    unit = item["unit"]
    unit_ok = (bool(re.search(r"\b(?:crore|crores|cr)\b", claim, re.I))
               and bool(re.search(r"\b(?:Rs|INR)\b|₹", claim, re.I))
               and not bool(re.search(r"\b(?:USD|EUR|GBP|dollars?|million|billion|lakhs?)\b|[$€£]", claim, re.I))) if unit == "Rs cr" else (
               bool(re.search(r"%|\bper\s*cent\b|\bpercent\b", claim, re.I))
               and not bool(re.search(r"\bbps\b|\bbasis points\b", claim, re.I))) if unit == "%" else unit.casefold() in claim.casefold()
    add("Printed unit", unit_ok, "The quote must print this unit; no currency, scaling or denominator conversion is assumed.")
    denominator = {"nim": (r"average total assets", "average total assets"),
                   "credit_cost": (r"average (?:advances|loans)", "average advances"),
                   "cost_income": (r"(?:net interest income|NII).*(?:fee|other income)", "NII plus fee and other income")}.get(item["metric"])
    if denominator:
        add("Comparable denominator", bool(re.search(denominator[0], claim, re.I)) and not bool(re.search(
                r"(?:interest[- ]earning|earning) assets" if item["metric"] == "nim" else r"(?:closing|ending|year[- ]end) (?:advances|loans)" if item["metric"] == "credit_cost" else r"gross (?:revenue|income)", claim, re.I)),
            f"The model uses {denominator[1]}; a different or unstated denominator is not comparable.")
    # Only inclusive wording is supported. Strict or negated comparators cannot silently turn into >= / <=.
    minimum = bool(re.search(r"\bat least\b|>=|≥", claim, re.I))
    maximum = bool(re.search(r"\bat most\b|\bup to\b|\bnot exceed\b|<=|≤", claim, re.I))
    range_word = bool(re.search(r"\bbetween\b|\brange\b", claim, re.I))
    unsupported = bool(re.search(r"\b(?:not at least|not at most|not between|not in (?:the )?range|more than|less than|strictly|exclusive|above|below|over|under)\b|(?<![<>=])[<>](?!=)", claim, re.I))
    criterion_ok = {"at_least": minimum and not maximum,
                    "at_most": maximum and not minimum,
                    "range": range_word and not minimum and not maximum}[item["criterion"]] and not unsupported
    metric_pattern = re.escape(item["label"]) if item["metric"] == "kpi" else WORDS[item["metric"]]
    selected = re.search(metric_pattern, claim, re.I)
    comparator = re.search(r"\bat least\b|\bat most\b|\bup to\b|\bnot exceed\b|\bbetween\b|\brange\b|>=|<=|≥|≤", claim, re.I)
    between = claim[selected.end():comparator.start()] if selected and comparator and selected.end() <= comparator.start() else ""
    other_metric = r"\b(?:capex|EBITDA|PAT|net profit|revenue|sales|loan growth|credit cost|cost.to.income|NIM|headcount|order book|advances|loan book|NII|net interest income|PPOP|provisions?)\b"
    competing = bool(re.search(other_metric, between, re.I))
    criterion_ok = criterion_ok and selected is not None and comparator is not None and selected.end() <= comparator.start() and not competing
    add("Comparison criterion", criterion_ok,
        "Use explicit inclusive 'at least', 'at most/up to/not exceed', or 'between/range' wording from the metric's guidance; strict or mixed comparators are not inferred.")
    # A later measure in the same sentence cannot lend its number to this guidance.
    # This also handles comma/and/while clauses that the statement splitter keeps together.
    bound_text = claim[comparator.end():] if criterion_ok else ""
    following_metric = re.search(other_metric, bound_text, re.I)
    if following_metric:
        bound_text = bound_text[:following_metric.start()]
    bounds = [item[k] for k in ("lower", "upper") if item[k] is not None]
    add("Bounds in quote", all(_number_in_quote(x, bound_text) for x in bounds),
        "Each exact signed bound must follow this metric's comparison and precede any other metric.")
    # A known document date constrains claimed issue dates and prevents retrospective statements being scored as guidance.
    report_date = _date(str((report or {}).get("date") or "")[:10])
    add("Issue date", report_date is None or report_date == _date(item["issued_on"]),
        "Use the document's recorded date when available. An undated source may be recorded but will remain unscored.")
    if any(c["pass"] is False for c in checks):
        return {"entry": None, "checks": checks, "status": "rejected"}
    item.update({"source_date_verified": report_date is not None,
                 "id": hashlib.sha1(json.dumps(item, sort_keys=True).encode()).hexdigest()[:12],
                 "file": report.get("file"), "checked": True, "checks": checks,
                 "recorded_at": datetime.now().isoformat(timespec="seconds")})
    return {"entry": item, "checks": checks, "status": "checked"}


def evaluate(company, notes):
    """Saved guidance scored against reported actuals only. No forecast or invented period fills a missing actual."""
    out = []
    dates, hist = company.get("dates") or [], company.get("hist") or []
    actual_basis = (company.get("source") or {}).get("basis")
    labels = model.labels([datetime.fromisoformat(str(d).replace("Z", "+00:00")) if isinstance(d, str) else d for d in dates])
    ratio_rows = None
    for key, raw in notes.items():
        if not key.startswith("guidance:") or not isinstance(raw, dict):
            continue
        result = {**raw, "actual": None, "status": "unavailable", "reason": "Saved guidance is not comparable."}
        out.append(result)
        try:
            item = _shape(raw, company)
        except (ValueError, TypeError):
            result["reason"] = "Saved guidance fields are invalid; check the citation again."
            continue
        if raw.get("checked") is not True or key != f"guidance:{raw.get('id')}":
            result["reason"] = "The saved item has not passed source checks."
            continue
        if raw.get("source_date_verified") is not True:
            result["reason"] = "The source has no verified issue date; a retrospective statement cannot be scored as prior guidance."
            continue
        match = [i for i, d in enumerate(dates) if str(d)[:10] == item["target_end"]]
        if not match:
            last = max((str(d)[:10] for d in dates), default="")
            result.update(status="pending" if item["target_end"] > last else "unavailable", reason="The exact target annual period has not been reported." if item["target_end"] > last else "No actual matches the exact target period; fiscal years are never interpolated.")
            continue
        if actual_basis not in ("consolidated", "standalone") or actual_basis != item["basis"]:
            result["reason"] = "Reporting basis is unknown or differs from the guidance; standalone and consolidated figures are never mixed."
            continue
        if len(match) != 1:
            result["reason"] = "More than one reported row matches the period."
            continue
        i = match[0]
        metric = item["metric"]
        if item["unit"] == "%" or metric in ("revenue", "ebitda", "pat", "nii", "ppop", "provisions"):
            if i == 0 or not 350 <= (_date(item["target_end"]) - _date(str(dates[i - 1])[:10])).days <= 380:
                result["reason"] = "A comparable full annual period is required for flow and ratio guidance."
                continue
        value = None
        if metric == "kpi":
            note = notes.get(f"ar:kpis:{item['year']}") or {}
            candidates = [r for r in note.get("rows", []) if isinstance(r, dict) and r.get("label") == item["label"] and r.get("unit") == item["unit"]] if isinstance(note, dict) and note.get("year") == item["year"] else []
            if len(candidates) == 1:
                value = candidates[0].get("amount")
            else:
                result["reason"] = "No unique approved KPI has the exact label, printed unit and target year."
                continue
        elif item["unit"] == "%":
            if ratio_rows is None:
                ratio_rows = (lender.ratios if company.get("kind") == "lender" else model.ratios)(hist)
            ratio = ratio_rows[i].get(metric)
            value = ratio * 100 if _finite(ratio) else None
        else:
            value = hist[i].get(metric)
        if not _finite(value):
            result["reason"] = "The reported metric is missing or invalid; it is not replaced with zero."
            continue
        lower, upper = item["lower"], item["upper"]
        met = (lower is None or value >= lower - 1e-9) and (upper is None or value <= upper + 1e-9)
        result.update(actual=value, status="achieved" if met else "missed", reason=f"Reported {labels[i]}, {actual_basis}; compared in the original unit.")
    return sorted(out, key=lambda r: (r.get("target_end", ""), r.get("recorded_at", "")), reverse=True)
