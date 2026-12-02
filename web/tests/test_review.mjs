// Compile the pure review helper with the project's existing TypeScript compiler.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-review-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/review.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { reviewItems } = createRequire(import.meta.url)(join(out, 'review.js'))
  const doc = { reviewed_at: null, proposals: [], note: { inputs_hash: 'current' } }
  const projection = { inputs_hash: 'current', tracking: {
    was: { recorded_at: '2026-05-01T10:00:00Z', new_years: ['FY2026'] }, records: [{ years: [{ year: 'FY2026', drivers: [{ label: 'NIM', hit: false }, { label: 'Credit cost', hit: true }] }] }],
  } }
  const before = JSON.stringify({ doc, projection })
  assert.deepEqual(reviewItems(doc, projection, []).map(r => r.id), ['new-results', 'misses'])
  assert.equal(reviewItems(doc, projection, [])[1].title, '1 forecast driver outside tolerance')
  assert.deepEqual(reviewItems({ ...doc, reviewed_at: '2026-05-02T10:00:00Z' }, projection, []), [], 'review acknowledges results without removing their history')
  assert.deepEqual(reviewItems({ ...doc, reviewed_at: 'invalid' }, projection, []).map(r => r.id), ['new-results', 'misses'])
  const guidance = [
    { id: 'g1', label: 'Revenue', year: 'FY2026', status: 'missed', recorded_at: '2026-05-01T10:00:00Z' },
    { id: 'g2', label: 'NIM', year: 'FY2027', status: 'pending', recorded_at: '2026-05-01T10:00:00Z' },
    { id: 'g3', label: 'Headcount', year: 'FY2026', status: 'unavailable', recorded_at: '2026-05-01T10:00:00Z' },
    { id: 'g4', label: 'PAT', year: 'FY2026', status: 'achieved', recorded_at: '2026-05-01T10:00:00Z' },
  ]
  const guidanceQueue = reviewItems(doc, null, guidance)
  assert.deepEqual(guidanceQueue.map(r => r.id), ['guidance', 'guidance-unknown'])
  assert.equal(guidanceQueue[0].title, '1 guidance item missed')
  assert.deepEqual(reviewItems({ ...doc, reviewed_at: '2026-05-02T10:00:00Z' }, null, guidance).map(r => r.id), ['guidance-unknown'])
  const oldGuidance = [{ ...guidance[0], recorded_at: '2026-04-01T10:00:00Z' }]
  const previouslyReviewed = { ...doc, reviewed_at: '2026-04-15T10:00:00Z' }
  assert.ok(reviewItems(previouslyReviewed, projection, oldGuidance).some(r => r.id === 'guidance'),
    'new results must surface previously pending guidance that is now missed, even if its source was reviewed earlier')
  assert.ok(!reviewItems({ ...doc, reviewed_at: '2026-05-02T10:00:00Z' }, projection, oldGuidance).some(r => r.id === 'guidance'),
    'reviewing after the results acknowledges the guidance miss')
  const proposals = { ...doc, proposals: [{ kind: 'assumption', status: 'proposed' }, { kind: 'mapping', status: 'rejected' }, { kind: 'ar_note', status: 'approved' }] }
  const proposalQueue = reviewItems(proposals, null, [])
  assert.equal(proposalQueue.length, 1)
  assert.equal(proposalQueue[0].title, '1 proposal awaiting a decision')
  assert.equal(proposalQueue[0].page, 'forecast')
  const stale = reviewItems({ ...doc, note: { inputs_hash: 'old' } }, projection, [])
  assert.equal(stale.filter(r => r.id === 'note').length, 1)
  assert.equal(stale.find(r => r.id === 'note').title, 'Research note is stale')
  assert.equal(reviewItems({ ...doc, note: null }, null, [])[0].title, 'Research note not written')
  assert.equal(reviewItems({ ...doc, note: null }, null, [], false)[0].title, 'Read the computed research facts', 'no drafting prompt without AI drafting')
  assert.equal(new Set(stale.map(r => r.id)).size, stale.length, 'one item per decision point')
  assert.equal(JSON.stringify({ doc, projection }), before, 'queue must not mutate model or projection')
  console.log('OK: results review queue, acknowledgments, guidance, proposals and stale notes')
} finally {
  rmSync(out, { recursive: true, force: true })
}
