#!/usr/bin/env bash
# Run every check: front-end types and unit tests, the self-checks, and each Python suite (engine, Excel
# parity, hosted demo, real-browser runs). Each suite logs to $LOGS; a failure prints its log tail. Exit 1 if any fail.
# Needs: .venv (uv sync), web/node_modules (npm ci), chromium + chromedriver on PATH, soffice for Excel parity.
set -u
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
LOGS=${LOGS:-$(mktemp -d)}
mkdir -p "$LOGS"
fail=0
run() {  # name, command...
  local name=$1; shift
  if "$@" > "$LOGS/$name.log" 2>&1; then echo "ok   $name"
  else echo "FAIL $name"; tail -n 40 "$LOGS/$name.log" | sed 's/^/     /'; fail=1; fi
}
run web bash -c 'cd web && npx tsc --noEmit -p . && npm test && npm run build'
run pdf_ai "$PY" -m backend.pdf_ai
run yahoo "$PY" -m backend.yahoo
for t in test_workbook test_feeds test_funds test_deals test_lbo test_merger test_scores test_sotp test_qoe test_risk test_fund test_montecarlo test_deal_sheets test_screens test_bands test_technicals test_shareholding test_tables test_indices test_market test_derivatives test_mfnav test_governance test_segments test_ratings test_ipo test_economy test_alerts test_portfolio test_changes test_tags test_intrinsic test_search test_insiders test_attach test_results_feed test_us test_look test_listed \
         test_model test_demo test_events test_dividends test_guidance test_lender_ai test_lender_tracking test_insurer test_browser test_hosted_workstation \
         test_pdf_ocr_browser test_import_workflow test_demo_browser; do
  run "$t" "$PY" -u -m "tests.$t"
done
[ $fail = 0 ] && echo "all suites passed"
exit $fail
