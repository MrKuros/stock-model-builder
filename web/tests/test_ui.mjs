// Typed numbers (ui/field-value.ts) and signed changes (lib.signed): nothing out of range is ever committed, and a
// change that rounds to zero carries no sign.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'ui-field-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/ui/field-value.ts'), '--target', 'ES2020',
    '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const req = createRequire(import.meta.url)
  const { readField, showField, boundsText } = req(join(out, 'ui/field-value.js'))
  const { signed, seed } = req(join(out, 'lib.js'))
  // B1: an LBO fee of 25% against a 0–20% bound is refused with the fix, never committed
  assert.deepEqual(readField('25', '%', { min: 0, max: 0.2, nullable: true }), { error: 'Enter 0–20%' })
  assert.deepEqual(readField('2.5%', '%', { min: 0, max: 0.2 }), { value: 0.025 })
  assert.deepEqual(readField('', '%', { nullable: true }), { value: null })
  assert.deepEqual(readField('', '%', { min: 0, max: 0.2 }), { error: 'Enter 0–20%' })
  assert.deepEqual(readField('abc', 'x'), { error: 'Enter a number' })
  assert.deepEqual(readField('Rs. 1,600', 'Rs'), { value: 1600 })
  assert.deepEqual(readField('0', 'Rs'), { error: 'Enter a number above 0' })
  assert.deepEqual(readField('-50', 'cr', { signed: true }), { value: -50 })
  assert.deepEqual(readField('12x', 'x', { min: 1, max: 30 }), { value: 12 })
  assert.equal(boundsText('x', 1), 'Enter 1x or more')
  assert.equal(boundsText('%', -0.5, 1), 'Enter −50–100%')
  assert.equal(showField(0.125, '%'), '12.5')
  assert.equal(showField(0.07 + 1e-17, '%'), '7')
  assert.equal(showField(null, '%'), '')
  // B7: rounded before the sign is chosen
  assert.equal(signed(-0.0004, 'pct'), '0.0%')
  assert.equal(signed(0.021, 'pct'), '+2.1%')
  assert.equal(signed(-0.021, 'pp'), '−2.1 pp')
  assert.equal(signed(0.00124, 'bps'), '+12 bps')
  assert.equal(signed(-3.6, 'days'), '−4 days')
  assert.equal(signed(null, 'x'), '–')
  // bull and bear seeded from base stay inside the server's bounds (growth -99% would otherwise give a -102% bear)
  const s = seed({ growth: { start: -0.99, end: null }, ebitda_margin: { start: 0.995, end: 0.99 } })
  assert.equal(s.bear.growth.start, -1)
  assert.equal(s.bull.ebitda_margin.start, 1)
  console.log('OK: fields refuse out-of-range values with the fix; signed changes never print −0.0')
} finally { rmSync(out, { recursive: true, force: true }) }
