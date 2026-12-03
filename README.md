# Stock Model Builder

[![tests](https://github.com/MrKuros/stock-model-builder/actions/workflows/tests.yml/badge.svg)](https://github.com/MrKuros/stock-model-builder/actions/workflows/tests.yml) [![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Pick a company listed in India and the app gives you a research note. The note compares CMP (the current market price) with the DCF fair value in three cases: bear, base and bull. It shows what today's price assumes about future growth (reverse DCF). It also shows ten years of key financial numbers, sensitivity tables, warning signs in the accounts ("forensic red flags") and a written thesis (the main argument about the company).

Behind the note sits a three-statement model: a profit and loss statement, balance sheet and cash flow statement that stay linked. You can adjust it. You can also export it to Excel with working formulas. The app runs on your own computer as a web app, with a page for every part. Your browser can install it so it opens in its own window.

Fixed rules produce the numbers. An AI command that you choose writes the words. Before the app saves any AI text, it checks every number in that text against the model. This is analysis, not advice: the app gives no price targets and no buy or sell calls.

Screenshots of the sample company ("Test Industries Ltd", made-up numbers):

![Summary: CMP Rs 1,600 against bear, base and bull fair values of Rs 900, 1,097 and 1,329, with the market-implied revenue CAGR against the base case](docs/screenshots/summary.png)

<table>
<tr>
<td><img src="docs/screenshots/forecast.png" alt="Forecast: the drivers by tier, each editable in place, with the effect on fair value" /></td>
<td><img src="docs/screenshots/valuation-dark.png" alt="DCF valuation in dark mode: CMP against fair value and the WACC × terminal growth and revenue growth × EBITDA margin sensitivity grids" /></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/landing.png" alt="Coverage: each company's CMP against its bear–bull fair-value range on one log scale, with implied growth, red flags and latest results" /></td>
</tr>
</table>

## Key terms

The app uses standard finance terms. These are the ones you will see most.

- **CMP:** current market price, the latest share price.
- **Fair value (FV):** what the model says one share is worth.
- **Bear, base, bull:** three scenarios (versions of the future): a gloomy case, a middle case and a hopeful case.
- **DCF (discounted cash flow):** a way to value a company. You estimate the cash it will make in future years. Then you shrink each year's cash to what it is worth today, because money later is worth less than money now. A **reverse DCF** runs this backwards: it starts from today's price and works out the growth the market must be expecting.
- **FCFF (free cash flow to firm):** the cash the business has left after running costs, taxes and new investment, before it pays lenders or shareholders.
- **WACC (weighted average cost of capital):** the average yearly return the company's lenders and shareholders expect. The DCF uses it to shrink future cash to today's value.
- **TG (terminal growth):** the steady growth rate assumed for every year after the forecast ends.
- **EV (enterprise value):** the value of the whole business, for lenders and shareholders together. Value for shareholders is EV minus net debt.
- **EBITDA:** earnings before interest, tax, depreciation and amortisation. A rough measure of the profit from running the business.
- **PAT:** profit after tax, also called net profit.
- **P/E, P/B, EV/EBITDA ("multiples"):** price ÷ earnings per share, price ÷ book value per share, and EV ÷ EBITDA. A lower multiple usually means a cheaper stock.
- **CAGR (compound annual growth rate):** the average yearly growth over several years.
- **ROE, ROCE:** return on equity and return on capital employed. How much profit the company makes for each rupee of shareholders' money, or of all the money invested in it.
- **pp, bps:** percentage points and basis points. Going from 10% to 13% is a rise of 3 pp. 100 bps = 1 pp.
- **Rs crore (₹ crore, Rs cr), lakh:** 1 crore = 10 million rupees. 1 lakh = 100,000 rupees.
- **NSE, BSE, SEBI, RBI:** NSE and BSE are India's two main stock exchanges. SEBI is the market regulator. RBI is India's central bank.
- **XBRL:** a computer-readable file format that companies use to file their results with the exchanges.
- **NBFC (non-banking financial company):** a lender that is not a bank. This README calls banks and NBFCs together "lenders".
- **Rules and AI:** "rules" means fixed code, with no AI. "AI" means a language model that the app calls through a command you set (`LLM_CMD`).
- **FY2025A, FY2027E:** the financial year ending in 2025 (A = actual) and in 2027 (E = estimate).

## Share a statement demo

[Open the live workstation](https://stock-model-statement-lab.vercel.app). The steps are: add a PDF or Excel file, review the financial statements, run the analysis, then download an Excel file with formulas.

On the hosted site, PDF imports do several things:

- The browser runs OCR (reading text from a scanned image) automatically for English scans.
- Each number shows the source page it came from.
- You can watch progress and cancel.
- The site recognises more layouts of financial statements.

The model works in INR (Indian rupees). Not every PDF has financial statements the app can pull out. See [PDF coverage and limits](docs/SHARING_DEMO.md) and [AI fallback account dependency](docs/PDF_AI_FOLLOWUP.md).

The hosted site now uses the full workstation front end, with all 13 company pages.
Your models and their versions are kept in your browser. It also has PDF search, uploaded peers and a portfolio.
The Python API (the server part the page talks to) keeps nothing between requests, so each visitor's saved library stays private. See [hosting and local instructions](docs/SHARING_DEMO.md).

## Pages

Every page has its own address. So a link, a bookmark, a reload or a second browser tab opens exactly that page.

Each company's pages sit in a side rail in three groups: Analysis, Model and Data. Each group shows a quiet count or status. On a phone, Summary, Valuation, Risks and Forecast sit along the bottom, with All pages beside them.

The company bar on every page holds the same controls in the same place:

- the company switcher
- CMP
- fair value for the active scenario
- the verdict ("Above bull FV · 21% downside")
- the scenario (Bear, Base, Bull)
- forecast years
- Check for new results
- Excel

Every page opens with an answer line, for example: "CMP Rs 2,461 (16.9x FY2027E P/E) is above bull-case fair value of Rs 2,254; 21% downside to base-case Rs 1,934. Market-implied revenue CAGR 13.5% vs 5.8% in our base case". Every page ends with its next step.

Standard abbreviations (CMP, FV, WACC, FCFF, TG, EV, CAGR, ROCE, P/E...) are labelled as such. Hover over one, or move keyboard focus to it, to see a short definition. All definitions come from one glossary (`web/src/Term.tsx`).

Keys: `/` goes to any company or page. 1–6 open the Analysis pages. `?` lists the keys and turns them off.

Older addresses (`/value`, `/priced-in`, `/changes`, `/business`, `/overview`, `/valuation#hinges`, `/checks`...) still open the page that replaced them.

| Page | Address | What it's for |
|---|---|---|
| Coverage | `/` | Shows every company's CMP against its bear–bull fair-value range, all on one shared log scale (a scale where equal steps mean equal percentage changes). CMP is always the middle line. Also shows the verdict, the growth today's price implies (reverse DCF) next to the base case, red flags and latest results. Filter chips: below bear FV, within range, above bull FV, needs a fix, new results, not reviewed. Sort by upside (FV ÷ CMP), most red flags, recently changed or A–Z. Buttons: Refresh prices and Check all for new results. Each row's ⋯ menu has Open, Versions and Delete (Delete asks you to confirm). The watchlist lists tickers you have not modelled yet |
| Portfolio | `/portfolio` | Your holdings (symbol, quantity, average cost), typed in or pasted as CSV, valued at CMP. For each holding and for the whole portfolio: market value, weight, unrealised P&L (gain or loss on shares you still hold), base-case FV and upside. Look-through P/E, EV/EBITDA (not for lenders) and P/B (for lenders): the portfolio's multiple as if you owned your share of each company's profit or book directly. NSE sector exposure. Top-5 weight and HHI (a score for how concentrated the portfolio is). Red flags and new results by holding. Build model for a holding that has none. An Excel export |
| Mutual funds | `/funds` | Search any mutual fund scheme. See its NAV (net asset value: the price of one unit), its returns over 1 month to 5 years against its benchmark index and the middle scheme of its category, a NAV chart, and how much its value fell from a peak. Compare up to four schemes side by side. These come from AMFI's daily NAV files (AMFI is the mutual fund industry body), on the app on your computer only: AMFI allows personal use only, so the shared site doesn't show them. The page also shows which schemes hold the companies you cover. Add a fund house's monthly portfolio disclosure (any fund house's spreadsheet works). For each company you then see the schemes, the shares they hold, the market value and the % of each scheme's NAV (net asset value, the scheme's total worth) |
| Screens | `/screens` | A query builder that filters the companies in your library. You can set conditions on: reported lines (revenue, EBITDA, PAT, CFO, which is cash from operations); margins; ROE; ROCE; debt/equity; net debt/EBITDA; net cash; cumulative CFO/PAT (total cash from operations ÷ total profit over the years); revenue, EBITDA or PAT CAGR over 3, 5 or 10 years; years of growth in a row; P/E, EV/EBITDA and P/B; and upside to bear or base fair value. Each condition has an operator and a value. Conditions go in AND / OR groups. They test each company's latest year or a year you choose. You can also screen on technical indicators: price against its 50 and 200-day averages, RSI, days since a golden cross, distance from the 52-week high and low, and strength against the Nifty. Ready-made screens: consistent compounders, turnarounds, cash-backed profits, cheap against own fair value, net cash, above the 200-day average, a golden cross in the last 30 days, RSI below 30 and near the 52-week high. Pledge and promoter stake screens are marked as coming with shareholding data. You can sort results by any column, and each result opens its company. You can save screens and run them again |
| Indices | `/indices` | Every Nifty index on the last trading day: its level, the day's change, and its P/E, P/B and dividend yield, grouped as broad, sectoral, thematic and strategy. Open one index to see where today's P/E, P/B and yield sit in up to 10 years of its own history. From NSE's published daily index file |
| Compare companies | `/compare` | Pick two to five companies from your library and see them side by side: valuation, growth over 3, 5 and 10 years, margins and returns, debt, and risk scores. The best value in each row is marked, with the better direction shown ("↓ cheaper"). Banks and NBFCs are compared on lender measures. Charts of revenue and EBITDA margin over ten years, a CSV for Excel, and a link you can share. Peers has a Compare side by side button |
| Market today | `/market` | The last trading day across every NSE share, from NSE's published daily files: the biggest gainers and losers, the most traded shares, the highest delivery % (the share of traded shares that were actually delivered, not bought and sold within the day), shares near their 52-week high or low, and how many rose or fell. Very small trades are left out of the gainers and losers. Each share links to NSE and to its model if you have one. The same file gives NSE's official close beside the price on Coverage and Price & market risk, and makes the High delivery % screen work |
| Economy | `/economy` | CPI inflation (how fast the prices people pay rose over a year), WPI inflation (the same for wholesale prices), IIP growth (factory and mine output), real GDP growth, RBI's repo rate (the rate RBI lends to banks at) and the 10-year government bond yield, each with a chart and its source. From MoSPI's open data and RBI's published rates. The DCF valuation page shows today's bond yield beside the risk-free rate, with a button to use it, and the latest inflation beside terminal growth |
| IPOs | `/ipos` | Companies planning to sell shares to the public for the first time, from SEBI's lists of offer documents: the draft (DRHP), the red herring prospectus (RHP, the version with a price band but no final price) and the final prospectus. Each company shows how far it has got, with links to SEBI. Model this IPO reads the restated financial statements (the audited past years, redone on today's accounting rules) from the offer document and fills in the issue price and the share count after the issue |
| Add company | `/add` | Search by name or NSE symbol, then click Build model or Watch price right on the match. A progress card keeps running while you look at other pages. You can also upload an Excel export (`/add#upload`) or open the sample company. If you add a company you already have, the app asks first: add these years to it, keep both, or replace it. On replace, the current version is kept under Versions. If a search finds no listed company, a note explains how to add an unlisted one and links to the rating agencies' own sites |
| Summary | `/c/<company>/summary` | A valuation overview: CMP, bear/base/bull fair values and one shared range. Then reverse DCF (Implied RoE for lenders), risks, results and peers. Then sensitivity, thesis points and Mark as reviewed |
| Valuation | `/c/<company>/valuation` | The DCF. CMP against bear/base/bull fair value. Sensitivity grids: WACC × TG, and revenue growth × EBITDA margin. A ▲ marks a cell at or above CMP. P/E, EV/EBITDA and P/B at CMP and at fair value, against the peer median and the company's own history. TV share of EV: how much of the value comes from the years after the forecast (TV is terminal value). Folded below: the eight DCF inputs and the bridge from EV to equity value |
| Reverse DCF | `/c/<company>/reverse-dcf` | What today's price expects. The ruler shows each fair value and the revenue growth it implies. Break-even drivers: each driver is moved one step, with the level at which base-case FV equals CMP. Each is tagged "above track record", "within track record" or "judgemental". For a bank or NBFC this page is **Implied RoE** instead. It shows the steady-state RoE (the long-run return on equity) that today's P/B prices in, against the base case and the record. It also shows FV at a steady RoE, and what moves value |
| Risks & forensics | `/c/<company>/risks` | Red flags found by rules, rated High, Medium, Low, Clear or Not tested. They include the Beneish M-score (a score that hints at profit manipulation) and disclosure checks. Outlier years are listed separately |
| Price & market risk | `/c/<company>/market` | Daily prices from Yahoo Finance (or a CSV) against fair value. Price returns over 1M to 5Y against the Nifty 50 index. The 52-week high and low (from closing prices) and how far the price is from each. NSE's delivery quantity and delivery % today (the share of traded shares that actually changed owners, rather than being bought and sold within the day). P/E, P/B and EV/EBITDA band charts: the multiple with its median and average ± 1 SD (standard deviation), today's percentile, and the price against lines of constant multiple. Volatility, beta (how much the stock moves with the market; relevered for the WACC, meaning adjusted for the company's own debt), drawdowns (falls from a peak) and one-day VaR (value at risk, a likely worst loss in one day). Technical indicators from the saved daily prices, each with one plain sentence: 20, 50 and 200-day averages (on the chart too), RSI (a 0–100 gauge of how fast the price moved lately), MACD (the gap between a short and a long average), golden and death crosses (the 50-day average crossing above or below the 200-day), average traded value and strength against the Nifty. The company's P/E, P/B and dividend yield beside its sector index and the Nifty 50 |
| Board & management | `/c/<company>/board` | Who runs the company, from its NSE filings: each director with their category (independent, executive or non-executive), committee seats, the CEO or managing director, the CFO (finance head), the company secretary and the statutory auditor (the outside firm that checks the accounts). A timeline of who joined and left in the last three years, with links to the filings. Four rules: the auditor resigned, the CFO or CEO changed more than once, an independent director resigned, and too few independent directors under SEBI's rule |
| Shareholding | `/c/<company>/ownership` | Who owns the company, quarter by quarter, from its NSE shareholding filings. Groups shown as % of shares: promoter and promoter group (the founders or controlling owners), FPIs (foreign portfolio investors), mutual funds, insurance companies, banks and FIs (financial institutions), other DIIs (domestic institutional investors), retail, corporate bodies and others. Shown as a chart and a table, as far back as filings go. The latest quarter against a year earlier. Named holders above 1%, against the previous filing. Promoter pledge and encumbrance (promoter shares pledged for loans or otherwise tied up). Three rules, each shown flagged or clear with its numbers. Each column links to its XBRL filing. Load all quarters reads the full history |
| Results tracking | `/c/<company>/tracking` | Check for new results. The quarters filed this year (Q1, H1, 9M) against the base case's run-rate for the full-year estimate (FY E). Actual against forecast, the effect on fair value and implied growth, driver changes you can accept, and the gap by driver (`#by-input`). A one-page quarterly variance sheet to print: the latest quarter against the one before and the same quarter a year earlier |
| Events & disclosures | `/c/<company>/events` | For the company's NSE symbol. Corporate actions back to 2005 (dividends, bonuses, splits, rights, buybacks), with ex-date, record date, amount or ratio, and NSE's text beside each; upcoming ones come first. Board meetings with the notice sent to the exchange (the intimation). Two years of announcements by category; those after your last review are marked new. Insider trades (SEBI PIT, the insider-trading rules) and substantial acquisitions (SAST Reg 29, the takeover rules), with holdings before and after. Promoters' net buying or selling over 12 months. Credit ratings: each rating action filed with the exchange, read from the agency's letter (agency, what was rated, the grade, the outlook, upgrade or downgrade, and the page); a downgrade, a negative outlook or a grade below investment grade also shows on Risks. Works for banks and NBFCs too |
| Peers | `/c/<company>/peers` | Compares the company's valuation with listed peers (similar companies). Explains why these peers were chosen. Uses standard column names with the better direction shown ("↓ cheaper"). You can change the set |
| Sector scorecard | `/c/<company>/scorecard` | Compares the company with the other companies in your library from its NSE industry (or sector, or the whole library). Shows the median and the company's rank on 3-year revenue CAGR, EBITDA margin, ROCE, net debt/EBITDA, P/E and EV/EBITDA, and how many companies are included. Also lists NSE's other companies in the sector that are not yet in your library, each with Add |
| Segments | `/c/<company>/segments` | Each business line's revenue, profit, assets and liabilities, read from the company's results filings, by year or by quarter. A chart of the revenue mix, the latest year by segment (share, margin, ROCE, growth) and the history by measure. Segments renamed between filings are matched. One button fills in the Sum of the parts page |
| Forecast | `/c/<company>/forecast` | The drivers (the inputs that move the forecast) in three tiers: key value drivers, other drivers, and balance-sheet items (folded). Each opens in place for editing. Suggest from documents. The forecast output |
| Research note | `/c/<company>/note` | The note the AI drafted. Rules check every number in it. Each cited number opens its source beside it |
| Financials | `/c/<company>/financials` | 3-, 5- and 10-year CAGRs, eight charts and key ratios. Each one opens the statement row behind it |
| Statements | `/c/<company>/statements/<profit-and-loss, balance-sheet, cash-flow, ratios, quarters>` | P&L (profit and loss), balance sheet, cash flow, ratios and quarterly results. Every reported line is shown, then the forecast in blue. For older years whose filings have no balance sheet, the table opens as P&L only. Refresh in Excel: each table has a fixed web address that Excel can load (Data › Get Data › From Web) and update later with Refresh All, on the app on your computer |
| Documents | `/c/<company>/documents` | The documents (you attach them right here), a box to ask them a question, data lineage (where each number came from), filings and the audit trail (a log of changes) |
| Ask the filings | `/c/<company>/ask` | Ask a question of the attached annual reports, transcripts and presentations. Suggested analyst questions cover guidance, capex plans (spending on plant and equipment), margin drivers, order book, capital allocation and risks. For a lender they cover loan growth, NIM (net interest margin), asset quality, deposits and capital. You get the answer with page citations that open the page text, its rule checks, and every question asked before. Without AI, it runs a keyword search over the pages |
| Versions | `/c/<company>/versions` | One copy for each day the model changed, plus copies kept when you replace it. Open any copy read-only (`?v=`) and restore it |

After any change that moves fair value, a bar appears under the company bar. It shows fair value before and after, the gap to CMP, whether the change is saved, and Undo. It also lists the drivers edited in this scenario, with Reset all to rule defaults.

Edited numbers are highlighted in yellow ("Edited · default 26.7%"). Rule defaults are blue. The AI's suggestions are purple until you use them.

Tabs open on the same company stay in step: a save in one tab reloads the others. The last save wins, and the other tab tells you so.

## What it does

- **Add a company by ticker:** type a name or NSE symbol. The app reads NSE's own results filings (XBRL, read by rules), today's price and share count, and the latest annual report and call transcript. It shows each step in plain words, with a Stop button. It tells you which years came from where and which are missing. An Excel export can fill in older years. Where both have the same year, the filing wins, and differences over 1% are listed. Net profit is compared before the minority's share (the part of profit that belongs to outside owners of subsidiaries). If the export shows a year that was restated later, the app points it out. Lease liabilities count as borrowings, as in the export. From FY2025 the filings put them inside other financial liabilities, and rules read them there. For earlier years the export's higher borrowings supply them, and the note says so. If you upload an export for a company you added by ticker, the app offers to add its years to that model instead of making a second one. Banks and NBFCs use the lender template (below). Insurers stop at the first step with a plain message. The download client is polite: one request a second, short timeouts, and only NSE's servers. It keeps what it downloads, so it works offline from what it has.
- **Banks and NBFCs (lender template):** the app spots a lender by NSE's industry. For an Excel export, it looks for a loan book with interest over a fifth of revenue. It reads lenders from their standalone results XBRL (the parent company on its own, without subsidiaries). Banks file asset quality and CET1 only there, and a consolidated bank includes its insurer's policyholder funds. For banks it reads interest earned and expended, other income, operating expenses, provisions (money set aside for bad loans), deposits, borrowings, investments, advances (loans given), GNPA/NNPA (gross and net non-performing assets, meaning bad loans) and CET1 (the core capital ratio). For NBFCs it reads finance costs, impairment and loans (Ind AS, India's accounting standards). Older years come from an export, where provisions sit inside operating expenses.
  - Drivers: loan growth; NIM (NII ÷ average total assets, where NII is net interest income); fee and other income; cost-to-income; credit cost (provisions ÷ average advances); tax; payout; advances % assets; RWA density (risk-weighted assets ÷ total assets); and a CET1 floor. If CET1 would fall below the floor, the model raises equity at year end.
  - The projection rolls forward a lender's balance sheet and P&L (NII, PPOP, provisions, PAT) with the RoA tree. PPOP is profit before provisions. The RoA tree splits return on assets into its parts.
  - Valuation is residual income from book. This values a lender at its book value plus the profit it earns above what shareholders require. There is no FCFF DCF, because deposits are a lender's raw material, not ordinary debt. Justified P/B = (RoE − g) ÷ (Ke − g), where Ke is the return shareholders require and g is long-run growth. The app shows P/B, P/ABV (price to book after subtracting bad loans) and P/E at CMP and at fair value, a Ke × RoE grid, and the RoE (and Ke) the market price implies.
  - Forensic rules: GNPA rising, provision coverage falling, credit cost spikes, NIM shrinking, yield vs cost of funds, the credit-deposit ratio, thin CET1, profit leaning on other income, and related parties from the annual report.
  - Peers are compared on P/B, P/E, loan growth, NIM, cost-to-income, credit cost, RoA, RoE, GNPA and CET1.
  - The Excel export has lender Model and Valuation sheets with live formulas. They are checked against the Python results in LibreOffice: a made-up bank in every test run, and HDFC Bank and Bajaj Finance through the real download with `LIVE_NET=1`.
- **BSE fallback:** when NSE has no data for a ticker, or refuses, the app looks the ticker up on BSE. It reads BSE's results XBRL files, price and announcements (call transcripts, presentations). It uses the same polite client: only approved servers, one request a second, size limits and a cache. You can add a company listed only on BSE by name or by its six-digit scrip code (BSE's company number). BSE's list doesn't say each file's period or basis, so the app reads each file to find them. You attach annual reports from BSE by hand. BSE's API refuses automated requests from some networks; the app then tells you so.
- **P&L-only years:** NSE's annual results filings before FY2023 have a P&L but no balance sheet. Where no Excel export covers those years, their P&L still opens the Statements table. It is marked P&L only, with the balance sheet and cash flow blank. These years also feed the revenue CAGR track record. Defaults, balance-sheet ratios and forensic checks start at the first full year.
- **Scheduled checks:** the app checks prices and new results in the background for every company added by ticker. It does this when the app starts (if the last run was over an hour ago) and once a day while the app runs. It uses rules only, through the same cache and polite client. New results are saved as a new version; your assumptions never change. Coverage marks them "new results", and an open company reloads with them. Coverage shows the last run and has a Turn off button. Start the app with `AUTO_CHECKS=0` to never start these checks. Use this when working offline, or when a second copy of the app uses the same models folder: Turn off is stored in `models/auto.json`, so it would switch off both.
- **Import:** the app reads a 10-year financials Excel export (a workbook with a "Data Sheet" tab). It also reads an analyst's own workbook, with the statements laid out by year on sheets of any name (`backend/workbook.py`). For such a workbook, rules find the statements by their lines, read years from headers like "FY 14-15 A" or "Mar-15", leave out forecast columns, take units from the title, and match labels.
  - Before the app saves such a workbook, "Where each line came from" shows each line's sheet, cell and label, the years used and left out, and each statement's unit. You can point a line at another row (or mark it absent) and change a unit. The browser remembers those choices for that layout. So the next file from the same template reads correctly by itself.
  - A workbook's own forecast years (its E columns) become the **Analyst case** on Valuation. It holds the analyst's drivers year by year. They are projected and valued at the same WACC as bear, base and bull, and shown against the base case. "Use as the … case" copies them in as year-by-year paths (undo puts the case back).
  - P&L, balance sheet and cash flow are in ₹ crore.
- **Data checks:** the app checks the books before modelling. Assets must equal liabilities. Lines must add up to their totals. PBT (profit before tax) less tax must match net profit. Year-end changes are flagged. Banks and NBFCs go to the lender template. Insurers are rejected with a clear message, because they need a different model.
- **Defaults from history:** rules set starting values from the company's past. Revenue uses its CAGR. Margins and working-capital days (how many days of sales or costs are tied up in stock, unpaid customer bills and unpaid supplier bills) use three-year ratio-of-sums: the three years' totals divided, rather than an average of three yearly ratios. Lumpy items like capex and other income use a median. The default interest rate is capped at 25% (since Phase 5, for every data source). So a company with almost no reported borrowings doesn't project a 1,000% rate. Models built only from an export that have tiny borrowings now project less interest than before.
- **Three-statement projection:** P&L, balance sheet and cash flow stay linked. Cash is the balancing item. The model borrows automatically when cash would go below zero. Depreciation and interest are worked out on opening balances, so no formula depends on its own result (no circular references).
- **Steering:** each input opens in place. You can type in the box, step it with − and +, or drag the slider track (arrow keys work too) past the reported years. The level the price needs is marked. If you go beyond the company's record, the app says so. "Change it gradually" moves an input from the rule's figure to yours across the forecast.
- **A business that left the group:** you can mark one on Forecast (revenue growth) or from an approved annual-report note. Its revenue and EBITDA are taken out of the base year before growth applies. If it still sits in the base balance sheet, its net block (fixed assets after depreciation) and borrowings leave the opening balance sheet too, and its net assets leave reserves. This way EV, net debt, WACC weights and capital employed describe the group that stays. Excel shows these amounts as blue inputs. The first forecast column and the Valuation bridge use the base year minus them.
- **Scenarios:** bear, base and bull. Bull and bear start at base ± 3 pp revenue growth and ± 1.5 pp EBITDA margin. The app and the Excel sheets use the same names. The chart shows them as overlays, and a single line compares them.
- **Return ratios:** ROE, ROCE, asset turnover (revenue ÷ assets), net debt/EBITDA and interest cover (how many times profit covers interest), for past years and the projection.
- **One-off detection:** the app flags unusual years in tax, capex, other income, margin, and the minority's share of profit (in years that report it separately). It uses robust statistics: the median and MAD (median absolute deviation, a measure of spread that one extreme year can't distort). You can leave flagged years out of the defaults. Sometimes a low capex figure is read from a falling net block, which means assets were sold or transferred. Such a year is marked unreliable rather than cited as low spending.
- **Fast growers fade:** if revenue grew more than 15% a year over the last three years, the default growth fades to half its pace (but no lower than terminal growth + 3 pp). Capex fades too, to the level that keeps the net block growing in step with revenue at that pace. Without this, the high growth would hold flat for every projected year.
- **Share count check:** the app compares two share counts: market cap ÷ price, and share capital ÷ face value. If the first is more than 5% higher, the company issued shares after the last balance sheet (an IPO or QIP, which are share sales to the public or to institutions). The data check then warns that net debt misses the money raised.
- **DCF valuation:** the app discounts FCFF at a WACC you build from the risk-free rate, the equity risk premium (the extra return investors want for owning shares), beta and the cost of debt. It adds a Gordon terminal value (the value of all years after the forecast, assuming steady growth forever). A bridge then turns this into value per share. The ruler puts CMP next to the bear, base and bull fair values. If the final year's FCFF is negative, the forecast has no fair value. The app says so and gives the exact final-year capex or EBITDA margin that turns FCFF positive (one click on Forecast). A fair value at or below zero is treated the same way, never shown as a value. The Excel export has a Valuation sheet with live formulas.
- **Sensitivity and reverse DCF:** value per share across a WACC × terminal growth grid (live formulas in Excel) and a revenue growth × EBITDA margin grid (fixed values, since each cell is a full new projection). Also the flat revenue growth that today's price implies.
- **Multiples cross-check:** P/E, EV/EBITDA and P/B at today's price and at each scenario's value, against the company's own year-end multiples. A flag shows when one sits outside its historical range.
- **Valuation bands (Price & market risk):**
  - The app takes ten years of daily closing prices from Yahoo Finance. They are adjusted for splits and bonuses but not for dividends.
  - Each day is set against the latest reported year before it (the trailing year). P/E uses net profit ÷ shares. P/B uses share capital + reserves. EV/EBITDA uses that year's net debt.
  - A year's figures apply from 60 days after its year end (SEBI's deadline for annual results). So no day uses results before they were published. Shares are the export's adjusted count for that year, or else today's count.
  - For each multiple the page shows the median, average ± 1 standard deviation, the 5th–95th percentile range and today's percentile. It lists the reported years used and each year's per-share figure.
  - The price band chart draws round multiples chosen by rule inside that range: the finest step of 1, 2, 2.5 or 5 × 10^k that gives at most five lines.
  - Returns are price returns against the Nifty 50 (a price index, so dividends are left out). They run from the last close on or before the same day 1–60 months back, with CAGRs for 3Y and 5Y.
  - In the local app, delivery comes from NSE's quote (the same cached answer as the price, 15 minutes). The hosted site reads only files NSE publishes, never its website's data interfaces. So there, delivery comes from NSE's full bhavcopy (one published file with every security's trading) for the latest trading day. The file is kept once fetched, and its data is end of day. If that file can't be reached, the page says delivery % is shown in the app on your computer, with a link to the company's NSE quote page.
  - Delivery history isn't fetched. NSE's historical endpoints refuse automated requests, and a year of daily files per view is too much to ask (`backend/bands.py`, `POST /api/market/bands` and `/api/market/delivery`, both also on the hosted site with a limit per visitor).
- **Quarters and TTM:** the last ten quarters (sales, operating profit and margin, net profit, year-on-year growth) next to the last reported year and the TTM (trailing twelve months, the last four quarters added up). A sentence describes TTM growth. The Excel export adds a Quarters sheet whose TTM column uses live SUM formulas.
- **Restatement check:** when you import a newer file for a company you've already modelled, the app lists any shared reported year whose revenue, EBITDA, net profit, total assets or borrowings moved by more than 0.5%. When a later filing restated (revised) a year, that year keeps its first-filed numbers until you switch to the restated ones in one click. You do this on Documents, where both figures are shown. While the numbers aren't like for like, the Summary points there.
- **Exchange filings (XBRL):** attach an NSE/BSE financial-results XBRL file to a model. Fixed rules map about 100 standard tags (labels inside the file) to statement lines in Rs crore. This includes cost of materials, payables and the balance sheet when it is filed. The rules list the tags they don't know. They check that PBT less tax equals profit. They also check that revenue and net profit match the export's figure for the same year or quarter within 1%. If an annual filing's revenue matches the export's, the app adds that year's trade payables, lease liabilities and cash-flow capex to the model (see below). Other filings are kept for reference.
- **AI-proposed mappings for leftover tags (optional):** set `LLM_CMD` to any command that reads a prompt on stdin (standard input) and prints the reply. No SDK (software kit) is needed, and any provider works. "Propose mappings" then asks the model which statement line each unknown tag belongs to. Rules check every answer: the line exists, the unit is right, the line isn't already filled, the sign and size make sense, and totals such as expenses and total income still match within 1%. You approve or reject each one. An approved mapping is saved to `mappings.json` in the model library, and rules read the filing again. From then on every filing uses it with no AI call. Projecting and exporting never call the model. Without `LLM_CMD` the button is off and everything else still works.
- **Explain unusual years (optional, words only):** each flagged year has an Explain action. Attach that year's annual-report PDF. Rules pick the few pages that mention exceptional or one-time items, the flagged line and the year. The text is read with the system's `pdftotext` tool. The model answers in at most two sentences, with a page and a quote. The app rejects the explanation unless that quote really appears on that page. Without a report, the model can explain from the numbers only, and the answer is labelled that way. When you approve it, the note is pinned next to the flag and marked as AI-written. No number uses it.
- **Annual-report notes (optional):** attach a year's annual-report PDF on Documents. The app can read these topics: segment revenue, debt maturity, capex, contingent liabilities (possible future costs, such as lawsuits), related-party transactions (deals with insiders or group companies), exceptional items, promoter pledge, the auditor's report, a business that moved out of the group, and operating numbers (order book, headcount, volumes).
  - For each topic, rules pick the most likely pages: three per topic, and for the auditor one of the three is kept for its signature page. The app shows you the pages and the exact prompt size before anything is sent.
  - The model returns each figure with its page and a quote. Rules check that every quote appears on its page and contains its number. They convert the unit (lakh, million...) to Rs crore.
  - Pledge is a percentage from 0 to 100, and a quoted "nil" counts as 0.
  - The auditor's report is words only: the firm, the opinion and whether the auditor changed. Each is checked against a quote on its page.
  - Exceptional items are words and citations for the note. They are never fed to the engine.
  - Rules tie the sums to the statements: segments to revenue within 2%, maturity buckets to borrowings within 5%, and capex to the XBRL cash flow when attached. A note that fails is kept as rejected.
  - Approved notes are drawn as a segment mix, a maturity ladder, contingent liabilities against net worth and a related-party table. An approved capex figure becomes that year's capex in the history behind the default.
- **Summary:** the company analysis opens with the model verdict and a valuation overview: CMP, the bear/base/bull fair values and their shared scale. The analysis workbench links to reverse DCF (Implied RoE for lenders), risks, results tracking and peers. Then come sensitivity, the research note's thesis points, sources and Mark as reviewed.
- **Research note:** the rules' valuation line, the AI's three-point thesis, what is priced in, risks and monitorables (things to watch), and key metrics. Every cited number opens its source beside it, without moving the page.
- **Risks & forensics:** each red flag is a card. It has a standard title ("Debtor days rising"), one severity scale used everywhere (High, Medium, Low, Clear, Not tested), why it matters, the rule and its threshold, a small chart of the flagged years, and links to its statement line and its forecast driver. Untested checks name the real reason: no annual report, AI reading off, or not read yet. Outlier years are listed separately and never counted as flags. If you exclude one from the rule defaults, the app offers the changed defaults in one click.
- **Financials, Statements, Documents:** Financials shows up to twelve years of reported CAGRs, charts and ratios, with an answer line. Statements shows every statement line, opening at the first year with a jump to the latest. Documents is one page for: the documents read, where each year's numbers came from, the filings line by line, annual-report reading, the audit trail, the AI setting, and deleting the model.
- **Forensic radar:** 15 rules. They cover cash conversion (how much profit turns into cash), receivable and inventory days, capital WIP (capital work in progress: assets still being built), other income, tax swings, debt and interest cover, working capital, and a Beneish-style M-score. From approved annual-report notes they also cover contingent liabilities, related parties, promoter pledge and the auditor. Each lit flag can be explained from the annual report, with a checked quote.
- **Shareholding:**
  - By NSE symbol, the app reads NSE's list of shareholding filings (promoter and public % for every quarter since 2015). It also reads each quarter's shareholding XBRL (from 2018): the latest eight by default and the rest on request. Each file is fetched once and kept.
  - Rules, not AI, sort the XBRL's categories into promoter, FPI (category I and II), mutual funds, insurance, banks and FIs, other DIIs, retail (both Rs 2 lakh bands), corporate bodies and others. Every % is the holding's shares over all shares, so the 2019, 2022 and 2025 formats read alike.
  - It also reads the named holders of 1% or more, and promoter shares that are pledged, under non-disposal undertakings (promises not to sell) or otherwise encumbered.
  - Three rules: promoter stake down more than 2 pp in four quarters; any pledge, or a rising one; FPI + MF stake down more than 3 pp in four quarters.
  - If NSE refuses part-way, the page shows what was kept and the reason.
  - You can add shareholding XBRL files you downloaded yourself on the page. They are read in memory and never kept.
  - The online app reads no exchange data interface. It links to the company's shareholding filings on NSE and BSE, and reads the files you add.
- **Drafted assumptions:** attach annual reports, earnings-call transcripts or investor presentations. The AI command then proposes the bear, base and bull cases for every driver, each with a page and a quote. Rules check the quote, the bounds, the company's own 10-year history, the order of the cases and the effect on cash. A value outside the history needs a quote that prints that figure. A quote with no number gets a "size not in the source" note. You accept, edit or reject each one.
- **Ask the filings:** ask a question about the attached documents. Rules pick the six pages that best match it, using BM25 (a standard keyword-scoring formula) over every page. There is no index or vector store (no separate search database). The AI command answers from those pages only, in at most four sentences, with a page and a quote for each claim. Rules reject an answer unless every citation is a page that was sent, every quote appears on its page, every number in the answer is printed on a cited page, and nothing reads as a recommendation. A failed answer is retried once with the reasons, then saved as "couldn't answer from the filings". Answers are kept per company (question, answer, citations, date) in `models/_answers/` and never change a number. When management gives a figure for a forecast driver ("revenue growth guidance of 1.5% to 3%"), the answer offers it as a proposal. The drafting rules check it, and the figure must also be printed in its quote. You then Use it or keep yours on Forecast. Without `LLM_CMD`, the same page search runs as plain keyword search.
- **Thesis writer:** "Write the note" sends the AI command only the numbers on the note and the quotes you approved, never whole pages. The numbers are: the verdict, what moves value, break-evens, key numbers, lit flags, and the inputs and their sources. The AI writes, in an analyst's tone with standard terms: a headline, three thesis points, what is priced in, risks, what would lift or lower fair value, and monitorables. Rules reject the note unless:
  - every number is one the app computed or one in a cited quote;
  - every reference exists;
  - every quote is on its page (a quote from a report whose text is gone passes only if it was approved);
  - nothing says buy, sell, target price or recommend;
  - nothing says never, always or ever (the history only starts at the export's first year);
  - each part fits its length.

  A failed note is retried once with the reasons, then shown. The saved note is marked AI-written. When an input changes, the note is marked "written for earlier inputs". It is only rewritten when you ask.
- **Peers:** rules list companies in the same NSE sector that are close in size, with the same industry first. The AI command picks 4–8 of them, with a one-line reason each. Rules check every pick: it is on the list, it is not the company itself, its data is available, and it has no buy/sell words. You tick and approve them. With AI off, rules tick the same-industry candidates for you to approve. Rules then build the comparison table: P/E, EV/EBITDA and P/B first, then size, growth, margins, returns, cash conversion and leverage (how much debt the company carries). The company is ranked, and every net-cash company ties as the least indebted. The Excel export adds a Peers sheet. When no candidate shares the company's industry, the page says so. NSE's sectors are the limit here: a coal miner's peers sit in Metals & Mining.
- **Events & disclosures:** the app reads NSE's lists of corporate actions, board meetings, announcements, insider trading (PIT) and Regulation 29 filings. It makes one request for each, through the polite client, and caches them for six hours. If NSE refuses one list, the page says so and still shows the rest. Rules read corporate actions from NSE's free text, such as "Interim Dividend - Rs 12 Per Share", "Bonus 1:1" and "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 1/- Per Share". A dividend given as a percentage stays a percentage. Text that no rule reads stays visible. The shared site never reads the exchanges' data interfaces. There, the page shows only what NSE's and BSE's published feeds carry (the latest announcements, and corporate actions going ex today; kept 15 minutes). Each other list links to the exchange.
- **Quarterly tracking:** each quarter filed in the first forecast year is scored YTD (year to date) against the base case's full-year estimate (FY E). Revenue and PAT are compared with FY E times the share of last year's total that the same quarters made. If last year's quarters aren't filed, each quarter counts as one quarter of the year (straight quarters / 4). EBITDA margin is compared in bps against FY E. Within 2% (revenue), 5% (PAT) and 100 bps counts as in line. Results tracking shows the table. Summary and Coverage show one line ("H1 FY27 behind FY27E run-rate: revenue −2.1%, PAT −8.0%").
- **Tracking new results:** when new annual results come in, the app keeps the forecast as it stood. It scores it input by input against what was reported (a hit is within one step). Results tracking shows the outcome: actual vs forecast by line, the fair-value range and implied growth before and after, and new or cleared red flags. For inputs that missed, the app offers the new rule default. Assumptions never change by themselves.
- **Watchlist and coverage:** Coverage shows each company's CMP against its fair-value range. CMP is refreshed from NSE when the page opens and the price is over 15 minutes old, and the time of the check is shown. Coverage also shows upside/(downside) to base-case FV, implied growth vs the base case, red flags, the latest results and a "new results" tag. You can sort by upside, most red flags or recently changed, and filter the same way. A small line per company draws CMP against base-case FV day by day. You can watch tickers before you model them, with a Build model button. Offline, the last prices kept are shown with their time.
- **Portfolio:** holdings are kept in `models/portfolio.json`. A damaged file is never overwritten. A repeated symbol is added at the weighted average cost. If a pasted CSV has any bad line, nothing is saved and the app names the line. Each holding is valued at its model's CMP, or the last price kept for a symbol without a model. The portfolio never goes online by itself (Refresh prices includes held symbols). Portfolio multiples are weighted harmonic means: total market value ÷ the held share of each company's PAT, EBITDA or book. They use CMP and the last reported year. Weights are of the value that has a CMP. Rules only; the Excel sheet holds the values.
- **Screens and the sector scorecard:** both run in the browser on the library list (`/api/models`). So they work the same on this computer and on the shared site.
  - Each row carries its reported years of a few lines (`server.screen_history`: revenue, EBITDA, PAT, CFO, ROE, ROCE, net debt/EBITDA and the balance-sheet lines behind debt/equity and net cash). Beside them sit its CMP, fair values and multiples at CMP. The rules are in `web/src/screens.ts`.
  - A company without a value for a condition fails it and is listed as not tested. A CAGR needs both the first and last values to be positive. EBITDA, ROCE and debt ratios are not tested for lenders.
  - Saved screens are kept in `models/screens.json` (a damaged file is never overwritten), or in the browser's library on the shared site.
  - The scorecard ranks against companies in your library only, and says how many. NSE's list of the sector (Nifty Total Market, cached a day) suggests the ones to add.
  - The scorecard is its own page rather than a section of Peers. Peers is a hand-picked set, with filings read for each one. The scorecard is a ranking against whatever your library holds.
- **Model library:** models save automatically to `models/` on your computer. You can reopen any of them from Coverage or the company switcher.
- **An installable app:** the app has a web app manifest (a small file that describes the app to the browser) and icons. So Chrome or Edge offers "Install app" and opens it in its own window. Old `#note`, `#model` and `#evidence` links still open the right page.
- **Today in your companies (Coverage):** the exchanges' latest announcements (NSE's announcements RSS feed and BSE's announcements XML), and NSE's bulk and block deals (large trades) of the last session, in the companies you cover. They are matched by NSE symbol, BSE scrip code or name. Also SEBI's and RBI's latest press releases. The app uses only what the exchanges and regulators publish as files and feeds. Each item links to its original, and nothing is stored (`backend/feeds.py`). The hosted site reads published files and feeds only, never an exchange website's own data interface (`sources.SITE_API`).
- **Fund holdings:** SEBI requires every fund house to publish its schemes' month-end portfolios. You download one and add it. `backend/funds.py` reads any fund house's layout by rules. It finds the header row by its columns on each scheme's sheet, takes the scheme's name from above it, reads value units from the header, and accepts % of NAV as a fraction or a percentage. It keeps equity shares only (a company's debentures, a kind of bond, have another ISIN security type). It matches your companies by ISIN (the unique code of each security, from NSE's published index list) or by name. Only your companies' holdings are kept, in the browser.
- **Excel export:** laid out the way an analyst builds a model. The sheets are: Assumptions (the scenario selector and the drivers), Scenario Analysis, Valuation, then the Income Statement, Balance Sheet and Cash Flow Statement on their own sheets, Ratio Analysis, Working Capital, Capex, Debt and Dividend schedules, and vertical (common-size, each line as a % of the total) and horizontal (growth) analysis. Year headers read FY2025A and FY2026E. A Comment column says how each line is worked out. Every projected statement cell is a live formula. Inputs are blue and links to other sheets are green. The selector switches the whole workbook between base, bull and bear. A company imported from an analyst's workbook adds an Analyst Case sheet. The workbook reader can read the export back in (a test checks this round trip).

## How the numbers stay trustworthy

**AI proposes, rules check, you approve.** Fixed rules produce the numbers. Anything an AI reads is only a proposal, shown with its source. Once you approve it, it is saved. So recalculating and exporting never call a model.

- **One engine:** `backend/model.py` computes everything the dashboard shows.
- **The Excel export is checked against that engine.** The test suite recalculates the exported workbook in LibreOffice. It compares every projected cell, in all three scenarios, with the Python results.
- **The checks are real:** they were run on 15 real Excel exports (TCS, JSW Steel, Tata Motors, Bharti Airtel, Coal India, Sun Pharma, Adani Ports, and others). The lender template was run on HDFC Bank, ICICI Bank, Kotak Mahindra Bank and Bajaj Finance's filings. Their FY2025 advances, NII, PAT and GNPA match the banks' published standalone results.
- **A pre-commit hook** (a script git runs before saving each commit) runs the tests and the TypeScript type check before every commit.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node.js 20+. LibreOffice is optional; only the Excel check in the tests uses it.

```bash
./run.sh          # installs dependencies, builds the UI, serves http://127.0.0.1:8000
./run.sh dev      # hot reload (Vite on :5173, API on :8000)
./run.sh test     # offline rules/API checks + Excel parity when LibreOffice is installed
./run.sh test --suite fast   # offline rules/API checks; no LibreOffice or frontend install
./run.sh test --suite excel  # fast checks + Excel parity; fails if LibreOffice is missing
./run.sh test --suite live   # live exchange integration only; independent of LibreOffice
./run.sh browser             # builds UI; Chromium upload/edit/save/reload/Excel smoke test
LIVE_NET=1 ./run.sh test     # backward-compatible: default checks, then live exchanges
```

Then open the app. Drop in an Excel export, or click **Try the sample company**. To use it like a desktop app, choose **Install app** in the browser's address bar.

The browser check needs `chromium` (or `chromium-browser`) and `chromedriver` on PATH. It runs a separate local server with a temporary model library and browser profile, so it never edits your saved companies. The default and fast test suites also cover annual lender tracking. Live exchange checks run only when you ask for them.

`npm --prefix web test` checks KPI history, comparison rules, and how the results-review queue behaves. (A KPI, or key performance indicator, is an operating number such as volumes or headcount.) Financials keeps approved operating figures across reports, with their printed units and source quotes. A YoY (year-on-year) change needs the exact same metric label and unit in two back-to-back annual periods. If there are duplicates or missing years, the app does not show the comparison. Percentage metrics show changes in percentage points. These figures never change forecast inputs.

You record management guidance (the company's own targets) on **Results tracking**. Quote a dated attached source. Choose the annual target, metric, reporting basis, printed units, and the minimum, maximum or range (ends included). Then check it and save it yourself. Comparing with actual results needs the exact annual period and a matching basis. Missing data, undated sources and definitions that don't match stay unscored. The review queue links new results, forecast misses, guidance misses, pending proposals and out-of-date notes to the place where you decide on each. Guidance never changes model assumptions.

Lender AI drafts use loan growth, NIM on average total assets, credit cost on average advances, and payout checks that take capital into account. Research notes on lenders use residual-income valuation, Ke and implied RoE. AI needs `LLM_CMD`. The browser test uses an offline mock (stand-in) command to check the whole process without a provider.

## Stack

| Part | Tech |
|---|---|
| Engine | Python, openpyxl |
| API | FastAPI. The client sends the model back with each request. The library folder also keeps uploaded filings, annual-report page text and mappings.json |
| UI | React 18 + TypeScript + Vite, with hand-drawn SVG charts and no UI or chart libraries |
| Tests | Plain-assert self-check (fast, Excel and live suites), plus LibreOffice headless (with no window) for Excel recalculation |


## Project layout

```
backend/                Python: the engine and the API
  model.py              parse, checks, defaults, three-statement projection, ratios, one-offs, DCF, Excel export
  lender.py             banks and NBFCs: lender template, residual income, forensic rules, Excel
  deals.py              deal analyses: comps, precedents, football field (with lbo, merger, sotp, qoe, scores)
  deal_sheets.py        the Merger, Sum of the parts, Quality of earnings and Credit Excel sheets
  risk.py, fund.py,     market risk (volatility, beta, VaR), fund returns, Monte Carlo
  montecarlo.py
  bands.py              valuation bands (P/E, P/B, EV/EBITDA), returns against the Nifty, 52-week range, NSE delivery
  guidance.py           management guidance against reported results
  sources.py            NSE/BSE client: search, quote, results filings, reports (polite, allow-listed, cached)
  yahoo.py              Yahoo Finance: prices, quotes, peers and merger targets by ticker
  ai.py, pdf_ai.py      LLM_CMD and Groq calls, PDF page text, quote and number checks
  sample.py             the sample company ("Test Industries Ltd")
  server.py             local app: API, model library, watchlist, serves web/dist
  demo_server.py        hosted app: stateless API (no library; the browser keeps the models)
web/                    React 18 + TypeScript + Vite front end
  src/                  pages (Summary, Valuation, Forecast, Deals...), ui/ components, styles/
  tests/                front-end unit tests (npm --prefix web test)
tests/                  Python suites, incl. Excel parity under LibreOffice and real-browser runs
scripts/                test_all.sh (every suite, as CI runs it), prepare_vercel_demo.py (hosted build)
data/                   public filings used as test fixtures
docs/                   design, plans and hosting notes
run.sh                  start the app, or run the tests
```

Run one suite with `uv run python -m tests.test_model` (any `tests.test_*`), or all of them with `scripts/test_all.sh`. GitHub Actions runs the same script on every push.

## Design notes

- **Professional research workspace:** [the design plan](docs/DESIGN.md) sets out the visual order of importance, colours, fonts, layouts for different screen sizes, and how the design is checked. Coverage shows how much is waiting for review. Summary leads with CMP and the scenario fair values.
- **Typography:** Aptos or Segoe UI Variable where installed, Inter otherwise, with tabular figures (digits of equal width, so columns line up). A fixed set of type sizes separates page titles, section heads, labels and numbers.
- **Colour shows where a number came from:** a spreadsheet-like palette (grid greys, Excel green for actions) in light and dark. Amber is for CMP and market prices. Blue is for the model's values and inputs. Red is for a lit rule. Green is for a passed check. Text colours pass contrast checks.
- **Numbers** use Indian digit grouping (1,23,456), with negatives in brackets.
- **Navigation:** a rail with the company switcher and each company's pages in three groups (Analysis, Model, Data). On a phone there is a top bar, and the four most used pages sit along the bottom with All pages beside them. Every page opens with what it is for and its answer line, and ends with its next step. Every navigation item is a real link.
- **Terminology:** standard usage from professional equity analysts (sell-side and buy-side): CMP, fair value, bear/base/bull, FCFF, WACC, TG, EV, CAGR, YoY, ROCE, P/E, pp, Rs cr. Each abbreviation shows its definition on hover and focus, from one glossary map.
- **Accessibility:** landmarks (labelled page regions for screen readers), a skip link, focus moves to the page heading after a page change, light and dark themes, works on screens down to 390 px wide, sliders and tabs work from the keyboard, and the reduced-motion setting is respected.

## Limitations

- **Input:** the app takes NSE's (or BSE's) filings by ticker, Excel exports, or both. Exchange XBRL results only build full years from FY2023, because earlier filings have no balance sheet. So a company added by ticker alone has about four full years, plus P&L-only years, until an Excel export fills the rest. BSE's API refused automated requests from the network this was built on, so the BSE path is tested against recorded answers only. Exchange sites can change their pages or refuse automated requests for a while. The app then says so and keeps what it already downloaded. Uploading an Excel export or an XBRL file by hand always works.
- **Working capital, leases and capex:** inventory and payable days run on COGS (cost of goods sold: the export's raw material cost less the change in inventory) when COGS is at least 10% of revenue in each of the last three years. Otherwise they run on revenue. Trade payables, lease liabilities and capex from the cash-flow statement come only from attached annual XBRL filings (capex also from an approved annual-report note). Without them, payables stay inside other liabilities, leases stay inside borrowings, and capex is worked out from the change in net block. A company added by ticker alone has no lease liabilities before FY2025 (those filings leave them in other liabilities), unless an Excel export fills them. Lease liabilities count as debt in the valuation and are held flat in the projection.
- **Annual-report reading:** it needs a text PDF (scanned reports have no text). It checks only what it can tie to the statements. It reads up to three pages per topic, so it can miss a note printed elsewhere. Contingent liabilities and related-party items have no total to tie to, so the quote checks are their only guard. Maturity tables that show undiscounted cash flows won't tie to the amount of borrowings shown on the balance sheet, so they come back rejected.
- **Thesis writer:** it checks numbers by value, not by meaning. A number that matches a computed fact passes even if the sentence links it to the wrong thing. So read the note before you mark it reviewed. It knows only what the app computed and the quotes you approved. It has no access to management, no channel checks (talks with suppliers, dealers or customers) and no industry news.
- **Banks and NBFCs:**
  - XBRL results carry a lender's balance sheet only from FY2024. So older years come from an export, where provisions sit inside operating expenses and advances include other assets. Credit cost and the provision-based checks start at the first filed year.
  - NBFCs file no GNPA or capital ratio in XBRL (the annual report has them, but the app does not read them yet). CASA (the share of cheap current and savings deposits) isn't filed at all.
  - NIM is on average total assets, not interest-earning assets, so it reads lower than banks' own figure.
  - The projected CET1 ratio is net worth ÷ RWA, with an effective density set so it matches the last reported CET1.
  - Subsidiaries (a bank's insurer, AMC (asset management company), NBFC) aren't valued: the model covers the standalone company only.
  - Annual lender tracking now scores seven drivers plus advances, NII, PPOP, provisions and PAT, with fair value and implied RoE before and after. Lender assumption drafts and research notes use the same cited propose-and-review process, with checks on lender ratios and capital. Quarterly lender tracking is still open. Insurers aren't supported.
- **Ask the filings:** it finds pages by their words. It folds plurals together and knows a small list of analyst synonyms, but does no broader word-stem matching. So a question worded differently from the document can miss the page that answers it. It reads six pages, so a question that needs a whole note spread over many pages works better when asked more narrowly. Like the note, the numbers check matches values, not meaning.
- It's a modelling tool, not investment advice. The forecasts are only as good as the assumptions you give it.

## Roadmap

1. ~~Daily driver: scenarios, fades, ratios, one-offs, model library~~ ✓
2. ~~Valuation: DCF (FCFF), sensitivity tables, reverse DCF, multiples~~ ✓
3. ~~Richer data: BSE/NSE XBRL, AI-proposed mappings, annual-report notes, quarterly/TTM~~ ✓
4. ~~The analyst: research note first, assumptions proposed from filings and concalls, forensic red-flag radar, thesis writer~~ ✓
5. ~~Hands-off coverage: fetch by ticker, automatic peers, tracking results against the forecast, watchlist~~ ✓
6. ~~Leftovers: a moved-out business's balance sheet, BSE fallback, quarterly tracking, P&L-only years, scheduled checks~~ ✓
7. ~~Banks and NBFCs: lender template, residual income, implied RoE, lender forensics and peers~~ ✓
8. ~~Ask the filings: cited Q&A over a company's documents, rules-checked~~ ✓
9. ~~Portfolio view: holdings at CMP against base FV, look-through multiples, sector exposure, concentration~~ ✓
10. Annual lender forecast tracking and approved operating KPI history across annual reports.
11. Lender AI assumption drafts and research notes, cited guidance versus actuals, and a results-review queue.
12. Optional: quarterly lender tracking and US companies

## License

MIT. See [LICENSE](LICENSE).
