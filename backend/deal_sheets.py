"""Excel sheets for the merger model, sum of the parts, quality of earnings and credit statistics (model.to_excel).
Inputs are blue; every result is a live formula over the cells on its sheet, mirroring merger.py, sotp.py, qoe.py
and scores.credit so a banker can change an input in Excel and see it recalculate."""
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter as L

from backend import scores

BLUE, BOLD, GREY = Font(color="0000FF"), Font(bold=True), Font(italic=True, color="808080")


def _rows(ws, start, items, formats):
    """Label / value rows from A{start}: items (key, label, value-or-formula, kind, font). Returns {key: "$B$n"}."""
    ref = {}
    for i, (key, label, v, kind, font) in enumerate(items):
        ws.cell(start + i, 1, label)
        c = ws.cell(start + i, 2, v)
        c.number_format = formats.get(kind, kind)
        if font:
            c.font = font
        ref[key] = f"$B${start + i}"
    return ref


def merger_sheet(wb, m, acq, tgt, formats):
    """'Merger' sheet: m = merger.analyse() output (terms in m['terms']); acq / tgt: the inputs it ran on."""
    ws = wb.create_sheet("Merger")
    ws["A1"] = f"Merger: this company acquires {tgt['name']}. Blue = terms and inputs, black = formulas (merger.py)."
    ws["A1"].font = GREY
    t = m["terms"]
    ref = _rows(ws, 3, [
        ("a_price", "Acquirer share price, Rs", acq["price"], "num", BLUE), ("a_shares", "Acquirer shares, crore", acq["shares"], "num", BLUE),
        ("a_cash", "Acquirer cash available, Rs cr", max(0.0, acq["cash"] or 0.0) if t["cash_used"] is None else min(max(0.0, t["cash_used"]), max(0.0, acq["cash"] or 0.0)), "num", BLUE),
        ("a_nd", "Acquirer net debt, Rs cr", acq["net_debt"], "num", BLUE),
        ("t_price", "Target share price, Rs", tgt["price"], "num", BLUE), ("t_shares", "Target shares, crore", tgt["shares"], "num", BLUE),
        ("t_book", "Target book equity, Rs cr", tgt["book"], "num", BLUE), ("t_nd", "Target net debt, Rs cr", tgt["net_debt"], "num", BLUE),
        ("prem", "Premium", t["premium"], "pct", BLUE), ("stake", "Stake bought", t["stake"], "pct", BLUE),
        ("stock", "Paid in shares", t["stock"], "pct", BLUE), ("kd", "Rate on new debt", t["debt_rate"], "pct", BLUE),
        ("yield", "Interest lost on cash", t["cash_yield"], "pct", BLUE), ("syn", "Run-rate synergies, Rs cr", t["synergies"], "num", BLUE),
        ("integ", "Integration costs (year one), Rs cr", t["integration"], "num", BLUE), ("fees", "Fees, % of price", t["fees"], "pct", BLUE),
        ("intang", "Intangibles, % of premium over book", t["intangibles"], "pct", BLUE), ("am_yrs", "Amortisation years", t["amort_years"], "0", BLUE),
        ("tax", "Tax rate", t["tax"], "pct", BLUE)], formats)
    r = 3 + 20
    ref.update(_rows(ws, r, [
        ("offer", "Offer price, Rs", f"={ref['t_price']}*(1+{ref['prem']})", "num", None),
        ("value", "Equity value paid, Rs cr", f"=B{r}*{ref['t_shares']}*{ref['stake']}", "num", None),
        ("new_sh", "New shares issued, crore", f"=B{r + 1}*{ref['stock']}/{ref['a_price']}", "num", None),
        ("from_cash", "Cash from the balance sheet (cash part and fees)", f"=MIN(B{r + 1}*(1-{ref['stock']})+B{r + 1}*{ref['fees']},MAX(0,{ref['a_cash']}))", "num", None),
        ("new_debt", "New debt", f"=B{r + 1}*(1-{ref['stock']})+B{r + 1}*{ref['fees']}-B{r + 3}", "num", None),
        ("pob", "Premium over book", f"=B{r + 1}-{ref['stake']}*{ref['t_book']}", "num", None),
        ("intangibles", "Intangibles written up", f"=MAX(0,B{r + 5})*{ref['intang']}", "num", None),
        ("goodwill", "Goodwill", f"=B{r + 5}-B{r + 6}", "num", None),
        ("amort", "Amortisation a year", f"=IF({ref['am_yrs']}>0,B{r + 6}/{ref['am_yrs']},0)", "num", None),
        ("pf_shares", "Pro-forma shares, crore", f"={ref['a_shares']}+B{r + 2}", "num", None),
        ("own", "Target holders' share", f"=B{r + 2}/B{r + 9}", "pct", None)], formats))
    top = r + 13
    phase = (t.get("phase") or [1.0, 1.0, 1.0])
    heads = ["", *[f"Year {i + 1}" for i in range(len(m["years"]))]]
    for j, h in enumerate(heads):
        ws.cell(top, 1 + j, h).font = BOLD
    lines = ["Synergy phase-in", "Acquirer profit (alone)", "Target profit", "Synergies", "Adjustments after tax", "Pro-forma profit",
             "EPS alone, Rs", "EPS pro forma, Rs", "Accretion / (dilution)", "Synergies to break even"]
    for i, label in enumerate(lines):
        ws.cell(top + 1 + i, 1, label)
    for y in range(len(m["years"])):
        cl = L(2 + y)
        rr = lambda i: f"{cl}{top + 1 + i}"  # noqa: E731
        vals = [phase[y] if y < len(phase) else 1.0, acq["pat"][y], tgt["pat"][y]]
        for i, v in enumerate(vals):
            c = ws[rr(i)]
            c.value, c.font = v, BLUE
            c.number_format = formats["pct"] if i == 0 else formats["num"]
        ws[rr(3)] = f"={ref['syn']}*{rr(0)}"
        ws[rr(4)] = (f"=({rr(3)}-{ref['new_debt']}*{ref['kd']}-{ref['from_cash']}*{ref['yield']}-{ref['amort']}"
                     f"{'-' + ref['integ'] if y == 0 else ''})*(1-{ref['tax']})")
        ws[rr(5)] = f"={rr(1)}+{ref['stake']}*{rr(2)}+{rr(4)}"
        ws[rr(6)] = f"={rr(1)}/{ref['a_shares']}"
        ws[rr(7)] = f"={rr(5)}/{ref['pf_shares']}"
        ws[rr(8)] = f'=IF({rr(6)}>0,{rr(7)}/{rr(6)}-1,"")'
        ws[rr(9)] = f'=IF({ref["tax"]}<1,({rr(6)}*{ref["pf_shares"]}-({rr(5)}-{rr(3)}*(1-{ref["tax"]})))/(1-{ref["tax"]}),"")'
        for i in range(3, 10):
            ws[rr(i)].number_format = formats["pct"] if i == 8 else formats["num"]
    ws.column_dimensions["A"].width = 40
    for col in "BCD":  # crore amounts here run to 9 digits (a large target's equity value, goodwill): room for them
        ws.column_dimensions[col].width = 16
    return ref, top


def sotp_sheet(wb, s_in, out, bridge, formats):
    ws = wb.create_sheet("Sum of the parts")
    ws["A1"] = "Sum of the parts: blue = typed parts, black = formulas (sotp.py)."
    ws["A1"].font = GREY
    for j, h in enumerate(("Part", "Kind", "EBITDA", "EV/EBITDA", "Value", "Enterprise value", "Source")):
        ws.cell(3, 1 + j, h).font = BOLD
    parts = s_in.get("parts") or []
    disc_row = 5 + len(parts)
    for i, p in enumerate(parts):
        k = 4 + i
        ws.cell(k, 1, p.get("name") or "").data_type = "s"
        ws.cell(k, 2, p.get("kind") or "segment")
        for j, key in ((3, "ebitda"), (4, "multiple"), (5, "value")):
            c = ws.cell(k, j, p.get(key))
            c.font, c.number_format = BLUE, formats["x"] if key == "multiple" else formats["num"]
        ws.cell(k, 6, f'=IF(B{k}="segment",IF(AND(ISNUMBER(C{k}),ISNUMBER(D{k}),N(C{k})>0),C{k}*D{k},""),'
                      f'IF(AND(ISNUMBER(E{k}),N(E{k})>0),E{k}*(1-$B${disc_row}),""))').number_format = formats["num"]
        ws.cell(k, 7, p.get("source"))
    last = 3 + max(1, len(parts))
    ref = _rows(ws, disc_row, [
        ("disc", "Holding-company discount", s_in.get("holdco_discount", 0.2), "pct", BLUE),
        ("ev", "Enterprise value of the parts", f'=IF(COUNT(F4:F{last})=0,"",SUM(F4:F{last}))', "num", None),
        ("net", "Net cash (cash - debt; investments too unless holdings are parts)", out["net"] if out else bridge["net"], "num", BLUE),
        ("nci", "Minority share", bridge["nci"], "pct", BLUE),
        # minorities claim a share of positive equity only, as the DCF's bridge
        ("equity", "Equity", f'=IF(B{disc_row + 1}="","",B{disc_row + 1}+B{disc_row + 2}-MAX(0,B{disc_row + 1}+B{disc_row + 2})*B{disc_row + 3})', "num", None),
        ("shares", "Shares, crore", bridge["shares"], "num", BLUE),
        ("ps", "Value per share, Rs", f'=IF(OR(B{disc_row + 4}="",N(B{disc_row + 5})<=0),"",IF(B{disc_row + 4}>0,B{disc_row + 4}/B{disc_row + 5},""))', "num", BOLD)], formats)
    ws.column_dimensions["A"].width = 38
    return ref


def qoe_sheet(wb, q_in, out, hist, labels, formats):
    ws = wb.create_sheet("Quality of earnings")
    ws["A1"] = "Quality of earnings: blue = typed adjustments, debt-like items and reported figures; black = formulas (qoe.py)."
    ws["A1"].font = GREY
    adj = [a for a in (q_in.get("adjustments") or []) if a.get("amount") is not None]
    last = hist[-1]
    ws.cell(3, 1, f"Reported EBITDA, {labels[-1]}")
    c = ws.cell(3, 2, last["ebitda"])
    c.font, c.number_format = BLUE, formats["num"]
    for i, a in enumerate(adj):
        ws.cell(4 + i, 1, a.get("label") or f"Adjustment {i + 1}")
        c = ws.cell(4 + i, 2, a["amount"])
        c.font, c.number_format = BLUE, formats["num"]
        ws.cell(4 + i, 3, a.get("source"))
    n_row = 4 + len(adj)
    ws.cell(n_row, 1, "Normalised EBITDA").font = BOLD
    ws.cell(n_row, 2, f"=SUM(B3:B{n_row - 1})").number_format = formats["num"]
    top = n_row + 2
    for j, h in enumerate(["", *labels]):
        ws.cell(top, 1 + j, h).font = BOLD
    lines = [("Revenue", "revenue"), ("EBITDA", "ebitda"), ("Cash from operations", "cfo"), ("Capex", "capex"),
             ("Net working capital", None)]
    for i, (label, key) in enumerate(lines):
        ws.cell(top + 1 + i, 1, label)
        for y, h in enumerate(hist):
            v = h.get(key) if key else (h["receivables"] + h["inventory"] + (h.get("other_ca") or 0.0) - h["other_liab"] - (h.get("payables") or 0.0))
            c = ws.cell(top + 1 + i, 2 + y, v)
            c.font, c.number_format = BLUE, formats["num"]
    calc = [("Cash from operations / EBITDA", lambda cl: f'=IF(AND(ISNUMBER({cl}{top + 3}),{cl}{top + 2}>0),{cl}{top + 3}/{cl}{top + 2},"")'),
            ("Free cash flow / EBITDA", lambda cl: f'=IF(AND(ISNUMBER({cl}{top + 3}),ISNUMBER({cl}{top + 4}),{cl}{top + 2}>0),({cl}{top + 3}-{cl}{top + 4})/{cl}{top + 2},"")'),
            ("Working capital / revenue", lambda cl: f'=IF({cl}{top + 1}>0,{cl}{top + 5}/{cl}{top + 1},"")')]
    for i, (label, f) in enumerate(calc):
        ws.cell(top + 6 + i, 1, label)
        for y in range(len(hist)):
            ws.cell(top + 6 + i, 2 + y, f(L(2 + y))).number_format = formats["pct"]
    pct_row, lastc = top + 8, L(1 + len(hist))
    firstc = L(max(2, 2 + len(hist) - 3))
    dl = [d for d in (q_in.get("debt_like") or []) if d.get("amount") is not None]
    r = top + 10
    ref = _rows(ws, r, [
        ("peg_pct", "Working-capital peg, % of revenue (last 3 years' average)", f'=IF(COUNT({firstc}{pct_row}:{lastc}{pct_row})=0,"",AVERAGE({firstc}{pct_row}:{lastc}{pct_row}))', "pct", None),
        ("peg", "Working-capital peg, Rs cr", f'=IF(B{r}="","",B{r}*{lastc}{top + 1})', "num", BOLD),
        ("vs", "Working capital now less the peg", f'=IF(B{r + 1}="","",{lastc}{top + 5}-B{r + 1})', "num", None),
        # the DCF bridge's net debt: without the debt of a business moved out of the base year (model.base_row)
        ("nd", "Net debt (borrowings and leases - cash - investments)", last["borrowings"] - (last.get("debt_out") or 0.0) + (last.get("lease") or 0.0)
         - last["cash"] - last["investments"], "num", BLUE)], formats)
    if last.get("debt_out"):
        ws.cell(r + 3, 3, f"Without Rs {last['debt_out']:,.1f} cr of borrowings moved out of the {labels[-1]} base, as the DCF's bridge")
    for i, d in enumerate(dl):
        ws.cell(r + 4 + i, 1, d.get("label") or f"Debt-like item {i + 1}")
        c = ws.cell(r + 4 + i, 2, d["amount"])
        c.font, c.number_format = BLUE, formats["num"]
        ws.cell(r + 4 + i, 3, d.get("source"))
    a = r + 4 + len(dl)
    ws.cell(a, 1, "Adjusted net debt").font = BOLD
    ws.cell(a, 2, f"=SUM(B{r + 3}:B{a - 1})").number_format = formats["num"]
    ws.column_dimensions["A"].width = 52
    return {"normalised": f"B{n_row}", "peg": ref["peg"], "adjusted_nd": f"B{a}"}


def credit_sheet(wb, hist, labels, formats):
    """'Credit' sheet: the reported lines as values and the credit ratios as formulas (scores.credit)."""
    ws = wb.create_sheet("Credit")
    ws["A1"] = "Credit statistics: reported lines (blue) and ratios as formulas (scores.py)."
    ws["A1"].font = GREY
    for j, h in enumerate(["Rs crore", *labels]):
        ws.cell(3, 1 + j, h).font = BOLD
    lines = [("Borrowings (incl. leases)", "debt"), ("Cash", "cash"), ("Investments", "investments"), ("EBITDA", "ebitda"),
             ("Interest", "interest"), ("Profit before tax", "pbt"), ("Equity (share capital + reserves)", None), ("Cash from operations", "cfo"),
             ("Total assets", "total_assets")]
    for i, (label, key) in enumerate(lines):
        ws.cell(4 + i, 1, label)
        for y, h in enumerate(hist):
            c = ws.cell(4 + i, 2 + y, h["share_cap"] + h["reserves"] if key is None else h["borrowings"] + (h.get("lease") or 0.0) if key == "debt" else h.get(key))
            c.font, c.number_format = BLUE, formats["num"]
    # a business moved out of the last year (model.base_row): its amounts under the reported lines, and that year's
    # ratios without them, as the DCF's bridge and scores.credit; interest, profit and cash from operations as reported
    last, lc = hist[-1], L(1 + len(hist))
    moved = [(i, label, v) for i, label, v in (
        (0, "borrowings", last.get("debt_out") or 0.0), (3, "EBITDA", last["ebitda_out"]),
        (6, "net assets, out of equity", (last.get("assets_out") or 0.0) - (last.get("debt_out") or 0.0)),
        (8, "assets", last.get("assets_out") or 0.0))] if last.get("ebitda_out") is not None else []
    adj = {}
    for k, (i, label, v) in enumerate(moved):
        ws.cell(13 + k, 1, f"Moved out of the {labels[-1]} base: {label}")
        c = ws.cell(13 + k, 1 + len(hist), v)
        c.font, c.number_format = BLUE, formats["num"]
        adj[i] = f"{lc}{13 + k}"
    R = lambda i, cl: f"({cl}{4 + i}-{adj[i]})" if cl == lc and i in adj else f"{cl}{4 + i}"  # noqa: E731
    ratios = [("Debt / EBITDA", lambda cl: f'=IF({R(3, cl)}>0,{R(0, cl)}/{R(3, cl)},"")', "x"),
              ("Net debt / EBITDA", lambda cl: f'=IF({R(3, cl)}>0,({R(0, cl)}-{R(1, cl)}-{R(2, cl)})/{R(3, cl)},"")', "x"),
              ("EBITDA / interest", lambda cl: f'=IF({R(4, cl)}>0,{R(3, cl)}/{R(4, cl)},"")', "x"),
              ("EBIT / interest", lambda cl: f'=IF({R(4, cl)}>0,({R(5, cl)}+{R(4, cl)})/{R(4, cl)},"")', "x"),
              ("Debt / equity", lambda cl: f'=IF({R(6, cl)}>0,{R(0, cl)}/{R(6, cl)},"")', "x"),
              # NM (blank) when debt is under scores.NO_DEBT of total assets, as scores.credit
              ("Cash from operations / debt", lambda cl: f'=IF(AND({R(0, cl)}>0,{R(0, cl)}>{scores.NO_DEBT}*{R(8, cl)},ISNUMBER({R(7, cl)})),'
                                                         f'{R(7, cl)}/{R(0, cl)},"")', "pct")]
    for i, (label, f, kind) in enumerate(ratios):
        ws.cell(14 + len(moved) + i, 1, label).font = BOLD
        for y in range(len(hist)):
            ws.cell(14 + len(moved) + i, 2 + y, f(L(2 + y))).number_format = formats[kind]
    ws.column_dimensions["A"].width = 36
