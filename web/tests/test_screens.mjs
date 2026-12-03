// Screens and the sector scorecard (src/screens.ts): metrics from the reported lines, operators, CAGR and every-year
// growth windows, AND / OR groups, a chosen year, ready-made screens and ranking.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-screens-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/screens.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const S = createRequire(import.meta.url)(join(out, 'screens.js'))

  const years = ['FY2019', 'FY2020', 'FY2021', 'FY2022', 'FY2023', 'FY2024']
  const co = (id, lines, extra = {}) => ({ id: `${id}/2026-12-01`, company: id, saved_at: '2026-12-01T10:00:00', price: 100,
    values: { bear: 80, base: 120, bull: 150 }, multiples: { pe: 20, ev_ebitda: 12, pb: 3 }, industry: 'IT - Software', sector: 'Information Technology',
    history: { years, lines: { share_cap: years.map(() => 10), reserves: years.map(() => 90), borrowings: years.map(() => 50), lease: years.map(() => 0),
      cash: years.map(() => 20), investments: years.map(() => 10), ...lines } }, ...extra })
  // a compounder: revenue x2 in 5 years (14.9% CAGR) ... make it 20%: 100 -> 248.83
  const grow = (a, g) => years.map((_, i) => a * (1 + g) ** i)
  const A = co('alpha', { revenue: grow(100, 0.2), pat: grow(10, 0.2), ebitda: grow(20, 0.2), cfo: grow(9, 0.2), roce: years.map(() => 0.22), nd_ebitda: years.map(() => 0.5) })
  const B = co('beta', { revenue: [100, 110, 105, 120, 130, 140], pat: [5, 6, 4, -2, -1, 3], ebitda: [10, 11, 9, 8, 9, 20], cfo: [1, 1, 1, 1, 1, 1], roce: years.map(() => 0.08), nd_ebitda: years.map(() => 2.5) },
    { price: 70, multiples: { pe: -5, ev_ebitda: 30, pb: 1 } })
  const C = co('gamma', { revenue: grow(100, 0.1), pat: grow(10, 0.1), ebitda: grow(15, 0.1), cfo: grow(10, 0.1), roce: years.map(() => 0.18), nd_ebitda: years.map(() => -0.4),
    borrowings: years.map(() => 0) }, { multiples: { pe: 15, ev_ebitda: 9, pb: 2 } })
  const bank = co('bank', { revenue: grow(100, 0.15), pat: grow(10, 0.15), ebitda: years.map(() => null), roce: years.map(() => null) }, { lender: true, industry: 'Banks' })
  const old = { ...A, id: 'alpha/2026-01-01', saved_at: '2026-01-01T10:00:00', price: 1 } // an older version of alpha: never screened
  const rows = [A, B, C, bank, old]

  // metrics: CAGR, every-year growth, cumulative CFO/PAT, D/E, net cash, margins, upside; lenders get no EBITDA ratios
  assert.ok(Math.abs(S.valueOf(A, 'rev_cagr', null, 5) - 0.2) < 1e-12)
  assert.ok(Math.abs(S.valueOf(A, 'rev_cagr', null, 3) - 0.2) < 1e-12)
  assert.equal(S.valueOf(A, 'rev_cagr', null, 10), null, 'ten years asked, six reported: no CAGR')
  assert.equal(S.valueOf(B, 'pat_cagr', null, 2), null, 'a loss at the start: no CAGR')
  assert.equal(S.valueOf(A, 'rev_up', null, 5), 5)
  assert.equal(S.valueOf(B, 'rev_up', null, 5), 4)
  assert.ok(Math.abs(S.valueOf(A, 'cfo_pat', null, 5) - 0.9) < 1e-12)
  assert.equal(S.valueOf(B, 'cfo_pat', null, 5), 5 / 10)
  assert.equal(S.valueOf(A, 'de', null), 0.5)
  assert.equal(S.valueOf(C, 'net_cash', null), 30)
  assert.equal(S.valueOf(B, 'ebitda_margin', null), 20 / 140)
  assert.ok(Math.abs(S.valueOf(B, 'ebitda_margin_chg', null, 1) - (20 / 140 - 9 / 130)) < 1e-12)
  assert.ok(Math.abs(S.valueOf(A, 'upside', null) - 0.2) < 1e-12)
  assert.equal(S.valueOf(B, 'upside_bear', null), 80 / 70 - 1)
  assert.equal(S.valueOf(B, 'pe', null), null, 'a negative P/E is not meaningful')
  assert.equal(S.valueOf(bank, 'ebitda_margin', null), null)
  assert.equal(S.valueOf(bank, 'net_cash', null), null, 'a lender has no net debt')
  assert.ok(Math.abs(S.valueOf(bank, 'roe', null) - 10 * 1.15 ** 5 / 100) < 1e-12, 'a lender’s ROE from PAT on net worth')
  assert.equal(S.valueOf(A, 'pledge', null), null, 'shareholding not read: no value')
  // a chosen year: that year for every company; one it didn't report has no value
  assert.equal(S.valueOf(B, 'pat', 'FY2022'), -2)
  assert.equal(S.valueOf(B, 'pat', 'FY2015'), null)
  assert.equal(S.valueOf(B, 'pe', 'FY2022'), null, 'valuation is at CMP whatever the year')
  assert.equal(S.valueOf(C, 'pe', 'FY2022'), 15)

  // operators, in the page's units (15 = 15%)
  assert.equal(S.test(0.2, { metric: 'roce', op: '>', value: 15 }), true)
  assert.equal(S.test(0.15, { metric: 'roce', op: '>', value: 15 }), false)
  assert.equal(S.test(0.15, { metric: 'roce', op: '>=', value: 15 }), true)
  assert.equal(S.test(0.5, { metric: 'de', op: '<', value: 0.5 }), false)
  assert.equal(S.test(0.5, { metric: 'de', op: '<=', value: 0.5 }), true)
  assert.equal(S.test(null, { metric: 'de', op: '<', value: 1 }), false, 'no value never passes')

  const screen = (groups, join = 'and', year = null) => ({ id: 't', name: 't', join, year, groups })
  const names = hits => hits.filter(h => h.pass).map(h => h.row.company).sort()
  // the newest version of each company only
  assert.equal(S.run(screen([]), rows).length, 4)
  assert.deepEqual(names(S.run(screen([]), rows)), ['alpha', 'bank', 'beta', 'gamma'], 'no conditions: every company')
  // AND inside a group; the columns carry each value
  const comp = S.run(S.PRESETS[0], rows)
  assert.deepEqual(names(comp), ['alpha'], 'consistent compounders')
  assert.ok(Math.abs(comp.find(h => h.row.company === 'alpha').values['rev_cagr:5'] - 0.2) < 1e-12)
  assert.equal(comp.find(h => h.row.company === 'bank').missing, true, 'a bank has no ROCE: missing, so it fails')
  // OR across groups: a turnaround by profit or by margin
  assert.deepEqual(names(S.run(S.PRESETS[1], rows)), ['beta'])
  assert.deepEqual(names(S.run(S.PRESETS[1], rows.map(r => r === B ? co('beta', { ...B.history.lines, pat: [5, 6, 4, -2, 1, 3] }) : r))), ['beta'], 'margin up 5 pp is enough')
  assert.deepEqual(names(S.run({ ...S.PRESETS[1], year: 'FY2023' }, rows)), [], 'in FY2023 beta was still in a loss')
  // OR inside a group, AND across groups
  assert.deepEqual(names(S.run(screen([{ join: 'or', conditions: [{ metric: 'roce', op: '>', value: 20 }, { metric: 'nd_ebitda', op: '<', value: 0 }] },
    { join: 'and', conditions: [{ metric: 'rev_up', op: '>=', value: 5, years: 5 }] }]), rows)), ['alpha', 'gamma'])
  assert.deepEqual(names(S.run(S.PRESETS[2], rows)), ['alpha', 'gamma'], 'cash-backed profits')
  assert.deepEqual(names(S.run(S.PRESETS[3], rows)), ['beta'], 'CMP below bear-case FV')
  assert.deepEqual(names(S.run(S.PRESETS[4], rows)), ['gamma'], 'net cash')
  assert.ok(S.PRESETS.filter(p => p.pending).every(p => p.groups.every(g => g.conditions.every(c => S.metric(c.metric).pending))), 'pending presets use pending metrics')
  assert.equal(S.colKey({ metric: 'rev_cagr', op: '>', value: 1 }), 'rev_cagr:5', 'a window defaults to the first offered')

  // technicals: read from the row's saved-price summary (server.screen_technicals), whatever year is chosen
  const tech = (o) => ({ px_sma50: 0.02, px_sma200: 0.05, rsi: 55, golden_days: null, death_days: 40, from_high: -0.2, from_low: 0.3, rs_6m: 0.01, rs_1y: -0.1, adtv: 120, ...o })
  const T = [{ ...A, technicals: tech({ px_sma200: 0.08, golden_days: 12, death_days: null, from_high: -0.03 }) },
    { ...B, technicals: tech({ px_sma200: -0.1, rsi: 24.5 }) }, { ...C, technicals: tech({ rsi: 72, golden_days: 45, death_days: null, from_high: -0.05 }) }, bank]
  const preset = n => S.PRESETS.find(p => p.name === n)
  assert.equal(S.valueOf(T[1], 'rsi', 'FY2020'), 24.5, 'a chosen year does not apply to prices')
  assert.equal(S.valueOf(bank, 'px_sma200', null), null, 'no saved prices: no value')
  assert.deepEqual(names(S.run(preset('Above 200-day average'), T)), ['alpha', 'gamma'])
  assert.deepEqual(names(S.run(preset('Golden cross in the last 30 days'), T)), ['alpha'], 'gamma’s cross is 45 days old; beta’s last cross is a death cross')
  assert.deepEqual(names(S.run(preset('RSI below 30'), T)), ['beta'])
  assert.deepEqual(names(S.run(preset('Near 52-week high'), T)), ['alpha', 'gamma'], '5% below the high is near (≥ −5%)')
  assert.equal(S.run(preset('Above 200-day average'), T).find(h => h.row.company === 'bank').missing, true)
  assert.deepEqual(names(S.run(screen([{ join: 'and', conditions: [{ metric: 'adtv', op: '>', value: 100 }] }]), T)), ['alpha', 'beta', 'gamma'], 'traded value in Rs crore')
  // delivery and turnover: NSE's last trading day, attached to the library rows from its full bhavcopy (row.eod)
  const eod = (delivery, turnover) => ({ symbol: 'X', series: 'EQ', date: '2026-12-02', source: 'f', close: 1, prev_close: 1, change_pct: 0, delivery, turnover })
  const E = [{ ...A, eod: eod(0.62, 40) }, { ...B, eod: eod(0.31, 900) }, { ...C, eod: eod(null, 5) }, bank]
  assert.ok(!preset('High delivery %').pending, 'delivery comes with the library rows now')
  assert.deepEqual(names(S.run(preset('High delivery %'), E)), ['alpha'], 'more than 50% delivered')
  assert.equal(S.run(preset('High delivery %'), E).find(h => h.row.company === 'gamma').missing, true, 'no delivery figure (a BE share): not tested')
  assert.equal(S.valueOf(E[1], 'turnover', 'FY2020'), 900, 'turnover in Rs crore, whatever year is chosen')

  // shareholding: the snapshot kept with each model (shareholding.snapshot); stakes in %, changes in pp, read as fractions
  const q = (date, promoter, fpi, dii, mf, pledge) => ({ date, promoter, fpi, dii, mf, retail: 5, pledge })
  const held = (now, ago) => ({ latest: now, previous: null, year_ago: ago, source: 'https://x', read_at: '2026-11-01T10:00:00',
    change: ago && Object.fromEntries(['promoter', 'fpi', 'dii', 'mf', 'retail', 'pledge'].map(k => [k, now[k] == null || ago[k] == null ? null : +(now[k] - ago[k]).toFixed(2)])) })
  const SH = [
    { ...A, holding: held(q('2026-09-30', 72, 9, 14, 6, 0), q('2025-09-30', 71, 10, 13, 5, 0)) }, // promoter up, FPI selling, MF buying
    { ...B, holding: held(q('2026-09-30', 60, 20, 8, 3, 12), q('2025-09-30', 62, 18, 9, 4, 25)) }, // pledge falling, MF selling
    { ...C, holding: held(q('2026-09-30', 50, 15, 10, 4, null), null) }, // no year-earlier filing read: no changes
    bank, // never read
  ]
  assert.equal(S.valueOf(SH[0], 'promoter', 'FY2020'), 0.72, 'the latest filing, whatever year is chosen')
  assert.equal(S.valueOf(SH[1], 'pledge_chg', null), -0.13, '−13 pp as a fraction')
  assert.equal(S.valueOf(SH[0], 'mf_chg', null), 0.01)
  assert.equal(S.valueOf(SH[2], 'promoter_chg', null), null, 'no year-earlier quarter: no change')
  assert.equal(S.valueOf(SH[2], 'pledge', null), null, 'pledge not filed: no value')
  assert.equal(S.valueOf(bank, 'promoter', null), null, 'not read yet: no value, never 0')
  assert.equal(S.notRead(bank, 'promoter_chg'), true)
  assert.equal(S.notRead(SH[2], 'promoter_chg'), false, 'read, the change just isn’t there')
  assert.equal(S.notRead(bank, 'roce'), false)
  assert.ok(['promoter', 'promoter_chg', 'pledge', 'pledge_chg', 'fpi', 'fpi_chg', 'dii', 'dii_chg', 'mf', 'mf_chg'].every(k => S.metric(k) && !S.metric(k).pending))
  assert.ok(!S.PRESETS.some(p => p.pending), 'no screen waits on shareholding any more')
  assert.deepEqual(names(S.run(preset('Promoter stake up over a year'), SH)), ['alpha'])
  assert.deepEqual(names(S.run(preset('Falling promoter stake'), SH)), ['beta'])
  assert.deepEqual(names(S.run(preset('Pledge falling'), SH)), ['beta'], '0% a year ago and now is not falling')
  assert.deepEqual(names(S.run(preset('Mutual funds buying'), SH)), ['alpha'])
  assert.deepEqual(names(S.run(preset('FPIs selling'), SH)), ['alpha'])
  assert.deepEqual(names(S.run(preset('High promoter pledge'), SH)), [])
  const notYet = S.run(screen([{ join: 'and', conditions: [{ metric: 'pledge', op: '<', value: 5 }] }]), SH)
  assert.deepEqual(names(notYet), ['alpha'], 'pledge under 5%: an unread company is not taken as 0% pledged')
  assert.equal(notYet.find(h => h.row.company === 'bank').missing, true, 'listed as not tested, with the link to read it')
  // dividends: yield on today's market cap, payout, DPS CAGR on the share count in today's shares, years paid
  const yrs10 = Array.from({ length: 11 }, (_, i) => `FY${2015 + i}`)
  const dco = (id, dividend, pat, shares, mcap) => ({ ...co(id, {}), mcap, history: { years: yrs10, lines: { dividend, pat, shares } } })
  const D1 = dco('steady', yrs10.map((_, i) => 40 * 1.1 ** i), yrs10.map((_, i) => 100 * 1.1 ** i), yrs10.map(() => 10), 4000)
  // a 1:1 bonus five years ago: the server sends the share count in today's shares (20 every year, not 10 then 20)
  const D2 = dco('bonus', yrs10.map((_, i) => 10 * 1.1 ** i), yrs10.map((_, i) => 12 * 1.1 ** i), yrs10.map(() => 20), 100)
  const D3 = dco('skipped', yrs10.map((_, i) => i === 4 ? 0 : 30), yrs10.map(() => 100), yrs10.map(() => 10), 1000)
  const D4 = dco('stingy', yrs10.map(() => 5), yrs10.map(() => 100), yrs10.map(() => 10), 1000)
  assert.ok(Math.abs(S.valueOf(D1, 'div_yield', null) - 40 * 1.1 ** 10 / 4000) < 1e-12, 'last year’s dividends ÷ market cap')
  assert.ok(Math.abs(S.valueOf(D1, 'payout', null) - 0.4) < 1e-12)
  assert.ok(Math.abs(S.valueOf(D1, 'dps_cagr', null, 5) - 0.1) < 1e-12)
  assert.ok(Math.abs(S.valueOf(D2, 'dps_cagr', null, 10) - 0.1) < 1e-12, 'DPS on the share count in today’s shares')
  assert.equal(S.valueOf(dco('noshares', D1.history.lines.dividend, D1.history.lines.pat, yrs10.map(() => null), 1), 'dps_cagr', null, 5), null, 'no share count: no DPS')
  assert.equal(S.valueOf(D1, 'div_years', null, 10), 10)
  assert.equal(S.valueOf(D3, 'div_years', null, 10), 9, 'one year skipped')
  assert.equal(S.valueOf(D3, 'div_years', null, 5), 5)
  assert.equal(S.valueOf(dco('short', [1, 1], [2, 2], [1, 1], 1), 'div_years', null, 10), null, 'ten years asked, two reported')
  assert.equal(S.valueOf(dco('loss', yrs10.map(() => 5), yrs10.map(() => -5), yrs10.map(() => 1), 1), 'payout', null), null, 'a loss: no payout')
  assert.deepEqual(names(S.run(preset('Steady dividend payers'), [D1, D2, D3, D4])), ['steady'],
    'bonus: payout above 80%; skipped: a year without; stingy: payout 5% and yield 0.5%')

  // promoter net buying from the insider-trade filings kept on this computer (server.insider_brief)
  const brief = (n6, p6) => ({ net_3m: 0, net_6m: n6, net_12m: n6, pct_3m: 0, pct_6m: p6, pct_12m: p6, buys: [], at: '2026-12-01T10:00:00+05:30' })
  const IN = [{ ...A, insider: brief(263274703, 0.416) }, { ...B, insider: brief(-5e7, -0.2) }, { ...C, insider: brief(0, 0) }, bank]
  assert.equal(S.valueOf(IN[0], 'prom_net_6m', 'FY2020'), 26.3274703, 'Rs crore, whatever year is chosen')
  assert.equal(S.valueOf(IN[0], 'prom_pct_12m', null), 0.00416, '% of all shares as a fraction')
  assert.equal(S.valueOf(bank, 'prom_net_6m', null), null, 'not read yet: no value, never 0')
  assert.equal(S.tradesNotRead(bank, 'prom_net_6m'), true)
  assert.equal(S.tradesNotRead(IN[2], 'prom_net_6m'), false, 'read: no trades is a real 0')
  assert.equal(S.tradesNotRead(bank, 'promoter'), false, 'shareholding is notRead’s')
  assert.deepEqual(names(S.run(preset('Promoters buying'), IN)), ['alpha'], 'net buying above 0: selling and no trades fail')

  // scorecard: cohort by industry (latest versions), medians, ranks with direction, ties share the better rank
  const it = S.cohort(rows, A, 'industry')
  assert.deepEqual(it.map(r => r.company).sort(), ['alpha', 'beta', 'gamma'])
  assert.equal(S.cohort(rows, { ...A, industry: null }, 'industry').length, 0)
  assert.equal(S.cohort(rows, A, 'library').length, 4)
  const card = Object.fromEntries(S.scorecard(it, A).map(l => [l.key, l]))
  assert.equal(card.roce.rank, 1); assert.equal(card.roce.of, 3); assert.equal(card.roce.median, 0.18)
  assert.equal(card.nd_ebitda.rank, 2, 'lower net debt/EBITDA ranks better: gamma is net cash')
  assert.equal(card.pe.of, 2, 'a loss-maker’s P/E is left out'); assert.equal(card.pe.rank, 2); assert.equal(card.pe.median, 17.5)
  assert.equal(card.ev_ebitda.rank, 2)
  assert.equal(S.rank(5, [5, 5, 3], 1), 1); assert.equal(S.rank(3, [5, 5, 3], 1), 3)
  assert.equal(S.median([]), null)
  // the company is always in its own scorecard, even when the list hasn't caught up with a new save
  assert.equal(S.scorecard([B, C], A).find(l => l.key === 'roce').of, 3)
  console.log('OK: screens evaluate metrics, operators, windows, AND/OR and years; the scorecard ranks against the median')
} finally { rmSync(out, { recursive: true, force: true }) }
