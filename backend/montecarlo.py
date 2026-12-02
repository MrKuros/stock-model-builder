"""Monte Carlo on the DCF and the LBO (docs/DEALS_PLAN.md, item 16): a distribution instead of three scenarios.
Rules only; draws are seeded, so the same inputs give the same answer.

DCF: each draw shifts the base case's revenue growth and EBITDA margin in every forecast year, and the WACC and
terminal growth, by normal amounts with the typed standard deviations; the company is re-projected and re-valued.
A draw whose WACC doesn't clear terminal growth by 0.5 pp, or whose final cash flow is negative, has no value and
is counted as such. LBO: each draw scales the base case's EBITDA path and moves the exit multiple."""
import random
import statistics

from backend import lbo
from backend import model

DEFAULTS = {"paths": 2000, "growth_sd": 0.02, "margin_sd": 0.015, "wacc_sd": 0.01, "g_sd": 0.005,
            "exit_sd": 1.0, "ebitda_sd": 0.10, "hurdle": 0.20}
SEED = 11
BINS = 24


def _summary(xs, cut=None):
    """Percentiles, mean, the share above `cut`, and a histogram of xs (sorted copy)."""
    if not xs:
        return None
    s = sorted(xs)
    q = lambda p: s[min(len(s) - 1, max(0, round(p * (len(s) - 1))))]  # noqa: E731
    lo, hi = q(0.01), q(0.99)  # the histogram's range leaves the extreme 1% at each end in the edge bins
    width = (hi - lo) / BINS or 1.0
    counts = [0] * BINS
    for x in s:
        counts[min(BINS - 1, max(0, int((x - lo) / width)))] += 1
    return {"n": len(s), "mean": statistics.fmean(s), "p5": q(0.05), "p25": q(0.25), "p50": q(0.5), "p75": q(0.75), "p95": q(0.95),
            "above": sum(x > cut for x in s) / len(s) if cut is not None else None,
            "hist": {"lo": lo, "width": width, "counts": counts}}


def dcf(hist, base, period, wacc, g, bridge, price, opts=None):
    """Value per share across draws. base: expand()-shaped base-case inputs; bridge: {net, nci, shares}."""
    o = {**DEFAULTS, **{k: v for k, v in (opts or {}).items() if v is not None}}
    rng = random.Random(SEED)
    values, failed = [], 0
    n = len(period)
    for _ in range(int(o["paths"])):
        dgr, dm = rng.gauss(0, o["growth_sd"]), rng.gauss(0, o["margin_sd"])
        w, gg = wacc + rng.gauss(0, o["wacc_sd"]), g + rng.gauss(0, o["g_sd"])
        a = {**base, "growth": [x + dgr for x in base["growth"]], "ebitda_margin": [x + dm for x in base["ebitda_margin"]]}
        x = model._dcf([r["fcff"] for r in model.project(hist, a, n)], period, w, gg)
        if not x or not bridge.get("shares"):
            failed += 1
            continue
        equity = x["ev"] + bridge["net"] - max(0.0, x["ev"] + bridge["net"]) * bridge["nci"]
        if equity <= 0:  # debt above the enterprise value: no equity value, as model.valuation reports it
            failed += 1
            continue
        values.append(equity / bridge["shares"])
    return {"inputs": o, "values": _summary(values, price), "failed": failed, "price": price}


def lbo_irr(ebitda0, ops, inp, opts=None):
    """The LBO's IRR across draws of the EBITDA path (scaled by one normal factor per draw) and the exit multiple.
    inp: lbo.analyse()'s inputs (entry and exit multiples filled in)."""
    o = {**DEFAULTS, **{k: v for k, v in (opts or {}).items() if v is not None}}
    rng = random.Random(SEED + 1)
    irrs, wipeouts, unbuilt = [], 0, 0
    for _ in range(int(o["paths"])):
        k = max(0.0, rng.gauss(1.0, o["ebitda_sd"]))
        m = max(0.5, inp["exit_multiple"] + rng.gauss(0, o["exit_sd"]))
        r = lbo.run(ebitda0, [dict(y, ebitda=y["ebitda"] * k) for y in ops], {**inp, "exit_multiple": m})
        if r.get("error"):
            unbuilt += 1  # the deal can't be built on that draw: not an outcome
            continue
        irr = r["returns"]["irr"]
        if irr is None:
            wipeouts += 1  # no equity left at exit: the sponsor loses everything, an IRR of -100%
            irr = -1.0
        irrs.append(irr)
    return {"inputs": o, "irr": _summary(irrs, o["hurdle"]), "wipeouts": wipeouts, "unbuilt": unbuilt, "paths": int(o["paths"])}
