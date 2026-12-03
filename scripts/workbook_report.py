"""What the workbook reader takes from a file, line by line: the sheets chosen for each statement, the year columns
(actual or forecast), the unit, each model line with the rows it came from, and the data checks.
Run: uv run python scripts/workbook_report.py FILE.xlsx [FILE...]"""
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import lender, model, workbook  # noqa: E402


def report(path):
    print(f"\n=== {path}")
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    if "Data Sheet" in wb.sheetnames:
        print("A financials export (Data Sheet): read by model.parse_export directly.")
    blocks = [b for ws in wb.worksheets for b in workbook._blocks(ws)]
    for st, what in (("pl", "P&L"), ("bs", "Balance sheet"), ("cf", "Cash flow")):
        b = workbook._pick(blocks, st)
        if not b:
            print(f"{what}: not found")
            continue
        cols = ", ".join(f"{d:%b %Y}{' (forecast)' if f else ''}" for d, f in b["cols"].values())
        print(f"{what}: '{b['title'][:70]}' · unit x{b['scale'] if b['scale'] is not None else '1 (crore assumed)'} · years {cols}")
        src = {}
        got = workbook._match(b["rows"], st, src)
        for k, v in got.items():
            vals = " ".join(f"{x:,.1f}" for x in list(v.values())[-3:])
            idx, how = src[k]
            used = " + ".join(f"{b['refs'][i]} {b['rows'][i][0]!r}" for i in idx)
            print(f"   {k:13} <- {used[:100]}{' (close spelling)' if how == 'close' else ''}  [{vals}]")
    try:
        co = model.parse_export(path, Path(path).stem)
    except ValueError as e:
        print(f"REFUSED: {e}")
        return
    print(f"Imported: {co['name']}, {', '.join(model.labels(co['dates']))}")
    bank = co.get("kind") == "lender"
    keys = (("advances", "deposits", "nii", "pat", "investments_lender", "total_assets") if bank else
            ("revenue", "ebitda", "pat", "borrowings", "cash", "net_block", "total_assets", "cfo", "dividend"))
    for k in keys:
        print(f"   {k:13} " + "  ".join("–" if h.get(k) is None else f"{h[k]:,.1f}" for h in co["hist"]))
    print("Checks:", (lender if bank else model).data_checks(co) or "clean")


if __name__ == "__main__":
    for f in sys.argv[1:]:
        report(f)
