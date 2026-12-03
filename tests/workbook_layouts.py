"""Real companies' statements (tests/fixtures/statements.json: Yahoo, Rs crore) written into the layouts analysts use,
with the model lines each should import as. tests/test_workbook.py reads every company in every layout and compares.
Each layout reproduces a way real workbooks differ; a new real file that breaks the reader adds a layout here."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl

DATA = json.loads((Path(__file__).parent / "fixtures" / "statements.json").read_text())


def g(y, k):
    return y.get(k) or 0.0


def statements(y):
    """One year's statements, tied out: the P&L adds up to PBT, the balance sheet balances."""
    dep, interest, pbt, tax, pat = g(y, "ReconciledDepreciation"), g(y, "InterestExpense"), y["PretaxIncome"], y["TaxProvision"], y["NetIncomeCommonStockholders"]
    rev, cogs = y["TotalRevenue"], g(y, "CostOfRevenue")
    ebitda = (y["OperatingIncome"] + dep) if y.get("OperatingIncome") is not None else pbt + interest + dep
    pl = {"revenue": rev, "cogs": cogs, "other_exp": rev - cogs - ebitda, "ebitda": ebitda, "dep": dep, "interest": interest,
          "other_income": pbt - (ebitda - dep - interest), "pbt": pbt, "tax": tax, "minority": pbt - tax - pat, "pat": pat}
    ta, eq = y["TotalAssets"], y["StockholdersEquity"]
    cap = g(y, "CapitalStock") or round(eq * 0.01, 2)
    a = {"ppe": g(y, "NetPPE"), "cwip": g(y, "ConstructionInProgress"), "intangibles": g(y, "OtherIntangibleAssets"),
         "goodwill": g(y, "Goodwill"), "inv_nc": g(y, "LongTermEquityInvestment"), "inv_c": g(y, "OtherShortTermInvestments"),
         "inventory": g(y, "Inventory"), "receivables": g(y, "AccountsReceivable"), "cash": g(y, "CashAndCashEquivalents")}
    a["other_assets"] = ta - sum(a.values())
    li = {"share_cap": cap, "reserves": eq - cap, "minority": g(y, "MinorityInterest"), "ltd": g(y, "LongTermDebt"),
          "std": g(y, "CurrentDebt"), "payables": g(y, "AccountsPayable")}
    li["other_liab"] = ta - sum(li.values())
    cf = {"cfo": y.get("OperatingCashFlow"), "capex": y.get("CapitalExpenditure"), "cfi": y.get("InvestingCashFlow"),
          "dividend": y.get("CashDividendsPaid"), "cff": y.get("FinancingCashFlow")}
    return pl, a, li, ta, cf


def expected(y):
    """The model lines a correct import gives, Rs crore."""
    pl, a, li, ta, cf = statements(y)
    return {"revenue": pl["revenue"], "pat": pl["pat"], "pbt": pl["pbt"], "tax": pl["tax"], "dep": pl["dep"],
            "interest": pl["interest"], "other_income": pl["other_income"], "total_assets": ta, "share_cap": li["share_cap"],
            "reserves": li["reserves"], "borrowings": li["ltd"] + li["std"], "cash": a["cash"], "inventory": a["inventory"],
            "receivables": a["receivables"], "net_block": a["ppe"] + a["intangibles"], "cwip": a["cwip"],
            "investments": a["inv_nc"] + a["inv_c"], "cfo": cf["cfo"], "cfi": cf["cfi"], "cff": cf["cff"]}


def years(sym):
    return list(DATA[sym].values())


def _rows(sym, sign=1):
    """[(section, label, [values by year], kind)] in a common Ind AS order; sign=-1 shows expenses as negatives."""
    ys = [statements(y) for y in years(sym)]
    col = lambda f: [f(s) for s in ys]  # noqa: E731
    e = lambda v: [sign * x for x in v]  # noqa: E731
    return [
        ("pl", "Revenue from Operations", col(lambda s: s[0]["revenue"])),
        ("pl", "Cost of Materials Consumed", e(col(lambda s: s[0]["cogs"]))),
        ("pl", "Other Expenses", e(col(lambda s: s[0]["other_exp"]))),
        ("pl", "EBITDA", col(lambda s: s[0]["ebitda"])),
        ("pl", "Depreciation and Amortisation Expense", e(col(lambda s: s[0]["dep"]))),
        ("pl", "Finance Costs", e(col(lambda s: s[0]["interest"]))),
        ("pl", "Other Income", col(lambda s: s[0]["other_income"])),
        ("pl", "Profit Before Tax", col(lambda s: s[0]["pbt"])),
        ("pl", "Tax Expense", e(col(lambda s: s[0]["tax"]))),
        ("pl", "Share of Non-controlling Interests", e(col(lambda s: s[0]["minority"]))),
        ("pl", "Net Profit attributable to Owners of the Company", col(lambda s: s[0]["pat"])),
        ("bs", "Property, Plant and Equipment", col(lambda s: s[1]["ppe"])),
        ("bs", "Capital Work-in-Progress", col(lambda s: s[1]["cwip"])),
        ("bs", "Goodwill", col(lambda s: s[1]["goodwill"])),
        ("bs", "Other Intangible Assets", col(lambda s: s[1]["intangibles"])),
        ("bs", "Non-current Investments", col(lambda s: s[1]["inv_nc"])),
        ("bs", "Inventories", col(lambda s: s[1]["inventory"])),
        ("bs", "Trade Receivables", col(lambda s: s[1]["receivables"])),
        ("bs", "Current Investments", col(lambda s: s[1]["inv_c"])),
        ("bs", "Cash and Cash Equivalents", col(lambda s: s[1]["cash"])),
        ("bs", "Other Assets", col(lambda s: s[1]["other_assets"])),
        ("bs", "Total Assets", col(lambda s: s[3])),
        ("bs", "Equity Share Capital", col(lambda s: s[2]["share_cap"])),
        ("bs", "Other Equity", col(lambda s: s[2]["reserves"])),
        ("bs", "Non-controlling Interests", col(lambda s: s[2]["minority"])),
        ("bs", "Long-term Borrowings", col(lambda s: s[2]["ltd"])),
        ("bs", "Short-term Borrowings", col(lambda s: s[2]["std"])),
        ("bs", "Trade Payables", col(lambda s: s[2]["payables"])),
        ("bs", "Other Liabilities", col(lambda s: s[2]["other_liab"])),
        ("bs", "Total Equity and Liabilities", col(lambda s: s[3])),
        ("cf", "Net Cash Generated from Operating Activities", col(lambda s: s[4]["cfo"])),
        ("cf", "Purchase of Property, Plant and Equipment", col(lambda s: s[4]["capex"])),
        ("cf", "Net Cash Used in Investing Activities", col(lambda s: s[4]["cfi"])),
        ("cf", "Dividends Paid", col(lambda s: s[4]["dividend"])),
        ("cf", "Net Cash Used in Financing Activities", col(lambda s: s[4]["cff"])),
    ]


def fy(d, style):
    """A year end in a header style."""
    y = int(d[:4])
    return {"ae": f"FY {(y - 1) % 100:02d}-{y % 100:02d} A", "fy": f"FY{y % 100:02d}", "mar": f"Mar-{y % 100:02d}",
            "date": datetime(y, 3, 31), "dec": f"Dec-{(y - 1) % 100:02d}", "long": f"{y - 1}-{y % 100:02d}", "int": y}[style]


def _write(ws, title, head, rows, scale=1.0, comment=True, as_text=False):
    ws.append([title])
    ws.append(["Particulars", *(["Comment"] if comment else []), *head])
    for label, vals in rows:
        cells = [None if v is None else v * scale for v in vals]
        if as_text:
            cells = [None if v is None else ("-" if v == 0 else (f"({abs(v):,.2f})" if v < 0 else f"{v:,.2f}")) for v in cells]
        ws.append([label, *([None] if comment else []), *cells])


def _forecast(vals, n=2):
    return [*vals, *[None if vals[-1] is None else vals[-1] * 1.1 ** (i + 1) for i in range(n)]]


def separate_sheets(sym):
    """One sheet per statement, actual columns marked A and two forecast columns marked E, crore, a comment column, a
    vertical-analysis decoy carrying the same labels as percentages."""
    ds = list(DATA[sym])
    head = [fy(d, "ae") for d in ds] + [f"FY {int(ds[-1][2:4]) + i:02d}-{int(ds[-1][2:4]) + i + 1:02d} E" for i in (0, 1)]
    wb = openpyxl.Workbook()
    rows = _rows(sym)
    rev = rows[0][2]
    _write(wb.active, "Vertical Analysis (% of revenue)", head, [(lb, _forecast([v / r if v is not None and r else None for v, r in zip(vals, rev)])) for st, lb, vals in rows if st == "pl"])
    wb.active.title = "Vertical Analysis_IS"
    for st, name in (("pl", "Income Statement "), ("bs", "Balance Sheet"), ("cf", "Cash Flow Statement")):
        _write(wb.create_sheet(name), f"{name.strip()} (INR in Crores)", head, [(lb, _forecast(vals)) for s, lb, vals in rows if s == st])
    return wb


def broker_one_pager(sym):
    """All three statements on one sheet under headings, Rs lakh, expenses as negatives, a Total debt line beside its
    parts, FY24 / FY25E headers."""
    ds = list(DATA[sym])
    head = [fy(d, "fy") for d in ds] + [f"FY{int(ds[-1][2:4]) + i:02d}E" for i in (1, 2)]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Financials"
    ws.append([f"{sym} key financials (Rs lakh)"])
    ws.append(["Y/E March", *head])
    rows = _rows(sym, sign=-1)
    debt = [a + b for a, b in zip(rows[25][2], rows[26][2])]
    for st, heading in (("pl", "Profit & Loss"), ("bs", "Balance Sheet"), ("cf", "Cash Flow")):
        ws.append([heading])
        for s, lb, vals in rows:
            if s == st:
                ws.append([lb, *[None if v is None else v * 100 for v in _forecast(vals)]])
                if lb == "Short-term Borrowings":
                    ws.append(["Total Debt", *[v * 100 for v in _forecast(debt)]])
    return wb


def both_views(sym):
    """Standalone statements first, then consolidated, on their own sheets; Mar-24 headers."""
    head = [fy(d, "mar") for d in DATA[sym]]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for view, k in (("Standalone", 0.7), ("Consolidated", 1.0)):
        rows = _rows(sym)
        for st, name in (("pl", "P&L"), ("bs", "Balance Sheet"), ("cf", "Cash Flow")):
            _write(wb.create_sheet(f"{view} {name}"), f"{view} {name} (Rs crore)", head, [(lb, [None if v is None else v * k for v in vals]) for s, lb, vals in rows if s == st], comment=False)
    return wb


def mixed_units(sym):
    """P&L in Rs million, balance sheet in Rs crore, cash flow in Rs lakh; 2023-24 style headers; numbers stored as
    text with Indian separators, brackets for negatives and dashes for nil."""
    head = [fy(d, "long") for d in DATA[sym]]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    rows = _rows(sym)
    for st, name, unit, k in (("pl", "Statement of Profit and Loss", "Rs in million", 10), ("bs", "Balance Sheet", "Rs in crore", 1),
                              ("cf", "Cash Flow Statement", "Rs in lakhs", 100)):
        _write(wb.create_sheet(name[:31]), f"{name} ({unit})", head, [(lb, vals) for s, lb, vals in rows if s == st], scale=k, comment=False, as_text=True)
    return wb


def bare_years(sym):
    """Bare years (2024) as headers, a Notes column of note numbers before the years."""
    head = [fy(d, "int") for d in DATA[sym]]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statements"
    ws.append(["Figures in Rs crore"])
    ws.append(["Particulars", "Note", *head])
    for i, (st, lb, vals) in enumerate(_rows(sym)):
        if lb in ("Revenue from Operations", "Property, Plant and Equipment", "Net Cash Generated from Operating Activities"):
            ws.append([{"pl": "Statement of Profit and Loss", "bs": "Balance Sheet", "cf": "Statement of Cash Flows"}[st]])
        ws.append([lb, 20 + i, *vals])
    return wb


def december(sym):
    """A December year end ("Dec-23" headers) and one more column that is the same year restated: the restated
    figures are the ones to take."""
    ds = list(DATA[sym])
    head = [fy(d, "dec") for d in ds]
    head.insert(len(head) - 1, head[-2] + " (Restated)")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    rows = _rows(sym)
    for st, name in (("pl", "Income Statement"), ("bs", "Balance Sheet"), ("cf", "Cash Flow")):
        out = []
        for s, lb, vals in rows:
            if s == st:
                orig = [None if v is None else v * 0.97 for v in vals]  # as first published, before the restatement
                out.append((lb, [*vals[:-2], orig[-2], vals[-2], vals[-1]]))
        _write(wb.create_sheet(name), f"{name} (INR crore)", head, [(lb, v[:len(ds) - 2] + v[len(ds) - 2:]) for lb, v in out], comment=False)
    return wb


def years_down(sym):
    """Years down the rows and the lines across the columns, one block per statement."""
    ds = list(DATA[sym])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["All figures in Rs crore"])
    for st, heading in (("pl", "Profit and Loss"), ("bs", "Balance Sheet"), ("cf", "Cash Flow")):
        rows = [(lb, vals) for s, lb, vals in _rows(sym) if s == st]
        ws.append([heading])
        ws.append(["Year", *[lb for lb, _ in rows]])
        for i, d in enumerate(ds):
            ws.append([fy(d, "fy"), *[vals[i] for _, vals in rows]])
        ws.append([])
    return wb


def revenue_parts(sym):
    """Revenue split into its parts above the total, then "Total income" (revenue plus other income), and the
    owners' and minorities' shares of profit as separate lines."""
    ds = list(DATA[sym])
    head = [fy(d, "ae") for d in ds]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    rows = _rows(sym)
    pl = {lb: vals for s, lb, vals in rows if s == "pl"}
    rev, oi = pl["Revenue from Operations"], pl["Other Income"]
    lines = [("Domestic Sales", [v * 0.8 for v in rev]), ("Export Sales", [v * 0.2 for v in rev]),
             ("Revenue from Operations", rev), ("Other Income", oi), ("Total Income", [a + b for a, b in zip(rev, oi)]),
             *[(lb, v) for lb, v in pl.items() if lb not in ("Revenue from Operations", "Other Income")]]
    _write(wb.create_sheet("P&L"), "Profit and Loss (Rs crore)", head, lines, comment=False)
    for st, name in (("bs", "BS"), ("cf", "CF")):
        _write(wb.create_sheet(name), f"{name} (Rs crore)", head, [(lb, v) for s, lb, v in rows if s == st], comment=False)
    return wb


def student_template(sym):
    """A popular student template: labels in the second column after "#" section markers, typos ("Depriciation",
    "Balace Sheet", "Total Liablity", "Total Asset"), year ends dated the 30th, and a "Common Sizing" sheet of the same
    lines as shares of total assets."""
    ds = list(DATA[sym])
    head = [datetime(int(d[:4]), 3, 30) for d in ds]
    typo = {"Depreciation and Amortisation Expense": "Depriciation", "Total Assets": "Total Asset",
            "Total Equity and Liabilities": "Total Liablity", "Property, Plant and Equipment": "Fixed Asset Net Block"}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Historical IFS"
    ws.append([None, "Historical Financial Statements"])
    ws.append([None, "Years", *head])
    rows = _rows(sym)
    for st, heading in (("pl", "Income Statement"), ("bs", "Balace Sheet"), ("cf", "Cash Flow")):
        ws.append(["#", heading])
        for s, lb, vals in rows:
            if s == st:
                ws.append([None, typo.get(lb, lb), *vals])
    cs = wb.create_sheet("Common Sizing")
    ta = rows[21][2]
    cs.append([None, "Particulars", *head])
    for s, lb, vals in rows:
        if s == "bs":
            cs.append([None, lb, *[v / t if v is not None and t else None for v, t in zip(vals, ta)]])
    return wb


def web_paste(sym):
    """A balance sheet pasted from a financials website: parents marked expandable ("Borrowings\xa0-") above their
    sub-lines, a gross block breakdown under "Fixed Assets\xa0-", totals in cells formatted as dates, "Cash
    Equivalents"; the P&L and cash flow on their own sheets."""
    ds = list(DATA[sym])
    head = [datetime(int(d[:4]), 3, 1) for d in ds]
    rows = {lb: vals for _, lb, vals in _rows(sym)}
    as_date = lambda v: datetime(1899, 12, 30) + timedelta(days=v)  # noqa: E731  a figure in a date-formatted cell
    nb = [a + b for a, b in zip(rows["Property, Plant and Equipment"], rows["Other Intangible Assets"])]
    debt = [a + b for a, b in zip(rows["Long-term Borrowings"], rows["Short-term Borrowings"])]
    wb = openpyxl.Workbook()
    bs = wb.active
    bs.title = "BALANCE SHEET"
    bs.append(["growth rate", 0.1])
    bs.append([None, *head])
    for lb, vals in (("Share Capital\xa0-", rows["Equity Share Capital"]), ("Equity Capital", rows["Equity Share Capital"]),
                     ("Reserves", rows["Other Equity"]), ("Borrowings\xa0-", debt), ("Long term Borrowings", rows["Long-term Borrowings"]),
                     ("Short term Borrowings", rows["Short-term Borrowings"]), ("Other Liabilities\xa0-", rows["Other Liabilities"]),
                     ("Fixed Assets\xa0-", nb), ("Land", [v * 0.1 for v in nb]), ("Plant Machinery", [v * 1.2 for v in nb]),
                     ("Intangible Assets", rows["Other Intangible Assets"]), ("Gross Block", [v * 1.6 for v in nb]),
                     ("Accumulated Depreciation", [v * 0.6 for v in nb]), ("CWIP", rows["Capital Work-in-Progress"]),
                     ("Investments", [a + b for a, b in zip(rows["Non-current Investments"], rows["Current Investments"])]),
                     ("Other Assets\xa0-", [0] * len(ds)), ("Inventories", rows["Inventories"]),
                     ("Trade receivables", [as_date(v) if v > 400 else v for v in rows["Trade Receivables"]]),
                     ("Cash Equivalents", rows["Cash and Cash Equivalents"]), ("Total Assets", [as_date(v) for v in rows["Total Assets"]])):
        bs.append([lb, *vals])
    for st, name in (("pl", "P&L"), ("cf", "CASH FLOW")):
        _write(wb.create_sheet(name), name, head, [(lb, v) for s, lb, v in _rows(sym) if s == st], comment=False)
    return wb


def provider_labels(sym):
    """Data-provider wording (Total Revenue, Pretax Income, Tax Provision, Common Stock, Net PPE, Accounts Receivable,
    Operating Cash Flow) with an " Ann." suffix on every label, an aggregate "Fixed Assets" line beside its components,
    and Mar '24 headers."""
    ds = list(DATA[sym])
    head = [f"Mar '{int(d[2:4]):02d}" for d in ds]
    words = {"Revenue from Operations": "Total Revenue", "Profit Before Tax": "Pretax Income", "Tax Expense": "Tax Provision",
             "Net Profit attributable to Owners of the Company": "Net Income Common Stockholders",
             "Equity Share Capital": "Common Stock", "Other Equity": "Reserves Plus Surplus", "Property, Plant and Equipment": "Net PPE",
             "Trade Receivables": "Accounts Receivable", "Net Cash Generated from Operating Activities": "Operating Cash Flow",
             "Net Cash Used in Investing Activities": "Investing Cash Flow", "Net Cash Used in Financing Activities": "Financing Cash Flow",
             "Long-term Borrowings": "Long Term Debt", "Short-term Borrowings": "Current Debt"}
    rows = _rows(sym)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for st, name in (("pl", "IS"), ("bs", "BS"), ("cf", "CFS")):
        out = []
        for s, lb, vals in rows:
            if s != st:
                continue
            if lb == "Property, Plant and Equipment":  # an aggregate line whose definition differs (here gross)
                out.append(("Fixed Assets Ann.", [v * 1.7 for v in vals]))
            out.append((f"{words.get(lb, lb)} Ann.", vals))
        _write(wb.create_sheet(name), {"IS": "Income Statement", "BS": "Balance Sheet", "CFS": "Cash Flow Statement"}[name], head, out, comment=False)
    return wb


def provider_raw(sym):
    """A data provider's raw balance sheet, nested: Cash Financial + Cash Equivalents under Cash And Cash Equivalents,
    under a cash-and-short-term-investments line; reserves as retained earnings, additional paid-in capital and other
    equity interest under Stockholders Equity; debt parts under Total Debt; goodwill beside its sum with intangibles.
    (A provider's "Construction In Progress" sits inside its Net PPE, so it isn't read as CWIP; the fixture keeps the two
    apart, so CWIP is labelled the Ind AS way here.)"""
    ds = list(DATA[sym])
    head = [datetime(int(d[:4]), 3, 31) for d in ds]
    ys = [statements(y) for y in years(sym)]
    col = lambda f: [f(s) for s in ys]  # noqa: E731
    a, li = (lambda k: col(lambda s: s[1][k])), (lambda k: col(lambda s: s[2][k]))  # noqa: E731
    add = lambda *vs: [sum(x) for x in zip(*vs)]  # noqa: E731
    part = lambda v, f: [x * f for x in v]  # noqa: E731
    res = li("reserves")
    bs = [("Cash Financial", part(a("cash"), .7)), ("Cash Equivalents", part(a("cash"), .3)), ("Cash And Cash Equivalents", a("cash")),
          ("Other Short Term Investments", a("inv_c")), ("Cash Cash Equivalents And Short Term Investments", add(a("cash"), a("inv_c"))),
          ("Accounts Receivable", a("receivables")), ("Inventory", a("inventory")), ("Net PPE", a("ppe")),
          ("Capital Work In Progress", a("cwip")), ("Goodwill", a("goodwill")), ("Other Intangible Assets", a("intangibles")),
          ("Goodwill And Other Intangible Assets", add(a("goodwill"), a("intangibles"))),
          ("Long Term Equity Investment", a("inv_nc")), ("Other Non Current Assets", a("other_assets")),
          ("Total Assets", col(lambda s: s[3])), ("Accounts Payable", li("payables")), ("Current Debt", li("std")),
          ("Long Term Debt", li("ltd")), ("Total Debt", add(li("std"), li("ltd"))), ("Other Liabilities", li("other_liab")),
          ("Common Stock", li("share_cap")), ("Additional Paid In Capital", part(res, .3)), ("Retained Earnings", part(res, .6)),
          ("Other Equity Interest", part(res, .1)), ("Stockholders Equity", add(li("share_cap"), res)),
          ("Minority Interest", li("minority")), ("Total Equity Gross Minority Interest", add(li("share_cap"), res, li("minority")))]
    wb = provider_labels(sym)
    ws = wb["BS"]
    wb.remove(ws)
    _write(wb.create_sheet("BS"), "Balance Sheet", head, bs, comment=False)
    return wb


LAYOUTS = {"separate sheets, A/E": separate_sheets, "broker one-pager, lakh, negatives": broker_one_pager,
           "standalone and consolidated": both_views, "mixed units, numbers as text": mixed_units, "bare years, notes column": bare_years,
           "December year end, restated column": december, "years down the rows": years_down, "revenue parts and total income": revenue_parts,
           "student template, typos, markers": student_template, "website paste, parents, date-formatted figures": web_paste,
           "data-provider labels, Ann. suffix": provider_labels, "data-provider raw balance sheet, nested lines": provider_raw}
