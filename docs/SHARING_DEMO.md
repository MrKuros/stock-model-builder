# Hosted full workstation

Live: **https://stock-model-statement-lab.vercel.app**

On November 27, 2026 the first demo, which had only three tabs, was replaced with the full workstation front end
(the part of the app that runs in the browser). It is hosted on Vercel, a web hosting service. Vercel project:
`stock-model-statement-lab`, team: `kashishs-projects-3d77ec95`. Current deployment (the live published version):
`dpl_BDcRZEcDyK5UcqGoR61L6cCumCc9`.

## PDF coverage update — November 28

The upload takes both searchable PDFs and scanned pages in the same step. Scanned pages are read with OCR (optical
character recognition: turning a picture of text into text). OCR only loads when it is needed. It reads English
only. It runs entirely in the user's browser, and its files come from the same site, so no document is sent to an
outside OCR company. Those files are the worker (a background script), the WASM core (fast compiled code that runs
in the browser) and the English language data, all packaged with the site. Pages are drawn at no more than 2,800
pixels on the longer side. The existing limits on files, pages and text still apply. Long scans show progress page
by page and can be cancelled. Files that finished before a cancel are kept. The extracted text, the OCR page
details and the confidence warnings are stored in IndexedDB (a database built into the browser), under layout
version 2.

The app's statement reader follows fixed rules, so the same file always gives the same result. It now recognises
more English statement headings, and more date styles: dates inside a line, ISO dates (like 2026-03-31) and
month-first dates. It also handles note references, amounts that wrap onto the next line, and pages marked as
continued. Amounts in INR (Indian rupees) thousands and billions are converted to the model's Rs crore. Price, face
value and share count are not scaled. Statements in a foreign currency stay as references, with a note explaining
why, because the model only works in INR. PDFs with no supported financial tables also stay as references instead
of opening empty forms.

This is **not a tool that turns any PDF into a model**. These still need the user to supply or check the source:
unfamiliar layouts, poor scans, reports not in English, password-protected files and incomplete statements. The
original PDF is not kept; the text taken from it is. See [the verified AI fallback dependency](PDF_AI_FOLLOWUP.md):
the Vercel AI Gateway returned `customer_verification_required`, and no billing settings were changed.

## What is available

The site uses the original company navigation and analysis screens, with all 13 pages: Summary, Valuation, Reverse
DCF (Implied RoE for lenders), Risks & forensics, Results tracking, Peers, Forecast, Research note, Financials,
Statements, Documents, Ask the filings and Versions. (A DCF, or discounted cash flow, values a company from the cash
it is expected to make. A reverse DCF works backwards from today's price to the growth it assumes. RoE is return on
equity.) Coverage, switching between companies, the portfolio, autosave, restore copies and phone navigation are
also back.

- Use **Add company** to upload annual PDF statements (up to 60 MiB), supported `.xlsx` financials exports (up to
  4 MiB), or both in one file picker. (A MiB is about one million bytes.) For a PDF-only import, the app pulls out
  the figures by itself and only asks about values it could not work out, before it creates the model. You do not
  need a model or Excel file first. Scanned pages are read with OCR in the browser automatically (English). Other
  workbooks are read when their statements are laid out by year, as in an analyst's own model; see
  `backend/workbook.py`.
- The app finds the reporting basis, the company, the year-end dates and the printed units when it can. You only
  have to choose the details it could not identify. All values stay open to inspection. Consolidated figures
  usually describe the whole group. Standalone figures describe the company alone, and the lender template needs
  them. Different bases are never mixed. If you pick a basis and have uploaded a PDF for that basis, the app
  switches to it. Blanks are not treated as zero.
- PDFs uploaded together with an Excel file are attached automatically as supporting documents. You can update an
  existing company and keep its assumptions, notes and the old version. Current price and share count are optional
  inputs. The app never makes up a live price.
- Three-statement forecasts (income statement, balance sheet and cash flow) for industrial companies, the DCF,
  sensitivity tables, the reverse DCF, financial charts and forensics (checks for warning signs in the accounts)
  all use the existing calculation engines, which always give the same answer for the same inputs.
- Banks and NBFCs (non-bank finance companies) use the lender engine, residual-income valuation (value based on
  profit above what shareholders expect) and implied RoE.
- You can compare other companies you have uploaded to your browser library, using the same kind of template.
- You can record holdings using the uploaded-company identifiers shown on Portfolio. Then compare market value, model
  value, profit and loss (P&L) and look-through multiples (the portfolio's valuation multiples, worked out from its
  holdings), and export them.
- You can attach PDF annual reports, transcripts and presentations up to 60 MiB. PDF.js (a PDF reader library)
  pulls out the text in the browser, and IndexedDB keeps it. Keyword search ranks the pages and opens the text of a
  page. Pages with little or no text (only images) are drawn and read on your own computer with Tesseract.js (an
  OCR library). Warnings about low-confidence scans stay visible. Extraction stops at 1,000 pages and four million
  text characters per PDF.
- You can write your own research notes, kept apart from AI-written text, and save them with the model. You can
  also review management guidance linked to its source, using the uploaded page text.
- You can download a company Excel file with live formulas, or a portfolio workbook with plain values.

AI writing, AI extraction and live exchange price feeds are **not set up** on this site. Their original pages are
still there, with messages that say truthfully what works. The site gives no fake AI answers and no fake live
prices. Upload current figures to update models. Prices stay as the figures in uploaded or saved data. Guidance
checks and yearly tracking only score records that actually exist.

## Persistence and privacy

Each visitor has their own library in their own browser. The hosted build catches only its own `/api/` requests
(the calls the app makes to its server) and saves the data in the browser. It uses localStorage (a small,
versioned store in the browser) for models, versions and holdings, and IndexedDB for report text. Refreshing the
page reopens a saved model. A different browser or device does not get the library. Clearing site data removes the
saved records. Download Excel to keep your numbers.

The calculation API works on the figures you send and does not keep them. Source-check actions send the relevant
source text so it can be checked. There is no shared model library on the server, and other visitors cannot list
your browser records. The owner's personal models, notes vault, handoff files and local passwords and keys are
left out of the deployment. Deleting a model removes report text only when no other model or version in the browser
still uses it. Browser storage errors are shown on screen. A failed save never quietly replaces the saved library.

## Architecture and updates

- `web/src/main.tsx`: in hosted mode it first installs the browser adapter (the code that answers the app's
  requests inside the browser), then loads the same `App` as the local workstation. It no longer loads a
  three-tab stand-in.
- `web/src/demo-api.ts`: keeps each visitor's models, versions, coverage, watchlist, portfolio and downloads
  separate in the browser, and sends calculation requests to the right place.
- `web/src/demo-documents.ts`: loads PDF.js only when needed, uses IndexedDB, runs keyword search, keeps the
  original page text and forwards source text for checks.
- `web/src/BrowserPeers.tsx`: compares uploaded companies with each other.
- `backend/demo_server.py`: calculation and source-check endpoints that keep nothing between requests. It does not
  read or write a personal library, run the AI command-line tool, fetch from the internet or run scheduled jobs.
- `scripts/prepare_vercel_demo.py`: builds the package to deploy (the backend package, the lockfile and the built
  front end) for FastAPI (the Python web framework) and Vercel's CDN (its network that serves files fast). The
  package goes in `.deploy/vercel-demo/`, which git ignores. It includes a fallback HTML page so that direct links
  to inner pages still work.

```bash
.venv/bin/python scripts/prepare_vercel_demo.py
cd .deploy/vercel-demo
vercel deploy --prod --yes --scope kashishs-projects-3d77ec95
```

The package keeps its `.vercel/` link folder (ignored by git), leaves out `.env*` files with passwords and keys,
and serves the API and the front end from the same web address (one origin). This setup needs no
`VITE_DEMO_API_URL` and no Render account. Deploy the generated folder, never the repo root. Updates are deployed
by hand with the CLI (the `vercel` command-line tool), not automatically when code is pushed to GitHub. No Git
commit or push was done. `Dockerfile.demo` and `render.yaml` are still there as another way to host the API, but
they need the front end to route or forward requests to the same address.

## Verification

```bash
npm --prefix web test
npm --prefix web run build:demo
npm --prefix web run build
.venv/bin/python -u -m tests.test_demo
.venv/bin/python -u -m tests.test_hosted_workstation
DEMO_PUBLIC_URL=https://stock-model-statement-lab.vercel.app .venv/bin/python -u -m tests.test_hosted_workstation
```

The browser test uses made-up industrial and lender workbooks and a one-page PDF, in a fresh browser profile. It:

- visits all 13 pages;
- edits a forecast driver with the keyboard;
- checks autosave, a reload straight to an inner page, and the Excel file with formulas;
- writes research notes and opens them again;
- attaches and searches a PDF and opens one of its pages;
- checks that nothing spills sideways on a phone screen;
- compares an uploaded peer;
- exports portfolio holdings through the browser's real download link.

It does not use personal saved models or real outside services. `tests/test_demo_browser.py` is now just another
way to start this full test. Screenshots in `/tmp/stock-workstation-review/` are temporary and use made-up data.

Nine backend tests cover calculations that keep no state, full model details, filings, tracking, guidance and
source checks, past assumptions, peer figures and the portfolio Excel file. Tests of the browser adapter cover:
keeping visitors apart, cached coverage, versions, request bodies (the data sent with each request), staying
within browser storage limits, CSV files that are written completely or not at all, and portfolio arithmetic. Vite
(the front-end build tool) was updated to 6.4.6. The dependency check found zero known security problems.

The full browser test passed both on this computer and against the current public production site, covering every
workflow listed above. No session with a real finance user trying the app has been recorded yet.

## Unified import workflow verification

`tests/test_import_workflow.py` covers this path: a real annual PDF → the app pulls out figures with sources →
checks of values it could not resolve → full workstation → reload straight to an inner page → Excel with formulas.
It also covers mixed Excel and PDF uploads, recovery from a broken file, keeping reporting bases apart, and the
upload and review layouts on phones. The real Jio PDFs are only local test files. The interface has no Jio example.
The existing made-up sample company still works without an upload.

`/api/import/financials` checks the annual figures the user has reviewed and converts printed units to Rs crore. It
only fills in balancing lines that follow documented rules. It returns the same model data as the Excel path.
Fourteen API tests passed. The reader is cautious: figures it cannot match stay blank for the user to fill in.
Source quotes and page numbers stay visible during review.

The unified import tests and the full workstation tests also passed against this public production site. A
PDF-only import produced a workbook with 480 formulas. The ten-year Excel path produced a workbook with 754
formulas.

## Automatic import and exception handling — November 28

The "review all fields" checkbox was removed. When the statements are complete and recognised, the app can create
a company without anyone typing in source values. The full table of figures is folded away by default. Only missing
or invalid required values are shown as problems to fix. If the basis, units or periods are unknown, the user must
still settle them. The app does not quietly guess.

If the row for dividends paid is missing, the app sets it to zero only when all of these are true: the financing
cash-flow section is complete, it has at least two recognised items, and they add up exactly to its reported total.
If payment types are unknown or combined, the section is incomplete, or the totals do not match, the value stays
unknown. A direct statement of dividends paid always comes first. Dividend income is never treated as a payment.
Calculated values keep their method, source pages and evidence, which are also shown under Documents. The reader
tests include both valid cases and cases built to trick it. Both real-browser test suites and fourteen API tests
passed on this computer before publishing.
