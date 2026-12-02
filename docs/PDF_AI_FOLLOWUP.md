# PDF extraction beyond recognised layouts

**Status, 1 December 2026: implemented with Groq** (`pdf_ai.py`, `POST /api/import/extract`, `GET /api/import/ai`).
The Vercel Gateway route below stays blocked; Groq's OpenAI-compatible API is used instead with the key in
`GROQ_API_KEY` (local: gitignored `.env`; hosted: Vercel production secret). Model `openai/gpt-oss-120b`
(`GROQ_MODEL` overrides). Free tier: 8,000 tokens a minute, so the browser sends at most five statement pages
(basis-consistent, P&L/balance sheet/cash flow first) and the server caps text at 16,000 characters.

The user triggers it explicitly ("Read with AI") from the import review or a reference-only PDF. Verification
(`pdf_ai.verify`): each figure's quoted label must be on the cited page line that prints every value (OCR dotted
thousands handled on whole-number pages); the line must name the field (`LABELS`: "Total liabilities" is not
total equity and liabilities); both year ends must be printed full dates one year apart, March unless "year
ended <month>" is printed; unit and basis must be printed. AI fills blanks only; rule values win; differing
years/units are refused; foreign-currency documents stay references. Accounting checks run on every draft.
Per-visitor limit 6 per 10 minutes per instance (`AI_EXTRACT_LIMIT`). Tested on 17 public filings; see
`handoff/VALIDATION.md`.

---

Original plan and Gateway finding (28 November):

Checked 28 November 2026. Browser OCR and the deterministic statement reader do
not provide universal semantic extraction. A PDF may contain different labels,
multiple reporting bases, several currencies, missing statements, or no financial
statements at all. Unknown figures must remain unresolved.

## Verified account dependency

The linked Vercel production project supplies `VERCEL_OIDC_TOKEN`. No production
AI Gateway API key or PDF extraction model is configured. A tiny authenticated
request to the available `google/gemini-3-flash` model returned HTTP 403 with
error type `customer_verification_required`: the account requires a valid credit
card on file to unlock Gateway requests, including its free credits.

No billing configuration or card information was changed. The temporary file
used to inspect the production environment was deleted. No credentials appear
in this document or repository. There is no dormant AI extraction endpoint.

AI extraction cannot be described as live until account verification, bounded
usage controls and an actual extraction test have succeeded. Account setup:
[Vercel AI Gateway](https://vercel.com/d?to=%2F%5Bteam%5D%2F~%2Fai).
Authentication reference:
[Vercel Python Gateway documentation](https://vercel.com/docs/ai-gateway/sdks-and-apis/python).

## Proposed implementation after activation

- Offer an explicit “Use AI extraction” action after the local reader cannot
  resolve a layout. Explain that selected source pages are sent to a hosted
  extraction service. Keep the PDF and library browser-owned.
- Accept `POST /api/import/extract` with `{pages: string[]}`. Bound page count,
  source characters, output tokens, request duration, per-user rate and total
  project spending before opening it publicly. Do not rely on an in-memory
  counter as a global spending limit across serverless instances.
- Return the existing `FinancialDraft` shape: name, reporting basis, unit,
  annual dates, field values, source evidence and warnings. Keep source page
  numbers stable. Never combine standalone and consolidated figures.
- Require field-and-year source quotations for each proposed number. Verify
  quotations occur in the supplied page and contain the proposed numeric token.
  This rejects invented numbers but cannot prove accounting classification or
  column selection; label all AI-derived values for user review and validate
  statement reconciliations separately.
- Preserve unknown values as `null`. Never turn omissions into zero, infer
  market prices, invent reporting dates, or silently convert currencies.
  Aggregations require complete explicit component evidence.
- Keep existing model construction validation and Excel export independent of
  AI availability. Handle account verification, exhausted credits, timeouts,
  invalid structured output and nonfinancial PDFs without losing uploaded text.
- Verify unfamiliar real statements, scans, annual columns in both orders,
  multi-basis reports, unsupported currencies, nonfinancial documents and
  malicious document instructions. Treat document text solely as input data.

