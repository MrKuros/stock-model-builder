"""Deal and fund analyses on top of a company's model (docs/DEALS_PLAN.md): trading comps statistics and implied
values, precedent transactions, an exit-multiple cross-check of the DCF and the football field. Rules only: every
number comes from the model, its peers or an input typed by the user. Mirrored by the Deals sheets in the Excel export.

Amounts are Rs crore; per-share values are Rs. A statistic is None where fewer than one usable value exists."""
import statistics

# The comps multiples, as model.peer_metrics names them: key, label, basis (what the target's metric is), kind.
# basis "ev": EV-based, valued through the DCF's bridge; "equity": equity value directly.
COMPS = (
    ("ev_ebitda", "EV/EBITDA, LTM", "ev", "ebitda", "ltm"), ("ntm_ev_ebitda", "EV/EBITDA, NTM", "ev", "ebitda", "ntm"),
    ("ev_sales", "EV/Sales, LTM", "ev", "revenue", "ltm"), ("ntm_ev_sales", "EV/Sales, NTM", "ev", "revenue", "ntm"),
    ("pe", "P/E, LTM", "equity", "pat", "ltm"), ("ntm_pe", "P/E, NTM", "equity", "pat", "ntm"),
    ("pb", "P/B, LTM", "equity", "book", "ltm"),
)
PRECEDENT_MULTIPLES = (("ev_ebitda", "EV/EBITDA", "ebitda"), ("ev_revenue", "EV/Revenue", "revenue"))
MAX_PRECEDENTS = 40


def stats(xs):
    """n, min, lower quartile, median, mean, upper quartile, max of the usable (finite) values. Quartiles are
    inclusive, as Excel's QUARTILE (= QUARTILE.INC), so the Comps and Precedents sheets' formulas give the same numbers."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return {"n": 0, "min": None, "q1": None, "median": None, "mean": None, "q3": None, "max": None}
    q = statistics.quantiles(xs, n=4, method="inclusive") if len(xs) > 1 else [xs[0]] * 3
    return {"n": len(xs), "min": xs[0], "q1": q[0], "median": q[1], "mean": statistics.fmean(xs), "q3": q[2], "max": xs[-1]}


def nm(x):
    """A multiple is NM (not meaningful: None) when it is <= 0, i.e. a negative EV (net cash above the market cap) or
    a negative denominator; it then stays out of the statistics. The Comps sheet writes it as the text "NM"."""
    return x if x is not None and x > 0 else None


def target_metrics(last, ntm):
    """The target's own denominators: the last reported year (LTM) and the base case's first projected year (NTM).
    Book equity = share capital + reserves at the last balance sheet (NTM P/B is not used)."""
    # a business moved out (model.base_row) leaves the denominators as it leaves the bridge's debt: its EBITDA,
    # revenue and net assets come off, so the stake isn't valued twice
    out = lambda k: last.get(f"{k}_out") or 0.0  # noqa: E731
    m = {"ltm": {"ebitda": None if last.get("ebitda") is None else last["ebitda"] - out("ebitda"),
                 "revenue": None if last.get("revenue") is None else last["revenue"] - out("revenue"), "pat": last.get("pat"),
                 "book": (last.get("share_cap") or 0.0) + (last.get("reserves") or 0.0) - (out("assets") - out("debt"))},
         "ntm": {k: (ntm or {}).get(k) for k in ("ebitda", "revenue", "pat")}}
    return m


def implied(multiple, basis, metric, bridge):
    """Value per share implied by a multiple on the target's metric. EV-based: EV + bridge (cash + investments -
    borrowings) less the minority claim; equity-based: the multiple times the metric. None without a positive
    metric, a positive multiple or a share count, or when the equity is not positive."""
    if nm(multiple) is None or metric is None or metric <= 0 or not bridge.get("shares"):
        return None
    if basis == "ev":
        ev = multiple * metric
        equity = ev + bridge["net"] - max(0.0, ev + bridge["net"]) * bridge["nci"]
    else:
        equity = multiple * metric
    return equity / bridge["shares"] if equity > 0 else None


def comps(table, target, bridge):
    """Per comps multiple: the peers' statistics (the target left out) and the per-share range they imply for the
    target at the lower quartile, median and upper quartile. table: model.peer_table() output (or None)."""
    rows = [p for p in (table or {}).get("peers", []) if p.get("metrics")]
    out = []
    for key, label, basis, metric, period in COMPS:
        s = stats([nm(p["metrics"].get(key)) for p in rows])
        m = target[period][metric]
        out.append({"key": key, "label": label, "basis": basis, "metric": metric, "period": period, "target_metric": m,
                    "own": ((table or {}).get("own") or {}).get("metrics", {}).get(key), **s,
                    "implied": {q: implied(s[q], basis, m, bridge) for q in ("q1", "median", "q3")}})
    return out


def precedents(deals, target, bridge):
    """Precedent transactions typed by the user: each deal's EV/EBITDA and EV/Revenue, statistics, and the target's
    implied range on its LTM numbers. "ev" is the stake's share of the target's enterprise value (equity price paid
    + stake x net debt), so EV for 100% = ev / stake; a price paid plus all of the target's net debt would overstate
    it by (1 / stake - 1) x net debt. Revenue and EBITDA are the whole target's.
    deals: [{name, date, acquirer, target, ev, revenue, ebitda, stake, premium, source}], amounts in Rs crore."""
    rows = []
    for d in deals[:MAX_PRECEDENTS]:
        ev, stake = d.get("ev"), d.get("stake") or 1.0
        full = ev / stake if ev is not None and 0 < stake <= 1 else None
        rows.append({**d, "ev_100": full,
                     "ev_ebitda": full / d["ebitda"] if nm(full) and nm(d.get("ebitda")) else None,
                     "ev_revenue": full / d["revenue"] if nm(full) and nm(d.get("revenue")) else None})
    out = []
    for key, label, metric in PRECEDENT_MULTIPLES:
        s = stats([r[key] for r in rows])
        m = target["ltm"][metric]
        out.append({"key": key, "label": label, "metric": metric, "target_metric": m, **s,
                    "implied": {q: implied(s[q], "ev", m, bridge) for q in ("q1", "median", "q3")}})
    premia = stats([d.get("premium") for d in rows])
    return {"rows": rows, "multiples": out, "premium": premia}


def exit_multiple(scenario, wacc, ebitda_last, multiple, bridge, period):
    """The DCF's terminal value cross-checked against an exit multiple, for one scenario (model.valuation's
    scenarios[s]): the EV/EBITDA the Gordon terminal value implies on the final projected year's EBITDA, and the
    value per share with the terminal value set at `multiple` x that EBITDA instead. The exit value is discounted
    at the exact final year end (the banking convention; the Gordon value keeps the model's own discounting), and
    the perpetual growth it implies is shown. None where the DCF has no value or the inputs are missing."""
    if scenario.get("ev") is None or not ebitda_last or ebitda_last <= 0:
        return None
    fcff_n, n = scenario["fcff"][-1], period[-1] + (0.5 if period[-1] % 1 else 0)
    out = {"implied_multiple": scenario["tv"] / ebitda_last, "multiple": multiple, "value": None, "implied_g": None}
    if multiple is None or multiple <= 0:
        return out
    tv = multiple * ebitda_last
    ev = scenario["pv_sum"] + tv * (1 + wacc) ** -n
    # the perpetuity worth the same today: the Gordon value is discounted at the last flow (N - 0.5 when mid-year)
    tv_eq = tv * (1 + wacc) ** -(n - period[-1])
    equity = ev + bridge["net"] - max(0.0, ev + bridge["net"]) * bridge["nci"]
    out.update(tv=tv, ev=ev, value=equity / bridge["shares"] if bridge.get("shares") and equity > 0 else None,
               implied_g=(tv_eq * wacc - fcff_n) / (tv_eq + fcff_n) if tv_eq + fcff_n > 0 else None, tv_share=tv * (1 + wacc) ** -n / ev if ev > 0 else None)
    return out


def football(dcf, comps_rows, precedent, hist_band, market, price, intrinsic=None):
    """Football field: per method a low-high range per share, with the point used as its middle. DCF, and the
    dividend discount and residual income of model.intrinsic(): bear to bull (base the middle); comps and precedents: the implied lower to upper quartile (median the middle); historical
    multiples: the reported years' min to max EV/EBITDA on the last year's EBITDA; 52-week: the typed low and high.
    Ranges without both ends are left out."""
    bars = []

    def add(group, label, low, mid, high, note):
        ends = [x for x in (low, mid, high) if x is not None]
        if len(ends) >= 2:
            bars.append({"group": group, "label": label, "low": min(ends), "mid": mid, "high": max(ends), "note": note})

    # a scenario in error (no equity left, a cash burn) has no value to plot
    v = {s: x["per_share"] if (x := dcf.get(s) or {}).get("per_share") is not None and x["per_share"] > 0 and not x.get("error") else None
         for s in ("bear", "base", "bull")}
    add("DCF", "DCF, bear to bull", v["bear"], v["base"], v["bull"], "Scenario values per share; base in the middle")
    sc = (intrinsic or {}).get("scenarios") or {}
    for key, group, label, note in (
            ("ddm", "Dividend discount", "Dividend discount, bear to bull", "Forecast dividends and a terminal value, at the cost of equity"),
            ("ri", "Residual income", "Residual income, bear to bull", "Book value plus profit above the cost of equity, fading after the forecast")):
        x = {s: ((sc.get(s) or {}).get(key) or {}).get("per_share") for s in ("bear", "base", "bull")}
        add(group, label, x["bear"], x["base"], x["bull"], note)
    for r in comps_rows:
        if r["key"] in ("ev_ebitda", "ntm_ev_ebitda", "pe", "ntm_pe"):
            i = r["implied"]
            add("Trading comps", f"Comps {r['label']}", i["q1"], i["median"], i["q3"], f"Peers' lower to upper quartile ({r['n']} peer{'' if r['n'] == 1 else 's'})")
    for r in (precedent or {}).get("multiples", []):
        i = r["implied"]
        add("Precedent transactions", f"Precedents {r['label']}", i["q1"], i["median"], i["q3"], f"Deals' lower to upper quartile ({r['n']} deal{'' if r['n'] == 1 else 's'})")
    if hist_band:
        add("Historical multiples", "Own EV/EBITDA range", hist_band.get("low"), hist_band.get("mid"), hist_band.get("high"),
            "Min to max of the reported years' EV/EBITDA on the last year's EBITDA")
    lo, hi = (market or {}).get("low52"), (market or {}).get("high52")
    if lo and hi:
        add("Market", "52-week range", lo, None, hi, "52-week low and high (fetched or typed)")
    return {"bars": bars, "price": price}


def history_band(hist_multiples, target, bridge):
    """The company's own EV/EBITDA range across its reported years (model._hist_multiples), applied to the last
    year's EBITDA, per share: min, median and max."""
    h, e = hist_multiples or {}, target["ltm"]["ebitda"]
    vals = {k: implied((h.get(k) or {}).get("ev_ebitda"), "ev", e, bridge) for k in ("min", "median", "max")}
    return {"low": vals["min"], "mid": vals["median"], "high": vals["max"]} if any(vals.values()) else None


def acquirer(valuation, base_rows, last, bridge):
    """This company as the merger's acquirer: its base case's next years, price, shares, cash and net debt."""
    from backend import merger
    return {"pat": [r["pat"] for r in base_rows[:merger.YEARS]], "ebitda": [r["ebitda"] for r in base_rows[:merger.YEARS]],
            "shares": valuation["shares"], "price": valuation["price"], "cash": last["cash"], "net_debt": -bridge["net"]}


def analyse(valuation, table, last, ntm, ebitda_final, deals_in, period, lbo_ops=None, base_rows=None, hist=None, labels=None):
    """All Phase 1 outputs for /api/project: comps, precedents, the exit-multiple cross-check per scenario and the
    football field. valuation: model.valuation() output; table: model.peer_table() or None; last: the last reported
    year; ntm: the base case's first projected year; ebitda_final: {scenario: final projected year's EBITDA};
    deals_in: the saved deal inputs ({precedents, exit_multiple, market, lbo}); period: the DCF's discount periods;
    base_rows / hist / labels: the base case's projected rows, the reported years and their labels, for the merger (this company as the
    acquirer), the sum of the parts and the quality of earnings.
    lbo_ops: the base case's operating lines (lbo.operating_case) for the LBO, which enters at the comps' median LTM
    EV/EBITDA (else the own historical median, else today's EV/EBITDA) unless an entry multiple is typed."""
    deals_in = deals_in or {}
    bridge = {"net": valuation["cash"] + valuation["investments"] - valuation["borrowings"], "nci": valuation["nci"] or 0.0,
              "shares": valuation["shares"]}
    target = target_metrics(last, ntm)
    c = comps(table, target, bridge)
    p = precedents(deals_in.get("precedents") or [], target, bridge)
    peer_median = next((r["median"] for r in c if r["key"] == "ev_ebitda"), None)
    hist_median = ((valuation.get("multiples") or {}).get("median") or {}).get("ev_ebitda")
    exit_x = deals_in.get("exit_multiple")
    source = "typed" if exit_x is not None else "peers' median LTM EV/EBITDA" if peer_median else "own historical median EV/EBITDA" if hist_median else None
    exit_x = exit_x if exit_x is not None else peer_median if peer_median else hist_median
    ex = {s: exit_multiple(x, valuation["wacc"], ebitda_final.get(s), exit_x, bridge, period)
          for s, x in valuation["scenarios"].items()} if not valuation.get("error") else {}
    band = history_band(valuation.get("multiples"), target, bridge)
    ff = football(valuation["scenarios"], c, p, band, deals_in.get("market"), valuation["price"], valuation.get("intrinsic"))
    lbo_out = None
    if lbo_ops is not None:
        from backend import lbo
        now = (valuation["scenarios"].get("base", {}).get("multiples") or {}).get("price_last", {}).get("ev_ebitda")
        lbo_out = lbo.analyse(target["ltm"]["ebitda"], lbo_ops, deals_in.get("lbo"), peer_median or hist_median or now)
    merger_out = sotp_out = qoe_out = None
    if base_rows is not None and hist:
        from backend import merger
        from backend import qoe
        from backend import sotp
        m = deals_in.get("merger") or {}
        merger_out = merger.analyse(acquirer(valuation, base_rows, last, bridge), m.get("target"), {k: v for k, v in m.items() if k != "target"})
        s_in = deals_in.get("sotp") or {}
        # holdings valued as parts would be counted twice if the bridge's investments stayed in net cash
        sotp_bridge = {**bridge, "net": bridge["net"] - valuation["investments"]} if any((x.get("kind") or "segment") != "segment" for x in s_in.get("parts") or []) else bridge
        sotp_out = sotp.run(s_in.get("parts") or [], s_in.get("holdco_discount", 0.2), sotp_bridge, target["ltm"]["ebitda"])
        sotp_out["investments_excluded"] = sotp_bridge is not bridge
        q_in = deals_in.get("qoe") or {}
        qoe_out = qoe.run(hist, labels or [str(i) for i in range(len(hist))], q_in.get("adjustments") or [], q_in.get("debt_like") or [])
    return {"bridge": bridge, "target": target, "comps": c, "precedents": p, "exit": {"multiple": exit_x, "source": source, "scenarios": ex},
            "football": ff, "lbo": lbo_out, "merger": merger_out, "sotp": sotp_out, "qoe": qoe_out}


# ---------- Excel: Comps, Precedents and Football field sheets (live formulas over the inputs written here) ----------

def _implied_formula(mult, metric, basis, net, nci, shares):
    """Excel formula for implied() on cell references: blank where implied() gives None."""
    eq = f"{mult}*{metric}" if basis == "equity" else f"({mult}*{metric}+{net}-MAX(0,{mult}*{metric}+{net})*{nci})"
    return f'=IF(OR(N({mult})<=0,{metric}="",N({metric})<=0,N({shares})<=0),"",IF({eq}>0,{eq}/{shares},""))'


def _stat_formulas(rng):
    """n, min, lower quartile, median, mean, upper quartile, max over a range, as stats(); blank without values."""
    blank = lambda f: f'=IF(COUNT({rng})=0,"",{f})'  # noqa: E731
    return [f"=COUNT({rng})", blank(f"MIN({rng})"), blank(f"QUARTILE({rng},1)"), blank(f"MEDIAN({rng})"),
            blank(f"AVERAGE({rng})"), blank(f"QUARTILE({rng},3)"), blank(f"MAX({rng})")]


STAT_LABELS = ("Count", "Low", "Lower quartile", "Median", "Mean", "Upper quartile", "High")


def excel(wb, out, table, deals_in, formats):
    """Add the deal sheets to a model workbook (model.to_excel). out: analyse()'s result; table: model.peer_table()
    or None; deals_in: the inputs.
    Typed inputs are blue; every multiple, statistic and implied value is a live formula over them."""
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter as L
    blue, bold, grey = Font(color="0000FF"), Font(bold=True), Font(italic=True, color="808080")
    deals_in = deals_in or {}

    def bridge_block(ws, top):
        """The target's denominators and bridge, as values from the model, at A{top}; returns their cell refs."""
        b, t = out["bridge"], out["target"]
        items = [("Net cash (cash + investments - borrowings), Rs cr", b["net"], "num"), ("Minority share of profit (applied to equity value)", b["nci"], "pct"),
                 ("Shares outstanding, crore", b["shares"], "num"), ("EBITDA, LTM", t["ltm"]["ebitda"], "num"),
                 ("Revenue, LTM", t["ltm"]["revenue"], "num"), ("Net profit, LTM", t["ltm"]["pat"], "num"),
                 ("Book equity, LTM", t["ltm"]["book"], "num"), ("EBITDA, NTM (base case)", t["ntm"]["ebitda"], "num"),
                 ("Revenue, NTM (base case)", t["ntm"]["revenue"], "num"), ("Net profit, NTM (base case)", t["ntm"]["pat"], "num")]
        ws.cell(top, 1, "This company (values from the model at export)").font = bold
        refs = {}
        for i, (label, v, kind) in enumerate(items):
            ws.cell(top + 1 + i, 1, label)
            c = ws.cell(top + 1 + i, 2, v)
            c.number_format = formats[kind]
            refs[label] = f"$B${top + 1 + i}"
        names = ["net", "nci", "shares", "ltm_ebitda", "ltm_revenue", "ltm_pat", "ltm_book", "ntm_ebitda", "ntm_revenue", "ntm_pat"]
        return dict(zip(names, refs.values()))

    # Precedents
    rows = (out.get("precedents") or {}).get("rows") or []
    if rows:
        ws = wb.create_sheet("Precedents")
        ws["A1"] = ("Precedent transactions: blue = typed deal inputs (Rs crore; stake and premium as %), black = formulas. EV paid = the "
                    "stake's share of the target's enterprise value (equity price paid + stake x net debt), so EV for 100% = EV paid / stake; "
                    "revenue and EBITDA are the whole target's.")
        ws["A1"].font = grey
        head = ["Deal", "Date", "EV paid (stake's share)", "Stake", "Revenue", "EBITDA", "Premium", "Source", "EV for 100%", "EV/EBITDA", "EV/Revenue"]
        for j, h in enumerate(head):
            ws.cell(3, 1 + j, h).font = bold
        first, last = 4, 3 + len(rows)
        for i, r in enumerate(rows):
            k = first + i
            vals = [r.get("name"), r.get("date"), r.get("ev"), r.get("stake"), r.get("revenue"), r.get("ebitda"), r.get("premium"), r.get("source")]
            for j, v in enumerate(vals):
                c = ws.cell(k, 1 + j, v)
                if j in (0, 1, 7):
                    c.data_type = "s"
                c.font = blue
                c.number_format = formats["pct"] if j in (3, 6) else formats["num"]
            ws.cell(k, 9, f'=IF(C{k}="","",IF(D{k}="",C{k},C{k}/D{k}))').number_format = formats["num"]
            ws.cell(k, 10, f'=IF(OR(N(I{k})<=0,N(F{k})<=0),"",I{k}/F{k})').number_format = formats["x"]
            ws.cell(k, 11, f'=IF(OR(N(I{k})<=0,N(E{k})<=0),"",I{k}/E{k})').number_format = formats["x"]
        s0 = last + 2
        for i, label in enumerate(STAT_LABELS):
            ws.cell(s0 + i, 9, label).font = bold
            for col in ("J", "K"):
                c = ws.cell(s0 + i, 10 if col == "J" else 11, _stat_formulas(f"{col}{first}:{col}{last}")[i])
                c.number_format = "0" if i == 0 else formats["x"]
        ref = bridge_block(ws, s0 + len(STAT_LABELS) + 1)
        r0 = s0 + len(STAT_LABELS) + 13
        ws.cell(r0, 1, "Implied value per share").font = bold
        for j, h in enumerate(("Lower quartile", "Median", "Upper quartile")):
            ws.cell(r0, 2 + j, h).font = bold
        for i, (col, metric, label) in enumerate((("J", ref["ltm_ebitda"], "EV/EBITDA on LTM EBITDA"), ("K", ref["ltm_revenue"], "EV/Revenue on LTM revenue"))):
            ws.cell(r0 + 1 + i, 1, label)
            for j, stat_row in enumerate((s0 + 2, s0 + 3, s0 + 5)):
                ws.cell(r0 + 1 + i, 2 + j, _implied_formula(f"{col}{stat_row}", metric, "ev", ref["net"], ref["nci"], ref["shares"])).number_format = formats["num"]
        ws.column_dimensions["A"].width = 44
        for j in range(2, 12):
            ws.column_dimensions[L(j)].width = 14

    # Comps
    comps_rows = [r for r in out.get("comps") or [] if r["n"] > 0]
    peers = [p for p in (table or {}).get("peers", []) if p.get("metrics")]
    if comps_rows and peers:
        ws = wb.create_sheet("Comps")
        ws["A1"] = ("Trading comps at export: each peer's multiples as values (read when compared); statistics and implied values are "
                    "formulas. LTM = last reported year; NTM = each company's base case, next year.")
        ws["A1"].font = grey
        ws.cell(3, 1, "Peer").font = bold
        for j, r in enumerate(comps_rows):
            ws.cell(3, 2 + j, r["label"]).font = bold
        first, last = 4, 3 + len(peers)
        for i, p in enumerate(peers):
            ws.cell(first + i, 1, p.get("name") or p.get("symbol")).data_type = "s"
            for j, r in enumerate(comps_rows):
                v = p["metrics"].get(r["key"])  # NM as text: COUNT, QUARTILE, MEDIAN and AVERAGE skip it, as stats()
                ws.cell(first + i, 2 + j, "NM" if v is not None and nm(v) is None else v).number_format = formats["x"]
        s0 = last + 2
        for i, label in enumerate(STAT_LABELS):
            ws.cell(s0 + i, 1, label).font = bold
            for j in range(len(comps_rows)):
                col = L(2 + j)
                ws.cell(s0 + i, 2 + j, _stat_formulas(f"{col}{first}:{col}{last}")[i]).number_format = "0" if i == 0 else formats["x"]
        ref = bridge_block(ws, s0 + len(STAT_LABELS) + 1)
        r0 = s0 + len(STAT_LABELS) + 13
        for k, h in enumerate(("Implied value per share: lower quartile", "median", "upper quartile")):
            ws.cell(r0 + k, 1, h).font = bold
            for j, r in enumerate(comps_rows):
                metric = ref[f"{r['period']}_{r['metric']}"] if f"{r['period']}_{r['metric']}" in ref else '""'
                stat = f"{L(2 + j)}{s0 + (2, 3, 5)[k]}"
                ws.cell(r0 + k, 2 + j, _implied_formula(stat, metric, r["basis"], ref["net"], ref["nci"], ref["shares"])).number_format = formats["num"]
        ws.column_dimensions["A"].width = 44
        for j in range(len(comps_rows)):
            ws.column_dimensions[L(2 + j)].width = 15

    # Football field
    bars = (out.get("football") or {}).get("bars") or []
    if bars:
        from openpyxl.chart import BarChart, Reference
        ws = wb.create_sheet("Football field")
        ws["A1"] = "Football field at export: each method's range per share (values from the model's sheets at export)."
        ws["A1"].font = grey
        for j, h in enumerate(("Method", "Low", "Middle", "High", "Range (high - low)", "Range from")):
            ws.cell(3, 1 + j, h).font = bold
        for i, b in enumerate(bars):
            k = 4 + i
            ws.cell(k, 1, b["label"])
            for j, v in enumerate((b["low"], b["mid"], b["high"])):
                ws.cell(k, 2 + j, v).number_format = formats["num"]
            ws.cell(k, 5, f"=D{k}-B{k}").number_format = formats["num"]
            ws.cell(k, 6, b["note"])
        k = 5 + len(bars)
        price = out["football"].get("price")
        ws.cell(k, 1, "CMP").font = bold
        ws.cell(k, 2, price).number_format = formats["num"]
        # chart data beside the table (H:J): each method's start and width, and CMP as a thin marker bar of its own
        lo = min([b["low"] for b in bars] + ([price] if price else []))
        hi = max([b["high"] for b in bars] + ([price] if price else []))
        step = 10 ** max(0, len(str(int(max(hi - lo, 1)))) - 1)  # a round axis: 100s for a Rs 1,000-wide field
        a_min, a_max = max(0, (lo * 0.95) // step * step), -(-(hi * 1.03) // step) * step
        w = (a_max - a_min) * 0.008  # a marker: thin enough to read as a line, wide enough to see
        for j, h in enumerate(("Chart: method", "Start", "Width")):
            ws.cell(3, 8 + j, h).font = grey
        for i in range(len(bars)):
            ws.cell(4 + i, 8, f"=A{4 + i}")
            ws.cell(4 + i, 9, f"=B{4 + i}").number_format = formats["num"]
            ws.cell(4 + i, 10, f"=MAX(E{4 + i},{w!r})").number_format = formats["num"]  # one value (a single deal) still shows
        rows = len(bars)
        if price:
            cm = 4 + rows
            ws.cell(cm, 8, f'="CMP Rs "&TEXT(B{k},"#,##0")')
            ws.cell(cm, 9, f"=B{k}-{w / 2!r}").number_format = formats["num"]
            ws.cell(cm, 10, w).number_format = formats["num"]
            rows += 1
        chart = BarChart()
        chart.type, chart.grouping, chart.overlap = "bar", "stacked", 100
        chart.title, chart.y_axis.title = "Value per share, Rs", None
        chart.add_data(Reference(ws, min_col=9, min_row=3, max_row=3 + rows), titles_from_data=True)
        chart.add_data(Reference(ws, min_col=10, min_row=3, max_row=3 + rows), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=8, min_row=4, max_row=3 + rows))
        chart.series[0].graphicalProperties.noFill = True  # the start only positions the bar
        chart.series[0].graphicalProperties.line.noFill = True
        chart.series[1].graphicalProperties.solidFill = "2456B8"
        if price:
            from openpyxl.chart.marker import DataPoint
            pt = DataPoint(idx=rows - 1)
            pt.graphicalProperties.solidFill = "B26B00"  # market amber, as in the app
            chart.series[1].dPt.append(pt)
        chart.y_axis.scaling.min, chart.y_axis.scaling.max = a_min, a_max
        chart.y_axis.number_format, chart.y_axis.delete, chart.x_axis.delete = "#,##0", False, False
        chart.legend = None
        chart.height, chart.width = 2.5 + 1.1 * rows, 22
        ws.add_chart(chart, f"A{k + 2}")
        ws.column_dimensions["A"].width = 34
        ws.column_dimensions["F"].width = 60
        ws.column_dimensions["H"].width = 26
