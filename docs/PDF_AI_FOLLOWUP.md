# PDF extraction beyond recognised layouts

**Status, 1 December 2026: implemented with Groq** (`pdf_ai.py`, `POST /api/import/extract`, `GET /api/import/ai`).
Groq is a hosted AI service. The Vercel Gateway route described below is still blocked. Instead, the app uses
Groq's API (the interface programs use to talk to it), which works the same way as OpenAI's. The key is in
`GROQ_API_KEY`: locally in the `.env` file, which git ignores; on the hosted site as a Vercel production secret. The
model is `openai/gpt-oss-120b` (`GROQ_MODEL` can change it). The free tier allows 8,000 tokens a minute. (A token
is a small piece of text, about three-quarters of a word.) So the browser sends at most five statement pages: all
on the same reporting basis, with the profit and loss (P&L), balance sheet and cash flow pages first. The server
also cuts the text off at 16,000 characters.

The user has to start it on purpose, with "Read with AI", from the import review or from a PDF that was only kept
for reference. The app then checks the AI's answer (`pdf_ai.verify`):

- Each figure comes with a quoted label. That label must be on the cited page, on the line that prints every value.
  OCR (reading text from a scanned image) sometimes prints thousands with dots; the check allows for this on pages
  of whole numbers.
- The line must name the field (`LABELS`). For example, "Total liabilities" is not "total equity and liabilities".
- Both year ends must be printed as full dates one year apart. They must be in March unless the page prints "year
  ended <month>".
- The unit and the basis must be printed.

AI only fills blanks. Values found by the app's fixed rules win. If the years or units differ, the AI's answer is
refused. Documents in foreign currencies stay as references only. The accounting checks run on every draft. Each
visitor can run it 6 times per 10 minutes on each server instance (`AI_EXTRACT_LIMIT`). It was tested on 17
public filings; see `handoff/VALIDATION.md`.

---

Original plan and Gateway finding (28 November):

Checked 28 November 2026. Reading the text of a PDF (in the browser, with OCR for scans) and then applying the
app's fixed statement-reading rules does not work for every PDF. The rules cannot understand what any layout
means. A PDF may use different labels, more than one reporting basis or several currencies. It may be missing
statements, or it may have no financial statements at all. Figures the app cannot identify must stay unresolved.

## Verified account dependency

The linked Vercel production project provides `VERCEL_OIDC_TOKEN` (a login token Vercel gives the project). No
production AI Gateway API key and no PDF extraction model are set up. (The AI Gateway is Vercel's service for
calling AI models.) We sent one tiny signed-in request to the available `google/gemini-3-flash` model. It returned
HTTP 403 (access refused) with the error type `customer_verification_required`. The account needs a valid credit
card on file before Gateway requests work, even the free credits.

No billing settings or card details were changed. The temporary file used to look at the production settings was
deleted. No passwords or keys appear in this document or the repository. There is no hidden, switched-off AI
extraction endpoint (web address) waiting in the code.

AI extraction cannot be called live until all three of these have worked: the account is verified, usage limits
are in place, and a real extraction test has passed. Account setup:
[Vercel AI Gateway](https://vercel.com/d?to=%2F%5Bteam%5D%2F~%2Fai).
Sign-in reference:
[Vercel Python Gateway documentation](https://vercel.com/docs/ai-gateway/sdks-and-apis/python).

## Proposed implementation after activation

- Offer a clear "Use AI extraction" button after the app's own reader cannot handle a layout. Explain that the
  chosen source pages are sent to an outside extraction service. The PDF and the library stay in the user's
  browser.
- Accept `POST /api/import/extract` with `{pages: string[]}`. Before opening it to the public, set limits on:
  the number of pages, the source characters, the output tokens, how long a request can take, how often each user
  can call it, and the total project spending. Do not count on a counter held in one server's memory as a spending
  limit for all servers. On a serverless host, many short-lived copies of the server run at once, and each has its
  own memory.
- Return the existing `FinancialDraft` shape: name, reporting basis, unit, annual dates, field values, source
  evidence and warnings. Keep source page numbers stable. Never mix standalone figures (the company alone) with
  consolidated figures (the company and its subsidiaries).
- Require a source quote for each field and year of every suggested number. Check that the quote appears on the
  page that was sent and contains the suggested number. This catches made-up numbers. It cannot prove that the
  number was put in the right accounting category or taken from the right column. So label every AI value for the
  user to review, and check separately that the statements add up.
- Keep unknown values as `null` (empty). Never turn a missing value into zero. Never guess market prices, make up
  reporting dates, or convert currencies without saying so. Only add up a total when every part of it has clear
  evidence.
- Building the model, checking it and the Excel export must keep working whether or not AI is available. Handle
  these problems without losing the uploaded text: account verification, used-up credits, timeouts, AI output in
  the wrong format, and PDFs that are not financial.
- Test with unfamiliar real statements, scans, year columns in either order, reports with more than one basis,
  unsupported currencies, non-financial documents, and documents that contain hidden instructions meant to trick
  the AI. Treat document text only as data, never as instructions.
