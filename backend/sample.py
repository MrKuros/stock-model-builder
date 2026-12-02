"""The sample company: a synthetic financials export ("Test Industries Ltd") with internally consistent numbers,
used by /api/sample for the demo and by the tests."""
import calendar
from datetime import datetime

import openpyxl


def fake_export(path, years=10, quarters=True):
    """Synthetic file in the export's 'Data Sheet' layout with internally consistent numbers. The Quarters block is
    laid out like the real export: ten quarter ends, the last three after the final year; quarters=False leaves only
    its heading, as in an export without quarterly data (Milky Mist)."""
    dates = [datetime(2016 + i, 3, 31) for i in range(years)]
    pl = {k: [] for k in ("Sales", "Raw Material Cost", "Other Income", "Depreciation", "Interest",
                          "Profit before tax", "Tax", "Net profit", "Dividend Amount")}
    bs = {k: [] for k in ("Equity Share Capital", "Reserves", "Borrowings", "Other Liabilities", "Total",
                          "Net Block", "Capital Work in Progress", "Investments", "Other Assets", "Total#2",
                          "Receivables", "Inventory", "Cash & Bank")}
    for i in range(years):
        rev = 1000 * 1.12 ** i
        dep, interest, oi = 40 + 3 * i, 20.0, 0.02 * rev
        pbt = 0.2 * rev + oi - dep - interest
        tax = 0.25 * pbt
        for k, v in zip(pl, (rev, 0.5 * rev, oi, dep, interest, pbt, tax, pbt - tax, 0.3 * (pbt - tax))):
            pl[k].append(round(v, 2))
        liab = (50, 400 + 80 * i, 200, 0.15 * rev)
        total = sum(liab)
        nb, cwip, inv = 500 + 30 * i, 20, 60
        rec, stock = 0.12 * rev, 0.08 * rev
        other_assets = total - nb - cwip - inv
        cash = other_assets - rec - stock - 0.03 * rev
        for k, v in zip(bs, (*liab, total, nb, cwip, inv, other_assets, total, rec, stock, cash)):
            bs[k].append(round(v, 2))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data Sheet"
    ws.append(["COMPANY NAME", "Test Industries Ltd"])
    ws.append([])
    ws.append(["META"])  # like the real export: Number of shares is a formula with no cached value
    for row in (["Number of shares", None], ["Face Value", 10], ["Current Price", 1600], ["Market Capitalization", 8000]):
        ws.append(row)
    ws.append(["PROFIT & LOSS"])
    ws.append(["Report Date", *dates])
    for k, v in pl.items():
        ws.append([k, *v])
    ws.append(["Quarters"])
    if quarters:
        for row in _quarter_rows(dates[-1]):
            ws.append(row)
    ws.append(["BALANCE SHEET"])
    ws.append(["Report Date", *dates])
    for k, v in bs.items():
        ws.append([k.split("#")[0], *v])
    ws.append(["CASH FLOW:"])
    ws.append(["Report Date", *dates])
    ws.append(["Cash from Operating Activity", *[100.0] * years])
    ws.append(["PRICE:", *[round(500 * 1.1 ** i, 2) for i in range(years - 1)], None])  # last year blank
    ws.append(["DERIVED:"])
    ws.append(["Adjusted Equity Shares in Cr", *[5.0] * years])
    wb.save(path)


def _quarter_rows(last_fy):
    """Ten quarters ending three after last_fy, growing ~12% a year; the first quarter has no Other Income and the
    last no Tax (exports leave gaps), so TTM tax must come out blank in Python and Excel alike."""
    ends = [divmod(last_fy.year * 12 + last_fy.month - 1 + 3 * (k - 6), 12) for k in range(10)]
    ends = [datetime(y, m + 1, calendar.monthrange(y, m + 1)[1]) for y, m in ends]  # Sep 2023 .. Dec 2025
    sales = [round(612 * 1.12 ** (k / 4), 2) for k in range(10)]  # the four to the year end sum to about its Sales
    exp = [round(0.8 * x, 2) for x in sales]
    oi = [None, *[round(0.02 * x, 2) for x in sales[1:]]]
    pbt = [round(x - e + (o or 0) - 12 - 5, 2) for x, e, o in zip(sales, exp, oi)]
    tax = [*[round(0.25 * x, 2) for x in pbt[:-1]], None]
    net = [round(0.75 * x, 2) for x in pbt]
    return [["Report Date", *ends], ["Sales", *sales], ["Expenses", *exp], ["Other Income", *oi],
            ["Depreciation", *[12] * 10], ["Interest", *[5] * 10], ["Profit before tax", *pbt], ["Tax", *tax],
            ["Net profit", *net], ["Operating Profit", *[round(x - e, 2) for x, e in zip(sales, exp)]]]
