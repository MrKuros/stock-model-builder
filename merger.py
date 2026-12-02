"""Merger model: the open company acquires another company from the library (docs/DEALS_PLAN.md, Phase 3). Rules only.

The target's base-case forecast is captured when it is chosen (target_snapshot), as peers' numbers are, so the
model recalculates without reading the library. The acquirer pays a premium over the target's share price for a
stake, in cash and new shares at the acquirer's price; cash comes from the acquirer's balance sheet up to a typed
amount and new debt for the rest. Pro-forma profit adds the targets' attributable profit and the after-tax
synergies, less after-tax interest on the new debt, interest lost on the cash used, amortisation of the intangible
write-up, and year-one integration costs. Fees are expensed at close (not in EPS) and paid in cash or new debt. Amounts in Rs crore; shares in
crore; prices in Rs.

ponytail: one closing at the start of the first forecast year, the stake's share of target profit (no minority
buy-out later), a flat tax rate on every adjustment, goodwill not tested for impairment."""

DEFAULTS = {"premium": 0.25, "stake": 1.0, "stock": 0.5, "cash_used": None, "debt_rate": 0.09, "cash_yield": 0.06,
            "synergies": 0.0, "phase": [0.25, 0.75, 1.0], "integration": 0.0, "fees": 0.015, "intangibles": 0.2,
            "amort_years": 10, "tax": 0.25}
YEARS = 3
PREMIUM_STEPS = (-0.15, -0.05, 0.0, 0.10, 0.20)  # accretion grid: premium (rows) x share of stock (columns)
STOCK_STEPS = (0.0, 0.25, 0.5, 0.75, 1.0)


def target_snapshot(name, rows, shares, price, book, net_debt, ebitda_last):
    """What the merger needs from the target, captured when it is chosen: its base case's first YEARS projected
    years (attributable profit, EBITDA), share count and price, last book equity and net debt."""
    return {"name": name, "pat": [r["pat"] for r in rows[:YEARS]], "ebitda": [r["ebitda"] for r in rows[:YEARS]],
            # a zero or negative count or price (typed, or a damaged quote) is a missing one: run() then says so,
            # where the saved deal inputs (MergerTarget, > 0) would otherwise drop the whole merger section
            "shares": shares if shares and shares > 0 else None, "price": price if price and price > 0 else None,
            "book": book, "net_debt": net_debt, "ebitda_last": ebitda_last}


def run(acq, tgt, terms):
    """acq: {pat, ebitda (first YEARS projected years), shares, price, cash, net_debt}; tgt: target_snapshot();
    terms: DEFAULTS-shaped. Returns the deal, the yearly pro-forma EPS and accretion, ownership, leverage, goodwill,
    flags; or {"error"}."""
    for who, d in (("acquirer", acq), ("target", tgt)):
        if not d.get("price") or d["price"] <= 0 or not d.get("shares") or d["shares"] <= 0:
            return {"error": f"The {who} needs a share price and share count: enter them under DCF inputs on its Valuation page."}
    n = min(YEARS, len(acq["pat"]), len(tgt["pat"]))
    t = terms
    offer = tgt["price"] * (1 + t["premium"])
    value = offer * tgt["shares"] * t["stake"]
    stock_value, cash_value = value * t["stock"], value * (1 - t["stock"])
    new_shares = stock_value / acq["price"]
    fees = t["fees"] * value
    # the cash part and the fees come from the acquirer's own cash (at most what it has, or less if typed), then new debt
    have = max(0.0, acq.get("cash") or 0.0)
    cash_avail = have if t["cash_used"] is None else min(max(0.0, t["cash_used"]), have)
    from_cash = min(cash_value + fees, cash_avail)
    new_debt = cash_value + fees - from_cash
    premium_over_book = value - t["stake"] * tgt["book"]
    intangibles = max(0.0, premium_over_book) * t["intangibles"]
    goodwill = premium_over_book - intangibles
    amort = intangibles / t["amort_years"] if t["amort_years"] > 0 else 0.0
    shares_pf = acq["shares"] + new_shares
    tax = t["tax"]
    years = []
    for y in range(n):
        syn = t["synergies"] * (t["phase"][y] if y < len(t["phase"]) else 1.0)
        adj = (syn - new_debt * t["debt_rate"] - from_cash * t["cash_yield"] - amort - (t["integration"] if y == 0 else 0.0)) * (1 - tax)
        pat_pf = acq["pat"][y] + t["stake"] * tgt["pat"][y] + adj
        eps_sa, eps_pf = acq["pat"][y] / acq["shares"], pat_pf / shares_pf
        ex_syn = pat_pf - syn * (1 - tax)
        years.append({"synergies": syn, "adjustments": adj, "pat_pf": pat_pf, "eps_standalone": eps_sa, "eps_pf": eps_pf,
                      "accretion": eps_pf / eps_sa - 1 if eps_sa > 0 else None,
                      "breakeven_synergies": (eps_sa * shares_pf - ex_syn) / (1 - tax) if tax < 1 else None})
    # a controlling stake (over half) consolidates the target's debt and EBITDA; a minority stake is an investment
    control = t["stake"] > 0.5
    ebitda_pf = acq["ebitda"][0] + (tgt["ebitda"][0] if control else 0.0) + years[0]["synergies"] if n else None
    nd_pf = acq["net_debt"] + (tgt["net_debt"] if control else 0.0) + new_debt + from_cash
    flags = []
    if t["stake"] >= 0.25:
        flags.append("Crossing 25% of a listed target triggers an open offer for at least 26% more under SEBI's takeover rules (SAST 2011).")
    if t["stake"] > 0.75:
        flags.append("Above 75%, minimum public shareholding rules apply: the acquirer must sell down or delist the target.")
    if acq["pat"][0] <= 0:
        flags.append("The acquirer's standalone profit is not positive, so EPS accretion isn't meaningful.")
    return {"error": None, "terms": t, "years": years,
            "deal": {"offer_price": offer, "value": value, "stock_value": stock_value, "cash_value": cash_value, "new_shares": new_shares,
                     "from_cash": from_cash, "new_debt": new_debt, "fees": fees, "goodwill": goodwill, "intangibles": intangibles,
                     "amortisation": amort, "premium_over_book": premium_over_book,
                     "implied_ev_ebitda": (offer * tgt["shares"] + tgt["net_debt"]) / tgt["ebitda_last"] if tgt.get("ebitda_last") and tgt["ebitda_last"] > 0 else None},
            "ownership": {"acquirer": acq["shares"] / shares_pf, "target_holders": new_shares / shares_pf},
            "leverage": {"net_debt": nd_pf, "ebitda": ebitda_pf, "nd_ebitda": nd_pf / ebitda_pf if ebitda_pf and ebitda_pf > 0 else None, "consolidated": control},
            "flags": flags}


def analyse(acq, tgt, terms_in):
    """run() with defaults filled in, plus the year-one accretion grid (premium x share paid in stock)."""
    if not tgt:
        return None
    terms = {**DEFAULTS, **{k: v for k, v in (terms_in or {}).items() if v is not None}}
    base = run(acq, tgt, terms)
    if base.get("error"):
        return base

    def acc(**ch):
        r = run(acq, tgt, {**terms, **ch})
        return None if r.get("error") or not r["years"] else r["years"][0]["accretion"]

    base["grid"] = {"premium": [terms["premium"] + d for d in PREMIUM_STEPS], "stock": list(STOCK_STEPS),
                    "accretion": [[acc(premium=terms["premium"] + d, stock=s) if terms["premium"] + d > -1 else None for s in STOCK_STEPS]
                                  for d in PREMIUM_STEPS]}
    return base
