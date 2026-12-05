// Attaching a listed document (web/src/attach.ts): the year it is attached as, and the shared site's download in
// parts put back together byte for byte.
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import ts from 'typescript'
const out = mkdtempSync(join(tmpdir(), 'stock-attach-'))
try {
  const source = readFileSync(new URL('../src/attach.ts', import.meta.url), 'utf8')
  writeFileSync(join(out, 'attach.cjs'), ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText)
  const { listedYear, fileName, downloadListed } = createRequire(import.meta.url)(join(out, 'attach.cjs'))

  const ar = 'https://nsearchives.nseindia.com/annual_reports/AR_32268_VIKASECO_2025_2026_A_4982562_04122026192542.pdf'
  assert.equal(listedYear({ url: ar, kind: 'annual' }), 'FY2026', 'an annual report: the year from its file name')
  assert.equal(listedYear({ url: ar, kind: 'annual', title: 'Annual report FY2025' }), 'FY2025', 'the list’s title wins')
  assert.equal(listedYear({ url: 'https://nsearchives.nseindia.in/annual_reports/AR_1_TCS_2024_2025_A_9.pdf', kind: 'annual' }), 'FY2025')
  assert.equal(listedYear({ url: 'https://nsearchives.nseindia.in/annual_reports/AR_1_X_2024_2026.pdf', kind: 'annual' }), null, 'not two years in a row')
  assert.equal(listedYear({ url: 'https://nsearchives.nseindia.in/corporate/TCS_1.pdf', kind: 'transcript', date: '2026-10-14' }), 'FY2027', 'a call: the year of its date')
  assert.equal(listedYear({ url: 'https://nsearchives.nseindia.in/corporate/TCS_1.pdf', kind: 'presentation', date: '2026-01-20' }), 'FY2026')
  assert.equal(fileName('https://www.bseindia.com/xml-data/corpfiling/AttachLive/Annual%20Report.pdf'), 'Annual Report.pdf')
  assert.equal(fileName('https://x/bad%E0%A4.pdf'), 'bad%E0%A4.pdf', 'a broken escape is kept as it is')

  // the shared site: parts of at most 4 MB (here 3 bytes) asked for in turn, put together into one File
  const whole = new TextEncoder().encode('%PDF-1.4 tiny')
  const asked = [], said = []
  globalThis.fetch = async (path, init) => {
    const { url, part } = JSON.parse(init.body)
    asked.push([path, url, part])
    const piece = whole.slice(part * 3, part * 3 + 3)
    return new Response(piece, { status: 200, headers: { 'X-File-Size': String(whole.length) } })
  }
  const file = await downloadListed(ar, m => said.push(m))
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), whole, 'the same bytes, in order')
  assert.equal(file.name, 'AR_32268_VIKASECO_2025_2026_A_4982562_04122026192542.pdf')
  assert.equal(asked.length, Math.ceil(whole.length / 3))
  assert.deepEqual(asked.map(a => a[2]), [0, 1, 2, 3, 4], 'each part once, in order')
  assert.ok(asked.every(a => a[0] === '/api/report/part' && a[1] === ar))
  assert.match(said.at(-1), /0\.0 of 0\.0 MB/)

  // a refusal comes back in the server's words; an empty part stops instead of looping
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: 'Only a PDF on NSE’s archive…' }), { status: 422 })
  await assert.rejects(downloadListed(ar), /Only a PDF on NSE/)
  globalThis.fetch = async () => new Response(new Uint8Array(0), { status: 200, headers: { 'X-File-Size': '10' } })
  await assert.rejects(downloadListed(ar), /empty or incomplete/)
  console.log('attach: ok')
} finally { rmSync(out, { recursive: true, force: true }) }
