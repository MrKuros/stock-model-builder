/** Screens and the sector scorecard, by rules, in the browser: the same on this computer and on the shared site. Every
 * number comes from the library list (/api/models): the reported lines server.screen_history sends, the CMP, the
 * bear/base/bull fair values and the multiples at CMP. Pure functions only (tests/test_screens.mjs). */
import type { HeldKey, ModelSummary, Technicals } from './lib'

export type Unit = 'cr' | 'pct' | 'pp' | 'x' | 'n' | 'd' | 'num'
export type Op = '>' | '>=' | '<' | '<='
export const OPS: [Op, string][] = [['>', '>'], ['>=', '≥'], ['<', '<'], ['<=', '≤']]
/** A value is in the unit the page shows: 15 means 15% (pct), 5 means 5 pp, 0.8 means 0.8x, 500 means Rs 500 cr,
 * 30 means 30 days (d), num a plain number (RSI). */
export interface Condition { metric: string; op: Op; value: number; years?: number }
export interface Group { join: 'and' | 'or'; conditions: Condition[] }
/** Groups are combined by `join`; inside a group, its conditions by the group's join. year: null = each company's
 * latest reported year, else that year (FY2024) for every company. */
export interface Screen { id: string; name: string; join: 'and' | 'or'; year: string | null; groups: Group[] }

type V = (number | null)[]
const fin = (x: number | null | undefined): x is number => x != null && Number.isFinite(x)
const div = (a: number | null | undefined, b: number | null | undefined) => fin(a) && fin(b) && b > 1e-6 ? a / b : null
/** Compound growth over k years ending at i; null unless both ends are positive. */
export const cagr = (v: V, i: number, k: number) => {
  const a = v[i - k], b = v[i]
  return i - k >= 0 && fin(a) && fin(b) && a > 0 && b > 0 ? (b / a) ** (1 / k) - 1 : null
}
/** Years the line rose in the last k years ending at i (k = every year); null without k + 1 years of it. */
export const upYears = (v: V, i: number, k: number) => {
  if (i - k < 0) return null
  let n = 0
  for (let j = i - k + 1; j <= i; j++) {
    const a = v[j - 1], b = v[j]
    if (!fin(a) || !fin(b)) return null
    if (b > a) n++
  }
  return n
}
/** Cumulative CFO ÷ cumulative PAT over the k years ending at i; null when a year is missing or the profits sum to a loss. */
export const cfoPat = (cfo: V, pat: V, i: number, k: number) => {
  if (i - k + 1 < 0) return null
  let c = 0, p = 0
  for (let j = i - k + 1; j <= i; j++) {
    if (!fin(cfo[j]) || !fin(pat[j])) return null
    c += cfo[j]!; p += pat[j]!
  }
  return p > 0 ? c / p : null
}

/** Years with a dividend paid (above zero) in the k years ending at i; null without k years of the line. */
export const paidYears = (v: V, i: number, k: number) => {
  if (i - k + 1 < 0) return null
  let n = 0
  for (let j = i - k + 1; j <= i; j++) {
    if (!fin(v[j])) return null
    if (v[j]! > 0) n++
  }
  return n
}

/** One company as the metrics read it: its lines, the year index screened, the library row. */
export interface Co { row: ModelSummary; years: string[]; line: (k: string) => V }
const coOf = (row: ModelSummary): Co => {
  const h = row.history
  return { row, years: h?.years ?? [], line: k => h?.lines[k] ?? [] }
}
const debt = (c: Co, i: number) => fin(c.line('borrowings')[i]) ? c.line('borrowings')[i]! + (c.line('lease')[i] ?? 0) : null
const equity = (c: Co, i: number) => fin(c.line('share_cap')[i]) && fin(c.line('reserves')[i]) ? c.line('share_cap')[i]! + c.line('reserves')[i]! : null
const margin = (c: Co, i: number) => div(c.line('ebitda')[i], c.line('revenue')[i])
/** Dividend per share in today's shares: dividends paid ÷ the year-end share count adjusted for bonuses and splits
 * (server.screen_history's shares line, dividends.shares). */
export const dpsLine = (c: Co): V => c.line('dividend').map((d, j) => div(d, c.line('shares')[j]))
const positive = (x: number | null | undefined) => fin(x) && x > 0 ? x : null
const toFv = (c: Co, s: 'bear' | 'base' | 'bull') => {
  const p = c.row.price, v = c.row.values?.[s]
  return fin(p) && p > 0 && fin(v) && v > 0 ? v / p - 1 : null
}

export interface Metric {
  key: string; label: string; short: string; group: string; unit: Unit
  years?: number[] // the windows offered; the first is the default
  cmp?: boolean // valued at today's CMP: the chosen year doesn't apply
  lender?: false // not meaningful for a bank or NBFC (EBITDA, capital employed, net debt)
  pending?: string // not available yet: why
  hint?: string // what a cmp metric is read on, beside the condition (default: today's CMP)
  of: (c: Co, i: number, k: number) => number | null
}
/** Technical indicators from the daily prices saved with each model (server.screen_technicals, technicals.py). */
const TECH = 'Technicals (saved daily prices)'
const tech = (key: keyof Technicals, label: string, short: string, unit: Unit): Metric =>
  ({ key, label, short, group: TECH, unit, cmp: true, hint: 'on the saved daily prices', of: c => { const v = c.row.technicals?.[key]; return typeof v === 'number' ? v : null } })
/** NSE's own figures on the last trading day, from its published full bhavcopy (Market.tsx withEod, one file for the
 * whole library): delivery % is the share of traded shares actually delivered, not squared off the same day. */
const DIV = 'Dividends'
const EOD = 'NSE, last trading day'
const EOD_HINT = 'on NSE’s last trading day'
/** The shareholding kept with each model when its Shareholding page reads it (or the scheduled checks do): the latest
 * quarter's filing and the change against the same quarter a year earlier. Stakes are % of all shares; pledge is the
 * promoter shares pledged, as % of the promoter holding. A company never read has no value (never 0). */
export const HOLD = 'Shareholding (latest filing)'
const HOLD_HINT = 'in the latest shareholding filing read'
const pc = (v: number | null | undefined) => fin(v) ? v / 100 : null
const held = (key: HeldKey, label: string, short: string): Metric[] => [
  { key, label, short, group: HOLD, unit: 'pct', cmp: true, hint: HOLD_HINT, of: c => pc(c.row.holding?.latest[key]) },
  { key: `${key}_chg`, label: `Change in ${label[0].toLowerCase()}${label.slice(1)} over a year`, short: `Δ ${short}`, group: HOLD, unit: 'pp', cmp: true,
    hint: 'against the same quarter a year earlier', of: c => pc(c.row.holding?.change?.[key]) },
]
/** Net promoter buying from NSE's insider-trade (SEBI PIT) filings as kept on this computer (Insiders & deals, Refresh
 * all, or a company's Events page): promoters' buys less their sells. A company never read has no value (never 0). */
export const INSIDER = 'Promoter trades (insider-trade filings)'
const INSIDER_HINT = 'in NSE’s insider-trade filings kept'
const insider = (k: '6m' | '12m', n: string): Metric[] => [
  { key: `prom_net_${k}`, label: `Promoter net buying over ${n}, Rs crore (sells count against)`, short: `Promoter net ${k.toUpperCase()}`, group: INSIDER, unit: 'cr', cmp: true,
    hint: INSIDER_HINT, of: c => c.row.insider ? c.row.insider[`net_${k}`] / 1e7 : null },
  { key: `prom_pct_${k}`, label: `Promoter net buying over ${n}, % of all shares`, short: `Promoter net ${k.toUpperCase()} %`, group: INSIDER, unit: 'pct', cmp: true,
    hint: INSIDER_HINT, of: c => pc(c.row.insider?.[`pct_${k}`]) },
]
export const METRICS: Metric[] = [
  { key: 'revenue', label: 'Revenue', short: 'Revenue', group: 'Reported lines', unit: 'cr', of: (c, i) => c.line('revenue')[i] ?? null },
  { key: 'ebitda', label: 'EBITDA', short: 'EBITDA', group: 'Reported lines', unit: 'cr', lender: false, of: (c, i) => c.line('ebitda')[i] ?? null },
  { key: 'pat', label: 'Net profit (PAT)', short: 'PAT', group: 'Reported lines', unit: 'cr', of: (c, i) => c.line('pat')[i] ?? null },
  { key: 'pat_prev', label: 'Net profit, the year before', short: 'PAT yr before', group: 'Reported lines', unit: 'cr', of: (c, i) => i > 0 ? c.line('pat')[i - 1] ?? null : null },
  { key: 'cfo', label: 'Cash from operations (CFO)', short: 'CFO', group: 'Reported lines', unit: 'cr', of: (c, i) => c.line('cfo')[i] ?? null },
  { key: 'ebitda_margin', label: 'EBITDA margin', short: 'EBITDA margin', group: 'Margins & returns', unit: 'pct', lender: false, of: margin },
  { key: 'ebitda_margin_chg', label: 'Change in EBITDA margin', short: 'Δ EBITDA margin', group: 'Margins & returns', unit: 'pp', lender: false, years: [1, 3, 5],
    of: (c, i, k) => { const a = margin(c, i - k), b = margin(c, i); return i - k >= 0 && fin(a) && fin(b) ? b - a : null } },
  { key: 'net_margin', label: 'Net margin', short: 'Net margin', group: 'Margins & returns', unit: 'pct', of: (c, i) => div(c.line('pat')[i], c.line('revenue')[i]) },
  { key: 'roe', label: 'ROE', short: 'ROE', group: 'Margins & returns', unit: 'pct',
    // the model's own ROE where it has one; a lender's from PAT on average net worth, the same rule
    of: (c, i) => c.line('roe')[i] ?? div(c.line('pat')[i], i > 0 && fin(equity(c, i - 1)) ? (equity(c, i)! + equity(c, i - 1)!) / 2 : equity(c, i)) },
  { key: 'roce', label: 'ROCE', short: 'ROCE', group: 'Margins & returns', unit: 'pct', lender: false, of: (c, i) => c.line('roce')[i] ?? null },
  { key: 'de', label: 'Debt/equity', short: 'D/E', group: 'Balance sheet', unit: 'x', lender: false, of: (c, i) => div(debt(c, i), equity(c, i)) },
  { key: 'nd_ebitda', label: 'Net debt/EBITDA', short: 'ND/EBITDA', group: 'Balance sheet', unit: 'x', lender: false, of: (c, i) => c.line('nd_ebitda')[i] ?? null },
  { key: 'net_cash', label: 'Net cash (cash + investments − debt)', short: 'Net cash', group: 'Balance sheet', unit: 'cr', lender: false,
    of: (c, i) => { const d = debt(c, i), x = c.line('cash')[i]; return fin(d) && fin(x) ? x + (c.line('investments')[i] ?? 0) - d : null } },
  { key: 'cfo_pat', label: 'CFO/PAT, cumulative', short: 'CFO/PAT', group: 'Balance sheet', unit: 'x', years: [5, 3, 10],
    of: (c, i, k) => cfoPat(c.line('cfo'), c.line('pat'), i, k) },
  { key: 'rev_growth', label: 'Revenue growth (YoY)', short: 'Rev growth', group: 'Growth', unit: 'pct', of: (c, i) => cagr(c.line('revenue'), i, 1) },
  { key: 'pat_growth', label: 'PAT growth (YoY)', short: 'PAT growth', group: 'Growth', unit: 'pct', of: (c, i) => cagr(c.line('pat'), i, 1) },
  { key: 'rev_cagr', label: 'Revenue CAGR', short: 'Rev CAGR', group: 'Growth', unit: 'pct', years: [5, 3, 10], of: (c, i, k) => cagr(c.line('revenue'), i, k) },
  { key: 'ebitda_cagr', label: 'EBITDA CAGR', short: 'EBITDA CAGR', group: 'Growth', unit: 'pct', lender: false, years: [5, 3, 10], of: (c, i, k) => cagr(c.line('ebitda'), i, k) },
  { key: 'pat_cagr', label: 'PAT CAGR', short: 'PAT CAGR', group: 'Growth', unit: 'pct', years: [5, 3, 10], of: (c, i, k) => cagr(c.line('pat'), i, k) },
  { key: 'rev_up', label: 'Years revenue grew', short: 'Rev up yrs', group: 'Growth', unit: 'n', years: [5, 3, 10], of: (c, i, k) => upYears(c.line('revenue'), i, k) },
  { key: 'pat_up', label: 'Years PAT grew', short: 'PAT up yrs', group: 'Growth', unit: 'n', years: [5, 3, 10], of: (c, i, k) => upYears(c.line('pat'), i, k) },
  { key: 'pe', label: 'P/E at CMP', short: 'P/E', group: 'Valuation at CMP', unit: 'x', cmp: true, of: c => positive(c.row.multiples?.pe) },
  { key: 'ev_ebitda', label: 'EV/EBITDA at CMP', short: 'EV/EBITDA', group: 'Valuation at CMP', unit: 'x', cmp: true, lender: false, of: c => positive(c.row.multiples?.ev_ebitda) },
  { key: 'pb', label: 'P/B at CMP', short: 'P/B', group: 'Valuation at CMP', unit: 'x', cmp: true, of: c => positive(c.row.multiples?.pb) },
  { key: 'upside', label: 'Upside to base-case FV', short: 'Upside', group: 'Valuation at CMP', unit: 'pct', cmp: true, of: c => toFv(c, 'base') },
  { key: 'upside_bear', label: 'Upside to bear-case FV', short: 'To bear FV', group: 'Valuation at CMP', unit: 'pct', cmp: true, of: c => toFv(c, 'bear') },
  { key: 'div_yield', label: 'Dividend yield at CMP (last year’s dividends ÷ market cap)', short: 'Div yield', group: DIV, unit: 'pct', cmp: true,
    of: (c, i) => div(c.line('dividend')[i], c.row.mcap) },
  { key: 'payout', label: 'Dividend payout (dividends ÷ PAT)', short: 'Payout', group: DIV, unit: 'pct',
    of: (c, i) => fin(c.line('pat')[i]) && c.line('pat')[i]! > 0 ? div(c.line('dividend')[i], c.line('pat')[i]) : null },
  { key: 'dps_cagr', label: 'Dividend per share (DPS) CAGR', short: 'DPS CAGR', group: DIV, unit: 'pct', years: [5, 3, 10], of: (c, i, k) => cagr(dpsLine(c), i, k) },
  { key: 'div_years', label: 'Years a dividend was paid', short: 'Div paid yrs', group: DIV, unit: 'n', years: [10, 5, 3], of: (c, i, k) => paidYears(c.line('dividend'), i, k) },
  tech('px_sma50', 'Price against its 50-day average', 'vs 50-day avg', 'pct'),
  tech('px_sma200', 'Price against its 200-day average', 'vs 200-day avg', 'pct'),
  tech('rsi', 'RSI, 14 days (0 to 100)', 'RSI', 'num'),
  tech('golden_days', 'Days since a golden cross (50-day above 200-day)', 'Since golden cross', 'd'),
  tech('from_high', 'Distance from the 52-week high', 'From 52W high', 'pct'),
  tech('from_low', 'Distance above the 52-week low', 'Above 52W low', 'pct'),
  tech('rs_6m', 'Relative strength against the Nifty 50, 6 months', 'RS vs Nifty 6M', 'pct'),
  tech('rs_1y', 'Relative strength against the Nifty 50, 1 year', 'RS vs Nifty 1Y', 'pct'),
  tech('adtv', 'Average daily traded value, 20 days', 'Traded value/day', 'cr'),
  { key: 'delivery', label: 'Delivery % of traded quantity', short: 'Delivery %', group: EOD, unit: 'pct', cmp: true, hint: EOD_HINT,
    of: c => c.row.eod?.delivery ?? null },
  { key: 'turnover', label: 'Traded value (turnover)', short: 'Turnover', group: EOD, unit: 'cr', cmp: true, hint: EOD_HINT,
    of: c => c.row.eod?.turnover ?? null },
  ...held('promoter', 'Promoter stake', 'Promoter'),
  ...held('pledge', 'Promoter shares pledged, % of promoter holding', 'Pledged'),
  ...held('fpi', 'FPI stake (foreign portfolio investors)', 'FPI'),
  ...held('dii', 'DII stake (domestic institutions: mutual funds, insurers, banks, others)', 'DII'),
  ...held('mf', 'Mutual fund stake', 'MF'),
  ...insider('6m', '6 months'),
  ...insider('12m', '12 months'),
]
export const metric = (key: string) => METRICS.find(m => m.key === key)
/** A shareholding condition on a company whose shareholding hasn't been read yet (its Shareholding page reads it). */
export const notRead = (row: ModelSummary, key: string) => metric(key)?.group === HOLD && !row.holding
/** A promoter-trade condition on a company whose insider-trade filings haven't been read yet (Insiders & deals reads them). */
export const tradesNotRead = (row: ModelSummary, key: string) => metric(key)?.group === INSIDER && !row.insider
/** The value in the page's unit (15 for 15%) as the line's own (0.15). */
const raw = (v: number, u: Unit) => u === 'pct' || u === 'pp' ? v / 100 : v
/** A column per distinct metric and window: "rev_cagr:5". */
export const colKey = (c: Condition) => `${c.metric}:${metric(c.metric)?.years ? c.years ?? metric(c.metric)!.years![0] : ''}`

/** Value of a metric for a company at a year (null: latest reported); null when it can't be computed. */
export function valueOf(row: ModelSummary, key: string, year: string | null, years?: number): number | null {
  const m = metric(key), c = coOf(row)
  if (!m || m.pending || (m.lender === false && row.lender)) return null
  const i = m.cmp ? c.years.length - 1 : year == null ? c.years.length - 1 : c.years.indexOf(year)
  if (!m.cmp && i < 0) return null
  const v = m.of(c, i, years ?? m.years?.[0] ?? 1)
  return fin(v) ? v : null
}
export function test(v: number | null, c: Condition): boolean {
  const m = metric(c.metric)
  if (v == null || !m) return false
  const t = raw(c.value, m.unit)
  return c.op === '>' ? v > t : c.op === '>=' ? v >= t : c.op === '<' ? v < t : v <= t
}

export interface Hit { row: ModelSummary; pass: boolean; values: Record<string, number | null>; missing: boolean }
/** Every company's values for the screen's columns, whether it passes, and whether a missing value decided that. */
export function run(screen: Screen, rows: ModelSummary[]): Hit[] {
  const groups = screen.groups.filter(g => g.conditions.length)
  return latestRows(rows).map(row => {
    const values: Record<string, number | null> = {}
    let missing = false
    const ok = (c: Condition) => {
      const k = colKey(c)
      if (!(k in values)) values[k] = valueOf(row, c.metric, screen.year, c.years)
      if (values[k] == null) missing = true
      return test(values[k], c)
    }
    const gOk = (g: Group) => g.join === 'or' ? g.conditions.map(ok).some(Boolean) : g.conditions.map(ok).every(Boolean)
    const res = groups.map(gOk) // every condition is read, so each column has its value
    const pass = !groups.length || (screen.join === 'or' ? res.some(Boolean) : res.every(Boolean))
    return { row, pass, values, missing }
  })
}

/** The newest version of each company (the list holds every saved version). */
export function latestRows(rows: ModelSummary[]): ModelSummary[] {
  const seen = new Map<string, ModelSummary>()
  for (const r of rows) {
    const s = r.id.slice(0, r.id.indexOf('/'))
    const o = seen.get(s)
    if (!o || (r.saved_at ?? '') > (o.saved_at ?? '') || ((r.saved_at ?? '') === (o.saved_at ?? '') && r.id > o.id)) seen.set(s, r)
  }
  return [...seen.values()]
}

/** Ready-made screens: one click loads them into the builder. A pending one waits on data the app doesn't have yet. */
export const PRESETS: (Omit<Screen, 'id'> & { why: string; pending?: string })[] = [
  { name: 'Consistent compounders', why: 'Revenue and PAT CAGR above 15% over 5 years, ROCE above 15%', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'rev_cagr', op: '>', value: 15, years: 5 }, { metric: 'pat_cagr', op: '>', value: 15, years: 5 }, { metric: 'roce', op: '>', value: 15 }] }] },
  { name: 'Turnarounds', why: 'A loss the year before and a profit in the last, or EBITDA margin up more than 5 pp in a year', join: 'or', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'pat_prev', op: '<', value: 0 }, { metric: 'pat', op: '>', value: 0 }] },
      { join: 'and', conditions: [{ metric: 'ebitda_margin_chg', op: '>', value: 5, years: 1 }] }] },
  { name: 'Cash-backed profits', why: 'Cumulative CFO/PAT above 0.8x over 5 years', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'cfo_pat', op: '>', value: 0.8, years: 5 }] }] },
  { name: 'Price below own fair value range', why: 'CMP below bear-case fair value', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'upside_bear', op: '>', value: 0 }] }] },
  { name: 'Net cash', why: 'Cash and investments above debt (incl. leases)', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'net_cash', op: '>', value: 0 }] }] },
  { name: 'Above 200-day average', why: 'Last close above its 200-day moving average', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'px_sma200', op: '>', value: 0 }] }] },
  { name: 'Golden cross in the last 30 days', why: 'The 50-day average moved above the 200-day in the last 30 days and is still above', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'golden_days', op: '<=', value: 30 }] }] },
  { name: 'RSI below 30', why: 'The price fell fast lately (14-day RSI under 30)', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'rsi', op: '<', value: 30 }] }] },
  { name: 'Near 52-week high', why: 'Last close within 5% of its 52-week high', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'from_high', op: '>=', value: -5 }] }] },
  { name: 'High delivery %', why: 'More than half the shares traded on the last trading day taken for delivery', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'delivery', op: '>', value: 50 }] }] },
  { name: 'Promoter stake up over a year', why: 'Promoters hold more than in the same quarter a year earlier', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'promoter_chg', op: '>', value: 0 }] }] },
  { name: 'Falling promoter stake', why: 'Promoters hold less than in the same quarter a year earlier', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'promoter_chg', op: '<', value: 0 }] }] },
  { name: 'Pledge falling', why: 'A smaller share of the promoter holding pledged than a year earlier', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'pledge_chg', op: '<', value: 0 }] }] },
  { name: 'Steady dividend payers', why: 'A dividend every year for 10 years, paying out 20% to 80% of profit, dividend yield above 1%', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'div_years', op: '>=', value: 10, years: 10 }, { metric: 'payout', op: '>=', value: 20 },
      { metric: 'payout', op: '<=', value: 80 }, { metric: 'div_yield', op: '>', value: 1 }] }] },
  { name: 'High promoter pledge', why: 'Promoter shares pledged above 20% of their holding', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'pledge', op: '>', value: 20 }] }] },
  { name: 'Mutual funds buying', why: 'Mutual funds hold more than a year earlier', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'mf_chg', op: '>', value: 0 }] }] },
  { name: 'Promoters buying', why: 'Promoters bought more shares than they sold over the last 6 months, in their insider-trade filings', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'prom_net_6m', op: '>', value: 0 }] }] },
  { name: 'FPIs selling', why: 'Foreign portfolio investors hold less than a year earlier', join: 'and', year: null,
    groups: [{ join: 'and', conditions: [{ metric: 'fpi_chg', op: '<', value: 0 }] }] },
]

// ---------- sector scorecard ----------

/** What the scorecard ranks, each with its better direction (1: higher is better). */
export const SCORE: { key: string; years?: number; dir: 1 | -1; label: string }[] = [
  { key: 'rev_cagr', years: 3, dir: 1, label: 'Revenue CAGR 3Y' }, { key: 'ebitda_margin', dir: 1, label: 'EBITDA margin' },
  { key: 'roce', dir: 1, label: 'ROCE' }, { key: 'nd_ebitda', dir: -1, label: 'Net debt/EBITDA' },
  { key: 'pe', dir: -1, label: 'P/E' }, { key: 'ev_ebitda', dir: -1, label: 'EV/EBITDA' },
]
export const median = (v: number[]) => {
  const s = [...v].sort((a, b) => a - b), m = s.length >> 1
  return !s.length ? null : s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}
/** 1 = best; ties share the better rank (two at the top are both 1st). */
export const rank = (v: number, all: number[], dir: 1 | -1) => 1 + all.filter(x => dir * (x - v) > 0).length
export type Basis = 'industry' | 'sector' | 'library'
/** The companies the scorecard compares: the latest version of each with the same NSE industry (or sector), or all. */
export function cohort(rows: ModelSummary[], self: ModelSummary, by: Basis): ModelSummary[] {
  const all = latestRows(rows)
  if (by === 'library') return all
  const want = self[by]
  return want ? all.filter(r => r[by] === want) : []
}
export interface ScoreLine { key: string; label: string; dir: 1 | -1; value: number | null; median: number | null; rank: number | null; of: number }
/** Each SCORE metric: the company's value, the cohort median, its rank and how many companies have a value. */
export function scorecard(rows: ModelSummary[], self: ModelSummary): ScoreLine[] {
  const slug = (id: string) => id.slice(0, id.indexOf('/'))
  const set = rows.some(r => slug(r.id) === slug(self.id)) ? rows.map(r => slug(r.id) === slug(self.id) ? self : r) : [self, ...rows]
  return SCORE.map(s => {
    const vals = set.map(r => valueOf(r, s.key, null, s.years)).filter(fin)
    const value = valueOf(self, s.key, null, s.years)
    return { key: s.key, label: s.label, dir: s.dir, value, median: median(vals), rank: value == null ? null : rank(value, vals, s.dir), of: vals.length }
  })
}
