// No runtime dependencies: compile the pure helper with the project's TypeScript compiler.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-kpis-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/kpis.ts'),
    '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { kpiHistory } = createRequire(import.meta.url)(join(out, 'kpis.js'))
  const metric = (amount, label = 'Headcount', unit = 'employees') => ({ label, amount, unit, page: 12, quote: `Reported ${amount} ${unit}.` })
  const note = (year, rows) => ({ [`ar:kpis:${year}`]: { year, file: `${year}.pdf`, rows } })
  const find = (rows, year, label = 'Headcount') => rows.find(r => r.year === year && r.label === label)
  const notes = { ...note('FY2023', [metric(100)]), ...note('FY2024', [metric(125)]), ...note('FY2025', [metric(150)]) }
  const before = JSON.stringify(notes)
  const rows = kpiHistory(notes)
  assert.deepEqual(rows.map(r => r.year), ['FY2025', 'FY2024', 'FY2023'])
  assert.equal(find(rows, 'FY2025').change, 25)
  assert.equal(find(rows, 'FY2025').growth, 0.2)
  assert.equal(find(rows, 'FY2024').change, 25)
  assert.equal(find(rows, 'FY2023').change, null)
  assert.equal(rows[0].file, 'FY2025.pdf')
  assert.equal(rows[0].page, 12)
  assert.equal(rows[0].quote, 'Reported 150 employees.')
  assert.equal(JSON.stringify(notes), before, 'history must not mutate saved notes')
  assert.deepEqual(kpiHistory(Object.fromEntries(Object.entries(notes).reverse())), rows, 'independent of note insertion order')
  assert.equal(find(kpiHistory({ ...note('FY2023', [metric(100)]), ...note('FY2025', [metric(150)]) }), 'FY2025').change, null, 'no comparison across a missing year')
  for (const changed of [metric(150, 'Employees'), metric(150, 'Headcount', 'people'), metric(150, 'headcount')]) {
    assert.equal(find(kpiHistory({ ...note('FY2024', [metric(100)]), ...note('FY2025', [changed]) }), 'FY2025', changed.label).change, null, 'no aliases or unit conversion')
  }
  for (const duplicateYear of ['FY2024', 'FY2025']) {
    const result = kpiHistory({ ...notes, ...note(duplicateYear, [metric(125), metric(125)]) })
    assert.equal(result.length, 4, 'duplicates remain separate')
    assert.equal(find(result, 'FY2025').change, null, 'duplicate current or prior year blocks comparison')
  }
  for (const amount of [null, undefined, NaN, Infinity, -Infinity, '125']) {
    const result = kpiHistory({ ...note('FY2024', [metric(amount)]), ...note('FY2025', [metric(150)]) })
    assert.equal(find(result, 'FY2024').amount, null)
    assert.equal(find(result, 'FY2025').change, null)
  }
  const zero = kpiHistory({ ...note('FY2024', [metric(0)]), ...note('FY2025', [metric(10)]) })
  assert.equal(find(zero, 'FY2025').change, 10)
  assert.equal(find(zero, 'FY2025').growth, null, 'no infinite percentage change from zero')
  const negative = kpiHistory({ ...note('FY2024', [metric(-10)]), ...note('FY2025', [metric(10)]) })
  assert.equal(find(negative, 'FY2025').growth, null, 'no misleading percentage from a negative base')
  const rates = kpiHistory({ ...note('FY2024', [metric(12.5, 'Attrition', '%')]), ...note('FY2025', [metric(10, 'Attrition', '%')]) })
  assert.equal(find(rates, 'FY2025', 'Attrition').change, -2.5, 'percentage observations retain percentage-point change')
  const mismatched = kpiHistory({ 'ar:kpis:FY2022': { year: 'FY2023', rows: [metric(100)] }, ...note('FY2024', [metric(125)]) })
  assert.equal(find(mismatched, 'FY2024').change, null)
  assert.equal(kpiHistory(note('FY2024 Dec', [metric(150)]))[0].change, null)
  assert.deepEqual(kpiHistory({ other: {}, 'ar:kpis:FY2024': null, 'ar:kpis:FY2025': { rows: [null, 5] } }), [])
  assert.equal(kpiHistory(note('FY2025', [{ amount: 10, page: -2, quote: false }]))[0].page, null)
  const tinyBase = kpiHistory({ ...note('FY2024', [metric(1)]), ...note('FY2025', [metric(1e308)]) })
  assert.equal(find(tinyBase, 'FY2025').growth, null, 'percentage display cannot overflow')
  const missingUnit = kpiHistory({ ...note('FY2024', [metric(10, 'Headcount', '')]), ...note('FY2025', [metric(20, 'Headcount', '')]) })
  assert.equal(find(missingUnit, 'FY2025').change, null)
  const overflow = kpiHistory({ ...note('FY2024', [metric(-1e308)]), ...note('FY2025', [metric(1e308)]) })
  assert.equal(find(overflow, 'FY2025').change, null)
  console.log('OK: KPI history, strict comparisons, duplicate and invalid-data handling, provenance')
} finally {
  rmSync(out, { recursive: true, force: true })
}
