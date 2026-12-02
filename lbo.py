"""Leveraged buyout of a company on its base-case forecast (docs/DEALS_PLAN.md, Phase 2). Rules only.

Entry at a multiple of the last reported EBITDA, cash-free and debt-free: the sponsor pays the enterprise value plus
fees and funds the opening cash; debt tranches are sized as multiples of that EBITDA and the sponsor's equity is the
balance. Each year: interest on the opening balances (no circularity), tax on EBITDA less D&A and all interest (PIK
included), mandatory amortisation, then a cash sweep repays the sweep tranches in order; a revolver keeps cash at
the minimum and is repaid first. Exit at a multiple of that year's EBITDA; the sponsor's IRR and MOIC follow from
its single investment and single exit (no interim dividends). Amounts in Rs crore.

ponytail: no tax losses carried forward, no interest on cash, financing fees expensed at close (not amortised)."""

DEFAULT_TRANCHES = (
    {"name": "Senior term loan", "multiple": 2.0, "rate": 0.10, "amort": 0.10, "sweep": True, "pik": False},
    {"name": "Term loan B", "multiple": 1.0, "rate": 0.115, "amort": 0.01, "sweep": True, "pik": False},
)
DEFAULTS = {"entry_multiple": None, "exit_multiple": None, "years": 5, "fees": 0.02, "financing_fees": 0.02,
            "min_cash": 0.0, "sweep": 1.0, "revolver_rate": 0.10, "max_leverage": 4.0, "min_cover": 2.0,
            "tranches": [dict(t) for t in DEFAULT_TRANCHES]}
ENTRY_STEPS = (-2.0, -1.0, 0.0, 1.0, 2.0)  # IRR grid: entry multiple (rows) x exit multiple (columns)
LEVERAGE_STEPS = (0.5, 0.75, 1.0, 1.25, 1.5)  # IRR grid: debt scaled (rows) x exit year (columns)


def irr(equity_in, equity_out, years):
    """The IRR of one investment and one exit; None when the exit equity is not positive."""
    if equity_in <= 0 or equity_out is None or equity_out <= 0 or years <= 0:
        return None
    return (equity_out / equity_in) ** (1 / years) - 1


def run(ebitda0, ops, inp):
    """The buyout. ebitda0: last reported EBITDA (the entry EBITDA); ops: per forecast year {ebitda, dep, capex,
    dnwc, tax_rate} (base case); inp: DEFAULTS-shaped inputs with entry and exit multiples set.
    Returns the sources and uses, the yearly schedule, returns, bridge, covenants and credit statistics; or
    {"error": ...} when the deal can't be built."""
    h = min(int(inp["years"]), len(ops))
    if ebitda0 is None or ebitda0 <= 0:
        return {"error": "The last reported EBITDA is not positive, so there is nothing to lever."}
    if h < 1:
        return {"error": "The holding period needs at least one forecast year."}
    m_in, m_out = inp["entry_multiple"], inp["exit_multiple"]
    ev = m_in * ebitda0
    tr = [dict(t, amount=t["multiple"] * ebitda0) for t in inp["tranches"]]
    debt0 = sum(t["amount"] for t in tr)
    fees = inp["fees"] * ev + inp["financing_fees"] * debt0
    cash0 = inp["min_cash"]
    uses = {"ev": ev, "fees": fees, "cash": cash0, "total": ev + fees + cash0}
    equity = uses["total"] - debt0
    if equity <= 0:
        return {"error": f"Debt of {debt0:,.0f} cr covers the whole price: lower the tranche multiples so the sponsor puts in equity."}
    sources = {"tranches": [{"name": t["name"], "amount": t["amount"]} for t in tr], "debt": debt0, "equity": equity, "total": uses["total"]}

    bal = [t["amount"] for t in tr]
    rev, cash, years = 0.0, cash0, []
    for t in range(h):
        o = ops[t]
        opening = list(bal)
        interest = [opening[i] * tr[i]["rate"] for i in range(len(tr))]
        cash_int = sum(x for i, x in enumerate(interest) if not tr[i]["pik"])
        pik = sum(x for i, x in enumerate(interest) if tr[i]["pik"])
        rev_int = rev * inp["revolver_rate"]
        taxable = o["ebitda"] - o["dep"] - cash_int - pik - rev_int
        tax = max(0.0, taxable) * o["tax_rate"]
        cfads = o["ebitda"] - tax - o["capex"] - o["dnwc"] - cash_int - rev_int
        bal = [opening[i] + (interest[i] if tr[i]["pik"] else 0.0) for i in range(len(tr))]
        mand = [min(tr[i]["amort"] * tr[i]["amount"], bal[i]) if not tr[i]["pik"] else 0.0 for i in range(len(tr))]
        bal = [b - m for b, m in zip(bal, mand)]
        avail = cash + cfads - sum(mand) - inp["min_cash"]
        draw = repay_rev = 0.0
        if avail < 0:
            draw = -avail  # the revolver keeps cash at the minimum
            avail = 0.0
        else:
            repay_rev = min(rev, avail)
            avail -= repay_rev
        rev += draw - repay_rev
        sweep_cash = avail * inp["sweep"]
        swept = [0.0] * len(tr)
        for i in range(len(tr)):
            if tr[i]["sweep"] and not tr[i]["pik"] and sweep_cash > 0:
                swept[i] = min(bal[i], sweep_cash)
                sweep_cash -= swept[i]
                bal[i] -= swept[i]
        cash = inp["min_cash"] + avail - sum(swept)
        debt = sum(bal) + rev
        net = debt - cash
        years.append({"ebitda": o["ebitda"], "dep": o["dep"], "capex": o["capex"], "dnwc": o["dnwc"], "tax_rate": o["tax_rate"],
                      "interest": interest, "cash_interest": cash_int + rev_int, "pik": pik, "tax": tax, "cfads": cfads,
                      "mandatory": mand, "sweep": swept, "revolver_draw": draw, "revolver_repay": repay_rev, "revolver": rev,
                      "balances": list(bal), "cash": cash, "debt": debt, "net_debt": net,
                      "leverage": net / o["ebitda"] if o["ebitda"] > 0 else None,
                      "cover": o["ebitda"] / (cash_int + rev_int) if cash_int + rev_int > 0 else None,
                      "fcf_debt": cfads / debt if debt > 0 else None})
    last = years[-1]
    ev_out = m_out * last["ebitda"]
    eq_out = ev_out - last["debt"] + last["cash"]
    out = {"irr": irr(equity, eq_out, h), "moic": eq_out / equity if eq_out > 0 else None, "equity_in": equity, "equity_out": eq_out,
           "ev_out": ev_out, "years": h}
    bridge = {"ebitda_growth": (last["ebitda"] - ebitda0) * m_in, "multiple": (m_out - m_in) * last["ebitda"],
              "deleveraging": (debt0 - last["debt"]) + (last["cash"] - cash0), "fees": -fees}
    bridge["total"] = sum(bridge.values())
    breaches = [{"year": i + 1, "test": test, "value": y[k], "limit": lim}
                for i, y in enumerate(years)
                for test, k, lim, bad in (("Net debt / EBITDA", "leverage", inp["max_leverage"], lambda v, lim: v is None or v > lim),
                                          ("EBITDA / cash interest", "cover", inp["min_cover"], lambda v, lim: v is not None and v < lim))
                if bad(y[k], lim)]
    return {"error": None, "inputs": {**inp, "years": h}, "ebitda0": ebitda0, "sources": sources, "uses": uses,
            "tranches": [{k: t[k] for k in ("name", "multiple", "rate", "amort", "sweep", "pik", "amount")} for t in tr],
            "schedule": years, "returns": out, "bridge": bridge, "breaches": breaches,
            "leverage_at_entry": debt0 / ebitda0}


def analyse(ebitda0, ops, inp, default_multiple):
    """run() with defaults filled in (entry multiple: the typed one, else `default_multiple`; exit: the entry
    multiple), plus the two IRR grids."""
    inp = {**DEFAULTS, **{k: v for k, v in (inp or {}).items() if v is not None}}
    if not inp.get("tranches"):
        inp["tranches"] = []
    if inp["entry_multiple"] is None:
        inp["entry_multiple"] = default_multiple
    if inp["entry_multiple"] is None or inp["entry_multiple"] <= 0:
        return {"error": "Enter an entry EV/EBITDA multiple: there are no peers or market prices to start from."}
    if inp["exit_multiple"] is None:
        inp["exit_multiple"] = inp["entry_multiple"]
    base = run(ebitda0, ops, inp)
    if base.get("error"):
        return base

    def grid_irr(**change):
        r = run(ebitda0, ops, {**inp, **change})
        return None if r.get("error") else r["returns"]["irr"]

    m_in, m_out, h = inp["entry_multiple"], inp["exit_multiple"], base["returns"]["years"]
    base["grid_multiples"] = {"entry": [m_in + d for d in ENTRY_STEPS], "exit": [m_out + d for d in ENTRY_STEPS],
                              "irr": [[grid_irr(entry_multiple=m_in + a, exit_multiple=m_out + b) if m_in + a > 0 and m_out + b > 0 else None
                                       for b in ENTRY_STEPS] for a in ENTRY_STEPS]}
    exit_years = list(range(max(1, h - 2), min(len(ops), h + 2) + 1))
    base["grid_leverage"] = {"scale": list(LEVERAGE_STEPS), "years": exit_years,
                             "debt": [s * base["leverage_at_entry"] for s in LEVERAGE_STEPS],
                             "irr": [[grid_irr(tranches=[dict(t, multiple=t["multiple"] * s) for t in inp["tranches"]], years=y)
                                      for y in exit_years] for s in LEVERAGE_STEPS]}
    return base


def operating_case(rows, tax_rates):
    """The LBO's per-year operating lines from the base case's projected rows (model.project) and tax rates:
    the change in working capital is what the row's FCFF already deducts (nopat + D&A - capex - FCFF)."""
    return [{"ebitda": r["ebitda"], "dep": r["dep"], "capex": r["capex"], "tax_rate": t,
             "dnwc": r["nopat"] + r["dep"] - r["capex"] - r["fcff"]} for r, t in zip(rows, tax_rates)]


def excel(wb, r, formats):
    """'LBO' sheet: the deal terms and tranches in blue, the base case's operating lines as values, and the sources
    and uses, debt schedule (interest on opening balances, PIK, mandatory repayment, the sweep in tranche order, the
    revolver), covenants and returns as live formulas, so changing a term in Excel recalculates the deal. The
    holding period sets the number of year columns (change it in the app). Mirrors run()."""
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter as L
    blue, bold, grey = Font(color="0000FF"), Font(bold=True), Font(italic=True, color="808080")
    ws = wb.create_sheet("LBO")
    ws["A1"] = ("Leveraged buyout on the base case. Blue = deal terms (edit them here), grey = base-case operating lines at "
                "export, black = formulas. Interest on opening balances; no tax losses carried forward; fees expensed.")
    ws["A1"].font = grey
    pct, num, x = formats["pct"], formats["num"], formats["x"]
    inp, sch, trs_in = r["inputs"], r["schedule"], r["tranches"]
    nt, h = len(trs_in), len(r["schedule"])

    # 1. layout: every row's number before any formula is written
    terms = [("e0", "Entry EBITDA (last reported), Rs cr", r["ebitda0"], num, None),
             ("m_in", "Entry EV / EBITDA", inp["entry_multiple"], x, blue), ("m_out", "Exit EV / EBITDA", inp["exit_multiple"], x, blue),
             ("fees", "Transaction fees, % of EV", inp["fees"], pct, blue), ("ffees", "Financing fees, % of debt", inp["financing_fees"], pct, blue),
             ("min_cash", "Minimum cash, Rs cr", inp["min_cash"], num, blue), ("sweep", "Cash sweep, % of spare cash", inp["sweep"], pct, blue),
             ("rev_rate", "Revolver rate", inp["revolver_rate"], pct, blue), ("max_lev", "Covenant: max net debt / EBITDA", inp["max_leverage"], x, blue),
             ("min_cov", "Covenant: min EBITDA / cash interest", inp["min_cover"], x, blue)]
    ref, row = {}, 4
    for k, *_ in terms:
        ref[k] = f"$B${row}"
        row += 1
    tr_head = row + 1
    tr_rows = list(range(tr_head + 1, tr_head + 1 + nt))
    su = tr_head + 2 + nt
    su_keys = ("ev", "debt0", "fee_amt", "uses", "equity")
    for j, k in enumerate(su_keys):
        ref[k] = f"$B${su + 1 + j}"
    head = su + 2 + len(su_keys)
    keys = ["ebitda", "dep", "capex", "dnwc", "tax_rate"]
    for n in range(nt):
        keys += [f"open{n}", f"int{n}", f"mand{n}", f"swp{n}", f"close{n}"]
    keys += ["rev_open", "rev_int", "cash_int", "pik", "tax", "cfads", "avail_pre", "draw", "repay", "avail", "rev_close", "cash",
             "debt", "net", "lev", "cov", "breach"]
    rows = {k: head + 1 + j for j, k in enumerate(keys)}
    ret = head + 2 + len(keys)
    for j, k in enumerate(("ev_out", "eq_out", "moic", "irr")):
        ref[k] = f"$B${ret + 1 + j}"
    cols = [L(3 + t) for t in range(h)]

    # 2. inputs, tranches, sources and uses
    ws.cell(3, 1, "DEAL TERMS").font = bold
    for j, (k, label, v, fmt, font) in enumerate(terms):
        ws.cell(4 + j, 1, label)
        c = ws.cell(4 + j, 2, v)
        c.number_format = fmt
        if font:
            c.font = font
    ws.cell(tr_head, 1, "TRANCHES").font = bold
    for j, hd in enumerate(("x EBITDA", "Rate", "Amortisation", "Sweep (1/0)", "PIK (1/0)", "Amount")):
        ws.cell(tr_head, 2 + j, hd).font = bold
    for t, rr in zip(trs_in, tr_rows):
        ws.cell(rr, 1, t["name"]).data_type = "s"
        for j, (v, f) in enumerate(((t["multiple"], x), (t["rate"], pct), (t["amort"], pct), (1 if t["sweep"] else 0, "0"), (1 if t["pik"] else 0, "0"))):
            c = ws.cell(rr, 2 + j, v)
            c.number_format, c.font = f, blue
        ws.cell(rr, 7, f"=B{rr}*{ref['e0']}").number_format = num
    ws.cell(su, 1, "SOURCES AND USES").font = bold
    debt0 = f"=SUM(G{tr_rows[0]}:G{tr_rows[-1]})" if nt else "=0"
    for j, (label, f) in enumerate((("Enterprise value", f"={ref['m_in']}*{ref['e0']}"), ("Debt raised", debt0),
                                    ("Fees", f"={ref['fees']}*{ref['ev']}+{ref['ffees']}*{ref['debt0']}"),
                                    ("Total uses (EV + fees + cash)", f"={ref['ev']}+{ref['fee_amt']}+{ref['min_cash']}"),
                                    ("Sponsor equity", f"={ref['uses']}-{ref['debt0']}"))):
        ws.cell(su + 1 + j, 1, label)
        ws.cell(su + 1 + j, 2, f).number_format = num
    ws.cell(su + 5, 2).font = bold

    # 3. the schedule
    ws.cell(head, 1, "Rs crore").font = bold
    for t, cl in enumerate(cols):
        ws[f"{cl}{head}"] = f"Year {t + 1}"
        ws[f"{cl}{head}"].font = bold
    labels = {"ebitda": "EBITDA", "dep": "Depreciation and amortisation", "capex": "Capex", "dnwc": "Increase in working capital",
              "tax_rate": "Tax rate", "rev_open": "Revolver: opening", "rev_int": "Revolver: interest", "cash_int": "Cash interest (incl. revolver)",
              "pik": "PIK interest", "tax": "Tax", "cfads": "Cash for debt service", "avail_pre": "Spare cash before the revolver",
              "draw": "Revolver drawn", "repay": "Revolver repaid", "avail": "Spare cash after the revolver", "rev_close": "Revolver: closing",
              "cash": "Cash", "debt": "Total debt", "net": "Net debt", "lev": "Net debt / EBITDA", "cov": "EBITDA / cash interest",
              "breach": "Covenant broken (1 = yes)"}
    for n, t in enumerate(trs_in):
        for k, w in (("open", "opening"), ("int", "interest"), ("mand", "mandatory repayment"), ("swp", "cash sweep"), ("close", "closing")):
            labels[f"{k}{n}"] = f"{t['name']}: {w}"
    for k in keys:
        ws.cell(rows[k], 1, labels[k])
    for t, cl in enumerate(cols):
        p = L(2 + t)  # the previous year's column (B holds nothing for year 1's links)
        c = lambda k: f"{cl}{rows[k]}"  # noqa: E731
        prev = lambda k: f"{p}{rows[k]}"  # noqa: E731
        f = {}
        for k in ("ebitda", "dep", "capex", "dnwc", "tax_rate"):
            f[k] = sch[t][k]
        for n, rr in enumerate(tr_rows):
            f[f"open{n}"] = f"=G{rr}" if t == 0 else f"={prev(f'close{n}')}"
            f[f"int{n}"] = f"={c(f'open{n}')}*$C${rr}"
            f[f"mand{n}"] = f"=IF($F${rr}=1,0,MIN($D${rr}*$G${rr},{c(f'open{n}')}))"
            left = f"{c(f'open{n}')}+{c(f'int{n}')}*$F${rr}-{c(f'mand{n}')}"
            before = "+".join(c(f"swp{k}") for k in range(n)) or "0"
            f[f"swp{n}"] = f"=IF(AND($E${rr}=1,$F${rr}=0),MIN({left},MAX(0,{c('avail')}*{ref['sweep']}-({before}))),0)"
            f[f"close{n}"] = f"={left}-{c(f'swp{n}')}"
        tsum = lambda k: "+".join(c(f"{k}{n}") for n in range(nt)) or "0"  # noqa: E731
        f["rev_open"] = "=0" if t == 0 else f"={prev('rev_close')}"
        f["rev_int"] = f"={c('rev_open')}*{ref['rev_rate']}"
        f["cash_int"] = "=" + "+".join([f"{c(f'int{n}')}*(1-$F${rr})" for n, rr in enumerate(tr_rows)] + [c("rev_int")])
        f["pik"] = "=" + ("+".join(f"{c(f'int{n}')}*$F${rr}" for n, rr in enumerate(tr_rows)) or "0")
        f["tax"] = f"=MAX(0,{c('ebitda')}-{c('dep')}-{c('cash_int')}-{c('pik')})*{c('tax_rate')}"
        f["cfads"] = f"={c('ebitda')}-{c('tax')}-{c('capex')}-{c('dnwc')}-{c('cash_int')}"
        f["avail_pre"] = f"={ref['min_cash'] if t == 0 else prev('cash')}+{c('cfads')}-({tsum('mand')})-{ref['min_cash']}"
        f["draw"] = f"=MAX(0,-{c('avail_pre')})"
        f["repay"] = f"=MIN({c('rev_open')},MAX(0,{c('avail_pre')}))"
        f["avail"] = f"=MAX(0,{c('avail_pre')})-{c('repay')}"
        f["rev_close"] = f"={c('rev_open')}+{c('draw')}-{c('repay')}"
        f["cash"] = f"={ref['min_cash']}+{c('avail')}-({tsum('swp')})"
        f["debt"] = f"={tsum('close')}+{c('rev_close')}"
        f["net"] = f"={c('debt')}-{c('cash')}"
        f["lev"] = f'=IF({c("ebitda")}>0,{c("net")}/{c("ebitda")},"")'
        f["cov"] = f'=IF({c("cash_int")}>0,{c("ebitda")}/{c("cash_int")},"")'
        f["breach"] = (f"=IF(OR({c('ebitda')}<=0,AND(ISNUMBER({c('lev')}),{c('lev')}>{ref['max_lev']}),"
                       f"AND(ISNUMBER({c('cov')}),{c('cov')}<{ref['min_cov']})),1,0)")
        for k in keys:
            cell = ws[c(k)]
            cell.value = f[k]
            cell.number_format = pct if k == "tax_rate" else x if k in ("lev", "cov") else "0" if k == "breach" else num
            if k in ("ebitda", "dep", "capex", "dnwc", "tax_rate"):
                cell.font = grey

    # 4. returns
    last = cols[-1]
    ws.cell(ret, 1, "RETURNS").font = bold
    for j, (label, f, fmt) in enumerate((("Exit EV", f"={ref['m_out']}*{last}{rows['ebitda']}", num),
                                         ("Sponsor equity out", f"={ref['ev_out']}-{last}{rows['debt']}+{last}{rows['cash']}", num),
                                         ("Money multiple", f'=IF({ref["eq_out"]}>0,{ref["eq_out"]}/{ref["equity"]},"")', '0.00"x"'),
                                         ("IRR", f'=IF({ref["eq_out"]}>0,({ref["eq_out"]}/{ref["equity"]})^(1/{h})-1,"")', pct))):
        ws.cell(ret + 1 + j, 1, label).font = bold if label in ("Money multiple", "IRR") else Font()
        ws.cell(ret + 1 + j, 2, f).number_format = fmt
    ws.column_dimensions["A"].width = 42
    for cl in ["B", *cols]:
        ws.column_dimensions[cl].width = 13
    return ref, rows
