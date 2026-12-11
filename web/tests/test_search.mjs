// Search filings in the browser (src/search.ts): the local app's rules (backend/ai.py, backend/search.py) on the same
// trimmed real pages as tests/test_search.py, with the same ranking, scores, counts and passages.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-search-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/search.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const S = createRequire(import.meta.url)(join(out, 'search.js'))

  assert.deepEqual(S.pageWords('Lithium-ion batteries and M&A, the margins 2019-20'),
    ['lithium-ion', 'lithium', 'ion', 'batterie', 'm&a', 'margin', '2019-20', '2019', '20'], 'as backend/ai.py terms()')
  assert.deepEqual(S.terms('Which of my companies mention capex?'), ['capex', 'expenditure'], 'asking words out, synonyms in')

  const fixture = id => JSON.parse(readFileSync(join(root, '..', 'tests', 'fixtures', 'search', `${id}.json`), 'utf8'))
  const doc = (slug, company, id, year, kind) => { const f = fixture(id); return { slug, company, report: { id, file: f.file, year, kind }, texts: f.pages, pages: f.pages.map(S.count) } }
  const docs = [doc('asian-paints-limited', 'Asian Paints Limited', '357b79998b42', 'FY2027', 'transcript'),
    doc('tata-consumer-products-limited', 'Tata Consumer Products Limited', 'b691dc8ba3ea', 'FY2027', 'transcript'),
    doc('maruti-suzuki-india-limited', 'Maruti Suzuki India Limited', '24bd0cf779f9', 'FY2026', 'annual'),
    doc('tata-consultancy-services-limited', 'Tata Consultancy Services Limited', '7a01b31bb5ce', 'FY2027', 'transcript')]

  const r = S.rank(docs, 'Which of my companies mention price increases?')
  assert.deepEqual(r.hits.map(h => [h.slug.slice(0, 6), h.page, h.score, h.all]), [['asian-', 1, 2.58, true], ['asian-', 2, 2.558, true],
    ['tata-c', 1, 1.652, true], ['tata-c', 2, 1.244, true], ['maruti', 1, 1.251, true], ['maruti', 2, 0.608, false]], 'tests/test_search.py: the same pages and scores')
  assert.deepEqual(r.every, { 'asian-paints-limited': 2, 'tata-consumer-products-limited': 2, 'maruti-suzuki-india-limited': 1 })
  assert.equal(r.hits[0].snippet, 'lower base. Overall, it has grown at a very good pitch overall, to some extent aided by some of the price increases as well, possibly a weighted price increase of about 6.8% or so of what is captured in it. Overall, 9|', 'ai.snippet')
  assert.deepEqual(S.rank(docs, 'lithium').hits.map(h => [h.slug.slice(0, 6), h.page]), [['maruti', 3], ['maruti', 2]], 'lithium-ion counts as lithium')
  assert.deepEqual(S.rank(docs, 'the and of').hits, [])

  const cap = S.rank(docs.flatMap(d => [d, { ...d, report: { ...d.report, id: d.report.id + 'x' } }]), 'price increase') // each document twice: 4 matching pages a company
  assert.equal(cap.matches['asian-paints-limited'], 4)
  assert.equal(cap.hits.filter(h => h.slug === 'asian-paints-limited').length, S.PER_COMPANY, 'at most three pages a company; the count says 4')
  assert.deepEqual([...new Set(cap.hits.map(h => h.slug))], ['asian-paints-limited', 'tata-consumer-products-limited', 'maruti-suzuki-india-limited'], 'a company’s pages stay together')

  assert.deepEqual(S.picks([...'aaabbc'].map((slug, n) => ({ slug, n })), 4).map(x => x.n), [0, 3, 5, 1], 'each company’s best page first')
  assert.deepEqual(S.marks('Price increases of 7%, priced in.', S.terms('price increase')),
    [{ text: 'Price', hit: true }, { text: ' ', hit: false }, { text: 'increases', hit: true }, { text: ' of 7%, priced in.', hit: false }],
    'the words searched for are marked, not other words')
  assert.equal(S.marks('1. \u0007Capital expenditure', ['expenditure']).map(m => m.text).join(''), '1. Capital expenditure', 'a PDF bell character is dropped')
  console.log('search ok')
} finally { rmSync(out, { recursive: true, force: true }) }
