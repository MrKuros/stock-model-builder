"""US companies by ticker, from the SEC's free public data (EDGAR), by rules (no AI).

Where the data comes from:
- www.sec.gov/files/company_tickers.json: each ticker's CIK (the SEC's number for a company).
- data.sec.gov/submissions/CIK##########.json: the company's name, industry code (SIC) and fiscal year end.
- data.sec.gov/api/xbrl/companyfacts/CIK##########.json: every US-GAAP number the company tagged in its 10-K
  (yearly) and 10-Q (quarterly) reports, each with its unit, period and the filing it came from.
SEC data is public-domain US government data, so it is read on demand, cached, and each year links to its 10-K.

The SEC's fair-access rules ask every program to name itself and a contact in its User-Agent and to make at most ten
requests a second. The User-Agent comes from the SEC_USER_AGENT setting (your app name and email, in .env locally or
in the Vercel project's environment when hosted); this code never adds a name or contact of its own. Without the
setting it sends a plain app name, and when the SEC refuses that, the message says how to set it.

The numbers fill the same lines an Indian company's results filings do (model.filing_row), so the whole engine works
unchanged. A US company's amounts are in US$ million and its share counts in millions (an Indian company's are in Rs
crore and crore shares); the company carries currency "USD" so every label says so. US-GAAP concepts are read by
rules with fallbacks across the common alternative tags (first found for a period wins); nothing is company-specific.
"""
import hashlib
import os
import re
import urllib.error
from datetime import date, datetime, timedelta

from backend import model, sources

HOSTS = frozenset({"data.sec.gov", "www.sec.gov"})
TICKERS = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{:010d}.json"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
FILING = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accn}-index.htm"
GAP = 0.2  # seconds between requests: five a second, half the SEC's limit
UA_ENV = "SEC_USER_AGENT"
APP_UA = "stock-model-builder (open-source research app)"  # sent only when SEC_USER_AGENT isn't set
TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")  # AAPL, BRK-B, BF.B
CIK = re.compile(r"\d{1,10}")
LIST_AGE, FACTS_AGE = 24 * 3600, 6 * 3600  # the ticker list changes rarely; facts when a company files
MAX_FACTS = 40 << 20  # a large company's facts file runs 5-10 MB
YEARS = 10  # annual years kept, as for an Indian company (server.FETCH_YEARS)
REFUSED = ("The SEC refused the request. It asks every app to say who is asking: set SEC_USER_AGENT to your app name "
           "and email (for example SEC_USER_AGENT=\"My Research me@example.com\") in the .env file on your computer, or "
           "in the Vercel project's environment variables for the hosted site, then restart the app. You can also type "
           "the company's CIK number instead of its ticker.")

# The SEC's industry codes (SIC) of banks, other lenders and insurers: the model doesn't fit them (in India they take
# the lender template; there's none for US companies).
LENDER_SIC = ((6000, 6199), (6300, 6411))
NOT_LENDERS = "US banks, lenders and insurers aren’t supported: their numbers need a lender’s model, which reads Indian filings only."

# std key -> US-GAAP concepts; for each period the first concept that has a value wins
FLOWS = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet"),
    "cost": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices"),
    "op_income": ("OperatingIncomeLoss",),
    "dep": ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization", "Depreciation"),
    "interest": ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense"),
    "pbt": ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
    "tax": ("IncomeTaxExpenseBenefit",),
    "pat": ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "cfi": ("NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"),
    "cff": ("NetCashProvidedByUsedInFinancingActivities", "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations"),
    "purchase_ppe": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "dividends_paid": ("PaymentsOfDividends", "PaymentsOfDividendsCommonStock"),
}
STOCKS = {  # positions at the period end
    "total_assets": ("Assets",),
    "equity_parent": ("StockholdersEquity",),
    "equity": ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
    "nci": ("MinorityInterest",),
    "paid_in": ("CommonStocksIncludingAdditionalPaidInCapital",),
    "common_stock": ("CommonStockValue",),
    "apic": ("AdditionalPaidInCapital", "AdditionalPaidInCapitalCommonStock"),
    "cash": ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"),
    "investments_current": ("ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
                            "AvailableForSaleSecuritiesCurrent"),
    # equity-method stakes are usually inside long-term investments, so they count only when nothing else is filed
    "investments_noncurrent": ("LongTermInvestments", "MarketableSecuritiesNoncurrent",
                               "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent", "AvailableForSaleSecuritiesNoncurrent",
                               "EquityMethodInvestments"),
    "receivables": ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"),
    "inventory": ("InventoryNet",),
    "payables": ("AccountsPayableCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"),
    "ppe": ("PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"),
    "goodwill": ("Goodwill",),
    "intangibles": ("IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"),
    # debt, put together in _debt()
    "ltd_noncurrent": ("LongTermDebtNoncurrent",),
    "ltd_lease_noncurrent": ("LongTermDebtAndCapitalLeaseObligations",),  # long-term debt with finance leases in it
    "ltd_total": ("LongTermDebt",),
    "ltd_current": ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    "ltd_due_12m": ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",),
    "debt_current": ("DebtCurrent",),
    "short_term": ("ShortTermBorrowings", "CommercialPaper"),
    "lease_noncurrent": ("FinanceLeaseLiabilityNoncurrent",),
    "lease_current": ("FinanceLeaseLiabilityCurrent",),
}
FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A")
# DCF starting points for a US company (an Indian one's are model.VALUATION): the 10-year Treasury yield near 4.25%
# (late 2026), a 5% equity risk premium (the extra return investors want from shares) and 3% long-run growth in US$.
# ponytail: fixed numbers, like India's; you change them on DCF valuation
VALUATION = {**model.VALUATION, "rf": 0.0425, "erp": 0.05, "g": 0.03}
ANNUAL, QUARTER = (350, 380), (80, 100)  # days a fiscal year (52 or 53 weeks too) and a quarter run


class Client(sources.Client):
    """sources.Client for the SEC's hosts: its User-Agent, no home page first, and a refusal that says how to fix it."""

    def __init__(self, cache, ua=None):
        ua = (ua or os.environ.get(UA_ENV) or "").strip() or APP_UA
        super().__init__(cache, HOSTS, None, GAP, "The SEC", {"Accept": "application/json", "User-Agent": ua})

    def _why(self, e):
        if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
            return REFUSED
        return super()._why(e)


def ticker(s):
    """A US ticker or a CIK number, strictly, or ValueError: nothing else ever reaches a URL."""
    s = (s or "").strip().upper()
    if not (TICKER.fullmatch(s) or CIK.fullmatch(s)):
        raise ValueError("A US ticker is letters (like AAPL or BRK-B); a CIK is the SEC's number for the company.")
    return s


def cik_of(c, t):
    """(CIK, ticker) for a ticker (the SEC's list) or a CIK typed as a number (no list needed)."""
    if CIK.fullmatch(t):
        return int(t), None
    rows, _ = c.json(TICKERS, LIST_AGE)
    for r in (rows.values() if isinstance(rows, dict) else rows):
        if str(r.get("ticker", "")).upper() == t.replace(".", "-") or str(r.get("ticker", "")).upper() == t:
            return int(r["cik_str"]), str(r["ticker"]).upper()
    raise sources.NotFound(f"The SEC has no listed company with the ticker {t}. Check it, or type its CIK number.")


def lender_sic(sic):
    try:
        n = int(sic)
    except (TypeError, ValueError):
        return False
    return any(a <= n <= b for a, b in LENDER_SIC)


def _days(x):
    return (date.fromisoformat(x["end"]) - date.fromisoformat(x["start"])).days if x.get("start") else None


def _index(facts, concept, unit="USD"):
    """{(start or None, end): (value, filed, form, accn)} of one concept from 10-K and 10-Q reports; the latest filed
    wins (a later report's restated figure)."""
    out = {}
    for x in ((facts.get("us-gaap") or {}).get(concept) or {}).get("units", {}).get(unit) or ():
        if x.get("form") not in FORMS or not isinstance(x.get("val"), (int, float)):
            continue
        k = (x.get("start"), x["end"])
        if k not in out or x.get("filed", "") >= out[k][1]:
            out[k] = (float(x["val"]), x.get("filed", ""), x["form"], x.get("accn"))
    return out


def _month_end(iso):
    """The nearest month end: a 52/53-week year ending Sat 26 Sep 2026 is the Sep 2026 year; one ending 1 Oct 2025 is
    Sep 2025. Quarters line up with years this way (model.filing_quarters works out the fourth by month ends)."""
    d = date.fromisoformat(iso)
    if d.day <= 15:
        d = d.replace(day=1) - timedelta(days=1)
    return model._month_end(datetime(d.year, d.month, 1), 0)


def _ytd(ix, start, end):
    """A quarter's value from year-to-date figures (10-Q cash flows are year to date): the period to `end` less the
    one to the day before `start`, both from the same fiscal-year start."""
    before = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    for (s, e), v in ix.items():
        if e == end and s and s < start and (s, before) in ix:
            return v[0] - ix[(s, before)][0]
    return None


def _value(ixs, start, end, quarter=False):
    """The first concept with a value for the period (start None = a position at `end`)."""
    for ix in ixs:
        v = ix.get((start, end))
        if v is not None:
            return v[0] / 1e6
        if quarter and start:
            q = _ytd(ix, start, end)
            if q is not None:
                return q / 1e6
    return None


def _debt(f):
    """Borrowings by rules from what was filed: long-term (non-current, or the total less the current part) plus
    short-term (DebtCurrent when filed, else the current part of long-term debt plus short-term borrowings or
    commercial paper). A company that files no current part of long-term debt (its own tag) gets the principal due in
    the next 12 months from the debt note. Finance leases go to the lease lines unless already inside long-term debt."""
    g = f.get
    nc, cur = g("ltd_noncurrent"), g("ltd_current")
    if nc is None and g("ltd_lease_noncurrent") is not None:
        nc = g("ltd_lease_noncurrent")
        f.pop("lease_noncurrent", None)  # already inside
    if nc is None and g("ltd_total") is not None:
        nc = g("ltd_total") - (cur or 0.0)
    if cur is None and nc is not None and g("debt_current") is None:
        cur = g("ltd_due_12m")
    current = g("debt_current") if g("debt_current") is not None else (cur or 0.0) + (g("short_term") or 0.0)
    f["borrowings_noncurrent"], f["borrowings_current"] = nc or 0.0, current
    for k in ("ltd_noncurrent", "ltd_lease_noncurrent", "ltd_total", "ltd_current", "ltd_due_12m", "debt_current", "short_term"):
        f.pop(k, None)


def _lines(f):
    """filing_row's lines from the US-GAAP values: paid-in capital as share capital, cost of revenue as COGS, and
    other income = PBT + interest - operating income (non-operating income and expense other than interest), so
    EBITDA = operating income + D&A."""
    if f.get("paid_in") is not None:
        f["share_cap"] = f.pop("paid_in")
    else:
        f["share_cap"] = (f.get("common_stock") or 0.0) + (f.get("apic") or 0.0)
    f.pop("common_stock", None), f.pop("apic", None)
    if f.get("cost") is not None:
        f["purchases"] = f.pop("cost")  # filing_row's COGS = materials + purchases + change in inventories
    op = f.pop("op_income", None)
    if f.get("interest") is None and f.get("pbt") is not None:
        f["interest"] = 0.0  # not filed on its own (inside other income, net): other income then carries it
    if op is not None and f.get("pbt") is not None:
        f["other_income"] = f["pbt"] + (f.get("interest") or 0.0) - op
        if f.get("revenue") is not None:
            f["total_exp"] = f["revenue"] - op + (f.get("interest") or 0.0)  # quarters: expenses = revenue - EBITDA
    for k in ("purchase_ppe", "dividends_paid"):
        if f.get(k) is not None:
            f[k] = -abs(f[k])  # paid out, as the Indian filings carry them
    if f.get("payables") is not None and f.get("total_assets") is not None and f["payables"] > f["total_assets"]:
        f.pop("payables")
    return {k: v for k, v in f.items() if v is not None}


def filings(facts, years=YEARS, quarters=12):
    """A companyfacts file -> (annual, quarter): plain dicts in parse_xbrl's shape ({kind, period_end, facts, ...}),
    newest first, amounts in US$ million. Years are the fiscal years the 10-Ks report (a 52/53-week year too); a
    quarter is a 10-Q's three months (cash-flow lines worked out from year-to-date figures)."""
    f = facts.get("facts") or {}
    ix = {k: [_index(f, c) for c in cs] for k, cs in {**FLOWS, **STOCKS}.items()}
    ends = {}  # fiscal year end -> (start, 10-K accession, filed)
    for pix in ix["pat"] + ix["revenue"]:
        for (s, e), (_, filed, form, accn) in pix.items():
            if s and form.startswith("10-K") and ANNUAL[0] <= _days({"start": s, "end": e}) <= ANNUAL[1]:
                if e not in ends or filed < ends[e][2]:  # the first 10-K that reported the year links to it
                    ends[e] = (s, accn, filed)
    qs = {}
    for pix in ix["revenue"] + ix["pat"]:
        for (s, e), (_, _, form, _) in pix.items():
            if s and form.startswith("10-Q") and QUARTER[0] <= _days({"start": s, "end": e}) <= QUARTER[1]:
                qs.setdefault(e, s)

    def period(kind, s, e, accn=None, filed=None):
        vals = {k: _value(ix[k], s if k in FLOWS else None, e, kind == "quarter")
                for k in (FLOWS if kind == "quarter" else ix)}
        if kind == "annual":
            _debt(vals)
        end = _month_end(e)
        return {"kind": kind, "period_start": s, "period_end": end.date().isoformat(), "date": e, "consolidated": True,
                "accn": accn, "filed": filed, "facts": _lines(vals)}

    annual = [period("annual", ends[e][0], e, ends[e][1], ends[e][2]) for e in sorted(ends, reverse=True)[:years]]
    quarter = [period("quarter", qs[e], e) for e in sorted(qs, reverse=True)[:quarters]]
    return annual, quarter


def shares(facts):
    """(shares outstanding in millions, as-of date, where from): the cover page's latest count (dei), else the
    latest diluted weighted average from the accounts; (None, None, None) when neither is filed."""
    f = facts.get("facts") or {}
    rows = ((f.get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}).get("units", {}).get("shares") or []
    if rows:
        last = max(x["end"] for x in rows)
        accn = max((x for x in rows if x["end"] == last), key=lambda x: x.get("filed", ""))["accn"]
        # several share classes on one cover page are added up
        n = sum({x["val"] for x in rows if x["end"] == last and x["accn"] == accn})
        if n > 0:
            return n / 1e6, last, "cover page of the latest report"
    ix = _index(f, "WeightedAverageNumberOfDilutedSharesOutstanding", "shares")
    if ix:
        (s, e), v = max(ix.items(), key=lambda kv: kv[0][1])
        return v[0] / 1e6, e, "diluted weighted average of the latest period"
    return None, None, None


def filing_link(cik, accn):
    return FILING.format(cik=int(cik), nodash=accn.replace("-", ""), accn=accn) if accn else None


def attached(cik, annual):
    """The annual periods as the model's attached filings (server.Filing): payables, finance leases and cash-flow
    capex reach the history through model.upgrade, as an Indian results filing's do."""
    return [{"id": hashlib.sha1(f"{cik}{x['accn']}{x['period_end']}".encode()).hexdigest()[:12],
             "file": f"SEC 10-K {model.fy(model._iso(x['period_end']))} ({x['accn']})", "kind": "annual",
             "company": None, "period_start": x["period_start"], "period_end": x["period_end"], "consolidated": True,
             "facts": x["facts"], "unmapped": [], "checks": []} for x in annual]


# ---------- labels: a US company's amounts read $ million, not Rs crore ----------

_WORDS = ((re.compile(r"\bRs\.?\s?(?=[\d(−-])"), "$"), (re.compile(r"\bRs\.?\s$"), "$"), (re.compile(r"₹\s?"), "$"), (re.compile(r"\bRs\b\.?"), "$"),
          (re.compile(r"\bINR\b"), "USD"), (re.compile(r"\bcrores?\b"), "million"), (re.compile(r"\bCrores?\b"), "Million"),
          (re.compile(r"\bcr\b"), "m"),
          (re.compile(r"\b(\d{1,2})((?:,\d\d)+),(\d{3})\b"), lambda m: f"{int(m.group(0).replace(',', '')):,}"))


def usd_text(s):
    """Rs crore words and Indian digit grouping -> $ million and US grouping: "Rs 1,64,177 cr" -> "$164,177 m".
    Mirrors web/src/units.ts."""
    for rx, to in _WORDS:
        s = rx.sub(to, s)
    return s


def relabel(wb):
    """Every text cell of an exported workbook in US$ million (model.to_excel for a US company)."""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if not isinstance(v, str):
                    continue
                # a formula: only its quoted text ("CMP Rs "&...), never its numbers or references
                t = re.sub(r'"[^"]*"', lambda m: usd_text(m.group(0)), v) if v.startswith("=") else usd_text(v)
                if t != v:
                    c.value = t
