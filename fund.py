"""Fund returns from cash flows (docs/DEALS_PLAN.md, item 14): what a PE fund's investors made. Rules only.

Cash flows are dated: capital calls negative, distributions positive, and the remaining net asset value (NAV) at
its date. IRR is the XIRR of the flows plus the NAV (actual/365 days, bisection, so it can't diverge); TVPI =
(distributions + NAV) / paid-in, DPI = distributions / paid-in, RVPI = NAV / paid-in. The Kaplan-Schoar public
market equivalent compounds each flow to the NAV date with the index (index level at the NAV date / at the flow's
date): above 1.0 the fund beat the index."""
from datetime import date

MAX_FLOWS = 400


def _d(s):
    return date.fromisoformat(s)


def xirr(flows):
    """flows: [(iso date, amount)]; None without both signs or without a solution in -99.99% .. 10,000%."""
    if not flows or not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    t0 = min(_d(d) for d, _ in flows)
    ts = [((_d(d) - t0).days / 365.0, a) for d, a in flows]
    npv = lambda r: sum(a / (1 + r) ** t for t, a in ts)  # noqa: E731
    # a very long span underflows (1 + r) ** t near -100%: start the bracket where it stays finite
    lo, hi = -0.9999, 100.0
    while lo < -0.5:
        try:
            npv(lo)
            break
        except (ZeroDivisionError, OverflowError):
            lo = (lo - 0.5) / 2 + 0.25 if lo < -0.9 else lo + 0.05
    try:  # a span of a century or more (a mistyped year) overflows (1 + r) ** t at the top of the bracket
        flo, fhi = npv(lo), npv(hi)
    except OverflowError:
        return None
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if abs(fm) < 1e-10:
            break
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def run(flows, nav, nav_date, index=None):
    """flows: [{date, amount, index}] (calls < 0, distributions > 0; index: the index level that day, optional);
    nav: remaining value at nav_date (index level at nav_date: `index`)."""
    flows = sorted((f for f in flows[:MAX_FLOWS] if f.get("date") and f.get("amount")), key=lambda f: f["date"])
    paid = -sum(f["amount"] for f in flows if f["amount"] < 0)
    dist = sum(f["amount"] for f in flows if f["amount"] > 0)
    if paid <= 0:
        return {"error": "Add at least one capital call (a negative amount)."}
    if nav and not nav_date:
        return {"error": "Enter the date of the value still held: the IRR needs it."}
    if nav and _d(nav_date) < _d(flows[-1]["date"]):
        return {"error": f"The value still held (NAV) is dated {nav_date}, before the last cash flow on {flows[-1]['date']}. "
                         "Date the NAV on or after the last call or distribution."}
    out = {"error": None, "paid_in": paid, "distributed": dist, "nav": nav or 0.0,
           "tvpi": (dist + (nav or 0.0)) / paid, "dpi": dist / paid, "rvpi": (nav or 0.0) / paid,
           "irr": xirr([(f["date"], f["amount"]) for f in flows] + ([(nav_date, nav)] if nav and nav_date else [])), "pme": None}
    if index and all(f.get("index") for f in flows):
        grow = lambda f: index / f["index"]  # noqa: E731
        calls = sum(-f["amount"] * grow(f) for f in flows if f["amount"] < 0)
        back = sum(f["amount"] * grow(f) for f in flows if f["amount"] > 0) + (nav or 0.0)
        out["pme"] = back / calls if calls > 0 else None
    return out
