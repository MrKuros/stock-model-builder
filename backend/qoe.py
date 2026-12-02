"""Quality of earnings (docs/DEALS_PLAN.md, item 9): what a buyer's diligence adjusts before agreeing a price.
Rules only; every adjustment and debt-like item is typed by the user, with where it came from.

Normalised EBITDA: the last reported EBITDA plus or minus each adjustment (one-off costs added back, one-off gains
taken off). Cash conversion: cash from operations and free cash flow as shares of EBITDA, per year. Working-capital
peg: the average net working capital as a share of revenue over the last three years, applied to the last year's
revenue; the target's actual working capital at close above or below it moves the price. Debt-like items (unfunded
gratuity, disputed taxes likely to be paid, deferred consideration...) add to net debt in the equity bridge.
Amounts in Rs crore."""

from backend import model

MAX_ITEMS = 30
PEG_YEARS = 3


def _nwc(h):
    return h["receivables"] + h["inventory"] + (h.get("other_ca") or 0.0) - h["other_liab"] - (h.get("payables") or 0.0)


def run(hist, labels, adjustments, debt_like):
    """hist: reported years (model rows); adjustments: [{label, amount, source}] (+ adds to EBITDA);
    debt_like: [{label, amount, source}]."""
    last = hist[-1]
    adj = [a for a in adjustments[:MAX_ITEMS] if a.get("amount") is not None]
    norm = last["ebitda"] + sum(a["amount"] for a in adj)
    conv = []
    for y, h in zip(labels, hist):
        cfo, capex = h.get("cfo"), h.get("capex")
        conv.append({"year": y, "ebitda": h["ebitda"], "cfo": cfo,
                     "cfo_ebitda": cfo / h["ebitda"] if cfo is not None and h["ebitda"] > 0 else None,
                     "fcf_ebitda": (cfo - capex) / h["ebitda"] if cfo is not None and capex is not None and h["ebitda"] > 0 else None})
    nwc = [{"year": y, "nwc": _nwc(h), "pct": _nwc(h) / h["revenue"] if h["revenue"] > 0 else None} for y, h in zip(labels, hist)]
    recent = [n["pct"] for n in nwc[-PEG_YEARS:] if n["pct"] is not None]
    avg = sum(recent) / len(recent) if recent else None
    peg = avg * last["revenue"] if avg is not None else None
    dl = [d for d in debt_like[:MAX_ITEMS] if d.get("amount") is not None]
    debt_like_total = sum(d["amount"] for d in dl)
    # the DCF bridge's net debt: leases are debt, and a business moved out of the base year leaves with its debt
    b = model.base_row(last)
    net_debt = model._debt(b) - b["cash"] - b["investments"]
    return {"reported_ebitda": last["ebitda"], "adjustments": adj, "normalised_ebitda": norm,
            "adjusted_margin": norm / last["revenue"] if last["revenue"] > 0 else None, "conversion": conv,
            "nwc": nwc, "peg_pct": avg, "peg": peg, "nwc_now": nwc[-1]["nwc"], "nwc_vs_peg": nwc[-1]["nwc"] - peg if peg is not None else None,
            "debt_like": dl, "debt_like_total": debt_like_total, "net_debt": net_debt, "adjusted_net_debt": net_debt + debt_like_total,
            "year": labels[-1]}
