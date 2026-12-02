# Deal and fund toolkit: plan

Goal: the analyses an investment banker or private-equity professional runs, built on the existing company model
(history, scenarios, forecast, DCF, peers, Excel). Updated 2026-12-01.

## Rules for every model

- A deterministic Python engine (as `model.py`, `lender.py`), an API endpoint that also runs on the hosted site,
  a company page, and a sheet in the formula Excel export.
- Inputs are editable, saved with the model version and shown as inputs; every output traces to an input or a cited
  source. AI may propose inputs from documents (checked quotes); it never computes.
- Done means: engine tests against hand-calculated cases, Python vs Excel recalculation parity, a browser test, an
  independent review pass, and a hosted deployment check.

## Interface

- [x] **Ask the filings floats.** A button on every company page opens a non-modal panel (question, suggestions,
  latest answer); Esc closes it and the page stays usable. The full history is a page reached from the panel, not a
  rail tab. Documents opens the panel instead of embedding a second search box.
- [x] A **Deals** rail group holds the new pages: Football field, Precedent transactions, LBO, Merger model, Sum of the
  parts, Credit & quality, Quality of earnings, Market risk, Monte Carlo, Tear sheet. Trading comps live on Peers; the
  exit-multiple check on Valuation; portfolio VaR and fund returns on Portfolio.
- An out-of-range deal input costs only its own section's results (server.ModelRequest.deal_inputs), never the model.

## Phase 1 — Valuation pack

1. [x] Trading comps v2 (Peers page): LTM and NTM P/E, EV/EBITDA, EV/Sales (NTM from each peer's own base case),
   P/B; count, low, quartiles, median, mean, high; implied value per share through the DCF's bridge.
2. [x] Precedent transactions (Deals page): typed or pasted deals, stake gross-up, EV/EBITDA, EV/Revenue, control
   premium; implied range. (AI-proposed rows from announcements: later, with cited quotes.)
3. [x] DCF: exit-multiple cross-check beside the perpetuity terminal value (implied multiple, value at exit,
   implied growth); mid-year convention and the explicit equity bridge already existed. Beta relevering and a
   target capital structure move to Phase 5, where peer betas come from price data (WACC override covers it now).
4. [x] Football field (Deals page): DCF bear–bull, comps quartiles, precedents quartiles, own historical EV/EBITDA
   range, typed 52-week range, CMP.
   Excel: Comps, Precedents and Football field sheets; statistics and implied values are live formulas, checked
   against the engine after LibreOffice recalculation (test_deals.py).

## Phase 2 — LBO

5. [x] LBO: entry multiple, sources and uses; revolver, term loans, senior notes, mezzanine/PIK with rates, amortisation
   and cash sweep; operating case from the forecast; covenant tests; exit; IRR, MOIC; sensitivities (entry × exit
   multiple, leverage × exit year); value-creation bridge. Interest on opening balances (no circularity) by default.
6. [x] Credit statistics and Altman Z / Z″ (Credit & quality page); debt capacity is tested on the LBO page.

## Phase 3 — M&A

7. [x] Merger model: acquirer and target from the library; premium, cash/stock/debt mix, phased synergies, fees,
   simplified purchase price allocation; pro-forma EPS, accretion/dilution, breakeven synergies, ownership,
   leverage; flag the SEBI open-offer trigger at 25%.
8. [x] Sum-of-the-parts: segment EBITDA × multiple, listed subsidiaries at market, holding-company discount.

## Phase 4 — Due diligence

9. [x] Quality of earnings: normalised EBITDA bridge from cited adjustments, cash conversion, working-capital peg,
   debt-like items into the equity bridge.
10. [x] Piotroski F-score, DuPont, ROIC vs WACC (economic profit).

## Phase 5 — Market risk and fund view

11. [x] Daily prices by CSV upload, or fetched from Yahoo Finance's public chart endpoint (yahoo.py: no key, no cookie; exchange bot protection is not bypassed).
12. [x] Volatility, beta vs Nifty, drawdown, Sharpe/Sortino; beta unlevered from peers and relevered at a target
    capital structure for the WACC.
13. [x] Portfolio VaR and expected shortfall (historical, parametric, Monte Carlo), correlations, risk contribution,
    stress replays.
14. [x] Fund returns (Portfolio page): IRR, TVPI, DPI from cash flows; PME vs Nifty.

## Phase 6 — Outputs

15. [x] One-page tear sheet (print or save as PDF from the browser).
16. [x] Monte Carlo on DCF and LBO inputs (seeded; on request, not on every recalculation).

## Phase 7 — Market data

17. [x] Prices by ticker (yahoo.py, Yahoo Finance's public chart and search endpoints: no key, no cookie): daily adjusted
    closes with the Nifty, CMP and the 52-week range, on Market risk and Football field. CSV upload stays as the fallback.
18. [x] Peers by ticker: each peer's last four reported years from Yahoo's annual figures, read by model.peer_metrics.
    EBITDA = operating income + depreciation (other income out), as in the statements the app reads.
19. [x] Merger target by ticker: run-rate (last reported year held flat for three years), labelled on the page.
20. [x] Monte Carlo runs on opening the page, at the default spreads.

## Limits

- Precedent deal data is entered or proposed with citations; no licensed database.
- A single PDF gives two years; scores and averages improve as years are added.
- Indian tax and regulatory points are flagged, not advised on.

## Checks

Engines: test_deals, test_lbo, test_merger, test_scores, test_sotp, test_qoe, test_risk, test_fund, test_montecarlo
(hand-calculated cases). Excel parity after LibreOffice recalculation: test_deals (Comps, Precedents), test_lbo (LBO),
test_deal_sheets (Merger, Sum of the parts, Quality of earnings, Credit). Browser: test_hosted_workstation (every page
at desktop and phone width, each tool exercised). test_deals also checks the Vercel module allowlist.
