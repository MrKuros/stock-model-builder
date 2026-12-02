"""Credit statistics and quality scores from a company's reported years (docs/DEALS_PLAN.md, items 6 and 10): debt
ratios and cover, Altman Z (Z for manufacturers with a share price, Z'' otherwise), Piotroski F-score, a DuPont
breakdown of return on equity, and ROIC against the WACC (economic profit). Rules only.

The statements as imported don't split current from non-current items, so working capital is receivables +
inventory + other current assets + cash - other liabilities (a stated proxy), and Piotroski's current-ratio test is
marked not testable rather than guessed. Amounts in Rs crore."""


NO_DEBT = 0.01  # debt under 1% of total assets is debt-free in substance: CFO / debt (thousands of %) is NM (None)


def _debt(h):
    """Borrowings plus lease liabilities (model._debt): Ind AS 116 EBITDA is before lease payments."""
    return h["borrowings"] + (h.get("lease") or 0.0)


def _div(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def _equity(h):
    return h["share_cap"] + h["reserves"]


def credit(hist, labels):
    """Per reported year: debt / EBITDA, net debt / EBITDA, EBITDA / interest, EBIT / interest, debt / equity,
    cash from operations / debt. The last year is the DCF's base (model.base_row): a business moved out of it leaves
    its debt, assets, net assets and EBITDA, as in the bridge and the deal sheets; interest, profit and cash from
    operations stay as reported (their split isn't typed). Earlier years as reported."""
    from backend import model  # here, not at the top: model imports this module (through deal_sheets)
    out = []
    for i, (y, h) in enumerate(zip(labels, hist)):
        if i == len(hist) - 1:
            h = model.base_row(h)
            h = {**h, "ebitda": h["ebitda"] - (h.get("ebitda_out") or 0.0)}
        debt = _debt(h)
        ebit = h["pbt"] + h["interest"]
        out.append({"year": y, "debt": debt, "net_debt": debt - h["cash"] - h["investments"],
                    "debt_ebitda": _div(debt, h["ebitda"]) if h["ebitda"] > 0 else None,
                    "nd_ebitda": _div(debt - h["cash"] - h["investments"], h["ebitda"]) if h["ebitda"] > 0 else None,
                    "ebitda_cover": _div(h["ebitda"], h["interest"]) if h["interest"] > 0 else None,
                    "ebit_cover": _div(ebit, h["interest"]) if h["interest"] > 0 else None,
                    "debt_equity": _div(debt, _equity(h)) if _equity(h) > 0 else None,
                    "cfo_debt": _div(h.get("cfo"), debt) if debt > max(0.0, NO_DEBT * h["total_assets"]) and h.get("cfo") is not None else None})
    return out


def altman(h, mcap=None, manufacturer=True):
    """Altman Z for the year h. With a market cap and a manufacturer (inventory on the books): the original
    Z = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5 (X4 = market cap / liabilities), safe above 2.99, distress below
    1.81. Otherwise Z'' = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4 (X4 = book equity / liabilities), safe
    above 5.85, distress below 4.35 (the emerging-markets form, which also fits companies without a share price)."""
    ta = h["total_assets"]
    if not ta or ta <= 0:
        return None
    liab = ta - _equity(h)
    wc = h["receivables"] + h["inventory"] + (h.get("other_ca") or 0.0) + h["cash"] - h["other_liab"]
    x1, x2, x3 = wc / ta, h["reserves"] / ta, (h["pbt"] + h["interest"]) / ta
    if mcap and mcap > 0 and manufacturer and liab > 0:
        x4, x5 = mcap / liab, h["revenue"] / ta
        z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
        model, safe, distress = "Z (manufacturer, market value)", 2.99, 1.81
        parts = {"working_capital_ta": x1, "retained_ta": x2, "ebit_ta": x3, "mcap_liabilities": x4, "sales_ta": x5}
    else:
        if liab <= 0:
            return None
        x4 = _equity(h) / liab
        z = 3.25 + 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
        model, safe, distress = "Z'' (non-manufacturer / emerging market, book value)", 5.85, 4.35
        parts = {"working_capital_ta": x1, "retained_ta": x2, "ebit_ta": x3, "book_equity_liabilities": x4}
    zone = "safe" if z > safe else "distress" if z < distress else "grey"
    return {"z": z, "model": model, "zone": zone, "safe": safe, "distress": distress, "parts": parts}


def piotroski(h, p, pp=None):
    """Piotroski F-score for year h against the year before p (pp: the year before that, for averages; None uses
    the opening assets). Each signal is 1, 0, or None when it can't be tested from these statements."""
    def roa(x, base):
        return _div(x["pat"], base["total_assets"]) if base["total_assets"] > 0 else None
    roa_now, roa_then = roa(h, p), roa(p, pp) if pp else None  # last year's needs the year before it
    gm = lambda x: _div(x["revenue"] - x["cogs"], x["revenue"]) if x.get("cogs") is not None and x["revenue"] > 0 else None  # noqa: E731
    at = lambda x, base: _div(x["revenue"], base["total_assets"]) if base["total_assets"] > 0 else None  # noqa: E731
    lev = lambda x: _div(_debt(x), x["total_assets"]) if x["total_assets"] > 0 else None  # noqa: E731
    cfo = h.get("cfo")
    test = lambda cond, *need: None if any(v is None for v in need) else int(cond)  # noqa: E731
    signals = [
        ("Profitable (ROA > 0)", "profitability", test(roa_now is not None and roa_now > 0, roa_now)),
        ("Cash from operations > 0", "profitability", test(cfo is not None and cfo > 0, cfo)),
        ("ROA rose", "profitability", test(roa_now is not None and roa_then is not None and roa_now > roa_then, roa_now, roa_then)),
        ("Cash from operations above profit (quality of earnings)", "profitability", test(cfo is not None and cfo > h["pat"], cfo)),
        ("Debt / assets fell", "leverage", test(lev(h) is not None and lev(p) is not None and lev(h) < lev(p), lev(h), lev(p))),
        ("Current ratio rose", "leverage", None),  # not testable: no current / non-current split
        # a bonus issue moves reserves into share capital without new money: new equity means share capital and
        # securities premium (reserves) both rising faster than retained profit, so test paid-in money, not the share line
        ("No new shares issued", "leverage", test(_equity(h) - _equity(p) <= h["pat"] - (h.get("dividend") or 0.0) + 1e-6, h["pat"])),
        ("Gross margin rose", "efficiency", test(gm(h) is not None and gm(p) is not None and gm(h) > gm(p), gm(h), gm(p))),
        ("Asset turnover rose", "efficiency", test(pp is not None and at(h, p) is not None and at(p, pp) is not None and at(h, p) > at(p, pp), at(h, p), at(p, pp) if pp else None)),
    ]
    tested = [s for s in signals if s[2] is not None]
    return {"score": sum(s[2] for s in tested), "tested": len(tested), "signals": [{"label": a, "group": g, "pass": v} for a, g, v in signals]}


def dupont(hist, labels):
    """ROE = net margin x asset turnover x equity multiplier, on average assets and equity (the first year: its own)."""
    out = []
    for i, (y, h) in enumerate(zip(labels, hist)):
        p = hist[i - 1] if i else h
        ta, eq = (h["total_assets"] + p["total_assets"]) / 2, (_equity(h) + _equity(p)) / 2
        nm, at, em = _div(h["pat"], h["revenue"]) if h["revenue"] > 0 else None, _div(h["revenue"], ta) if ta > 0 else None, _div(ta, eq) if eq > 0 else None
        out.append({"year": y, "net_margin": nm, "asset_turnover": at, "equity_multiplier": em,
                    "roe": nm * at * em if None not in (nm, at, em) else None})
    return out


def roic(hist, labels, wacc):
    """Return on invested capital (EBIT after tax on average equity + borrowings - cash - investments) and the
    economic profit it makes over the WACC: (ROIC - WACC) x invested capital."""
    out = []
    for i, (y, h) in enumerate(zip(labels, hist)):
        p = hist[i - 1] if i else h
        ic = lambda x: _equity(x) + _debt(x) - x["cash"] - x["investments"]  # noqa: E731
        cap = (ic(h) + ic(p)) / 2
        tax = _div(h["tax"], h["pbt"]) if h["pbt"] > 0 else None
        nopat = (h["pbt"] + h["interest"] - h["other_income"]) * (1 - min(max(tax, 0.0), 0.5)) if tax is not None else None
        r = _div(nopat, cap) if cap > 0 and nopat is not None else None
        out.append({"year": y, "invested_capital": cap, "nopat": nopat, "roic": r,
                    "spread": r - wacc if r is not None and wacc is not None else None,
                    "economic_profit": (r - wacc) * cap if r is not None and wacc is not None else None})
    return out


def analyse(hist, labels, mcap, wacc):
    """All of it for the Credit & quality page: per-year credit statistics, DuPont and ROIC; Altman Z and the
    F-score for the last reported year (the F-score needs the year before)."""
    last = hist[-1]
    manufacturer = last["inventory"] > 0.02 * last["revenue"] if last["revenue"] > 0 else False
    return {"credit": credit(hist, labels), "dupont": dupont(hist, labels), "roic": roic(hist, labels, wacc),
            "altman": altman(last, mcap, manufacturer), "altman_hist": [altman(h, None, False) for h in hist],
            "piotroski": piotroski(last, hist[-2], hist[-3] if len(hist) > 2 else None) if len(hist) > 1 else None,
            "year": labels[-1], "wacc": wacc}
