"""Insurers, life and general: a template by rules only, beside lender.py's for banks and NBFCs. A year from the
insurer's results filing, defaults, a projection, a valuation, forensic checks and an Excel workbook with live
formulas. Never imports ai.

Where the numbers come from:
- NSE's integrated filing (financials) XBRL on nsearchives.nseindia.in. Insurers file it in SEBI's insurance formats
  (INTEGRATED_FILING_LI_... for life, _GI_... for general) from the June 2024 quarter, so the annual results start
  at FY2025: two or three years so far. model.parse_xbrl reads them with LIFE_TAGS or GENERAL_TAGS.
- Embedded value (EV) and value of new business (VNB) are in no filing. You type them for a year (notes
  "adj:insurer:FY2026" {ev, vnb}), or approve them read from the investor presentation with page quotes (the
  annual-report topic "insurer", notes "ar:insurer:FY2026"). Nothing is guessed: without EV a life insurer has no
  fair value.

Plain terms. GWP: gross written premium, all premium sold in the year. NWP: what is kept after reinsurance. NEP: the
part of premium earned in the year (cover already given). Loss ratio: claims / NEP. Expense ratio: commission and
operating costs / NWP. Combined ratio: the two added; under 100% means underwriting itself makes money. APE:
new-business premium with single premiums counted at a tenth (first-year regular premium + 10% of single premium).
VNB: the value of profits expected from the year's new policies. EV: net worth plus the value of profits expected
from policies already sold. Solvency ratio: available capital / the capital IRDAI requires (1.5x is its control
level)."""
import math
import statistics
from types import SimpleNamespace

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from backend import lender, model
from backend.model import SCENARIOS, _div, expand, fy, labels

# ---------- reading the filings ----------

LIFE_TAGS = {  # SEBI's life insurance results format (IntegratedFinance_LI)
    "IncomeFirstYearPremium": "fyp", "IncomeRenewalPremium": "renewal", "IncomeSinglePremium": "single",
    "GrossPremiumIncome": "gross_premium", "NetPremiumIncome": "net_premium",
    "NetCommission": "commission", "Commission": "commission_gross",
    "OperatingExpensesRelatedToInsuranceBusiness": "opex", "BenefitsPaidNet": "benefits",
    "TransferredToShareholdersAccount": "to_shareholders", "IncomeUnderShareholdersAccount": "inv_income_sh",
    "ProfitLossBeforeTax": "pbt", "ProvisionsForTaxes": "tax", "ProfitLossAfterTaxAndExtraordinaryItems": "pat",
    "InvestmentsShareholders": "inv_sh", "InvestmentsPolicyholders": "inv_ph",
    "AssetsHeldToCoverLinkLiabilities": "inv_linked",
    "PersistencyRatio13ThMonth": "persist_13", "PersistencyRatio61ThMonth": "persist_61",
    "ConservationRatio": "conservation_filed",
}
GENERAL_TAGS = {  # SEBI's general insurance results format (IntegratedFinance_GI)
    "GrossPremiumsWritten": "gwp", "NetPremiumWritten": "nwp", "PremiumEarned": "nep", "IncurredClaims": "claims",
    "NetCommission": "commission", "CommissionsAndBrokerageNet": "commission",
    "OperatingExpensesRelatedToInsuranceBusiness": "opex", "PremiumDeficiency": "prem_deficiency",
    "IncomeFromInvestmentsNet": "inv_income_ph", "ShareholdersAccountIncomeFromInvestments": "inv_income_sh",
    "ProfitOrLossBeforeTax": "pbt", "ProvisionForTax": "tax", "ProfitLossAfterTax": "pat", "Investments": "investments",
}
BOTH_TAGS = {  # the balance sheet and solvency, named alike in both formats
    "ShareCapital": "share_cap", "ReservesAndSurplus": "reserves", "Borrowings": "borrowings", "Loans": "loans",
    "FixedAssets": "fixed_assets", "DeferredTaxAsset": "dta", "CashAndBankBalances": "cash",
    "CurrentAssets": "current_assets", "SolvencyRatio": "solvency",
}
MARK = {"GrossPremiumIncome": LIFE_TAGS, "GrossPremiumsWritten": GENERAL_TAGS}  # model.parse_xbrl: which format
# read at the period end; ratios as filed (filing_row scales them)
STOCKS = {"share_cap", "reserves", "borrowings", "loans", "fixed_assets", "dta", "cash", "current_assets", "investments",
          "inv_sh", "inv_ph", "inv_linked"}
RATIOS = {"solvency", "persist_13", "persist_61", "conservation_filed"}


def tags(root_tags):
    """The insurer tags for a filing whose element names are root_tags, or None for anyone else's filing."""
    for mark, t in MARK.items():
        if mark in root_tags:
            return {**t, **BOTH_TAGS}
    return None


def times(v):
    """A filed solvency ratio as times: filers type 1.94 (times), 0.0194 (194% / 100) or 194 (per cent)."""
    # ponytail: no insurer runs below 0.3x or above 30x, so the three forms can't be confused
    return None if v is None or v <= 0 else round(v * 100 if v < 0.3 else v / 100 if v > 30 else v, 6)


def frac(v):
    """A filed persistency or conservation ratio as a fraction: 0.869, or 0.0088 for 88% (SBI Life types percents
    into the fraction field), or 88."""
    return None if v is None or v <= 0 else round(v * 100 if v < 0.05 else v / 100 if v > 1.5 else v, 6)


def kind_of(hist):
    """'life' or 'general' for an insurer's years (life years carry APE, general ones NEP), else None."""
    h = hist[-1] if hist else {}
    return "life" if "ape" in h else "general" if "nep" in h else None


def filing_row(x):
    """An annual results filing's facts (model.parse_xbrl with LIFE_TAGS or GENERAL_TAGS) -> one insurer year, or None
    without premiums, PBT, net profit or share capital. Amounts in Rs crore, ratios as fractions (solvency in times).
    Investments include cash; other assets are loans, fixed assets, deferred tax and current assets less cash, so total
    assets are gross (the filed balance sheet nets current liabilities off the assets)."""
    life = x.get("gross_premium") is not None
    if not (life or x.get("nep") is not None) or x.get("pbt") is None or x.get("pat") is None or not x.get("share_cap"):
        return None
    g = lambda k: x.get(k) or 0.0  # noqa: E731
    inv = g("inv_sh") + g("inv_ph") + g("inv_linked") if life else g("investments")
    cash, other = g("cash"), g("loans") + g("fixed_assets") + g("dta") + g("current_assets") - g("cash")
    r = {"pbt": x["pbt"], "tax": g("tax"), "pat": x["pat"], "dividend": abs(g("dividends_paid")),
         "share_cap": x["share_cap"], "reserves": g("reserves"), "borrowings": g("borrowings"), "investments": inv,
         "cash": cash, "other_assets": other, "total_assets": inv + cash + other, "solvency": times(x.get("solvency"))}
    if life:
        # SBI Life files NetCommission with rewards in it, others only Commission
        com = x["commission"] if x.get("commission") is not None else g("commission_gross")
        r.update({"fyp": g("fyp"), "single": g("single"), "renewal": g("renewal"), "gross_premium": x["gross_premium"],
                  "net_premium": g("net_premium"), "expenses": com + g("opex"), "benefits": g("benefits"),
                  "to_shareholders": g("to_shareholders"), "persist_13": frac(x.get("persist_13")),
                  "persist_61": frac(x.get("persist_61")), "conservation_filed": frac(x.get("conservation_filed")),
                  "ev": None, "vnb": None})
    else:
        # premium deficiency (a reserve when premiums won't cover claims) counts as an expense
        exp, inv_inc = g("commission") + g("opex") + g("prem_deficiency"), g("inv_income_ph") + g("inv_income_sh")
        uw = x["nep"] - g("claims") - exp
        r.update({"gwp": g("gwp"), "nwp": g("nwp"), "nep": x["nep"], "claims": g("claims"), "expenses": exp, "uw": uw,
                  "inv_income": inv_inc, "other": x["pbt"] - uw - inv_inc})
    return r


def derive(rows):
    """Insurer years (filing_row) -> history rows with net worth, the liabilities side, APE (life) and total income
    (life: gross premium; general: NEP), which the library reads as the year's size."""
    out = []
    for r in rows:
        h = dict(r)
        h["equity"] = h["share_cap"] + h["reserves"]
        h["ins_liab"] = h["total_assets"] - h["equity"] - h["borrowings"]
        h["total_liab"] = h["equity"] + h["borrowings"] + h["ins_liab"]
        if "gross_premium" in h:
            h["ape"] = h["fyp"] + 0.1 * h["single"]
            h["total_income"] = h["gross_premium"]
        else:
            h["total_income"] = h["nep"]
        h["chk_bs"] = h["total_assets"] - h["total_liab"]
        out.append(h)
    return out


def from_filings(name, annual, market=None, least=2, quarters=()):
    """An insurer company from annual results filings (one basis), oldest first -> (company, skipped [{year, why}]).
    ValueError with fewer than `least` years. Quarters aren't read yet."""
    years, skipped = {}, []
    for f in annual:
        end = model._iso(f.get("period_end") or "")
        if not end or f.get("kind") != "annual":
            continue
        r = filing_row(f["facts"])
        if r is None:
            skipped.append({"year": fy(end), "why": "the filing has no insurance lines"})
        else:
            years[end] = r
    dates = sorted(years)
    kinds = {"gross_premium" in years[d] for d in dates}
    if len(kinds) > 1:
        raise ValueError("The filings mix the life and general insurance formats, so they can't make one model.")
    if len(dates) < max(least, 1):
        raise ValueError(("No annual results filing in XBRL has an insurer's lines" if not dates else
                          "Only one year of annual results was filed in XBRL (insurers file it from FY2025)")
                         + "; the model needs at least two years.")
    m = market or {}
    return ({"name": name, "kind": "lender", "dates": dates, "hist": derive([years[d] for d in dates]), "quarters": None,
             "market": {"price": m.get("price"), "shares": m.get("shares"), "face_value": m.get("face_value"),
                        "price_hist": [None] * len(dates), "shares_hist": [None] * len(dates)}}, skipped)


def merge(filed, other):
    """Filings win; an earlier model of the same insurer fills only older years. -> (company, filled years,
    mismatches over 1% on the years both have)."""
    have = {d.date() for d in filed["dates"]}
    if kind_of(other["hist"]) != kind_of(filed["hist"]):
        return filed, [], []
    add = [(d, h) for d, h in zip(other["dates"], other["hist"]) if d.date() not in have and d < filed["dates"][0]]
    mism = []
    for d, h in zip(other["dates"], other["hist"]):
        if d.date() in have:
            f = filed["hist"][[x.date() for x in filed["dates"]].index(d.date())]
            for k, line in (("pat", "Net profit"), ("total_income", "Premium")):
                if abs(f[k] - h[k]) > model.MERGE_TOL * max(abs(f[k]), 1.0):
                    mism.append({"year": fy(d), "line": line, "filing": f[k], "export": h[k]})
    co = {**filed, "dates": [d for d, _ in add] + filed["dates"], "hist": [h for _, h in add] + filed["hist"]}
    co["market"] = {**(co.get("market") or {}), "price_hist": [None] * len(co["dates"]),
                    "shares_hist": [None] * len(co["dates"])}
    return co, [fy(d) for d, _ in add], mism


# ---------- EV and VNB: typed by you or read from the investor presentation ----------

KPI_EV, KPI_VNB = ("embedded value", "ev"), ("value of new business", "vnb")
NOT_KPI = ("margin", "unwind", "growth", "return", "ratio", "%", "per share")  # "VNB margin", "EV unwind": not amounts


def _kpi(rows, words):
    """The first row's amount whose label names the figure ("Embedded value (Indian EV)", "VNB"), never a ratio of it."""
    for r in rows or ():
        label = str((r or {}).get("label") or "").strip().lower()
        if any(label == w or label.startswith((w + " (", w + ",")) or (len(w) > 3 and label.startswith(w + " "))
               for w in words) and not any(x in label for x in NOT_KPI) \
                and isinstance(r.get("amount"), (int, float)) and math.isfinite(r["amount"]):
            return float(r["amount"])
    return None


def kpis(notes):
    """{year label: {ev, vnb}} in Rs crore: what you typed ("adj:insurer:FY2026" {ev, vnb}) wins over an approved
    reading of the investor presentation ("ar:insurer:FY2026" rows labelled "Embedded value", "Value of new
    business" or "VNB")."""
    out = {}
    for k, v in (notes or {}).items():
        if not isinstance(v, dict):
            continue
        if k.startswith("ar:insurer:"):
            got = {"ev": _kpi(v.get("rows"), KPI_EV), "vnb": _kpi(v.get("rows"), KPI_VNB)}
        elif k.startswith("adj:insurer:"):
            got = {x: float(v[x]) for x in ("ev", "vnb") if isinstance(v.get(x), (int, float)) and math.isfinite(v[x])
                   and v[x] > 0}
        else:
            continue
        y = k.split(":")[2]
        mine = k.startswith("adj:")
        for x, val in got.items():
            if val is not None and (mine or out.get(y, {}).get(x) is None):
                out.setdefault(y, {})[x] = val
    return out


def with_kpis(co, notes):
    """The company with each year's EV and VNB from the notes (life insurers; others unchanged)."""
    if kind_of(co["hist"]) != "life":
        return co
    k = kpis(notes)
    ys = labels(co["dates"])
    return {**co, "hist": [{**h, "ev": k.get(y, {}).get("ev"), "vnb": k.get(y, {}).get("vnb")} for y, h in zip(ys, co["hist"])]}


# ---------- drivers and layout ----------

G_DRIVERS = [
    ("gwp_growth", "GWP growth", "pct"),
    ("retention", "Retention (NWP % GWP)", "pct"),
    ("earned", "Earned % written (NEP % NWP)", "pct"),
    ("loss_ratio", "Loss ratio (claims % NEP)", "pct"),
    ("expense_ratio", "Expense ratio (commission & opex % NWP)", "pct"),
    ("inv_yield", "Investment yield (% opening investments)", "pct"),
    ("float_pct", "Float % NWP (investments not funded by net worth)", "pct"),
    ("other_pct", "Other income less other costs % NEP", "pct"),
    ("tax_rate", "Tax rate", "pct"),
    ("payout", "Dividend payout", "pct"),
    ("rsm_pct", "Required solvency margin % NWP", "pct"),
    ("solvency_min", "Solvency floor (equity raised below it)", "x"),
]
L_DRIVERS = [
    ("ape_growth", "APE growth (new business)", "pct"),
    ("conservation", "Conservation (renewal % last year's FYP + renewal)", "pct"),
    ("vnb_margin", "VNB margin (VNB % APE)", "pct"),
    ("ev_unwind", "EV unwind (expected return on EV)", "pct"),
    ("exp_ratio", "Expense ratio (commission & opex % gross premium)", "pct"),
    ("roe_stat", "Statutory PAT % opening net worth", "pct"),
    ("payout", "Dividend payout", "pct"),
    ("rsm_pct", "Required solvency margin % gross premium", "pct"),
    ("solvency_min", "Solvency floor (equity raised below it)", "x"),
]
DRIVERS = {"general": G_DRIVERS, "life": L_DRIVERS}
# bull / bear around base, as seed() in web/src/lib.ts: growth +/- 3 pp, loss ratio -/+ 2 pp, VNB margin +/- 2 pp
SHIFT = {"gwp_growth": 0.03, "loss_ratio": -0.02, "ape_growth": 0.03, "vnb_margin": 0.02}
SOLVENCY_FLOOR = 1.5  # IRDAI's control level: below 150% the regulator steps in
UNWIND = 0.09  # ponytail: a typical EV unwind in Indian life insurers' EV walks (8-10%); not filed, so typed over
BALANCE = [
    ("BALANCE SHEET", None, "head"),
    ("Share capital", "share_cap", "num"), ("Reserves", "reserves", "num"), ("Net worth", "equity", "num"),
    ("Borrowings", "borrowings", "num"), ("Insurance liabilities & other", "ins_liab", "num"),
    ("Total liabilities", "total_liab", "num"),
    ("Investments", "investments", "num"), ("Cash & bank balances", "cash", "num"),
    ("Other assets", "other_assets", "num"), ("Total assets", "total_assets", "num"),
    ("", None, None),
    ("CAPITAL", None, "head"),
    ("Required solvency margin (proxy)", "rsm", "num"), ("Solvency ratio", "solvency", "x"),
    ("Equity raised", "raised", "num"),
    ("", None, None),
]
G_LAYOUT = [
    ("ASSUMPTIONS", None, "head"), *[(label, key, kind) for key, label, kind in G_DRIVERS], ("", None, None),
    ("PROFIT & LOSS", None, "head"),
    ("Gross written premium (GWP)", "gwp", "num"), ("Net written premium (NWP)", "nwp", "num"),
    ("Net earned premium (NEP)", "nep", "num"), ("Claims incurred (net)", "claims", "num"),
    ("Commission & operating expenses", "expenses", "num"), ("Underwriting profit", "uw", "num"),
    ("Investment income", "inv_income", "num"), ("Other income less other costs", "other", "num"),
    ("Profit before tax", "pbt", "num"), ("Tax", "tax", "num"), ("Net profit (PAT)", "pat", "num"),
    ("Dividend", "dividend", "num"),
    ("", None, None),
    *BALANCE,
    ("RATIOS", None, "head"),
    ("Combined ratio (loss + expense)", "combined", "pct"), ("Underwriting margin (% NEP)", "uw_margin", "pct"),
    ("Return on equity (RoE)", "roe", "pct"), ("Premium leverage (NWP / net worth)", "nwp_leverage", "x"),
    ("Investment leverage (investments / net worth)", "inv_leverage", "x"),
    ("", None, None),
    ("CHECKS (should be 0)", None, "head"),
    ("Assets - liabilities", "chk_bs", "chk"),
]
L_LAYOUT = [
    ("ASSUMPTIONS", None, "head"), *[(label, key, kind) for key, label, kind in L_DRIVERS], ("", None, None),
    ("PROFIT & LOSS", None, "head"),
    ("First-year premium (regular)", "fyp", "num"), ("Single premium", "single", "num"),
    ("Renewal premium", "renewal", "num"), ("Gross premium", "gross_premium", "num"),
    ("APE (FYP + 10% of single)", "ape", "num"), ("Net premium", "net_premium", "num"),
    ("Commission & operating expenses", "expenses", "num"), ("Benefits paid (net)", "benefits", "num"),
    ("Surplus moved to shareholders", "to_shareholders", "num"),
    ("Profit before tax", "pbt", "num"), ("Tax", "tax", "num"), ("Net profit (PAT)", "pat", "num"),
    ("Dividend", "dividend", "num"),
    ("", None, None),
    *BALANCE,
    ("EMBEDDED VALUE (typed or read from the investor presentation)", None, "head"),
    ("Value of new business (VNB)", "vnb", "num"), ("Embedded value (EV)", "ev", "num"),
    ("Return on EV (RoEV)", "roev", "pct"),
    ("", None, None),
    ("RATIOS", None, "head"),
    ("13th-month persistency (filed)", "persist_13", "pct"), ("61st-month persistency (filed)", "persist_61", "pct"),
    ("Return on equity (RoE)", "roe", "pct"),
    ("", None, None),
    ("CHECKS (should be 0)", None, "head"),
    ("Assets - liabilities", "chk_bs", "chk"),
]
LAYOUT = {"general": G_LAYOUT, "life": L_LAYOUT}
REQUIRED = {"general": ("gwp", "nwp", "nep", "claims", "expenses", "inv_income", "pbt", "tax", "pat", "share_cap",
                        "reserves", "total_assets", "investments"),
            "life": ("fyp", "single", "renewal", "gross_premium", "expenses", "pbt", "tax", "pat", "share_cap",
                     "reserves", "total_assets")}
# driver values the server refuses (server.LENDER_LIMITS' shape): key -> (low, high, why)
LIMITS = {
    "general": {"gwp_growth": (-1.0, None, "premiums would turn negative"),
                "retention": (0.0, 1.0, "an insurer can't keep more premium than it writes"),
                "tax_rate": model.LIMITS["tax_rate"], "payout": model.LIMITS["payout"]},
    "life": {"ape_growth": (-1.0, None, "new business would turn negative"),
             "payout": model.LIMITS["payout"]},
}


# ---------- ratios and defaults ----------

def ratios(hist):
    """Per reported year: the drivers as they were and the ratios beside them. A flow over a balance uses the
    opening balance (investment yield, statutory RoE) or the average (RoE), so the first year has none of those."""
    life = kind_of(hist) == "life"
    out = []
    for i, h in enumerate(hist):
        p = hist[i - 1] if i else None
        eq = (h["equity"] + p["equity"]) / 2 if p else None
        sol = h.get("solvency")
        r = {"tax_rate": _div(h["tax"], h["pbt"]), "payout": _div(h["dividend"], h["pat"]) if h["pat"] > 0 else None,
             "solvency_min": None, "roe": _div(h["pat"], eq), "rsm": h["equity"] / sol if sol else None,
             "raised": None}
        if life:
            ev, pev = h.get("ev"), p and p.get("ev")
            prem = p["fyp"] + p["renewal"] if p else None
            r.update({"ape_growth": _div(h["ape"], p["ape"]) - 1 if p and p["ape"] else None,
                      "conservation": _div(h["renewal"], prem) if prem else h.get("conservation_filed"),
                      "vnb_margin": _div(h["vnb"], h["ape"]) if h.get("vnb") is not None else None, "ev_unwind": None,
                      "exp_ratio": _div(h["expenses"], h["gross_premium"]),
                      "roe_stat": _div(h["pat"], p["equity"]) if p and p["equity"] > 0 else None,
                      "rsm_pct": _div(r["rsm"], h["gross_premium"]) if r["rsm"] else None,
                      "roev": (ev - pev + h["dividend"]) / pev if ev is not None and pev else None})
        else:
            inv = lambda x: x["investments"] + x["cash"]  # noqa: E731
            r.update({"gwp_growth": _div(h["gwp"], p["gwp"]) - 1 if p and p["gwp"] else None,
                      "retention": _div(h["nwp"], h["gwp"]), "earned": _div(h["nep"], h["nwp"]),
                      "loss_ratio": _div(h["claims"], h["nep"]), "expense_ratio": _div(h["expenses"], h["nwp"]),
                      "inv_yield": _div(h["inv_income"], inv(p)) if p and inv(p) > 0 else None,
                      "float_pct": _div(inv(h) - h["equity"] - h["borrowings"], h["nwp"]),
                      "other_pct": _div(h["other"], h["nep"]),
                      "rsm_pct": _div(r["rsm"], h["nwp"]) if r["rsm"] else None,
                      "uw_margin": _div(h["uw"], h["nep"]),
                      "nwp_leverage": _div(h["nwp"], h["equity"]), "inv_leverage": _div(inv(h), h["equity"])})
            r["combined"] = r["loss_ratio"] + r["expense_ratio"] if None not in (r["loss_ratio"], r["expense_ratio"]) else None
        out.append(r)
    return out


def _window(hist, years, exclude, labels_):
    keep = [i for i in range(len(hist)) if not labels_ or labels_[i] not in exclude]
    return keep[-years:] or list(range(len(hist)))


def defaults(hist, years=3, exclude=(), labels_=None):
    """Rule defaults over the last 3 reported years (a year you leave out is skipped): growth is the median of the
    year-on-year growth, ratios are ratios of sums (each year weighted by its size), and the balance-sheet links
    (float, required solvency margin) are the last year's, so the first projected year starts where the books end.
    Life: VNB margin is the last year's VNB / APE (0 until you type VNB), EV unwind the typical UNWIND."""
    w = _window(hist, years, exclude, labels_)
    if len(hist) < 2:
        raise ValueError("Needs at least two reported years.")
    r, ros, last = ratios(hist), model._ros, hist[-1]
    grow = lambda k: statistics.median(xs) if (xs := [r[i][k] for i in w if r[i][k] is not None]) else 0.0  # noqa: E731
    tax = [(hist[i]["tax"], hist[i]["pbt"]) for i in w if hist[i]["pbt"] > 0]
    d = {"payout": min(max(ros([(hist[i]["dividend"], hist[i]["pat"]) for i in w if hist[i]["pat"] > 0]), 0.0), 1.0),
         "solvency_min": SOLVENCY_FLOOR}
    if kind_of(hist) == "life":
        prior = [i for i in w if i > 0]
        vnb = last.get("vnb")
        d.update({"ape_growth": grow("ape_growth"),
                  "conservation": ros([(hist[i]["renewal"], hist[i - 1]["fyp"] + hist[i - 1]["renewal"]) for i in prior])
                  if prior else (last.get("conservation_filed") or 0.0),
                  "vnb_margin": vnb / last["ape"] if vnb is not None and last["ape"] > 0 else 0.0,
                  "ev_unwind": UNWIND,
                  "exp_ratio": ros([(hist[i]["expenses"], hist[i]["gross_premium"]) for i in w]),
                  "roe_stat": ros([(hist[i]["pat"], hist[i - 1]["equity"]) for i in prior]) if prior else 0.0,
                  "rsm_pct": r[-1]["rsm_pct"] or 0.0})
    else:
        inv = lambda x: x["investments"] + x["cash"]  # noqa: E731
        prior = [i for i in w if i > 0]
        d.update({"gwp_growth": grow("gwp_growth"),
                  "retention": min(ros([(hist[i]["nwp"], hist[i]["gwp"]) for i in w]), 1.0),
                  "earned": ros([(hist[i]["nep"], hist[i]["nwp"]) for i in w]),
                  "loss_ratio": ros([(hist[i]["claims"], hist[i]["nep"]) for i in w]),
                  "expense_ratio": ros([(hist[i]["expenses"], hist[i]["nwp"]) for i in w]),
                  "inv_yield": ros([(hist[i]["inv_income"], inv(hist[i - 1])) for i in prior]) if prior else 0.0,
                  "float_pct": r[-1]["float_pct"] or 0.0,
                  "other_pct": ros([(hist[i]["other"], hist[i]["nep"]) for i in w]),
                  "tax_rate": min(max(ros(tax), 0.0), 1.0),
                  "rsm_pct": r[-1]["rsm_pct"] or 0.0})
    return d


def default_notes(hist, exclude=(), labels_=None):
    """Where a default isn't the usual rule's: {driver: words} for the Forecast page."""
    if kind_of(hist) != "life":
        return {}
    y = labels_[-1] if labels_ else "the last year"
    return {"ev_unwind": "typical 9% (not filed): type the company's own from its EV walk",
            **({} if hist[-1].get("vnb") is not None else
               {"vnb_margin": f"0 until you type {y}'s VNB (Valuation page)"})}


# ---------- projection ----------

def project(hist, a, n=5):
    """The insurer's premiums, profit and capital, n years. a: {driver: float or [n floats]}. Net worth rolls forward
    with PAT less dividend; when the solvency ratio (net worth / required margin) would fall under the floor, equity is
    raised to the floor at year end (shown, and in the valuation as a negative dividend). No circularity: investment
    income runs on the opening investments, a life insurer's PAT on opening net worth."""
    at = lambda k, t: a[k][t] if isinstance(a[k], list) else a[k]  # noqa: E731
    life = kind_of(hist) == "life"
    keys = [k for k, _, _ in DRIVERS["life" if life else "general"]]
    p, out = hist[-1], []
    mix = _div(p["investments"], p["investments"] + p["cash"]) if p["investments"] + p["cash"] else 1.0
    for t in range(n):
        x = {k: at(k, t) for k in keys}
        c = dict(x)
        if life:
            c["fyp"], c["single"] = p["fyp"] * (1 + x["ape_growth"]), p["single"] * (1 + x["ape_growth"])
            c["ape"] = c["fyp"] + 0.1 * c["single"]
            c["renewal"] = x["conservation"] * (p["fyp"] + p["renewal"])
            c["gross_premium"] = c["total_income"] = c["fyp"] + c["single"] + c["renewal"]
            c["expenses"] = x["exp_ratio"] * c["gross_premium"]
            c["pat"] = x["roe_stat"] * p["equity"]
            size = c["gross_premium"]
        else:
            c["gwp"] = p["gwp"] * (1 + x["gwp_growth"])
            c["nwp"] = x["retention"] * c["gwp"]
            c["nep"] = c["total_income"] = x["earned"] * c["nwp"]
            c["claims"] = x["loss_ratio"] * c["nep"]
            c["expenses"] = x["expense_ratio"] * c["nwp"]
            c["uw"] = c["nep"] - c["claims"] - c["expenses"]
            c["inv_income"] = x["inv_yield"] * (p["investments"] + p["cash"])
            c["other"] = x["other_pct"] * c["nep"]
            c["pbt"] = c["uw"] + c["inv_income"] + c["other"]
            c["tax"] = max(0.0, c["pbt"] * x["tax_rate"])
            c["pat"] = c["pbt"] - c["tax"]
            size = c["nwp"]
        c["dividend"] = max(0.0, c["pat"] * x["payout"])
        c["rsm"] = x["rsm_pct"] * size
        c["raised"] = max(0.0, x["solvency_min"] * c["rsm"] - (p["equity"] + c["pat"] - c["dividend"]))
        c["share_cap"] = p["share_cap"]
        c["reserves"] = p["reserves"] + c["pat"] - c["dividend"] + c["raised"]
        c["equity"] = c["share_cap"] + c["reserves"]
        c["solvency"] = c["equity"] / c["rsm"] if c["rsm"] > 0 else None
        c["borrowings"] = p["borrowings"]
        avg_e = (p["equity"] + c["equity"]) / 2
        c["roe"] = c["pat"] / avg_e if avg_e > 1e-6 else None
        if life:
            c["vnb"] = x["vnb_margin"] * c["ape"]
            ev0 = p.get("ev")
            c["ev"] = None if ev0 is None else ev0 * (1 + x["ev_unwind"]) + c["vnb"] - c["dividend"] + c["raised"]
            c["roev"] = (c["ev"] - ev0 + c["dividend"] - c["raised"]) / ev0 if ev0 else None
            # ponytail: the life balance sheet beyond net worth (policyholders' funds, linked assets) isn't projected
            for k in ("net_premium", "benefits", "to_shareholders", "pbt", "tax", "investments", "cash", "other_assets",
                      "total_assets", "ins_liab", "total_liab", "persist_13", "persist_61", "chk_bs"):
                c[k] = None
        else:
            book = c["equity"] + c["borrowings"] + x["float_pct"] * c["nwp"]  # investments and cash
            c["investments"], c["cash"] = book * mix, book * (1 - mix)
            c["other_assets"] = p["other_assets"]
            c["total_assets"] = c["investments"] + c["cash"] + c["other_assets"]
            c["ins_liab"] = c["total_assets"] - c["equity"] - c["borrowings"]
            c["total_liab"] = c["equity"] + c["borrowings"] + c["ins_liab"]
            c["combined"] = x["loss_ratio"] + x["expense_ratio"]
            c["uw_margin"] = c["uw"] / c["nep"] if c["nep"] else None
            c["nwp_leverage"] = c["nwp"] / c["equity"] if c["equity"] > 1e-6 else None
            c["inv_leverage"] = book / c["equity"] if c["equity"] > 1e-6 else None
            c["chk_bs"] = c["total_assets"] - c["total_liab"]
        out.append(c)
        p = c
    return out


TRACK = {"general": (("gwp_growth", "GWP growth", 0.03), ("loss_ratio", "Loss ratio", 0.02),
                     ("expense_ratio", "Expense ratio", 0.015), ("inv_yield", "Investment yield", 0.005),
                     ("tax_rate", "Tax rate", 0.05), ("payout", "Dividend payout", 0.05)),
         "life": (("ape_growth", "APE growth", 0.03), ("conservation", "Conservation", 0.02),
                  ("vnb_margin", "VNB margin", 0.015), ("exp_ratio", "Expense ratio", 0.01),
                  ("roe_stat", "Statutory PAT % opening net worth", 0.02), ("payout", "Dividend payout", 0.05))}
TRACK_LINES = {"general": (("gwp", "GWP"), ("nep", "NEP"), ("uw", "Underwriting profit"), ("pat", "PAT")),
               "life": (("ape", "APE"), ("gross_premium", "Gross premium"), ("vnb", "VNB"), ("pat", "PAT"))}


def forecast_record(co, a, proj):
    k = kind_of(co["hist"])
    return lender.forecast_record(co, a, proj, TRACK[k], TRACK_LINES[k])


def track(records, co):
    k = kind_of(co["hist"])
    return lender.track(records, co, TRACK[k], TRACK_LINES[k], ratios)


# ---------- valuation ----------

GRID_MARGIN = (-0.04, -0.02, 0.0, 0.02, 0.04)  # life grid columns: VNB margin + step
IMPACT = {"general": (("gwp_growth", "GWP growth", 0.02), ("loss_ratio", "Loss ratio", 0.02),
                      ("expense_ratio", "Expense ratio", 0.01), ("inv_yield", "Investment yield", 0.005)),
          "life": (("ape_growth", "APE growth", 0.02), ("vnb_margin", "VNB margin", 0.02))}


def _appraisal(rows, ev0, ke, g, shift=0.0):
    """Appraisal value: EV today + the present value of each forecast year's VNB + a terminal value of new business
    (the last year's VNB growing at g forever). shift moves the VNB margin in every year (the grid)."""
    if ev0 is None or not model._clears(ke, g):
        return None
    vnb = [r["ape"] * (r["vnb_margin"] + shift) for r in rows]
    df = [(1 + ke) ** -(t + 1) for t in range(len(rows))]
    pv = [v * d for v, d in zip(vnb, df)]
    tv = vnb[-1] * (1 + g) / (ke - g)
    return {"vnb": vnb, "df": df, "pv": pv, "pv_sum": sum(pv), "tv": tv, "pv_tv": tv * df[-1],
            "value": ev0 + sum(pv) + tv * df[-1]}


def valuation(projs, hist, val, market, inputs=None, note=False):
    """General insurer: residual income from book, as a lender (lender.valuation: P/B, justified P/B, implied RoE,
    the Ke x RoE grid). Life insurer: appraisal value = EV + the value of future new business (each year's VNB
    discounted at Ke, and a terminal value at g), with P/EV, the VNB multiple the price pays and the long-run VNB growth
    it implies. P/B and P/E at CMP for both. Mirrors the Valuation sheet in to_excel()."""
    if kind_of(hist) != "life":
        v = lender.valuation(projs, hist, val, market)
        v["insurer"] = "general"
        if note and inputs and "base" in inputs and not v["error"] and v["shares"]:
            ke, g, b0, sh = v["ke"], v["g"], v["book"], v["shares"]
            v["note"] = {"impact": impact(hist, inputs["base"], ke, g, sh, b0),
                         "roe_scale": [[r, b0 * (r - g) / (ke - g) / sh] for r in lender.ROE_SCALE]}
        return v
    vin, last = {**model.VALUATION, **(val or {})}, hist[-1]
    market = market or {}
    price = model._pos(vin["price"] if vin["price"] is not None else market.get("price"))
    shares = model._pos(vin["shares"] if vin["shares"] is not None else market.get("shares"))
    ke_build = vin["rf"] + vin["beta"] * vin["erp"]
    ke = vin["wacc_override"] if vin["wacc_override"] is not None else ke_build
    g, b0, ev0, vnb0 = vin["g"], last["equity"], last.get("ev"), last.get("vnb")
    error = None
    if not math.isfinite(ke) or ke <= 0:
        error = "Those inputs give no cost of equity. Check the beta, rates and share price."
    elif not model._clears(ke, g):
        error = (f"Ke ({model._pct(ke)}) must be at least 0.5 pp above terminal growth ({model._pct(g)}). "
                 "Lower the growth or raise Ke.")
    elif ev0 is None:
        error = ("No embedded value (EV) for the last reported year. Life insurers are valued on EV, which no filing "
                 "carries: type EV and VNB from the investor presentation below, or read them from it on Documents.")
    ps = lambda x: x / shares if x is not None and shares else None  # noqa: E731
    mcap = price * shares if price and shares else None
    bvps, eps = ps(b0), ps(last["pat"])
    out = {}
    for s, rows in projs.items():
        x = None if error else _appraisal(rows, ev0, ke, g)
        per = ps(x and x["value"])
        e1 = ps(rows[0]["pat"])
        out[s] = {"vnb": x and x["vnb"], "df": x and x["df"], "pv": x and x["pv"], "pv_sum": x and x["pv_sum"],
                  "tv": x and x["tv"], "pv_tv": x and x["pv_tv"], "equity": x and x["value"], "per_share": per,
                  "upside": per / price - 1 if per is not None and price else None,
                  "error": None if error or per is None or per > 0 else "The appraisal value comes out at or below zero.",
                  "vnb_multiple": (x["value"] - ev0) / vnb0 if x and vnb0 else None,
                  "pev_value": x["value"] / ev0 if x and ev0 > 0 else None,
                  "tv_share": x["pv_tv"] / x["value"] if x and x["value"] > 0 else None,
                  "pb_value": per / bvps if per and bvps and bvps > 0 else None,
                  "pe_price": price / e1 if price and e1 and e1 > 0 else None,
                  "pe_value": per / e1 if per and e1 and e1 > 0 else None,
                  "grid": [[ps((_appraisal(rows, ev0, ke + dk, g, dm) or {}).get("value")) if not error else None
                            for dm in GRID_MARGIN] for dk in lender.GRID_KE],
                  "roe_t": None, "justified_pb": None, "fv_jpb": None, "ri": None, "fcff": [], "fix": None}
    base = out.get("base") or {}
    implied_g = None
    if mcap and base.get("pv_sum") is not None and base["vnb"][-1] > 0:
        xx = (mcap - ev0 - base["pv_sum"]) * (1 + ke) ** len(base["vnb"]) / base["vnb"][-1]
        implied_g = (xx * ke - 1) / (xx + 1) if xx > 0 else None
    nb = None
    if note and inputs and "base" in inputs and not error and shares:
        nb = {"impact": impact(hist, inputs["base"], ke, g, shares, b0)}
    return {"kind": "lender", "insurer": "life", "note": nb, "inputs": vin, "price": price, "shares": shares, "ke": ke,
            "ke_build": ke_build, "g": g, "error": error, "book": b0, "bvps": bvps, "abvps": None, "nnpa": None,
            "pb": price / bvps if price and bvps and bvps > 0 else None, "pabv": None,
            "pe": price / eps if price and eps and eps > 0 else None, "implied_roe": None, "implied_ke": None,
            "ev0": ev0, "vnb0": vnb0, "evps": ps(ev0), "pev": mcap / ev0 if mcap and ev0 and ev0 > 0 else None,
            "vnb_multiple_cmp": (mcap - ev0) / vnb0 if mcap and ev0 is not None and vnb0 else None,
            "implied_vnb_g": implied_g,
            "borrowings": 0.0, "cash": 0.0, "investments": 0.0, "wacc": ke, "kd": None,
            "steps": {"ke": lender.GRID_KE, "margin": GRID_MARGIN}, "scenarios": out, "intrinsic": None}


def impact(hist, a, ke, g, shares, b0):
    """Each driver one step down and up, the others at base: value per share either way (the biggest swing first)."""
    life, out = kind_of(hist) == "life", []
    n = len(next(iter(a.values())))
    for k, label, step in IMPACT["life" if life else "general"]:
        vals = []
        for d in (-step, step):
            rows = project(hist, {**a, k: [max(0.0, x + d) for x in a[k]]}, n)
            x = _appraisal(rows, hist[-1].get("ev"), ke, g) if life else lender._ri(rows, b0, ke, g)
            vals.append(x["value"] / shares if x and shares else None)
        out.append({"key": k, "label": label, "step": step, "down": vals[0], "up": vals[1],
                    "swing": abs(vals[1] - vals[0]) if None not in vals else None})
    return sorted(out, key=lambda r: -(r["swing"] or 0))


# ---------- checks ----------

def data_checks(co):
    """PBT - tax = net profit, and 12-month years."""
    issues = []
    for d, h in zip(co["dates"], co["hist"]):
        if abs(h["pbt"] - h["tax"] - h["pat"]) > max(model.TOL, 0.05 * abs(h["pat"])):
            issues.append(f"{fy(d)}: PBT - tax vs net profit off by {h['pbt'] - h['tax'] - h['pat']:,.1f} cr")
    d = co["dates"]
    return issues + [f"{fy(b)}: period is {(b - a).days} days (year-end change?), its growth/ratios are distorted"
                     for a, b in zip(d, d[1:]) if not 330 <= (b - a).days <= 400]


def oneoffs(hist, labels_):
    """A general insurer's tax-rate outlier (a write-back or a write-down), offered for leaving out of the defaults.
    A life insurer's tax is on the shareholders' account only and normally tiny, so it isn't flagged."""
    if kind_of(hist) == "life":
        return []
    out = []
    for i, h in enumerate(hist):
        t = _div(h["tax"], h["pbt"]) if h["pbt"] > 0 else None
        if t is not None and not lender.TAX_ODD[0] <= t <= lender.TAX_ODD[1]:
            out.append({"year": labels_[i], "metric": "tax_rate", "value": t, "typical": 0.25,
                        "note": f"{labels_[i]} tax rate was {model._pct(t)}, against about 25% normally"})
    return out


COMBINED_LEVEL = (1.10, 1.05)  # combined ratio above 110% high, 105% medium: underwriting loses money
COMBINED_UP = (0.05, 0.03, 0.015)  # ... or up this much against the earliest of the last three years
LOSS_UP = (0.05, 0.03, 0.015)  # loss ratio up
SOLVENCY_LOW = (1.5, 1.7, 1.8)  # under 1.5x high (IRDAI's control level), 1.7x medium, 1.8x low
PERSIST_DOWN = (0.04, 0.02, 0.01)  # 13th-month persistency down
PERSIST_LEVEL = (0.70, 0.75)  # ... or under 70% high, 75% medium
VNB_DOWN = (0.04, 0.02, 0.01)  # VNB margin down
EXP_UP = (0.03, 0.015)  # life expense ratio up


def forensic(hist, labels_, notes=None):
    """The insurer's forensic radar, in model.forensic's shape. Rules only, on the reported years; each change is the
    last year against the earliest of the last three (two years is all the XBRL has so far)."""
    out, r, life = [], ratios(hist), kind_of(hist) == "life"
    y, last, pc = labels_[-1], hist[-1], model._pct
    pp = lambda x: f"{x * 100:+.1f} pp"  # noqa: E731

    def add(key, title, sev, value, threshold, years, fact, detail, rule, needs=None):
        out.append({"key": key, "title": title, "severity": sev, "value": value, "threshold": threshold,
                    "years": years, "fact": fact, "detail": detail, "rule": rule, "needs": needs})

    def series(k, src=r):
        return [(labels_[i], x.get(k)) for i, x in enumerate(src) if x.get(k) is not None][-3:]

    def trend(key, title, k, cuts, rule, words, level=None, below=False, src=r, needs="Needs two reported years"):
        xs = series(k, src)
        if len(xs) < 2:
            add(key, title, "not_checked", None, None, [a for a, _ in xs], needs, "Needs two years of it.", rule)
            return
        (y0, a), (y1, b) = xs[0], xs[-1]
        sev = model._sev(a - b if below else b - a, cuts)
        if level:
            sev = model._worst(sev, model._sev(b, level, below=below))
        add(key, title, sev, b, level[1] if level else None, [a for a, _ in xs], f"{words} {pc(b)} in {y1} ({pp(b - a)} vs {y0})",
            f"{words} was {pc(b)} in {y1}, against {pc(a)} in {y0}.", rule)

    rule = (f"Solvency ratio as filed: under {SOLVENCY_LOW[2]}x low, {SOLVENCY_LOW[1]}x medium, {SOLVENCY_LOW[0]}x high "
            "(IRDAI's control level is 1.5x)")
    if last.get("solvency") is None:
        add("capital", "Thin capital", "not_checked", None, None, [], "Solvency not filed",
            "The results filing gives no solvency ratio.", rule)
    else:
        s = last["solvency"]
        add("capital", "Thin capital", model._sev(s, SOLVENCY_LOW, below=True), s, SOLVENCY_LOW[1], [y],
            f"Solvency {s:.2f}x in {y}", f"Available capital was {s:.2f} times what IRDAI requires in {y}.", rule)
    if life:
        trend("persistency", "Policies lapsing (13th-month persistency)", "persist_13", PERSIST_DOWN,
              f"13th-month persistency (policies still paying in their second year) down {PERSIST_DOWN[2] * 100:.0f} pp "
              f"low, {PERSIST_DOWN[1] * 100:.0f} medium, {PERSIST_DOWN[0] * 100:.0f} high; or under "
              f"{pc(PERSIST_LEVEL[1])} medium, {pc(PERSIST_LEVEL[0])} high", "13th-month persistency",
              level=PERSIST_LEVEL, below=True, src=hist)
        trend("vnb_margin", "New-business margin falling", "vnb_margin", VNB_DOWN,
              f"VNB margin (VNB / APE) down {VNB_DOWN[2] * 100:.0f} pp low, {VNB_DOWN[1] * 100:.0f} medium, "
              f"{VNB_DOWN[0] * 100:.0f} high", "VNB margin", below=True,
              needs="Needs VNB for two years: type it, or read it from the investor presentation")
        trend("expenses", "Costs rising (expense ratio)", "exp_ratio", EXP_UP,
              f"Commission and opex / gross premium up {EXP_UP[1] * 100:.1f} pp medium, {EXP_UP[0] * 100:.0f} pp high",
              "Expense ratio")
    else:
        trend("combined", "Underwriting losses (combined ratio)", "combined", COMBINED_UP,
              f"Combined ratio (claims / NEP + costs / NWP) up {COMBINED_UP[2] * 100:.1f} pp low, "
              f"{COMBINED_UP[1] * 100:.0f} medium, {COMBINED_UP[0] * 100:.0f} high; or above {pc(COMBINED_LEVEL[1])} "
              f"medium, {pc(COMBINED_LEVEL[0])} high", "Combined ratio", level=COMBINED_LEVEL)
        trend("loss_ratio", "Claims rising (loss ratio)", "loss_ratio", LOSS_UP,
              f"Claims / NEP up {LOSS_UP[2] * 100:.1f} pp low, {LOSS_UP[1] * 100:.0f} medium, {LOSS_UP[0] * 100:.0f} high",
              "Loss ratio")
    yr, nt = model._note(notes, "related")
    rule = f"Related-party transactions / premium income: above {model.NOTE_SHARE[1]:.0%} medium, {model.NOTE_SHARE[0]:.0%} high"
    top = last["total_income"]
    if nt and isinstance(nt.get("total"), (int, float)) and top > 0:
        sh = nt["total"] / top
        add("related", "Related-party transactions", model._sev(sh, model.NOTE_SHARE), sh, model.NOTE_SHARE[1], [yr],
            f"{pc(sh)} of premium income ({yr})", f"Related-party transactions of {model._cr(nt['total'])} in {yr}.", rule)
    else:
        add("related", "Related-party transactions", "not_checked", None, None, [], "Needs the annual report",
            "Attach an annual report and read its related-party note.", rule, "annual report")
    return out


def key_numbers(hist, labels_):
    """The note's key numbers: the last year against the median of the ones before (model.key_numbers' shape)."""
    r, life = ratios(hist), kind_of(hist) == "life"
    keys = ((("ape_growth", "APE growth", r), ("vnb_margin", "VNB margin", r), ("exp_ratio", "Expense ratio", r),
             ("persist_13", "13th-month persistency", hist), ("roe", "RoE", r)) if life else
            (("combined", "Combined ratio", r), ("loss_ratio", "Loss ratio", r), ("expense_ratio", "Expense ratio", r),
             ("inv_yield", "Investment yield", r), ("roe", "RoE", r)))
    out = []
    for k, label, src in keys:
        xs = [x.get(k) for x in src]
        prev = [x for x in xs[-4:-1] if x is not None]
        out.append({"key": k, "label": label, "kind": "pct", "year": labels_[-1], "last": xs[-1],
                    "typical": statistics.median(prev) if prev else None})
    return out


def cagrs(hist, labels_, years):
    """Every rolling `years`-year CAGR of premium (life: gross premium; general: NEP), model.cagrs' shape."""
    return model.cagrs([{"revenue": h["total_income"]} for h in hist], labels_, years)


def quarter_ratios(co):
    return None  # ponytail: insurers' quarters aren't read yet


def filing_quarters(filings, keep=12, have=None):
    return None


def quarter_row(x):
    return None


def quarter_track(co, proj):
    return None  # no quarters, so no quarter against the forecast year (lender.quarter_track's None)


# ---------- peers ----------

PEERS = {
    "general": (("mcap", "Market cap, Rs crore", "num", 1), ("pb", "P/B", "x", -1), ("pe", "P/E", "x", -1),
                ("gwp", "GWP, Rs crore", "num", 1), ("g3", "GWP growth (CAGR, up to 3 years)", "pct", 1),
                ("combined", "Combined ratio", "pct", -1), ("loss_ratio", "Loss ratio", "pct", -1),
                ("roe", "RoE", "pct", 1), ("solvency", "Solvency ratio", "x", 1)),
    "life": (("mcap", "Market cap, Rs crore", "num", 1), ("pb", "P/B", "x", -1), ("pe", "P/E", "x", -1),
             ("pev", "P/EV", "x", -1), ("ape", "APE, Rs crore", "num", 1),
             ("g3", "APE growth (CAGR, up to 3 years)", "pct", 1), ("vnb_margin", "VNB margin", "pct", 1),
             ("persist_13", "13th-month persistency", "pct", 1), ("roe", "RoE", "pct", 1),
             ("solvency", "Solvency ratio", "x", 1)),
}


def peer_metrics(hist, price=None, shares=None):
    """An insurer's comparison measures from its last reported year, at a price and share count."""
    h, n, r = hist[-1], len(hist), ratios(hist)[-1]
    mcap = price * shares if price and shares and price > 0 and shares > 0 else None
    life, k = kind_of(hist) == "life", min(3, len(hist) - 1)
    size = "ape" if life else "gwp"
    out = {"mcap": mcap, "pb": mcap / h["equity"] if mcap and h["equity"] > 0 else None,
           "pe": mcap / h["pat"] if mcap and h["pat"] > 0 else None, size: h[size],
           "g3": model._cagr(hist[n - 1 - k][size], h[size], k) if k else None, "roe": r["roe"],
           "solvency": h.get("solvency")}
    if life:
        out.update(pev=mcap / h["ev"] if mcap and h.get("ev") else None, vnb_margin=r["vnb_margin"],
                   persist_13=h.get("persist_13"))
    else:
        out.update(combined=r["combined"], loss_ratio=r["loss_ratio"])
    return out


# ---------- Excel ----------

HIST_FORMULA = {"equity": "={share_cap}+{reserves}", "total_liab": "={equity}+{borrowings}+{ins_liab}",
                "chk_bs": "=ROUND({total_assets}-{total_liab},2)"}


def _proj(k, x, base):
    """Projected column formulas (as project()); x(key, prev) -> cell ref, base(key) -> the last reported year's."""
    avg_e = f"(({x('equity', 1)}+{x('equity')})/2)"
    common = {
        "dividend": f"=MAX(0,{x('pat')}*{x('payout')})",
        "raised": f"=MAX(0,{x('solvency_min')}*{x('rsm')}-({x('equity', 1)}+{x('pat')}-{x('dividend')}))",
        "share_cap": f"={x('share_cap', 1)}",
        "reserves": f"={x('reserves', 1)}+{x('pat')}-{x('dividend')}+{x('raised')}",
        "equity": f"={x('share_cap')}+{x('reserves')}",
        "solvency": f"=IFERROR(IF({x('rsm')}>0,{x('equity')}/{x('rsm')},\"\"),\"\")",
        "borrowings": f"={x('borrowings', 1)}",
        "roe": f"=IFERROR(IF({avg_e}>1E-6,{x('pat')}/{avg_e},\"\"),\"\")",
    }
    return common.get(k)


def _proj_general(k, x, base):
    book = f"({x('equity')}+{x('borrowings')}+{x('float_pct')}*{x('nwp')})"
    return _proj(k, x, base) or {
        "gwp": f"={x('gwp', 1)}*(1+{x('gwp_growth')})",
        "nwp": f"={x('retention')}*{x('gwp')}",
        "nep": f"={x('earned')}*{x('nwp')}",
        "claims": f"={x('loss_ratio')}*{x('nep')}",
        "expenses": f"={x('expense_ratio')}*{x('nwp')}",
        "uw": f"={x('nep')}-{x('claims')}-{x('expenses')}",
        "inv_income": f"={x('inv_yield')}*({x('investments', 1)}+{x('cash', 1)})",
        "other": f"={x('other_pct')}*{x('nep')}",
        "pbt": f"={x('uw')}+{x('inv_income')}+{x('other')}",
        "tax": f"=MAX(0,{x('pbt')}*{x('tax_rate')})",
        "pat": f"={x('pbt')}-{x('tax')}",
        "rsm": f"={x('rsm_pct')}*{x('nwp')}",
        "investments": f"={book}*IFERROR({base('investments')}/({base('investments')}+{base('cash')}),1)",
        "cash": f"={book}-{x('investments')}",
        "other_assets": f"={x('other_assets', 1)}",
        "total_assets": f"={x('investments')}+{x('cash')}+{x('other_assets')}",
        "ins_liab": f"={x('total_assets')}-{x('equity')}-{x('borrowings')}",
        "total_liab": f"={x('equity')}+{x('borrowings')}+{x('ins_liab')}",
        "combined": f"={x('loss_ratio')}+{x('expense_ratio')}",
        "uw_margin": f"=IFERROR({x('uw')}/{x('nep')},\"\")",
        "nwp_leverage": f"=IFERROR(IF({x('equity')}>1E-6,{x('nwp')}/{x('equity')},\"\"),\"\")",
        "inv_leverage": f"=IFERROR(IF({x('equity')}>1E-6,({x('investments')}+{x('cash')})/{x('equity')},\"\"),\"\")",
        "chk_bs": f"=ROUND({x('total_assets')}-{x('total_liab')},2)",
    }.get(k)


def _proj_life(k, x, base):
    ev0 = x("ev", 1)
    return _proj(k, x, base) or {
        "fyp": f"={x('fyp', 1)}*(1+{x('ape_growth')})",
        "single": f"={x('single', 1)}*(1+{x('ape_growth')})",
        "ape": f"={x('fyp')}+0.1*{x('single')}",
        "renewal": f"={x('conservation')}*({x('fyp', 1)}+{x('renewal', 1)})",
        "gross_premium": f"={x('fyp')}+{x('single')}+{x('renewal')}",
        "expenses": f"={x('exp_ratio')}*{x('gross_premium')}",
        "pat": f"={x('roe_stat')}*{x('equity', 1)}",
        "rsm": f"={x('rsm_pct')}*{x('gross_premium')}",
        "vnb": f"={x('vnb_margin')}*{x('ape')}",
        "ev": f"=IF(ISNUMBER({ev0}),{ev0}*(1+{x('ev_unwind')})+{x('vnb')}-{x('dividend')}+{x('raised')},\"\")",
        "roev": f"=IFERROR(({x('ev')}-{ev0}+{x('dividend')}-{x('raised')})/{ev0},\"\")",
    }.get(k)


def to_excel(co, scenarios, n=5, active="base", val=None, peers=None, at=None):
    """An insurer's workbook: reported years as values, projections as live formulas (inputs blue, picked from the
    Scenarios sheet by the selector in B3), and a Valuation sheet of formulas: residual income for a general insurer
    (lender's sheet), the appraisal value for a life insurer. Mirrors project() and valuation()."""
    kind, hist = kind_of(co["hist"]), co["hist"]
    life = kind == "life"
    wb = openpyxl.Workbook()

    def hist_value(key, h, r, x):
        if f := HIST_FORMULA.get(key):
            return f.format(**{k: x(k) for k in ("share_cap", "reserves", "equity", "borrowings", "ins_liab",
                                                   "total_assets", "total_liab")})
        if key == "ape":
            return f"={x('fyp')}+0.1*{x('single')}"
        return h[key] if key in h else r.get(key)
    note = ("Rs crore. Insurer template (" + ("life: premiums by type, PAT on opening net worth, VNB = margin x APE, EV "
            "rolled forward with its unwind and VNB" if life else "general: claims on earned premium, costs on written "
            "premium, investment income on opening investments") + "); equity is raised at year end when the solvency "
            "ratio (net worth / required margin) would fall under the floor. Blue = typed input or reported figure, "
            "black = formula, green = link to another sheet (the drivers, from the Scenarios sheet as B3 picks).")
    cell, headers, formats, head_fill = lender.model_sheet(
        wb, co, scenarios, n, active, LAYOUT[kind], DRIVERS[kind], ratios(hist), hist_value,
        _proj_life if life else _proj_general, note, {"pat", "total_liab", "total_assets", "equity", "ev"})
    nh = len(hist)
    ex = {s: expand(scenarios[s], n) for s in SCENARIOS}
    v = valuation({s: project(hist, ex[s], n) for s in SCENARIOS}, hist, val, co.get("market"))
    if life:
        _life_sheet(wb, co, n, v, cell, headers[nh:], formats, head_fill)
    else:
        vref = lender._valuation_sheet(wb, co, n, v, cell, headers[nh:], formats, head_fill, npa=False,
                                       why="No FCFF DCF: an insurer's float (premiums held until claims are paid) is "
                                           "its raw material.")
        model._intrinsic_sheet(wb, n, nh, headers[nh:], cell, vref, lambda j: cell("equity", j), formats, head_fill)
    return lender.finish(wb, peers, at, formats, PEERS[kind])


def _life_sheet(wb, co, n, v, at, years, formats, head_fill):
    """'Valuation' sheet for a life insurer: the appraisal value of the scenario Model!B3 picks, as formulas."""
    inp, nh, y = v["inputs"], len(co["hist"]), labels(co["dates"])[-1]
    vs = wb.create_sheet("Valuation")
    vs["A1"] = "Appraisal value, for the scenario picked in Model!B3"
    vs["A1"].font = Font(bold=True, size=14)
    vs["A2"] = (f"From the {y} embedded value (EV). Value = EV + PV of each forecast year's VNB (value of new business) "
                "+ PV of a terminal value of new business = last VNB x (1 + g) / (Ke - g). EV and VNB are typed or read "
                "from the investor presentation. Rs crore; per share in Rs. Blue = typed input or reported figure, black = "
                "formula, green = link to another sheet.")
    vs["A2"].font = Font(italic=True, color="808080")
    blue, bold = Font(color="0000FF"), Font(bold=True)
    ref, r = {}, 4

    def put(key, label, value, fmt="num", font=None):
        nonlocal r
        vs.cell(r, 1, label)
        c = vs.cell(r, 2, value)
        c.number_format = formats.get(fmt, fmt)
        if font:
            c.font = font
        ref[key] = f"$B${r}"
        r += 1

    put("rf", "Risk-free rate", inp["rf"], "pct", blue)
    put("beta", "Beta", inp["beta"], "0.00", blue)
    put("erp", "Equity risk premium", inp["erp"], "pct", blue)
    put("ke_build", "Ke = rf + beta x ERP", f"={ref['rf']}+{ref['beta']}*{ref['erp']}", "pct")
    put("ke_override", "Ke typed (blank = the build-up)", inp["wacc_override"], "pct", blue)
    put("ke", "Ke used", f"=IF(ISNUMBER({ref['ke_override']}),{ref['ke_override']},{ref['ke_build']})", "pct", bold)
    put("g", "Terminal growth of VNB", inp["g"], "pct", blue)
    has = lambda k: f"ISNUMBER({ref[k]})"  # noqa: E731
    put("ev0", f"Embedded value, {y} (blank = not typed)", f"=IF(ISNUMBER({at('ev', nh - 1)}),{at('ev', nh - 1)},\"\")")
    put("vnb0", f"VNB, {y} (blank = not typed)", f"=IF(ISNUMBER({at('vnb', nh - 1)}),{at('vnb', nh - 1)},\"\")")
    ok = f"AND({ref['ke']}>0,ROUND({ref['ke']}-{ref['g']},10)>={model.MIN_SPREAD},{has('ev0')})"
    vs.cell(r, 1, f'=IF({ok},"","Needs EV, and Ke at least 0.5 pp above terminal growth")').font = Font(color="C00000")
    r += 1
    put("price", "CMP (Rs)", v["price"], "#,##0.00", blue)
    put("shares", "Shares (crore)", v["shares"], "#,##0.00", blue)
    put("book", f"Net worth, {y}", f"={at('equity', nh - 1)}")
    mcap = f"{ref['price']}*{ref['shares']}"
    put("pb", "P/B at CMP", f"=IFERROR(IF(AND({has('price')},{has('shares')},{ref['book']}>0),{mcap}/{ref['book']},\"\"),\"\")", "x")
    put("pev", "P/EV at CMP", f"=IFERROR(IF(AND({has('price')},{has('shares')},{ref['ev0']}>0),{mcap}/{ref['ev0']},\"\"),\"\")", "x")
    put("mult_cmp", "VNB multiple at CMP = (market cap - EV) / VNB",
        f"=IFERROR(IF(AND({has('price')},{has('shares')},{has('ev0')}),({mcap}-{ref['ev0']})/{ref['vnb0']},\"\"),\"\")", "x")
    r += 1
    vs.cell(r, 1, "Rs crore").font = bold
    for j, yr in enumerate(years):
        vs.cell(r, 2 + j, yr).font = bold
        vs.cell(r, 2 + j).fill = head_fill
    r += 1
    rows = {}
    for key, label in (("t", "Year (t)"), ("ape", "APE"), ("margin", "VNB margin"), ("vnb", "VNB"),
                       ("df", "Discount factor"), ("pv", "PV of VNB")):
        vs.cell(r, 1, label)
        rows[key] = r
        for j in range(n):
            c, cl = vs.cell(r, 2 + j), get_column_letter(2 + j)
            c.value = {"t": j + 1, "ape": f"={at('ape', nh + j)}", "margin": f"={at('vnb_margin', nh + j)}",
                       "vnb": f"={at('vnb', nh + j)}", "df": f"=1/(1+{ref['ke']})^{cl}{rows['t']}",
                       "pv": f"={cl}{rows.get('vnb')}*{cl}{rows.get('df')}"}[key]
            c.number_format = ("0" if key == "t" else "0.0000" if key == "df" else formats["pct"] if key == "margin"
                               else formats["num"])
        r += 1
    rng = lambda k: f"$B${rows[k]}:${get_column_letter(1 + n)}${rows[k]}"  # noqa: E731
    lastc = get_column_letter(1 + n)
    put("pv_sum", "Sum of PV of VNB", f"=IF({ok},SUM({rng('pv')}),\"\")")
    put("tv", "Terminal value of new business", f"=IF({ok},{lastc}{rows['vnb']}*(1+{ref['g']})/({ref['ke']}-{ref['g']}),\"\")")
    put("pv_tv", "PV of terminal value", f"=IF({ok},{ref['tv']}*{lastc}{rows['df']},\"\")")
    put("value", "Appraisal value = EV + PV of VNB + PV of TV", f"=IF({ok},{ref['ev0']}+{ref['pv_sum']}+{ref['pv_tv']},\"\")",
        "num", bold)
    put("per_share", "Fair value per share (Rs)", f"=IFERROR(IF(AND({ok},{has('shares')}),{ref['value']}/{ref['shares']},\"\"),\"\")",
        "#,##0.00", bold)
    put("upside", "Upside / (downside) to CMP",
        f"=IFERROR(IF(AND({has('price')},ISNUMBER({ref['per_share']})),{ref['per_share']}/{ref['price']}-1,\"\"),\"\")", "pct")
    put("pev_value", "P/EV at fair value", f"=IFERROR({ref['value']}/{ref['ev0']},\"\")", "x")
    put("mult", "VNB multiple at fair value = (value - EV) / VNB", f"=IFERROR(({ref['value']}-{ref['ev0']})/{ref['vnb0']},\"\")", "x")
    xx = f"(({mcap}-{ref['ev0']}-{ref['pv_sum']})*(1+{ref['ke']})^{n}/{lastc}{rows['vnb']})"
    put("implied_g", "Long-run VNB growth the price implies",
        f"=IFERROR(IF(AND({ok},{has('price')},{has('shares')},{xx}>0),({xx}*{ref['ke']}-1)/({xx}+1),\"\"),\"\")", "pct")
    r += 1
    vs.cell(r, 1, "Fair value per share (Rs): Ke (rows) x VNB margin shift (columns)").font = bold
    r += 1
    for j, dm in enumerate(GRID_MARGIN):
        c = vs.cell(r, 2 + j, dm)
        c.number_format, c.font = '+0.0%;-0.0%;0.0%', bold
    grid_top = r
    for i, dk in enumerate(lender.GRID_KE):
        rr = grid_top + 1 + i
        k = f"$A{rr}"
        a = vs.cell(rr, 1, f"={ref['ke']}+{dk}")
        a.number_format, a.font = formats["pct"], bold
        for j in range(len(GRID_MARGIN)):
            d = f"{get_column_letter(2 + j)}${grid_top}"
            body = (f"({ref['ev0']}+SUMPRODUCT({rng('ape')}*({rng('margin')}+{d})/(1+{k})^{rng('t')})"
                    f"+{lastc}${rows['ape']}*({lastc}${rows['margin']}+{d})*(1+{ref['g']})/({k}-{ref['g']})/(1+{k})^{n})/{ref['shares']}")
            c = vs.cell(rr, 2 + j, f"=IFERROR(IF(AND({k}>0,ROUND({k}-{ref['g']},10)>={model.MIN_SPREAD},{has('shares')},"
                                   f"{has('ev0')}),{body},\"\"),\"\")")
            c.number_format = "#,##0.00"
    vs.column_dimensions["A"].width = 52
    for j in range(max(n, len(GRID_MARGIN))):
        vs.column_dimensions[get_column_letter(2 + j)].width = 13
    vs.sheet_properties.tabColor = "DDE4EE"
    return ref


# ---------- the lender module's interface, per kind (server.book picks one) ----------

def _engine(kind):
    fns = (ratios, defaults, default_notes, project, valuation, forensic, data_checks, oneoffs, key_numbers, cagrs,
           peer_metrics, to_excel, track, forecast_record, quarter_ratios, filing_quarters, quarter_row, quarter_track, filing_row,
           derive, from_filings, merge)
    return SimpleNamespace(kind=kind, DRIVERS=DRIVERS[kind], KEYS=[k for k, _, _ in DRIVERS[kind]],
                           LAYOUT=LAYOUT[kind], REQUIRED=REQUIRED[kind], LIMITS=LIMITS[kind], SHIFT=SHIFT,
                           PEERS=PEERS[kind], TRACK_LINES=TRACK_LINES[kind], Q_LAYOUT=[],
                           **{f.__name__: f for f in fns})


LIFE, GENERAL = _engine("life"), _engine("general")


def engine(hist):
    """LIFE or GENERAL for an insurer's years, None for anyone else's."""
    return {"life": LIFE, "general": GENERAL}.get(kind_of(hist))
