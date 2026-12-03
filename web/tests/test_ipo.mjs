// Offer documents (RHP, prospectus): the restated-statement finder, the issue facts and the statement reader on the
// restated columns (a part-year stub, then three financial years). Fixtures: trimmed pdftotext text of four real
// offer documents filed with SEBI (tests/fixtures/ipo), four companies, two layouts of column dates.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-ipo-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/pdf-financials.ts'), join(root, 'src/offer-document.ts'),
    '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const load = createRequire(import.meta.url)
  const { draftFinancials } = load(join(out, 'pdf-financials.js'))
  const { offerFacts, onlyPages, restatedPages } = load(join(out, 'offer-document.js'))
  const doc = name => {
    const f = JSON.parse(readFileSync(join(root, '..', 'tests', 'fixtures', 'ipo', `${name}.json`), 'utf8'))
    return Array.from({ length: f.pages }, (_, i) => f.text[String(i + 1)] ?? '')
  }
  const read = pages => draftFinancials(onlyPages(pages, offerFacts(pages).pages), 'offer.pdf')
  const near = (a, b) => assert.ok(Math.abs(a - b) < 0.01, `${a} != ${b}`)

  // Crystal Crop Protection: an RHP, consolidated, Rs million; a fresh issue and an offer for sale, price not yet fixed
  const crystal = doc('crystal'), cf = offerFacts(crystal)
  assert.deepEqual(cf.pages, [465, 466, 467, 468], 'the full restated statements, not the summary chapter (page 104)')
  assert.equal(cf.kind, 'RHP')
  assert.equal(cf.price, null, 'a pre-IPO placement price is not the offer price; the RHP leaves the price blank')
  assert.equal(cf.sharesBefore, 150116700)
  assert.equal(cf.sharesAfter, null, 'post-issue shares are [●] until the price is fixed')
  assert.equal(cf.faceValue, 10)
  near(cf.freshIssue, 3550.03e6)
  const c = read(crystal)
  assert.deepEqual(c.dates, ['2024-03-31', '2025-03-31', '2026-03-31'], 'three financial years; the June quarter stub is left out')
  assert.equal(c.unit, 'million'); assert.equal(c.basis, 'consolidated'); assert.equal(c.unsupportedReason, undefined)
  assert.deepEqual(c.rows.map(r => r.revenue), [22299.27, 26905.1, 31519.68])
  assert.deepEqual(c.rows.map(r => r.pat), [872.37, 1183.92, 1449.14], '"Profit for the period/ year"')
  near(c.rows[2].tax, 484.77) // current tax + earlier years + deferred
  assert.deepEqual(c.rows.map(r => r.total_assets), [25419.21, 35384.25, 39272.44])
  assert.deepEqual(c.rows.map(r => r.cfo), [3377.87, 3830.29, 2564.15])
  assert.deepEqual(c.rows.map(r => r.dividend), [94.32, 85.4, 136.39], '"Dividend paid during the year"')
  assert.ok(c.evidence.revenue.every(e => e.page === 466), 'evidence keeps the PDF page numbers')

  // Encube Ethicals: an RHP, offer for sale only (shares unchanged), two half-year stubs, dates printed on two lines
  const encube = doc('encube'), ef = offerFacts(encube)
  assert.equal(ef.kind, 'RHP')
  assert.equal(ef.sharesBefore, 304926240); assert.equal(ef.sharesAfter, 304926240); assert.equal(ef.freshIssue, null); assert.equal(ef.faceValue, 1)
  const e = read(encube)
  assert.deepEqual(e.dates, ['2024-03-31', '2025-03-31', '2026-03-31'], '"30th September" over "2026": both stubs left out')
  assert.equal(e.unit, 'million')
  assert.deepEqual(e.rows.map(r => r.revenue), [10859, 13448, 18487])
  assert.deepEqual(e.rows.map(r => r.pbt), [2081, 3342, 5902], '"Restated Profit before Tax"')
  assert.deepEqual(e.rows.map(r => r.pat), [1561, 2496, 4367])
  assert.deepEqual(e.rows.map(r => r.total_liab), [18718, 23001, 27921])

  // BLS Polymers: the final prospectus, standalone, Rs lakh: the issue price and the shares after the issue are printed
  const bls = doc('blsp'), bf = offerFacts(bls)
  assert.equal(bf.kind, 'Prospectus')
  assert.equal(bf.price, 150); assert.equal(bf.sharesBefore, 45031834); assert.equal(bf.sharesAfter, 62031834, '"6,20,31,834^": Indian grouping, footnote mark')
  const b = read(bls)
  assert.deepEqual(b.dates, ['2024-03-31', '2025-03-31', '2026-03-31']); assert.equal(b.unit, 'lakh')
  assert.deepEqual(b.rows.map(r => r.revenue), [29635.83, 32843.59, 34942.83])
  assert.deepEqual(b.rows.map(r => r.pat), [752.2, 2113.6, 2700.94])
  assert.deepEqual(b.rows.map(r => r.tax), [217.13, 713.45, 897.61])

  // Zetwerk: a prospectus; "Restated Consolidated Summary Statement of ..." under "Annexure I -", two stubs, a loss
  // "before tax from continuing operations", preference shares that convert at listing in equity, "Equity Shares comprising:"
  const zet = doc('zetwerk'), zf = offerFacts(zet)
  assert.equal(zf.kind, 'Prospectus'); assert.equal(zf.price, 151)
  assert.equal(zf.sharesBefore, 1506772659); assert.equal(zf.sharesAfter, 1694254778)
  const z = read(zet)
  assert.deepEqual(z.dates, ['2024-03-31', '2025-03-31', '2026-03-31'])
  assert.deepEqual(z.rows.map(r => r.revenue), [123643.72, 113318.56, 159133.23])
  assert.deepEqual(z.rows.map(r => r.pbt), [-7984.05, -2045.51, -9164.43])
  near(z.rows[2].reserves, 46584.75 - 159.61) // other equity + instruments entirely equity in nature
  assert.ok(z.warnings.some(w => /discontinued operations/.test(w)), 'the loss for the year includes discontinued operations: flagged')
  // A notes page quoting a statement's name is not a statement
  assert.deepEqual(restatedPages(['Zetwerk Limited\nAnnexure VI - Notes to the Restated Consolidated Summary Statements\n46 Taxes\nRestated Consolidated Summary Statement of Profit and Loss:']), [])

  // Only the summary chapter: used. No restated statements at all (an annual report): nothing.
  const summary = ['RED HERRING PROSPECTUS', 'SUMMARY OF RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS\n(₹ in million)\nRevenue from operations   10   20   30']
  assert.deepEqual(restatedPages(summary), [2])
  assert.deepEqual(restatedPages(['Consolidated Balance Sheet\nAs at 31 March 2026', 'in the Restated Consolidated Statement of Profit and Loss as income']), [])
  assert.equal(offerFacts(['Annual Report 2025-26']).kind, null)
  // A price band printed on the cover (an addendum announcing it)
  assert.deepEqual(offerFacts(['RED HERRING PROSPECTUS\nPRICE BAND: ₹ 100 TO ₹ 105 PER EQUITY SHARE OF FACE VALUE OF ₹ 10 EACH']).band, [100, 105])
  console.log('OK: offer documents: restated statements found and read (stub columns left out), issue price and post-issue shares by rules')
} finally { rmSync(out, { recursive: true, force: true }) }
