// Compile the pure extraction helper, with no browser or PDF dependency.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-pdf-draft-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/pdf-financials.ts'), '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { draftFinancials, needsScanRecognition } = createRequire(import.meta.url)(join(out, 'pdf-financials.js'))
  const statement = 'Consolidated Statement of Profit and Loss for the year ended 31 March 2026 (Rs in crore)\nRevenue from operations   1,468   1,282\nOther income   28   11\nProfit before tax   403   351\nTax expense   103   90\nProfit for the year   300   261'
  assert.equal(needsScanRecognition(statement), false, 'readable statement text')
  assert.equal(needsScanRecognition('Annual Report 2026\n12'), true, 'header-only scan page')
  assert.equal(needsScanRecognition('\uE001\uE002\uE003 '.repeat(40)), true, 'private-use glyph codes')
  assert.equal(needsScanRecognition('!"#$%&\'()*+,-./ '.repeat(10)), true, 'symbol-mapped glyphs')
  assert.equal(needsScanRecognition('Wkh Frpsdq| kdv uhsruwhg vwurqj jurzwk lq uhyhqxh dqg surilw iru wkh |hdu hqghg lq Pdufk zlwk ehwwhu pdujlqv dfurvv doo vhjphqwv dqg jhrjudsklhv '.repeat(2)), true, 'shifted font mapping')
  assert.equal(needsScanRecognition('कंपनी का राजस्व और लाभ इस वर्ष बढ़ा। '.repeat(6)), false, 'non-Latin text is real text, not garbage')
  assert.equal(needsScanRecognition('gd ¥& 2 FF 3d zg F zz &§ Fs & QF\n8 3 2 & 88 © ¢ o ¢ © 3 qo 8 Z 2\n=} 3 [] = (=1 S > g » = 2 j= [73 3\nm 2 2 x 5 5 8 8 9 oS'), true, 'OCR fragments of a sideways scan')
  assert.equal(needsScanRecognition('Inventories   2   1\nTotal Assets   1000   900\nEquity Share Capital   89   89\nOther Equity   327   296\nBorrowings   51   45\nCash   165   80\nTrade Receivables   25   24\nInvestments   37   28'), false, 'short-number statement rows')
  assert.equal(needsScanRecognition('ƵĚŝƚĞĚ ŽŶƐŽůŝĚĂƚĞĚ ĂůĂŶĐĞ ^ŚĞĞƚ ; ĐƌŽƌĞͿ DĂƌĐŚ ϯϭ͕ ϮϬϮϱ WƌŽƉĞƌƚǇ͕ ƉůĂŶƚ ĂŶĚ ĞƋƵŝƉŵĞŶƚ ϭϬ͕ϵϳϴ ϵ͕ϯϳϲ'), true, 'font mapped to shifted code points')
  assert.equal(needsScanRecognition('(1,234.56)   (2,345.67)   12.5%   3,456   '.repeat(5)), false, 'number-heavy table')
  console.log('OK: unreadable text layers (scans, broken font maps) are detected; real and non-Latin text kept')
  const pages = [
    'Example Digital Limited\nConsolidated Financial Statements\n2025-26',
    `Consolidated Balance Sheet\nAs at 31st March, 2026\n(in crore)\n31st March, 2026  31st March, 2025
Property, Plant and Equipment   1   250   180
Spectrum  1  188  147
Other Intangible Assets  1  33  20
Goodwill  2  6  6
Capital Work-in-Progress  1  14  60
Spectrum Under Development  1  8  54
Other Intangible Assets Under Development  1  6  17
Investments  3  37  28
Investments  8  26  19
Trade Receivables  9  25  24
Cash and Cash Equivalents  10  165  80
Other Bank Balances  11  3  4
Inventories  7  2  1
Total Assets  1000  900
Equity Share Capital  14  89  89
Other Equity  15  327  296
Borrowings  16  51  45
Lease Liabilities  7  8
Deferred Payment Liabilities  17  99  104
Borrowings  21  19  27
Lease Liabilities  6  3
Deferred Payment Liabilities  17  4  4
Total Liabilities  540  515
Total Equity and Liabilities  1000  900`,
    `Consolidated Statement of Profit and Loss\nFor the year ended 31st March, 2026\n(in crore)\n2025-26  2024-25
Revenue from Operations  26  1468  1282
Other Income  27  28  11
Finance Costs  30  86  49
Depreciation and Amortisation Expense  1  272  241
Profit Before Share of Profit / (Loss) of Associate / Joint Venture and Tax  403  351
Tax Expenses
Current tax  33  1  0
Deferred tax  33  101  89
Profit After Tax  301  262
Share of Profit / (Loss) of Associate and Joint Venture  (1)  (1)
Profit for the year  300  261
Other Comprehensive Income
Income tax relating to items  (20)  (30)
Total Comprehensive Income for the Year  500  700
Earnings Per Equity Share of Face Value of Rs 10 Each`,
    `Consolidated Statement of Cash Flows\nFor the year ended 31st March, 2026\n(in crore)\n2025-26  2024-25
Profit Before Tax as per Statement of Profit and Loss  403  351
Net Cash flow from Operating Activities (A)  775  681
Net Cash flow (used in) Investing Activities (B)  (435)  (637)
Net Cash flow from / (used in) Financing Activities (C)  (254)  10`,
    'Notes to the financial statements\nRevenue from Operations  99  99\nTotal Assets  88  88',
  ]
  const draft = draftFinancials(pages, 'example.pdf')
  assert.equal(draft.name, 'Example Digital Limited')
  assert.equal(draft.basis, 'consolidated')
  assert.equal(draft.unit, 'crore')
  assert.equal(draft.faceValue, 10)
  assert.deepEqual(draft.dates, ['2025-03-31', '2026-03-31'])
  const [old, now] = draft.rows
  assert.equal(now.revenue, 1468); assert.equal(old.revenue, 1282)
  assert.equal(now.total_liab, 1000, 'model total includes equity, never liabilities-only subtotal')
  assert.equal(now.net_block, 250 + 188 + 33 + 6, 'spectrum and intangible assets are retained')
  assert.equal(now.cwip, 14 + 8 + 6)
  assert.equal(now.borrowings, 51 + 7 + 99 + 19 + 6 + 4, 'spectrum financing and leases are debt candidates')
  assert.equal(now.investments, 37 + 26)
  assert.equal(now.cash, 165 + 3)
  assert.equal(now.tax, 102, 'only the bounded tax-expense group is added')
  assert.equal(now.pat, 300, 'use annual profit, not comprehensive income')
  assert.equal(now.cfo, 775); assert.equal(now.cfi, -435); assert.equal(now.cff, -254)
  assert.equal(now.dividend, null, 'missing dividend is not silently zero')
  assert.equal(draft.evidence.borrowings.length, 6)
  assert.equal(draft.evidence.revenue[0].page, 3)
  assert.ok(draft.warnings.some(w => /Blank cells/.test(w)))
  assert.deepEqual(draftFinancials(['Independent auditor\'s report\nWe audited the Consolidated Balance Sheet and statements.\nTotal Assets 100 90'], 'report.pdf').dates, [], 'audit mentions do not create a primary statement')
  const units = draftFinancials(pages.map((p, i) => i === 3 ? p.replace('(in crore)', '(in million)') : p), 'example.pdf')
  assert.equal(units.unit, null, 'mixed units require review')
  const unsupported = draftFinancials(['Company report\nUnknown data'], 'report.pdf')
  assert.equal(unsupported.basis, null); assert.equal(unsupported.unit, null)
  assert.equal(unsupported.faceValue, null)
  const completeCF = `Consolidated Statement of Cash Flows\nFor the year ended 31st March, 2026\n(in crore)\n2025-26  2024-25
Net Cash flow from Operating Activities (A)  775  681
Cash Flow From Investing Activities
Dividend Income  3  2
Net Cash flow (used in) Investing Activities (B)  (435)  (637)
C Cash Flow From Financing Activities:
Payment of Lease Liabilities  (300)  (50)
Proceeds from Borrowings - Non-current (including Current Maturities)  50  70
Finance costs paid  (4)  (10)
Net Cash flow from / (used in) Financing Activities (C)  (254)  10`
  const withCF = text => pages.map((page, i) => i === 3 ? text : page)
  const resolved = draftFinancials(withCF(completeCF), 'example.pdf')
  assert.deepEqual(resolved.rows.map(r => r.dividend), [0, 0], 'complete known financing rows reconcile to zero unlisted cash dividends')
  assert.deepEqual(resolved.inferred.dividend.dates, ['2025-03-31', '2026-03-31'])
  assert.deepEqual(resolved.inferred.dividend.pages, [4])
  assert.match(resolved.inferred.dividend.method, /not a direct dividend disclosure/)
  assert.match(resolved.evidence.dividend[0].quote, /sum exactly/)
  assert.equal(resolved.rows[1].dividend, 0, 'dividend income in investing activities is not paid dividends')
  const explicitCF = completeCF.replace('Finance costs paid  (4)  (10)', 'Finance costs paid  (4)  (10)\nDividends paid  (7)  (5)').replace('Activities (C)  (254)  10', 'Activities (C)  (261)  5')
  const explicit = draftFinancials(withCF(explicitCF), 'example.pdf')
  assert.deepEqual(explicit.rows.map(r => r.dividend), [5, 7], 'direct paid dividends retain source amounts')
  assert.equal(explicit.inferred?.dividend, undefined)
  const unknown = draftFinancials(withCF(completeCF.replace('Finance costs paid', 'Other payments')), 'example.pdf')
  assert.deepEqual(unknown.rows.map(r => r.dividend), [null, null], 'unknown/netted payments cannot prove zero dividends')
  const off = draftFinancials(withCF(completeCF.replace('Activities (C)  (254)  10', 'Activities (C)  (253)  10')), 'example.pdf')
  assert.deepEqual(off.rows.map(r => r.dividend), [0, null], 'one unreconciled year stays unknown without blocking the reconciled period')
  const noHeader = draftFinancials(withCF(completeCF.replace('C Cash Flow From Financing Activities:', '')), 'example.pdf')
  assert.deepEqual(noHeader.rows.map(r => r.dividend), [null, null], 'section boundaries are mandatory')
  const incomplete = draftFinancials(withCF(completeCF.replace('Finance costs paid  (4)  (10)', 'Unresolved financing item\nFinance costs paid  (4)  (10)')), 'example.pdf')
  assert.deepEqual(incomplete.rows.map(r => r.dividend), [null, null], 'unparsed nonnumeric rows do not silently disappear')
  const ambiguousPaid = draftFinancials(withCF(completeCF.replace('Finance costs paid  (4)  (10)', 'Finance costs paid  (4)  (10)\nDividends on equity shares paid  -  -')), 'example.pdf')
  assert.deepEqual(ambiguousPaid.rows.map(r => r.dividend), [null, null], 'an unrecognised paid-dividend disclosure blocks zero inference')
  const weakCF = draftFinancials(withCF(completeCF.replace('Payment of Lease Liabilities  (300)  (50)\nProceeds from Borrowings - Non-current (including Current Maturities)  50  70\n', '').replace('Activities (C)  (254)  10', 'Activities (C)  (4)  (10)')), 'example.pdf')
  assert.deepEqual(weakCF.rows.map(r => r.dividend), [null, null], 'a single component is insufficient')
  // Alternative English report layouts: inline dates, month-first dates,
  // plural headings, note references, numbered labels and wrapped amounts.
  const alternate = [
    'Example Manufacturing Limited\nStandalone Financial Statements',
    `STATEMENT OF FINANCIAL POSITION as of December 31, 2025 and 2024
Amounts in million
Property, Plant and Equipment  80  70
Capital Work in Progress  4  3
Investments  10  9
Accounts Receivable  7  6
Inventories  8  7
Cash and Cash Equivalents  5  4
Total Assets  120  105
Share Capital  30  30
Reserves and Surplus  20  15
Borrowings  40  35
Total Liabilities and Shareholders' Equity  120  105`,
    `STATEMENT OF OPERATIONS
For the years ended December 31, 2025 and 2024
(in millions)
1. Revenue (Note 4)  200  180
Other Income  3  2
Depreciation & Amortization Expense
12  10
Interest Expense  5  4
Income Before Tax  25  20
Income Tax Expense  6  5
Profit for the Year  19  15`,
    `STATEMENTS OF CASH FLOWS
For the years ended December 31, 2025 and 2024
(in millions)
Net cash provided by operating activities  24  22
Net cash used in investing activities  (10)  (9)
Net cash used in financing activities  (5)  (4)
Dividends paid  (2)  (1)`,
  ]
  const alternative = draftFinancials(alternate, 'example.pdf')
  assert.equal(alternative.basis, 'standalone')
  assert.equal(alternative.unit, 'million')
  assert.deepEqual(alternative.dates, ['2024-12-31', '2025-12-31'])
  assert.equal(alternative.rows[1].revenue, 200)
  assert.equal(alternative.rows[0].revenue, 180)
  assert.equal(alternative.rows[1].dep, 12, 'wrapped label and numeric-only amount row retain their association')
  assert.equal(alternative.rows[1].pbt, 25)
  assert.equal(alternative.rows[1].tax, 6)
  assert.equal(alternative.rows[1].receivables, 7)
  assert.equal(alternative.rows[1].reserves, 20)
  assert.equal(alternative.rows[1].total_liab, 120)
  assert.equal(alternative.rows[1].dividend, 2)
  assert.match(alternative.evidence.dep[0].quote, /Amortization Expense.*12/)
  const abbreviated = draftFinancials(alternate.map(p => p.replaceAll('December 31, 2025 and 2024', '31-Dec-2025  31-Dec-2024')), 'report.pdf')
  assert.deepEqual(abbreviated.dates, alternative.dates, 'abbreviated date columns preserve annual period mapping')
  const iso = draftFinancials(alternate.map(p => p.replaceAll('December 31, 2025 and 2024', '2025-12-31  2024-12-31')), 'report.pdf')
  assert.deepEqual(iso.dates, alternative.dates, 'unambiguous ISO dates are supported')
  const ascending = draftFinancials(alternate.map(p => p.replaceAll('December 31, 2025 and 2024', '31 Dec 2024  31 Dec 2025')), 'report.pdf')
  assert.equal(ascending.rows[0].revenue, 200, 'amount columns follow printed dates even when oldest is first')
  const noCalendar = draftFinancials(alternate.map(p => p.replaceAll('December 31, 2025 and 2024', '2025  2024')), 'report.pdf')
  assert.deepEqual(noCalendar.dates, [], 'bare years must not invent the month/day of a fiscal calendar')
  const noteHeadings = draftFinancials(['Notes to consolidated balance sheets\nTotal Assets 100 90\nTotal Liabilities and Equity 100 90\n31 Dec 2025 31 Dec 2024'], 'report.pdf')
  assert.deepEqual(noteHeadings.dates, [], 'notes and audit mentions remain excluded with broader headings')
  const mixedBasis = draftFinancials([
    'Example Digital Limited\nConsolidated Financial Statements',
    pages[1].replace('Consolidated', 'Standalone').replace('1000', '9999'),
    ...pages.slice(1),
  ], 'mixed.pdf')
  assert.equal(mixedBasis.rows[1].total_assets, 1000, 'standalone pages cannot leak into a consolidated draft')
  assert.equal(mixedBasis.evidence.total_assets[0].page, 3)
  const bsLines = pages[1].split('Equity Share Capital')
  const splitBS = draftFinancials([
    pages[0], bsLines[0],
    'Consolidated Balance Sheet (continued)\n31 March 2026  31 March 2025\n(in crore)\nEquity Share Capital' + bsLines[1],
    ...pages.slice(2),
  ], 'split.pdf')
  assert.equal(splitBS.rows[1].total_assets, 1000)
  assert.equal(splitBS.rows[1].share_cap, 89, 'explicit continuation pages contribute their own source rows')
  assert.equal(splitBS.evidence.share_cap[0].page, 3)
  for (const currency of ['USD', '$', 'EUR', '€', 'GBP', '£', 'U.S. dollars', 'euros', 'pounds sterling']) {
    const foreign = draftFinancials(alternate.map(p => p.replace('Amounts in million', `Amounts in ${currency} million`)), 'foreign.pdf')
    assert.match(foreign.unsupportedReason, /foreign currency/, currency + ' must not silently become INR')
    assert.equal(foreign.unit, null)
    assert.equal(foreign.rows[1].revenue, 200, 'source candidates remain available as reference')
  }
  for (const [scale, expected] of [['INR thousands', 'thousand'], ['₹ in billions', 'billion'], ["Rs. '000", 'thousand'], ['₹’000', 'thousand'], ['INR 000s', 'thousand']]) {
    const scaled = draftFinancials(alternate.map(p => p.replace('Amounts in million', `Amounts in ${scale}`).replace('(in millions)', `(in ${scale})`)), 'scaled.pdf')
    assert.equal(scaled.unsupportedReason, undefined, scale + ' is a supported INR scale')
    assert.equal(scaled.unit, expected)
    assert.equal(scaled.rows[1].revenue, 200, 'parser retains printed units for server conversion')
  }
  const currencyNote = draftFinancials(alternate.map(p => p + '\nNote: USD transactions were translated into Indian rupees. USD revenue crossed a billion last year.'), 'inr.pdf')
  assert.equal(currencyNote.unsupportedReason, undefined, 'currency mentions in notes below primary table rows are not the reporting currency')
  {
    // Lines a fully itemised statement never prints are zero; anything short of an exact sum stays blank.
    const bs = `Example Holdings Limited\nStandalone Balance Sheet as at 31 March, 2026\n(Rs. in crore)\nParticulars   Notes   As at 31st March, 2026   As at 31st March, 2025
ASSETS\nNon - Current Assets\nProperty, Plant and Equipment   1   2,691   1,235\nInvestments   2   1,82,641   1,87,002\nTotal Non-Current Assets   1,85,332   1,88,237
Current Assets\nFinancial Assets\nTrade Receivables   5   755   710\nCash and Cash Equivalents   6   4,484   240\nTotal Current Assets   5,239   950\nTotal Assets   1,90,571   1,89,187
EQUITY AND LIABILITIES\nEquity\nEquity Share Capital   9   8,939   8,939\nOther Equity   10   1,77,546   1,76,887\nTotal Equity   1,86,485   1,85,826
Current Liabilities\nTrade Payables Due to:   12\nMicro and Small Enterprises   88   53\nOthers   3,998   3,308\nTotal Current Liabilities   4,086   3,361\nTotal Equity and Liabilities   1,90,571   1,89,187`
    const pl = `Example Holdings Limited\nStandalone Statement of Profit and Loss for the year ended 31 March, 2026\n(Rs. in crore)\nParticulars   Notes   2025-26   2024-25
INCOME\nRevenue from Operations   16   16,167   11,868\nOther Income   17   148   44\nTotal Income   16,315   11,912\nEXPENSES\nEmployee Benefits Expense   18   3,300   2,969
Depreciation and Amortisation Expense   1   863   661\nOther Expenses   19   10,432   7,012\nTotal Expenses   14,595   10,642\nProfit Before Tax   1,720   1,270\nTax Expenses\nDeferred Tax   439   324
Profit for the Year   1,281   946\nSee accompanying Notes to the Standalone Financial Statements`
    const omitted = draftFinancials([bs, pl], 'example.pdf')
    for (const field of ['interest', 'borrowings', 'inventory', 'cwip']) {
      assert.deepEqual(omitted.rows.map(r => r[field]), [0, 0], `${field}: never mentioned, so recorded as 0`)
      assert.match(omitted.evidence[field][0].quote, /^No .* line anywhere in the (?:balance sheet|profit and loss statement) \(p\. \d\), so recorded as 0\.$/)
    }
    assert.deepEqual(omitted.notPrinted, ['interest', 'borrowings', 'cwip', 'inventory'], 'every zero is listed for the visible warning')
    assert.equal(omitted.notPrinted.includes('dividend'), false, 'no cash flow statement read: dividends stay unknown')
    const misread = draftFinancials([bs, pl.replace('Profit Before Tax', 'Finance Costs 2O 1OO 9O\nProfit Before Tax')], 'example.pdf')
    assert.deepEqual(misread.rows.map(r => r.interest), [null, null], 'a printed but unreadable finance-cost row stays blank, never 0')
    const core = draftFinancials([bs.replace(/Equity Share Capital.*\n/, ''), pl], 'example.pdf')
    assert.deepEqual(core.rows.map(r => r.share_cap), [null, null], 'core lines are never assumed to be 0')
    // One landscape sheet printed as two pages (balance sheet | P&L), split by the reader with a form feed.
    const spread = draftFinancials([`${bs}\n\f\n${pl}`], 'spread.pdf')
    assert.deepEqual(spread.rows.map(r => [r.revenue, r.pat, r.total_assets]), [[11868, 946, 189187], [16167, 1281, 190571]], 'each half reads as its own statement')
    assert.equal(spread.evidence.revenue[0].page, 1)
    // A cash flow statement continued on a page with only its financing section.
    const cfo = `Example Holdings Limited\nStandalone Statement of Cash Flows for the year ended 31 March, 2026\n(Rs. in crore)\nParticulars   2025-26   2024-25
A. Cash flow from operating activities\nProfit before tax   1,720   1,270\nNet cash generated from operating activities (A)   2,100   1,500
B. Cash flow from investing activities\nPurchase of property, plant and equipment   (900)   (700)\nNet cash used in investing activities (B)   (900)   (700)`
    const cff = `Example Holdings Limited\nStandalone Statement of Cash Flows for the year ended 31 March, 2026\n(Rs. in crore)\nParticulars   2025-26   2024-25
C. Cash flow from financing activities\nDividend paid (including dividend paid to non-controlling shareholders)   (600)   (500)\nNet cash used in financing activities (C)   (600)   (500)`
    {
      // An exchange results filing: cover letter and segment pages also say "Financial Results"; the year columns
      // follow three quarter columns; the balance sheet is a "Statement of Assets and Liabilities".
      const cover = 'Example Motors Limited\nSub: Financial Results for the year ended March 31, 2026\nWe enclose the audited financial results.\nTotal income   1   2\nProfit before tax   3   4'
      const segments = 'Audited Consolidated Statement of Financial Results - segments\nSegment revenue   5,000   4,800   4,600   19,000   17,000\nSegment results   900   850   800   3,400   3,000\nTotal   900   850   800   3,400   3,000'
      const results = `Audited Consolidated Statement of Financial Results for the quarter and year ended March 31, 2026\n(Rs in crore)
Quarter ended   Year ended\nMarch 31, 2026   December 31, 2025   March 31, 2025   March 31, 2026   March 31, 2025
Revenue from operations   5,000   4,800   4,600   19,000   17,000\nOther income   100   90   80   400   300
Finance costs   10   10   10   40   38\nDepreciation and amortisation expense   50   45\nProfit before tax   900   850   800   3,400   —
Total tax expense   200   190   180   800   700\nProfit for the period   700   660   620   2,600   2,300`
      const assets = `Statement of Consolidated Assets and Liabilities\n(Rs in crore)\nAs at   As at\nParticulars   March 31, 2026   March 31, 2025
Property, plant and equipment   236.382   174,314\nInvestments   689.459)   646,015\nInventories   51.230   41,196\nCash and cash equivalents   780   4.557
Total assets   977,851   866.082\nEquity share capital   1,572   1,572\nOther equity   938.895   838,248\nTotal equity and liabilities   977,851   866.082`
      const filing = draftFinancials([cover, segments, results, assets], 'results.pdf')
      assert.deepEqual(filing.dates, ['2025-03-31', '2026-03-31'])
      assert.deepEqual(filing.rows.map(r => [r.revenue, r.pat, r.tax]), [[17000, 2300, 700], [19000, 2600, 800]], 'the statement page, not the cover letter or segments')
      assert.deepEqual(filing.rows.map(r => r.pbt), [null, 3400], 'a dash where profit before tax belongs is an unread cell, not 0')
      assert.deepEqual(filing.rows.map(r => r.dep), [null, null], 'a row that lost cells on a five-column page is not guessed')
      assert.deepEqual(filing.rows.map(r => [r.net_block, r.investments, r.total_assets]), [[174314, 646015, 866082], [236382, 689459, 977851]],
        'dots read as thousands separators on a scanned page; a lone ")" from a table rule is not a minus')
      const lettered = draftFinancials([results, assets.replace('Statement of Consolidated Assets and Liabilities', 'Balance Sheet   CONSOLIDATED')], 'results.pdf')
      assert.equal(lettered.rows[1].total_assets, 977851, 'basis printed beside the balance sheet title')
      const otherOnly = draftFinancials([results.replace('Revenue from operations', 'Other operating revenue'), assets], 'results.pdf')
      assert.deepEqual(otherOnly.rows.map(r => r.revenue), [null, null], 'other operating revenue alone is not revenue')
    }
    {
      // Layouts seen across annual reports, each written here as a generic statement.
      const audit = 'Independent Auditor’s Report\nTo the Members of Example Steel Limited\nReport on the audit of the standalone financial statements'
      // Note and page-reference columns; a restated balance sheet with an opening-balance third column.
      const restated = `Balance Sheet\nas at March 31, 2025\n(₹ crore)\nAs at   As at   As at\nNote Page   March 31, 2025   March 31, 2024   April 1, 2023
Property, plant and equipment   3   F44   9,320.38   9,235.82   9,193.48\nInvestments   6   F54   7,269.90   6,624.00   4,028.84\nInventories   11   F71   2,293.38   2,465.57   2,551.05
Cash and cash equivalents   13   F73   311.19   455.68   121.13\nTotal assets   25,413.27   24,792.63   24,441.97\nEquity share capital   15   F74   124.86   124.86   122.24
Other equity   16   F78   12,548.33   13,998.08   13,778.75\n(i) Borrowings   17   F82   5,104.09   3,671.59   3,156.88\nTotal equity and liabilities   25,413.27   24,792.63   24,441.97`
      const plRefs = `Statement of Profit and Loss\nfor the year ended March 31, 2025\n(₹ crore)\nNote Page   March 31, 2025   March 31, 2024
I   Revenue from operations   24   F94   13,251.66   14,093.26\n(f )   Depreciation and amortisation expense   29   F96   625.31   600.89\nProfit before tax   1,871.88   1,950.47
Total tax expense   474.91   384.28\nProfit for the year   1,396.97   1,566.19`
      const steel = draftFinancials([audit, restated, plRefs], 'report.pdf')
      assert.equal(steel.name, 'Example Steel Limited', 'the auditor’s addressee names the company')
      assert.deepEqual(steel.rows.map(r => [r.revenue, r.dep, r.net_block, r.total_assets]), [[14093.26, 600.89, 9235.82, 24792.63], [13251.66, 625.31, 9320.38, 25413.27]],
        'page references are not amounts; the opening-balance column is not a year')
      // A financial company's balance sheet: each side closes with a bare "Total"; liabilities continue overleaf.
      const assetsSide = 'Balance Sheet\n(₹ In Crore)\nAs at 31 March\nParticulars   Note No.   2025   2024\nASSETS\nCash and cash equivalents   3   18.04   20.97\nInvestment in subsidiaries and joint venture   6A   5,743.89   4,171.55\nOther investments   6B   2,140.23   2,229.59\nTotal   8,524.82   6,650.53'
      const liabilitiesSide = 'Balance Sheet (Contd.)\n(₹ In Crore)\nAs at 31 March\nParticulars   Note No.   2025   2024\nLIABILITIES AND EQUITY\nOther financial liabilities   12   153.02   81.56\nEquity share capital   16   159.60   159.41\nOther equity   17   8,212.20   6,409.56\nTotal   8,524.82   6,650.53'
      const holding = draftFinancials([assetsSide, liabilitiesSide], 'holding.pdf')
      assert.deepEqual(holding.rows.map(r => [r.investments, r.share_cap, r.total_assets, r.total_liab]), [[6401.14, 159.41, 6650.53, 6650.53], [7884.12, 159.6, 8524.82, 8524.82]])
      // A bank: unlabelled standalone statements precede labelled consolidated ones; Form B prints no profit before tax.
      const bankBS = 'BALANCE SHEET\nAS ON MARCH 31, 2024\n(₹ in Thousands)\nAs on   As on\nSchedule\nMarch 31, 2024   March 31, 2023\nCAPITAL AND LIABILITIES\nCapital   1   4,870   4,232\nReserves and surplus   2   296,182   216,991\nDeposits   3   2,524,550   2,129,885\nTOTAL   3,178,389   2,680,040\nASSETS\nAdvances   9   2,091,403   1,744,469\nTOTAL   3,178,389   2,680,040'
      const bankPL = 'PROFIT AND LOSS ACCOUNT\nFOR THE YEAR ENDED MARCH 31, 2024\n(₹ in Thousands)\nYear ended   Year ended\nMarch 31, 2024   March 31, 2023\nInterest earned   13   221,882   168,036\nInterest expended   15   138,947   95,714\nProvisions and contingencies   14,538   17,838\nNet profit for the year   37,205   30,105'
      const bankCF = 'CASH FLOW STATEMENT\nFOR THE YEAR ENDED MARCH 31, 2024\n(₹ in Thousands)\nYear ended   Year ended\nMarch 31, 2024   March 31, 2023\nNet Profit before taxes   49,783   40,445\nNet Cash Flow from Operating Activities   64,311   4,893\nNet Cash flow from Financing Activities   38,708   60,381'
      const bank = draftFinancials([bankBS, bankPL, bankCF, ...[bankBS, bankPL, bankCF].map(t => 'CONSOLIDATED ' + t.replace(/49,783/, '50,000'))], 'bank.pdf')
      assert.equal(bank.basis, 'standalone', 'unlabelled statements before the consolidated ones are standalone')
      assert.deepEqual(bank.rows.map(r => [r.pbt, r.tax, r.pat]), [[40445, 10340, 30105], [49783, 12578, 37205]], 'profit before tax from the cash flow; tax is the difference')
      assert.ok(bank.inferred.pbt && bank.inferred.tax, 'both are marked as calculated')
      // A results filing: the balance-sheet page keeps the "Financial Results" title; formula references; a split amount.
      const resultsBS = 'Statement of Standalone Audited Financial Results for the quarter and year ended 31.03.2025\n(Rs. in Lakhs)\nParticulars   As at   As at\n31.03.2025   31.03,2024\nASSETS\n(a) Property, Plant and Equipment   21,809.30   13,929.29\n(i) Investments   0.00   0.00\n(ii) Investments   562485   520678\nTOTAL ASSETS   1,25,397.42   1,06,208.27\nEQUITY AND LIABILITIES\n(a) Equity Share Capital   1,786.66   1,786.66\n(b) Other Equity   55,837.28   48,857.46\nTOTAL EQUITY AND LIABILITIES   1,25,397.42   1,06,208.27'
      const resultsPL = `Statement of Standalone Audited Financial Results for the quarter and year ended 31.03.2025\n(Rs. in Lakhs)\nQuarter ended   Year ended\n31.03.2025   31.12.2024   31.03.2024   31.03.2025   31.03.2024
(a) Revenue from Operations   1,04,582.75   87,803.41   97,910.46   4,01 483.14   3,30,169.11\n3   Profit before Tax (1 - 2)   3,957.40   2,935.96   2,508.26   12,037.03   9,880.42
8   Profit for the Period   2,958.40   2,191.67   1,895.33   9,004.01   7,285.38`
      const results = draftFinancials([resultsPL, resultsBS], 'results.pdf')
      assert.deepEqual(results.rows.map(r => [r.revenue, r.pbt, r.pat, r.net_block, r.total_assets]), [[null, 9880.42, 7285.38, 13929.29, 106208.27], [null, 12037.03, 9004.01, 21809.3, 125397.42]],
        'a split amount stays blank; a formula reference is not an amount; the balance sheet reads under a results title')
      assert.deepEqual(results.rows.map(r => r.investments), [null, null], 'a part that lost its decimal point leaves the total unknown, not understated')
    }
    {
      // Cases that once produced wrong (not missing) numbers.
      const sheet = (rows, head = 'Particulars   Note   As at 31 March 2025   As at 31 March 2024') => `Balance Sheet as at 31 March 2025\n(₹ in crore)\n${head}\n${rows}`
      const base = 'Property, plant and equipment   3   500.25   450.10\nInventories   5   210.40   190.20\nCash and cash equivalents   7   80.10   70.30\nEquity share capital   9   100.00   100.00\nOther equity   10   690.75   610.60\nTotal assets   1,000.00   900.00\nTotal equity and liabilities   1,000.00   900.00\nTrade receivables   6   30.15   25.40\nInvestments   4   20.10   15.60\nOther current assets   8   12.30   11.20'
      const noteBlank = draftFinancials([sheet(base + '\nCapital work-in-progress   4   120.50')], 'x.pdf')
      assert.deepEqual(noteBlank.rows.map(r => r.cwip), [null, null], 'a note number beside one amount is not a year')
      const appointed = draftFinancials([sheet(base, 'Particulars   Note   As at 31 March 2025   As at 31 March 2024\nScheme effective from the appointed date 1 April 2023')], 'x.pdf')
      assert.deepEqual(appointed.rows.map(r => r.net_block), [450.1, 500.25], 'a date in a sentence is not an opening-balance column')
      const subtotal = draftFinancials([sheet('ASSETS\nNon-current assets\nProperty, plant and equipment   3   500.25   450.10\nTotal   600.00   540.00\nCurrent assets\nInventories   5   400.00   360.00\nTotal assets   1,000.00   900.00\nEQUITY AND LIABILITIES\nEquity share capital   9   100.00   100.00\nTotal equity and liabilities   1,000.00   900.00')], 'x.pdf')
      assert.deepEqual(subtotal.rows.map(r => r.total_assets), [900, 1000], 'a bare subtotal never beats the labelled total')
      const deposits = draftFinancials([sheet('ASSETS\nProperty, plant and equipment   3   500.25   450.10\nDeposits   4   100.00   90.00\nTotal assets   1,000.00   900.00\nEQUITY AND LIABILITIES\nEquity share capital   9   100.00   100.00\nBorrowings   12   50.00   40.00\nTotal equity and liabilities   1,000.00   900.00')], 'x.pdf')
      assert.deepEqual(deposits.rows.map(r => r.borrowings), [40, 50], 'security deposits on the assets side are not borrowings')
      const swapped = draftFinancials([`Statement of Audited Financial Results for the quarter and year ended 31.03.2025\n(₹ in crore)\nQuarter ended   Year ended\n31.03.2025   31.12.2024   31.03.2024   31.03.2025   3l.O3.2O24
Revenue from operations   300   280   250   1,100   1,000\nProfit before tax   30   28   25   110   100\nTotal tax expense   8   7   6   28   25\nProfit for the period   22   21   19   82   75`], 'x.pdf')
      assert.notDeepEqual(swapped.rows.map(r => r.revenue), [1100, 1000], 'an unreadable newest date never swaps the years')
      const halfYear = draftFinancials([sheet(base, 'Particulars   Note   As at 30.09.2025   As at 31.03.2025')], 'x.pdf')
      assert.match(halfYear.unsupportedReason ?? '', /two full financial years/, 'a half-year balance sheet is not two years')
      const addressed = draftFinancials(['Independent Auditor’s Report\nTo the Members of Beta Steel Limited\nas furnished to the Board of Directors of the Holding Company by the management of Alpha Power Limited', sheet(base)], 'x.pdf')
      assert.equal(addressed.name, 'Beta Steel Limited')
    }
    const continued = draftFinancials([bs, pl, cfo, cff], 'example.pdf')
    assert.deepEqual(continued.rows.map(r => [r.cfo, r.cff, r.dividend]), [[1500, -500, 500], [2100, -600, 600]], 'the financing page is read too')
  }
  // Optional real-source integration; no source text is committed to the tests.
  const source = join(root, '../data/financial-statements/jio-platforms/Jio-Platforms-Consolidated-Financial-Statements-FY2025-26.pdf')
  if (existsSync(source)) {
    const extracted = spawnSync('pdftotext', ['-layout', source, '-'], { encoding: 'utf8' })
    if (extracted.status === 0) {
      const jio = draftFinancials(extracted.stdout.split('\f'), 'Jio-Platforms.pdf')
      assert.equal(jio.name, 'Jio Platforms Limited')
      assert.deepEqual(jio.dates, ['2025-03-31', '2026-03-31'])
      assert.equal(jio.rows[1].revenue, 146885)
      assert.equal(jio.rows[1].total_liab, 615594)
      assert.equal(jio.rows[1].borrowings, 51455 + 7562 + 99552 + 19326 + 6326 + 4962)
      assert.equal(jio.rows[1].net_block, 250992 + 188120 + 33797 + 6079)
      assert.equal(jio.rows[1].cwip, 14467 + 8611 + 6828)
      assert.equal(jio.rows[1].tax, 118 + 10182)
      assert.equal(jio.rows[1].pat, 30049)
      assert.equal(jio.rows[1].cfo, 77556)
      assert.equal(jio.rows[1].cfi, -43591)
      assert.equal(jio.rows[1].cff, -25419)
      assert.equal(jio.faceValue, 10)
      assert.deepEqual(jio.rows.map(r => r.dividend), [0, 0], 'official financing components reconcile exactly in both periods')
      assert.ok(jio.inferred.dividend.pages.length && jio.evidence.dividend.every(e => /Calculated/.test(e.quote)))
      console.log('OK: official Jio primary statements map to two review years with spectrum assets/debt and provenance')
    }
  }
  console.log('OK: conservative PDF candidates, date order, units, primary statement boundaries, nulls and source evidence')
} finally { rmSync(out, { recursive: true, force: true }) }
