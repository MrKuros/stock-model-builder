// Portfolio concentration checks (src/portfolio-checks.ts): one stock, one sector, the top three and the count.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-pf-checks-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/portfolio-checks.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { concentrationChecks: c } = createRequire(import.meta.url)(join(out, 'portfolio-checks.js'))
  const by = list => Object.fromEntries(list.map(x => [x.key, x]))

  // four holdings: TCS 40% (one stock and one sector over), top three 85%, fewer than 10; one has no sector
  let k = by(c([{ symbol: 'TCS', weight: 0.4 }, { symbol: 'INFY', weight: 0.3 }, { symbol: 'ITC', weight: 0.15 }, { symbol: 'X', weight: 0.15 }, { symbol: 'Y', weight: null }],
    [['Information Technology', 0.7, ['TCS', 'INFY']], ['FMCG', 0.15, ['ITC']], ['Not classified', 0.15, ['X']]]))
  assert.deepEqual([k.stock.over, k.sector.over, k.top3.over, k.holdings.over], [true, true, true, true])
  assert.match(k.stock.text, /TCS is 40\.0%, INFY is 30\.0% of value/)
  assert.match(k.sector.text, /Information Technology is 70\.0%.*Sector unknown for X \(15\.0%\)/)
  assert.match(k.holdings.text, /^4 holdings with a price: fewer than 10/)

  // twelve equal holdings in four sectors: nothing over
  const rows = Array.from({ length: 12 }, (_, i) => ({ symbol: `S${i}`, weight: 1 / 12 }))
  k = by(c(rows, [0, 1, 2, 3].map(j => [`Sector ${j}`, 0.25, rows.slice(j * 3, j * 3 + 3).map(r => r.symbol)])))
  assert.deepEqual([k.stock.over, k.sector.over, k.top3.over, k.holdings.over], [false, false, false, false])

  // the shared site has no sectors: that check says so instead of passing
  k = by(c([{ symbol: 'A', weight: 1 }], [['Not classified', 1, ['A']]]))
  assert.equal(k.sector.over, null)
  assert.match(k.sector.text, /not checked/)
  assert.match(k.top3.text, /^The only holding is 100\.0%/)
  assert.deepEqual(c([{ symbol: 'A', weight: null }], []), [], 'no prices: nothing to check')
  // 20.03% shows as 20.0%: not "above 20.0%"
  k = by(c([{ symbol: 'A', weight: 0.2003 }, { symbol: 'B', weight: 0.7997 }], []))
  assert.deepEqual(k.stock.text, 'B is 80.0% of value: above 20.0% in one stock.')
  console.log('portfolio checks ok')
} finally {
  rmSync(out, { recursive: true, force: true })
}
