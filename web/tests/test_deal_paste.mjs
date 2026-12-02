// Pasted precedent deals: the server's limits (server.Precedent) are applied, so a paste never stops the model.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'deal-paste-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/deal-paste.ts'), '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { parsePasted } = createRequire(import.meta.url)(join(out, 'deal-paste.js'))
  const rows = parsePasted('Deal (acquirer / target)\tDate\tEV\nA / B\t15 March 2024 (announced)\t5000\t0.51\t2500\t500\t25%\tpress\nC / D, 2024, -5, 51, 0, 400, 1500, x\nE / F, 2023, 900, 100%, 700, , 30, filing')
  assert.equal(rows.length, 3, 'the header row is skipped')
  assert.equal(rows[0].date.length, 20, 'dates are cut to 20 characters')
  assert.equal(rows[0].stake, 0.51, '0.51 without % is a fraction, not 0.51%')
  assert.equal(rows[0].premium, 0.25)
  assert.equal(rows[1].ev, null, 'a negative EV is left blank')
  assert.equal(rows[1].revenue, null, 'zero revenue is left blank')
  assert.equal(rows[1].stake, 0.51, '51 is 51%')
  assert.equal(rows[1].premium, null, 'a premium above 1000% is left blank')
  assert.equal(rows[2].stake, 1)
  assert.equal(rows[2].premium, 0.3)
  assert.equal(rows[2].ebitda, null)
  console.log('OK: pasted deals: header skipped, shares read as % or fractions, server limits applied')
} finally { rmSync(out, { recursive: true, force: true }) }
