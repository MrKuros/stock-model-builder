"""Sum of the parts (docs/DEALS_PLAN.md, item 8): value each business separately and add them up. Rules only.

Operating segments: segment EBITDA x a multiple (both typed; segment EBITDA comes from the annual report's segment
note). Listed holdings: the stake's market value (shares held x price, typed) less a holding-company discount.
Other assets at a typed value. The enterprise values add up; the group's net debt (from the DCF's bridge) and
minorities come off to give equity per share. Amounts in Rs crore."""

MAX_PARTS = 20


def run(parts, holdco_discount, bridge, group_ebitda=None):
    """parts: [{name, kind: "segment"|"listed"|"other", ebitda, multiple, value}]; holdco_discount: fraction off
    listed holdings and other assets; bridge: {net, nci, shares} (deals.analyse). Returns each part's value, the
    total, equity and value per share, and a check of segment EBITDA against the group's."""
    rows, ev = [], 0.0
    for p in parts[:MAX_PARTS]:
        kind = p.get("kind") or "segment"
        if kind == "segment":
            v = p["ebitda"] * p["multiple"] if p.get("ebitda") is not None and p.get("multiple") is not None and p["ebitda"] > 0 else None
            # say why a segment adds nothing, so it isn't dropped silently from the total
            note = ("EBITDA x multiple" if v is not None else "not valued: EBITDA is zero or negative; enter it as another asset at a value"
                    if p.get("ebitda") is not None and p["ebitda"] <= 0 else "not valued yet: needs EBITDA and a multiple")
        else:
            v = p["value"] * (1 - holdco_discount) if p.get("value") is not None and p["value"] > 0 else None
            note = ("not valued yet: needs a value" if v is None else f"value less {holdco_discount:.0%} holding discount" if holdco_discount
                    else "value")
        rows.append({**p, "kind": kind, "ev": v, "note": note})
        ev += v or 0.0
    total = ev if any(r["ev"] is not None for r in rows) else None
    # minorities claim a share of positive equity only, as the DCF's bridge (model.valuation)
    pre = None if total is None else total + bridge["net"]
    equity = None if pre is None else pre - max(0.0, pre) * (bridge.get("nci") or 0.0)
    seg_ebitda = sum(r["ebitda"] for r in rows if r["kind"] == "segment" and r.get("ebitda") is not None)
    return {"parts": rows, "ev": total, "equity": equity, "net": bridge["net"],
            "per_share": equity / bridge["shares"] if equity is not None and equity > 0 and bridge.get("shares") else None,
            "segment_ebitda": seg_ebitda, "group_ebitda": group_ebitda,
            "unallocated": group_ebitda - seg_ebitda if group_ebitda is not None and seg_ebitda else None}
