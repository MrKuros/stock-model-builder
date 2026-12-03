# Deal and fund toolkit: plan

Goal: add the analyses that investment bankers and private-equity (PE) investors run. PE firms buy whole
companies, often with borrowed money. These tools build on the company model the app already has: history,
scenarios, forecast, DCF, peers and Excel. (A DCF, or discounted cash flow, values a company by adding up the cash
it is expected to make in the future, shrunk to what that cash is worth today.) Updated 2026-12-01.

## Rules for every model

- Each model has four parts. First, a Python engine that always gives the same answer for the same inputs (like
  `model.py` and `lender.py`). Second, an API endpoint (a web address the app sends data to and gets results from)
  that also runs on the hosted site. Third, a company page. Fourth, a sheet in the Excel export that uses live formulas.
- The user can edit every input. Inputs are saved with the model version and shown as inputs. Every output can be
  traced back to an input or a cited source. AI may suggest inputs it reads from documents, and the app checks its
  quotes. AI never does the calculations.
- A model is done when it has passed all of these:
  - engine tests against cases worked out by hand;
  - a parity check: Python and the recalculated Excel file give the same numbers;
  - a browser test;
  - a separate review;
  - a check of the live hosted site after deployment.

## Interface

- [x] **Ask the filings floats.** A button on every company page opens a panel with a question box, suggested
  questions and the latest answer. The panel floats over the page and does not block it. Esc closes it and the page
  stays usable. The full history of questions is its own page, reached from the panel, not a tab in the side menu
  (the rail). The Documents page opens this panel instead of showing a second search box.
- [x] A **Deals** group in the side menu holds the new pages: Football field, Precedent transactions, LBO, Merger
  model, Sum of the parts, Credit & quality, Quality of earnings, Market risk, Monte Carlo, Tear sheet. Trading comps
  live on Peers. The exit-multiple check lives on Valuation. Portfolio VaR and fund returns live on Portfolio. (Each
  of these terms is explained below, where its tool is described.)
- If a deal input is out of range, only that section loses its results (server.ModelRequest.deal_inputs). The rest of
  the model still works.

## Phase 1 — Valuation pack

1. [x] Trading comps v2 (Peers page). "Comps" means comparing the company with similar listed companies (peers).
   The page shows these price multiples for each peer:
   - P/E: share price divided by earnings per share.
   - EV/EBITDA: enterprise value (the value of the whole business, debt included) divided by EBITDA (operating
     profit before interest, tax, depreciation and amortisation).
   - EV/Sales.
   - P/B: share price divided by book value per share.

   P/E, EV/EBITDA and EV/Sales come in two versions: LTM (the last twelve months, reported) and NTM (the next
   twelve months, taken from each peer's own base case). For each multiple the page shows the count, low,
   quartiles, median, mean and high. It then turns the multiples into a value per share for our company, using the
   same steps the DCF uses to get from business value to share value (the "bridge").
2. [x] Precedent transactions (Deals page). These are past takeover deals. The user types or pastes them in. The
   page scales a part-stake deal up to a 100% value (stake gross-up). It shows EV/EBITDA, EV/Revenue and the
   control premium (the extra price a buyer paid to take control) and gives an implied value range. (Later: AI
   suggests rows from deal announcements, with cited quotes.)
3. [x] DCF: an exit-multiple check sits beside the usual terminal value. The terminal value is the worth of all cash
   after the forecast years; the usual way assumes the cash keeps growing at a steady rate forever (perpetuity). The
   check shows the multiple that this value implies, the value at exit and the growth it implies. The mid-year
   convention (counting each year's cash as arriving in mid-year) and the step-by-step equity bridge already
   existed. Re-gearing beta to a target mix of debt and equity moves to Phase 5, where peer betas come from price
   data. (Beta measures how much a stock moves with the market.) For now, typing in a WACC override covers this.
   (WACC is the weighted average cost of capital: the blended return lenders and shareholders expect.)
4. [x] Football field (Deals page). This is a chart of value ranges side by side: DCF bear to bull, comps quartiles,
   precedents quartiles, the company's own past EV/EBITDA range, a typed 52-week price range, and the CMP (current
   market price).
   Excel: Comps, Precedents and Football field sheets. Statistics and implied values are live formulas. A test
   recalculates the file in LibreOffice and checks it against the engine (test_deals.py).

## Phase 2 — LBO

5. [x] LBO (leveraged buyout: buying a company mostly with borrowed money and paying the debt from its cash). The
   page covers:
   - the entry multiple (the price paid), and sources and uses (where the money comes from and where it goes);
   - the debt layers, each with its rate, repayment schedule (amortisation) and cash sweep (spare cash used to
     repay debt early): a revolver (a credit line drawn as needed), term loans, senior notes, and mezzanine or PIK
     debt (riskier debt; PIK means "payment in kind", so interest is added to the loan instead of paid in cash);
   - the operating case, taken from the forecast;
   - covenant tests (limits the lenders set, such as maximum debt to earnings);
   - the exit;
   - IRR (the yearly return on the investment) and MOIC (money out divided by money in);
   - sensitivity tables (entry × exit multiple, and leverage × exit year);
   - a value-creation bridge showing where the return came from.

   By default, interest is charged on each year's opening debt balance. This avoids a circular calculation.
6. [x] Credit statistics and the Altman Z / Z″ scores (Credit & quality page). Altman Z is a formula that estimates
   the risk of bankruptcy. The LBO page tests how much debt the company can carry.

## Phase 3 — M&A

M&A means mergers and acquisitions: one company buying or joining with another.

7. [x] Merger model. The user picks the buyer (acquirer) and the target from the library. Inputs: the premium paid;
   the mix of cash, shares and debt used to pay; synergies (cost savings or extra sales from combining) phased in
   over time; fees; and a simple purchase price allocation (splitting the price across the assets bought). Outputs:
   pro-forma EPS (earnings per share of the combined company); accretion or dilution (whether EPS goes up or down);
   the synergies needed to break even; who owns what share; and debt levels. The page flags the SEBI open-offer
   trigger at 25%. (SEBI is India's market regulator. A buyer who reaches 25% of a listed company must offer to buy
   shares from other shareholders.)
8. [x] Sum-of-the-parts: value each business segment separately and add them up. Each segment's EBITDA is multiplied
   by a multiple. Listed subsidiaries count at their market value. A holding-company discount is then taken off.

## Phase 4 — Due diligence

Due diligence is the detailed check a buyer does before a deal.

9. [x] Quality of earnings. The page builds a normalised EBITDA bridge: it starts from reported EBITDA and removes
   one-off items, each with a cited source. It also shows cash conversion (how much profit turns into cash), a
   working-capital peg (the normal level of working capital agreed for a deal), and debt-like items that move into
   the equity bridge.
10. [x] Piotroski F-score (a 0–9 score of financial strength), DuPont (splitting return on equity into margin, asset
    use and debt), and ROIC vs WACC (return on invested capital compared with its cost; the gap is economic
    profit).

## Phase 5 — Market risk and fund view

11. [x] Daily prices, either from an uploaded CSV file or fetched from Yahoo Finance's public chart endpoint
    (yahoo.py: no key, no cookie; the app does not get around any exchange's bot protection).
12. [x] Volatility (how much the price swings), beta vs the Nifty (India's main stock index), drawdown (the biggest
    fall from a peak), and the Sharpe and Sortino ratios (return per unit of risk). Beta is unlevered from peers
    (the effect of their debt is removed) and then relevered at a target mix of debt and equity for the WACC.
13. [x] Portfolio VaR and expected shortfall. VaR (value at risk) is the loss a portfolio should not exceed on most
    days, for example 95% of days. Expected shortfall is the average loss on the worse days beyond that. Both are
    worked out three ways: from past prices (historical), from a formula (parametric) and from random trials (Monte
    Carlo). The page also shows correlations, how much each holding adds to risk, and stress replays (past market
    crashes applied to today's portfolio).
14. [x] Fund returns (Portfolio page), worked out from cash flows: IRR; TVPI (total value divided by money paid
    in); DPI (cash paid back divided by money paid in); and PME vs the Nifty (public market equivalent: how the fund
    did against simply buying the index).

## Phase 6 — Outputs

15. [x] A one-page tear sheet (a short company summary). The user can print it or save it as a PDF from the browser.
16. [x] Monte Carlo on DCF and LBO inputs. Monte Carlo runs the model many times with random inputs to show the
    spread of results. It is seeded (the same seed gives the same random numbers) and runs on request, not on every
    recalculation.

## Phase 7 — Market data

17. [x] Prices by ticker (yahoo.py, using Yahoo Finance's public chart and search endpoints: no key, no cookie).
    The app gets daily closing prices adjusted for splits and dividends, together with the Nifty, the CMP and the
    52-week range. These appear on Market risk and Football field. CSV upload stays as the backup.
18. [x] Peers by ticker: each peer's last four reported years, from Yahoo's annual figures, read by
    model.peer_metrics. EBITDA = operating income + depreciation (other income left out), matching the statements
    the app reads.
19. [x] Merger target by ticker: run-rate, meaning the last reported year is held flat for three years. The page
    labels it as such.
20. [x] Monte Carlo runs when the page opens, using the default spreads.

## Limits

- The user types in precedent deal data, or AI suggests it with citations. There is no paid deal database.
- A single PDF gives two years of figures. Scores and averages get better as more years are added.
- The app flags Indian tax and regulatory points. It does not give advice on them.

## Checks

Engines: test_deals, test_lbo, test_merger, test_scores, test_sotp, test_qoe, test_risk, test_fund, test_montecarlo
(all against cases worked out by hand). Excel matches Python after recalculation in LibreOffice: test_deals (Comps,
Precedents), test_lbo (LBO), test_deal_sheets (Merger, Sum of the parts, Quality of earnings, Credit). Browser:
test_hosted_workstation (every page at desktop and phone width, with each tool used). test_deals also checks the
list of modules allowed on Vercel (the hosting service).
