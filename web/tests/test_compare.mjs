// Compare companies (src/compare.ts): the rows each mix of companies gets (lenders and others apart, only common rows
// when mixed), the best value per row by its better direction, the address's picks, peers found in the library,
// the chart series and the CSV for Excel.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-compare-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/compare.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const C = createRequire(import.meta.url)(join(out, 'compare.js'))

  const years = ['FY2015', 'FY2016', 'FY2017', 'FY2018', 'FY2019', 'FY2020', 'FY2021', 'FY2022', 'FY2023', 'FY2024', 'FY2025']
  const k = v => years.map(() => v)
  const grow = (a, g) => years.map((_, i) => a * (1 + g) ** i)
  const co = (id, lines, extra = {}) => ({ id: `${id}/2026-12-01`, company: `${id} Ltd`, saved_at: '2026-12-01T10:00:00', price: 100, mcap: 1000, flags: 2,
    values: { bear: 80, base: 120, bull: 150 }, multiples: { pe: 20, ev_ebitda: 12, pb: 3 }, lender: false,
    quality: { piotroski: { score: 6, tested: 8 }, altman: { z: 3.1, zone: 'safe', model: 'Z (manufacturer)' } },
    history: { years, lines: { share_cap: k(10), reserves: k(90), borrowings: k(50), lease: k(0), cash: k(20), investments: k(10), pbt: k(30), interest: k(5),
      receivables: k(20), inventory: k(10), payables: k(10), dividend: k(20), ...lines } }, ...extra })
  const A = co('alpha', { revenue: grow(100, 0.2), pat: grow(10, 0.2), ebitda: grow(20, 0.2), cfo: grow(9, 0.2), roce: k(0.22), nd_ebitda: k(0.5) }, { symbol: 'ALPHA' })
  const B = co('beta', { revenue: grow(200, 0.1), pat: grow(10, 0.1), ebitda: grow(30, 0.1), cfo: grow(12, 0.1), roce: k(0.15), nd_ebitda: k(1.5), interest: k(30) },
    { price: 50, mcap: 500, multiples: { pe: 15, ev_ebitda: 9, pb: 2 }, flags: 0, quality: { piotroski: { score: 8, tested: 9 }, altman: { z: 1.2, zone: 'distress', model: "Z'' (non-manufacturer)" } } })
  const bank = (id, nim) => co(id, { revenue: grow(100, 0.1), pat: grow(15, 0.1), ebitda: k(null), roce: k(null), nd_ebitda: k(null),
    nii: years.map((_, i) => nim * 1000 * (1.1 ** i)), total_assets: years.map((_, i) => 1000 * (1.1 ** i)), gnpa_pct: k(0.02), cet1: k(0.16) },
    { lender: true, quality: null, multiples: { pe: 12, ev_ebitda: null, pb: 1.8 } })
  const H = bank('hdfc', 0.04), I = bank('icici', 0.045)

  // ---- rows per mix ----
  const keys = cos => C.rowsFor(cos).rows.map(r => r.key)
  assert.ok(keys([A, B]).includes('ev_ebitda') && keys([A, B]).includes('roce') && !keys([A, B]).includes('nim'), 'companies: their own rows, no lender rows')
  assert.ok(keys([H, I]).includes('nim') && keys([H, I]).includes('gnpa') && keys([H, I]).includes('pb') && !keys([H, I]).includes('ebitda_margin'), 'lenders: NIM, GNPA, P/B; no EBITDA')
  const mix = C.rowsFor([A, H])
  assert.equal(mix.mixed, true)
  assert.ok(mix.rows.every(r => r.kind === 'all'), 'a lender with another company: only the common rows')
  assert.ok(!keys([A, H]).includes('nim') && !keys([A, H]).includes('roce') && keys([A, H]).includes('pe') && keys([A, H]).includes('roe'))

  // ---- values ----
  const row = key => C.ROWS.find(r => r.key === key)
  const val = (key, c) => row(key).of(c)
  assert.ok(Math.abs(val('rev_cagr5', A) - 0.2) < 1e-9 && Math.abs(val('rev_cagr10', B) - 0.1) < 1e-9, '5 and 10-year CAGR')
  assert.ok(Math.abs(val('rev_growth', A) - 0.2) < 1e-9, 'latest year growth')
  assert.ok(Math.abs(val('div_yield', A) - 0.02) < 1e-12, 'dividends paid ÷ market cap')
  assert.ok(Math.abs(val('payout', A) - 20 / A.history.lines.pat.at(-1)) < 1e-12, 'dividends ÷ PAT')
  assert.equal(val('dps_cagr5', A), null, 'no share count: no DPS')
  assert.ok(Math.abs(val('dps_cagr5', co('d', { pat: k(100), dividend: grow(10, 0.08), shares: k(5) })) - 0.08) < 1e-12, 'DPS CAGR on today’s share count')
  assert.equal(val('div_streak', A), 11)
  assert.equal(val('div_streak', co('cut', { pat: k(100), dividend: [...k(5).slice(1), 0] })), 0, 'no dividend last year: the run is broken')
  assert.equal(val('int_cover', A), 7, '(PBT + interest) ÷ interest')
  const wc = val('wc_days', A)
  assert.ok(Math.abs(wc - 20 / A.history.lines.revenue.at(-1) * 365) < 1e-9, 'receivables + inventory − payables, in days of revenue')
  assert.equal(val('wc_days', co('nopay', { revenue: k(100), payables: k(null) })), null, 'no payables: no working-capital days, never a guess')
  const avgA = (1000 * 1.1 ** 10 + 1000 * 1.1 ** 9) / 2
  assert.ok(Math.abs(val('nim', I) - 0.045 * 1000 * 1.1 ** 10 / avgA) < 1e-12, 'NIM: NII on average total assets')
  assert.ok(Math.abs(val('roa', H) - H.history.lines.pat.at(-1) / avgA) < 1e-12, 'RoA: PAT on average total assets')
  assert.equal(val('gnpa', H), 0.02)
  assert.equal(val('piotroski', B), 8)
  assert.equal(val('fv_base', A), 120)

  // ---- best per row, by the better direction ----
  assert.deepEqual([...C.best(row('pe'), [A, B])], [1], 'P/E: lower is cheaper')
  assert.deepEqual([...C.best(row('rev_cagr5'), [A, B])], [0], 'growth: higher is better')
  assert.deepEqual([...C.best(row('flags'), [A, B])], [1], 'fewer warning signs')
  assert.deepEqual([...C.best(row('cmp'), [A, B])], [], 'a price has no better direction')
  assert.deepEqual([...C.best(row('altman'), [A, B])], [], "Altman's Z and Z'' are on different scales: not ranked")
  assert.deepEqual([...C.best(row('altman'), [A, { ...B, quality: { ...B.quality, altman: { ...A.quality.altman, z: 5 } } }])], [1])
  assert.deepEqual([...C.best(row('roe'), [A, { ...A, id: 'twin/2026-12-01' }])], [0, 1], 'ties both count')
  assert.deepEqual([...C.best(row('ev_ebitda'), [A, { ...B, multiples: { pe: 15, ev_ebitda: null, pb: 2 } }])], [], 'one value: nothing to compare')
  assert.deepEqual([...C.best(row('nim'), [H, I])], [1])

  // ---- shareholding: the snapshot kept with each model ----
  const held = (promoter, change, pledge) => ({ latest: { date: '2026-09-30', promoter, fpi: 10, dii: 12.5, mf: 6, retail: 5, pledge }, previous: null,
    year_ago: null, change: { promoter: change, fpi: null, dii: null, mf: null, retail: null, pledge: null }, source: null, read_at: '2026-11-01T10:00:00' })
  const HA = { ...A, holding: held(72, 1.5, 0) }, HB = { ...B, holding: held(55, -2, 18) }
  assert.ok(['promoter', 'promoter_chg', 'pledge', 'fpi', 'dii'].every(k => keys([A, B]).includes(k) && keys([H, I]).includes(k) && keys([A, H]).includes(k)), 'for every kind of company')
  assert.equal(val('promoter', HA), 0.72)
  assert.equal(val('promoter_chg', HB), -0.02, 'percentage points as a fraction')
  assert.equal(val('dii', HA), 0.125)
  assert.equal(val('pledge', A), null, 'not read yet: no value, never 0')
  assert.deepEqual([...C.best(row('pledge'), [HA, HB])], [0], 'less pledged is safer')
  assert.deepEqual([...C.best(row('promoter_chg'), [HA, HB])], [0], 'promoters adding is better')
  assert.deepEqual([...C.best(row('promoter'), [HA, HB])], [], 'a stake has no better direction')
  assert.ok(C.toCsv([HA, HB], ['A', 'B']).includes('Shareholding,Change in promoter stake over a year,pp,↑ more,1.5,-2'), 'pp in the CSV as 1.5')

  // ---- the address and the library ----
  assert.deepEqual(C.slugsOf('?c=tcs,infosys,tcs,../x,a,b,c,d'), ['tcs', 'infosys', 'a', 'b', 'c'], 'each once, nothing odd, at most five')
  assert.deepEqual(C.slugsOf(''), [])
  assert.equal(C.compareHref(['tcs', 'infosys']), '/compare?c=tcs,infosys')
  assert.equal(C.compareHref([]), '/compare')
  const old = { ...A, id: 'alpha/2026-11-01', saved_at: '2026-11-01T10:00:00', price: 1 }
  assert.deepEqual(C.picked([old, A, B], ['beta', 'gone', 'alpha']).map(r => r.id), ['beta/2026-12-01', 'alpha/2026-12-01'], 'latest version, in the order picked')
  const named = { ...B, company: 'Gamma Industries Ltd', id: 'gamma/2026-12-01' }
  assert.deepEqual(C.peerSlugs([A, B, named, { ...H, symbol: 'HDFCBANK' }], 'beta', ['ALPHA.NS', 'HDFCBANK', 'NOTHERE', 'UPLOAD-1', 'Gamma Industries Ltd']),
    ['beta', 'alpha', 'gamma', 'hdfc'], 'by NSE symbol, Yahoo ticker or name; peers not in the library are left out')

  // ---- charts ----
  const rev = C.series([A, co('short', { revenue: [null, null, null, null, null, null, null, 1, 2, 3, 4] })], C.revenueAt)
  assert.equal(rev.years.length, 10, 'the last ten years')
  assert.equal(rev.years[0], 'FY2016')
  assert.deepEqual(rev.values[1].slice(0, 6), [null, null, null, null, null, null], 'a company with fewer years: gaps')
  assert.ok(Math.abs(C.marginAt(A, 3) - 0.2) < 1e-12)
  assert.deepEqual(C.indexed([null, 50, 100]), [null, 100, 200], 'first value = 100')

  // ---- CSV for Excel ----
  const csv = C.toCsv([A, B], ['Alpha', 'Beta, "B"'])
  const lines = csv.trim().split('\r\n')
  assert.equal(lines[0], 'Group,Measure,Unit,Better,Alpha,"Beta, ""B"""', 'quoted where needed')
  assert.ok(lines.includes('Valuation,P/E,times,↓ cheaper,20,15'))
  assert.ok(lines.includes('Valuation,Dividend yield,%,↑ higher,2,4'), 'percent as 2 for 2%')
  assert.equal(lines.length, 1 + C.rowsFor([A, B]).rows.length)
  // chart line tags: the first word, else initials where two names share it, else numbered
  assert.deepEqual(C.chartTags(['Infosys', 'Tata Motors', 'Tata Steel']), ['Infosys', 'TM', 'TS'])
  assert.deepEqual(C.chartTags(['Test Industries', 'Test Bank']), ['TI', 'TB'])
  assert.deepEqual(C.chartTags(['Tata Steel', 'Tata Sons']), ['TS 1', 'TS 2'])

  // ---- a tag's, list's or index's companies picked: the first five, A to Z, said in a line ----
  const six = ['a', 'b', 'c', 'd', 'e', 'f'].map(s => ({ id: `${s}/2026-12-01` }))
  assert.deepEqual(C.groupPicks(six, new Set(['f', 'b', 'x']), 'Nifty 50'), { slugs: ['b', 'f'], note: 'Nifty 50: its 2 companies.' })
  const all6 = C.groupPicks(six, new Set(six.map(r => r.id.split('/')[0])), '“Core”')
  assert.deepEqual(all6.slugs, ['a', 'b', 'c', 'd', 'e'])
  assert.equal(all6.note, '“Core”: the first five of its 6 companies, A to Z.')
  assert.equal(C.groupPicks(six, new Set(['a']), 'Nifty IT').note, 'Nifty IT: one company in your library; add more to compare.')
  assert.equal(C.groupPicks(six, new Set(), 'Nifty IT').note, 'Nifty IT: no company in your library; add more to compare.')
  console.log('compare: ok')
} finally {
  rmSync(out, { recursive: true, force: true })
}
