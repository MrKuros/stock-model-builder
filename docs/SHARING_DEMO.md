# Hosted full workstation

Live: **https://stock-model-statement-lab.vercel.app**

The first three-tab demo was replaced with the complete workstation frontend on
November 27, 2026. Vercel project: `stock-model-statement-lab`, team:
`kashishs-projects-3d77ec95`. Current deployment:
`dpl_BDcRZEcDyK5UcqGoR61L6cCumCc9`.

## PDF coverage update — November 28

The upload accepts searchable PDFs and scanned pages in one workflow. OCR is lazy,
English, same-origin and browser-local: worker, WASM core and language data are
packaged with the site, with no document upload to an OCR vendor. Page rendering
is bounded to 2,800 pixels on the longer side; the existing file/page/text limits
remain. Long scans show page progress and can be cancelled. Successfully completed
files survive cancellation. Extracted text, OCR page metadata and confidence flags
are cached in IndexedDB using layout version 2.

The deterministic reader now recognises additional English statement headings,
inline/ISO/month-first dates, note references, wrapped amounts and explicit
continuation pages. INR thousands and billions convert to model Rs crore without
scaling price, face value or share count. Detected foreign-currency statements
remain references with an explanation because the model is INR-specific. PDFs
without supported financial tables stay references rather than opening blank forms.

This is **not universal PDF-to-model extraction**. Unfamiliar layouts, poor scans,
non-English reports, password-protected files and incomplete statements still need
appropriate source/review. The original PDF is not retained; extracted page text
is retained. See [the verified AI fallback dependency](PDF_AI_FOLLOWUP.md): Vercel
Gateway returned `customer_verification_required`; no billing setup was changed.

## What is available

The original company navigation and analytical components are used, including
all 13 pages: Summary, Valuation, Reverse DCF (Implied RoE for lenders), Risks &
forensics, Results tracking, Peers, Forecast, Research note, Financials,
Statements, Documents, Ask the filings and Versions. Coverage, company switching,
portfolio, autosave, restore copies and mobile navigation are also restored.

- Use **Add company** to upload annual PDF statements (up to 60 MiB), supported
  `.xlsx` financials exports (up to 4 MiB), or both in one picker. PDF-only imports
  extract figures automatically and ask only about unresolved values before
  model creation; a pre-existing model or Excel file is not required. Scanned pages use automatic browser OCR (English).
  Other workbooks are read when their statements are laid out by year (an analyst's own model); see `backend/workbook.py`.
- Reporting basis, company, annual dates and printed units are detected when possible.
  Only unidentified reporting details need a choice; all values remain inspectable.
  Consolidated normally describes the group; standalone describes the entity and
  is required by the lender template. Different bases are never merged. Selecting
  a basis switches to a matching PDF when one has been uploaded. Blanks are not zero.
- PDFs provided with Excel attach automatically as supporting documents. Existing
  companies can be updated while preserving assumptions, notes and the old version.
  Current price and shares are optional inputs; no live quote is fabricated.
- Industrial three-statement forecasts, DCF, sensitivities, reverse DCF,
  financial charts and forensics use the existing deterministic engines.
- Banks/NBFCs use the lender engine, residual-income valuation and implied RoE.
- Compare other uploaded companies from the browser library, with like templates.
- Record holdings using the uploaded-company identifiers shown on Portfolio;
  compare market value, model value, P&L and look-through multiples, then export.
- Attach PDF annual reports/transcripts/presentations up to 60 MiB.
  PDF.js extracts text in the browser and IndexedDB retains it. Keyword search
  ranks pages and opens extracted page text. Sparse/image-only pages are rendered
  and recognised locally with Tesseract.js; low-confidence scan warnings remain visible. Extraction is
  bounded to 1,000 pages and four million text characters per PDF.
- Write personal research notes separately from AI prose, save them with the
  model, and review source-linked management guidance using uploaded page text.
- Download live-formula company Excel or a values-based portfolio workbook.

AI-generated writing/extraction and live exchange feeds are **not configured**.
Their original pages remain present, with accurate capability messages. No fake
AI answers or live prices are provided. Upload current figures to update models;
prices remain the figures in uploaded/saved data. Guidance evaluation and annual
tracking score only data/forecast records that are actually available.

## Persistence and privacy

Each visitor has a separate browser library. The hosted build intercepts only
its own `/api/` requests for persistence, using a versioned localStorage store
for models/versions/holdings and IndexedDB for report text. Refreshing reopens a
saved model; a different browser/device does not inherit the library. Site-data
clearing removes local records. Download Excel to preserve numerical work.

The calculation API processes submitted figures temporarily. Source-check actions
send the relevant source text for validation. There is no shared server model
library, and another visitor cannot list your browser records. Original personal
models, vault, handoff and local credentials are excluded from deployment.
Deleting a model removes report text only when no remaining browser model/version
references it. Browser storage errors are shown; failed writes do not silently
replace the saved library.

## Architecture and updates

- `web/src/main.tsx`: hosted mode installs the browser adapter, then loads the
  same `App` as the local workstation; it no longer loads a three-tab substitute.
- `web/src/demo-api.ts`: isolated browser models, versions, coverage, watchlist,
  portfolio, downloads and deterministic API routing.
- `web/src/demo-documents.ts`: lazy PDF.js extraction, IndexedDB, keyword search,
  original page text and source-text forwarding for checks.
- `web/src/BrowserPeers.tsx`: uploaded-company relative comparison.
- `backend/demo_server.py`: stateless calculation/source-check endpoints; no personal
  library reads/writes, CLI AI, network fetching or scheduler lifecycle.
- `scripts/prepare_vercel_demo.py`: FastAPI/CDN deployment package (the backend package, the lockfile and the built front end)
  under ignored `.deploy/vercel-demo/`, including deep-link HTML fallback.

```bash
.venv/bin/python scripts/prepare_vercel_demo.py
cd .deploy/vercel-demo
vercel deploy --prod --yes --scope kashishs-projects-3d77ec95
```

The package preserves its ignored `.vercel/` link, excludes `.env*` credentials,
and deploys the API and frontend on one origin. No `VITE_DEMO_API_URL` or Render
account is needed for this setup. Deploy the generated directory, never the repo
root. Updates currently use CLI deployment, not automatic GitHub pushes. No Git
commit or push was performed. `Dockerfile.demo` / `render.yaml` remain available
as an alternative API host, but require frontend same-origin routing/proxy setup.

## Verification

```bash
npm --prefix web test
npm --prefix web run build:demo
npm --prefix web run build
.venv/bin/python -u -m tests.test_demo
.venv/bin/python -u -m tests.test_hosted_workstation
DEMO_PUBLIC_URL=https://stock-model-statement-lab.vercel.app .venv/bin/python -u -m tests.test_hosted_workstation
```

The browser test uses synthetic industrial/lender workbooks and a one-page PDF
with a fresh browser profile. It visits all 13 pages, edits a driver with the
keyboard, checks autosave/deep reload and formula Excel, writes/reopens research
notes, attaches/searches a PDF and opens its page, checks mobile overflow, then
compares an uploaded peer and exports portfolio holdings through the actual
native download link. It does not use personal saved models or real providers.
`tests/test_demo_browser.py` is now a compatibility entry point for this full test.
Screenshots in `/tmp/stock-workstation-review/` are temporary synthetic artifacts.

Nine backend tests cover stateless calculations, full model metadata, filings,
tracking, guidance/source checks, historical assumptions, peer metrics and
portfolio Excel. Browser-adapter tests cover isolation, cached coverage, versions,
Request bodies, quota safety, atomic CSV and portfolio arithmetic. Vite was
patched to 6.4.6; the dependency audit reported zero vulnerabilities.

The complete browser test passed both locally and against the current public
production deployment, including every workflow listed above. A real finance-user
acceptance session has not yet been recorded.

## Unified import workflow verification

`tests/test_import_workflow.py` covers real annual PDF → automatic source-backed extraction
→ unresolved-value checks → full workstation → deep reload → formula Excel,
plus Excel/PDF batches, corrupt-file recovery, reporting-basis separation and
mobile upload/review layouts. The real Jio PDFs are local test fixtures only;
there is no Jio-specific example in the user interface. The existing fictional
sample remains available without an upload.

`/api/import/financials` validates user-reviewed annual figures, converts printed
units to Rs crore, derives only documented balancing classifications and returns
the same model payload as the Excel path. Fourteen API tests passed. The parser
is conservative: unmatched figures remain blank and need user completion;
source quotes and page numbers remain visible in the review.

The unified import suite and full workstation suite also passed against this
public production deployment. PDF-only imports produced a 480-formula workbook;
the ten-year Excel path produced a 754-formula workbook.

## Automatic import and exception handling — November 28

The all-fields review checkbox was removed. Complete, recognised statements can
create a company without typing source values; the full figure table is collapsed
by default. Only missing or invalid required values appear as exceptions.
Unknown basis/units/periods still require resolution rather than a silent guess.

A missing paid-dividend row is calculated as zero only when a complete financing
cash-flow section contains at least two recognised components and reconciles
exactly to its reported total. Unknown/netted payment categories, incomplete
sections and mismatched totals leave the value unknown. Direct dividend disclosures
take priority; dividend income is never treated as a payment. Calculated values
retain their method, source pages and evidence, also available under Documents.
Parser tests include valid and adversarial cases; both real-browser suites and
fourteen API tests passed locally before publishing.
