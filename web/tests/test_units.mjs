// A US company's labels (units.ts usdText, mirroring backend sec.usd_text) and fiscal quarters (lib.qfy with fyEnd).
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(root, 'node_modules', '.test-units-')) // inside web/, so units.js finds react
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/units.ts'), join(root, 'src/lib.ts'),
    '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const req = createRequire(import.meta.url)
  const { usdText } = req(join(out, 'units.js'))
  const { qfy, fyEnd } = req(join(out, 'lib.js'))
  assert.equal(usdText('Rs 1,64,177 cr of revenue (Rs crore); CMP Rs 2,345.50'), '$164,177 m of revenue ($ million); CMP $2,345.50')
  assert.equal(usdText('CMP Rs '), 'CMP $', 'the number is the next text node: no gap left before it')
  assert.equal(usdText('Shares: Crore · Rs/sh · ₹12 cr · INR'), 'Shares: Million · $/sh · $12 m · USD')
  assert.equal(usdText('Net debt / EBITDA 2.1x; 12,345 shares; across the market'), 'Net debt / EBITDA 2.1x; 12,345 shares; across the market', 'nothing else moves')
  assert.equal(usdText(usdText('Rs 1,23,45,678 cr')), '$12,345,678 m', 'a fixed point: rewriting twice changes nothing')
  // Indian companies: April–March years, as before
  assert.equal(fyEnd.month, 2)
  assert.equal(qfy('2026-09-30'), 'Q2 FY27')
  assert.equal(qfy('2027-03-31'), 'Q4 FY27')
  assert.equal(qfy('2026-12-31'), 'Q3 FY27')
  // Apple: the year ends in September, so Dec 2025 is Q1 FY26; Walmart: January, so Oct 2026 is Q3 FY27
  fyEnd.month = 8
  assert.equal(qfy('2025-12-31'), 'Q1 FY26')
  assert.equal(qfy('2026-09-30'), 'Q4 FY26')
  fyEnd.month = 0
  assert.equal(qfy('2026-10-31'), 'Q3 FY27')
  assert.equal(qfy('2027-01-31'), 'Q4 FY27')
  console.log('units ok')
} finally {
  rmSync(out, { recursive: true, force: true })
}
