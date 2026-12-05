/** Compare companies: 2 to 5 companies from the library side by side, by rules, in the browser (the same on this
 * computer and on the shared site). Every number comes from the library list (/api/models): the reported lines
 * (server.screen_history), CMP, fair values and multiples, market cap, warning signs, the Credit & scores page's
 * Piotroski F and Altman Z, and the technicals. Pure functions only (tests/test_compare.mjs). */
import type { ModelSummary } from './lib'
import { cagr, latestRows, valueOf } from './screens'
import { csv } from './csv'

/** rs: rupees a share; pct: a fraction shown as %; pp: a change in percentage points (0.012 = +1.2 pp); x: times; d: days;
 * n: a count; num: a plain number. */
export type Unit = 'rs' | 'pct' | 'pp' | 'x' | 'd' | 'n' | 'num'
/** all: every company; co: companies other than banks and NBFCs; lender: banks and NBFCs only. */
export type Kind = 'all' | 'co' | 'lender'
export interface Row {
  key: string; label: string; group: string; unit: Unit; kind: Kind
  dir: 1 | -1 | 0 // the better direction: 1 higher, -1 lower, 0 neither (a price, a fair value, RSI)
  better?: string // the direction in words, as on Peers: "↓ cheaper"
  same?: (r: ModelSummary) => string | null // only rank companies on the same basis (Altman's Z against Z'')
  of: (r: ModelSummary) => number | null
}
export const MAX = 5

type V = (number | null)[]
const fin = (x: number | null | undefined): x is number => x != null && Number.isFinite(x)
const line = (r: ModelSummary, k: string): V => r.history?.lines[k] ?? []
const last = (r: ModelSummary) => (r.history?.years.length ?? 0) - 1
const at = (r: ModelSummary, k: string, i = last(r)) => { const v = line(r, k)[i]; return fin(v) ? v : null }
const div = (a: number | null, b: number | null) => fin(a) && fin(b) && b > 1e-6 ? a / b : null
/** A flow over the average of a balance at the year's start and end (the year's end alone in the first year). */
const onAvg = (r: ModelSummary, flow: string, bal: string) => {
  const i = last(r), a = at(r, bal, i), p = i > 0 ? at(r, bal, i - 1) : null
  return div(at(r, flow, i), fin(a) && fin(p) ? (a + p) / 2 : a)
}
const s = (key: string, years?: number) => (r: ModelSummary) => valueOf(r, key, null, years)
const growth = (k: string) => (r: ModelSummary) => cagr(line(r, k), last(r), 1)

const VAL = 'Valuation', GRO = 'Growth', RET = 'Profitability and returns', BS = 'Balance sheet', RISK = 'Quality and risk'
// the shareholding kept with each model (the latest filing its Shareholding page read), as Screens reads it
const OWN = 'Shareholding'
const CHEAP = '↓ cheaper', UP = '↑ better', FAST = '↑ faster', SAFE = '↓ safer'
export const ROWS: Row[] = [
  { key: 'cmp', label: 'CMP (current market price), Rs', group: VAL, unit: 'rs', kind: 'all', dir: 0, of: r => fin(r.price) ? r.price : null },
  ...(['bear', 'base', 'bull'] as const).map((c): Row => ({ key: `fv_${c}`, label: `Fair value, ${c} case, Rs`, group: VAL, unit: 'rs', kind: 'all', dir: 0,
    of: r => r.values?.[c] ?? null })),
  { key: 'upside', label: 'Upside to base-case fair value', group: VAL, unit: 'pct', kind: 'all', dir: 1, better: '↑ more', of: s('upside') },
  { key: 'pe', label: 'P/E', group: VAL, unit: 'x', kind: 'all', dir: -1, better: CHEAP, of: s('pe') },
  { key: 'ev_ebitda', label: 'EV/EBITDA', group: VAL, unit: 'x', kind: 'co', dir: -1, better: CHEAP, of: s('ev_ebitda') },
  { key: 'pb', label: 'P/B', group: VAL, unit: 'x', kind: 'all', dir: -1, better: CHEAP, of: s('pb') },
  // dividends paid in the last reported year over today's market cap
  { key: 'div_yield', label: 'Dividend yield', group: VAL, unit: 'pct', kind: 'all', dir: 1, better: '↑ higher', of: r => div(at(r, 'dividend'), r.mcap ?? null) },
  { key: 'payout', label: 'Dividend payout (dividends ÷ PAT)', group: VAL, unit: 'pct', kind: 'all', dir: 0, of: s('payout') },
  { key: 'dps_cagr5', label: 'Dividend per share (DPS) CAGR, 5 years', group: VAL, unit: 'pct', kind: 'all', dir: 1, better: FAST, of: s('dps_cagr', 5) },
  { key: 'div_streak', label: 'Years in a row with a dividend', group: VAL, unit: 'n', kind: 'all', dir: 1, better: '↑ longer',
    of: r => { const v = line(r, 'dividend'); let n = 0; for (let j = v.length - 1; j >= 0 && fin(v[j]) && v[j]! > 0; j--) n++; return v.length ? n : null } },
  ...([3, 5, 10] as const).flatMap((k): Row[] => [
    { key: `rev_cagr${k}`, label: `Revenue CAGR, ${k} years`, group: GRO, unit: 'pct', kind: 'all', dir: 1, better: FAST, of: s('rev_cagr', k) },
    { key: `ebitda_cagr${k}`, label: `EBITDA CAGR, ${k} years`, group: GRO, unit: 'pct', kind: 'co', dir: 1, better: FAST, of: s('ebitda_cagr', k) },
    { key: `pat_cagr${k}`, label: `PAT CAGR, ${k} years`, group: GRO, unit: 'pct', kind: 'all', dir: 1, better: FAST, of: s('pat_cagr', k) },
  ]),
  { key: 'rev_growth', label: 'Revenue growth, latest year', group: GRO, unit: 'pct', kind: 'all', dir: 1, better: FAST, of: growth('revenue') },
  { key: 'ebitda_growth', label: 'EBITDA growth, latest year', group: GRO, unit: 'pct', kind: 'co', dir: 1, better: FAST, of: growth('ebitda') },
  { key: 'pat_growth', label: 'PAT growth, latest year', group: GRO, unit: 'pct', kind: 'all', dir: 1, better: FAST, of: growth('pat') },
  { key: 'ebitda_margin', label: 'EBITDA margin', group: RET, unit: 'pct', kind: 'co', dir: 1, better: UP, of: s('ebitda_margin') },
  { key: 'net_margin', label: 'PAT margin', group: RET, unit: 'pct', kind: 'co', dir: 1, better: UP, of: s('net_margin') },
  { key: 'roe', label: 'ROE', group: RET, unit: 'pct', kind: 'all', dir: 1, better: UP, of: s('roe') },
  { key: 'roce', label: 'ROCE', group: RET, unit: 'pct', kind: 'co', dir: 1, better: UP, of: s('roce') },
  { key: 'cfo_pat', label: 'Cash conversion (CFO/PAT), 3 years', group: RET, unit: 'x', kind: 'co', dir: 1, better: UP, of: s('cfo_pat', 3) },
  { key: 'nim', label: 'NIM (net interest income on average assets)', group: RET, unit: 'pct', kind: 'lender', dir: 1, better: UP, of: r => onAvg(r, 'nii', 'total_assets') },
  { key: 'roa', label: 'RoA (profit on average assets)', group: RET, unit: 'pct', kind: 'lender', dir: 1, better: UP, of: r => onAvg(r, 'pat', 'total_assets') },
  { key: 'nd_ebitda', label: 'Net debt/EBITDA', group: BS, unit: 'x', kind: 'co', dir: -1, better: SAFE, of: s('nd_ebitda') },
  { key: 'de', label: 'Debt/equity', group: BS, unit: 'x', kind: 'co', dir: -1, better: SAFE, of: s('de') },
  { key: 'int_cover', label: 'Interest cover (EBIT/interest)', group: BS, unit: 'x', kind: 'co', dir: 1, better: SAFE.replace('↓', '↑'),
    of: r => { const p = at(r, 'pbt'), i = at(r, 'interest'); return fin(p) && fin(i) && i > 0 ? (p + i) / i : null } },
  { key: 'wc_days', label: 'Working-capital days (receivables + inventory − payables)', group: BS, unit: 'd', kind: 'co', dir: -1, better: '↓ leaner',
    of: r => { const a = at(r, 'receivables'), b = at(r, 'inventory'), c = at(r, 'payables'), v = at(r, 'revenue')
      return fin(a) && fin(b) && fin(c) && fin(v) && v > 0 ? (a + b - c) / v * 365 : null } },
  { key: 'gnpa', label: 'Gross NPA (bad loans), % of loans', group: BS, unit: 'pct', kind: 'lender', dir: -1, better: SAFE, of: r => at(r, 'gnpa_pct') },
  { key: 'cet1', label: 'CET1 / CRAR, as filed', group: BS, unit: 'pct', kind: 'lender', dir: 1, better: '↑ stronger', of: r => at(r, 'cet1') },
  { key: 'flags', label: 'Warning signs (rules)', group: RISK, unit: 'n', kind: 'all', dir: -1, better: '↓ fewer', of: r => fin(r.flags) ? r.flags : null },
  { key: 'piotroski', label: 'Piotroski F-score', group: RISK, unit: 'n', kind: 'co', dir: 1, better: UP, of: r => r.quality?.piotroski?.score ?? null },
  { key: 'altman', label: 'Altman Z-score', group: RISK, unit: 'num', kind: 'co', dir: 1, better: SAFE.replace('↓', '↑'),
    same: r => r.quality?.altman?.model ?? null, of: r => r.quality?.altman?.z ?? null },
  { key: 'rsi', label: 'RSI, 14 days (0 to 100)', group: RISK, unit: 'num', kind: 'all', dir: 0, of: s('rsi') },
  { key: 'px_sma200', label: 'Price against its 200-day average', group: RISK, unit: 'pct', kind: 'all', dir: 0, of: s('px_sma200') },
  { key: 'promoter', label: 'Promoter stake, % of shares', group: OWN, unit: 'pct', kind: 'all', dir: 0, of: s('promoter') },
  { key: 'promoter_chg', label: 'Change in promoter stake over a year', group: OWN, unit: 'pp', kind: 'all', dir: 1, better: '↑ more', of: s('promoter_chg') },
  { key: 'pledge', label: 'Promoter shares pledged, % of their holding', group: OWN, unit: 'pct', kind: 'all', dir: -1, better: SAFE, of: s('pledge') },
  { key: 'fpi', label: 'FPI stake (foreign portfolio investors)', group: OWN, unit: 'pct', kind: 'all', dir: 0, of: s('fpi') },
  { key: 'dii', label: 'DII stake (domestic institutions)', group: OWN, unit: 'pct', kind: 'all', dir: 0, of: s('dii') },
]
export const GROUPS = [VAL, GRO, RET, BS, RISK, OWN]

/** The rows that mean something for every picked company: a bank or NBFC mixed with other companies gets only the
 * common rows (mixed: true), lenders alone add their own, other companies theirs. */
export function rowsFor(cos: ModelSummary[]): { rows: Row[]; mixed: boolean; lenders: boolean } {
  const n = cos.filter(r => r.lender).length
  const mixed = n > 0 && n < cos.length, lenders = n > 0 && !mixed
  return { rows: ROWS.filter(r => r.kind === 'all' || (!mixed && r.kind === (lenders ? 'lender' : 'co'))), mixed, lenders }
}

/** Which columns hold the best value on a row (ties all count); none with fewer than two values, no direction, or
 * values on different bases. */
export function best(row: Row, cos: ModelSummary[]): Set<number> {
  const vals = cos.map(row.of)
  const have = vals.filter(fin)
  if (!row.dir || have.length < 2) return new Set()
  if (row.same && new Set(cos.filter((_, i) => fin(vals[i])).map(row.same)).size > 1) return new Set()
  const top = row.dir > 0 ? Math.max(...have) : Math.min(...have)
  return new Set(vals.flatMap((v, i) => (v === top ? [i] : [])))
}

/** The slugs an address picks: ?c=tcs,infosys -> ['tcs', 'infosys']; at most five, each once, nothing odd. */
export function slugsOf(search: string): string[] {
  const c = new URLSearchParams(search).get('c') ?? ''
  return [...new Set(c.split(',').map(x => x.trim()).filter(x => /^[a-z0-9-]{1,80}$/.test(x)))].slice(0, MAX)
}
export const compareHref = (slugs: string[]) => slugs.length ? `/compare?c=${slugs.slice(0, MAX).join(',')}` : '/compare'
const slugOf = (id: string) => id.slice(0, id.indexOf('/'))

/** A tag's, list's or index's companies to compare: those in `group` among `all` (already A to Z), the first five, and
 * a line saying what was picked. */
export function groupPicks(all: ModelSummary[], group: Set<string>, what: string): { slugs: string[]; note: string } {
  const got = all.map(r => slugOf(r.id)).filter(s => group.has(s))
  return { slugs: got.slice(0, MAX), note: `${what}: ${got.length > MAX ? `the first five of its ${got.length} companies, A to Z.`
    : got.length < 2 ? `${got.length ? 'one company' : 'no company'} in your library; add more to compare.` : `its ${got.length} companies.`}` }
}

/** The picked companies at their latest saved version, in the order picked; a slug not in the library is left out. */
export function picked(rows: ModelSummary[], slugs: string[]): ModelSummary[] {
  const all = latestRows(rows)
  return slugs.flatMap(s => all.filter(r => slugOf(r.id) === s).slice(0, 1))
}

/** A company and its peers, as library slugs: a peer is in the library when its NSE symbol (or Yahoo ticker, .NS/.BO
 * left off) is a library company's symbol or ticker, or its name is the company's name (peers picked from statements
 * saved in the browser). Peers not in the library are left out. */
export function peerSlugs(rows: ModelSummary[], self: string, peers: string[]): string[] {
  const bare = (t: string | null | undefined) => (t ?? '').trim().toUpperCase().replace(/\.(NS|BO)$/, '')
  const want = new Set(peers.map(bare).filter(Boolean))
  const found = latestRows(rows).filter(r => slugOf(r.id) !== self && [r.symbol, r.ticker, r.company].some(x => want.has(bare(x)))).map(r => slugOf(r.id))
  return [self, ...found].slice(0, MAX)
}

/** Fiscal years with a reported value for any picked company, the last ten, and each company's value per year. */
export function series(cos: ModelSummary[], of: (r: ModelSummary, i: number) => number | null): { years: string[]; values: (number | null)[][] } {
  const years = [...new Set(cos.flatMap(r => r.history?.years ?? []))].filter(y => /^FY\d{4}$/.test(y)).sort().slice(-10)
  const values = cos.map(r => years.map(y => { const i = r.history?.years.indexOf(y) ?? -1; if (i < 0) return null; const v = of(r, i); return fin(v) ? v : null }))
  return { years: years.filter((_, j) => values.some(v => v[j] != null)), values: values.map(v => v.filter((_, j) => values.some(w => w[j] != null))) }
}
export const revenueAt = (r: ModelSummary, i: number) => at(r, 'revenue', i)
export const marginAt = (r: ModelSummary, i: number) => div(at(r, 'ebitda', i), at(r, 'revenue', i))
/** Each line as 100 at its first value, so a small company's growth reads beside a large one's. */
export const indexed = (v: (number | null)[]) => { const b = v.find(fin); return v.map(x => fin(x) && b && b > 0 ? x / b * 100 : null) }

/** The comparison as CSV for Excel: one row per measure, a column per company; percentages as 12.5 (with % in the
 * unit), others as they read. */
export function toCsv(cos: ModelSummary[], names: string[]): string {
  const { rows } = rowsFor(cos)
  const unit = (u: Unit) => ({ rs: 'Rs', pct: '%', pp: 'pp', x: 'times', d: 'days', n: 'count', num: '' })[u]
  const num = (v: number | null, u: Unit) => v == null ? '' : String(+(u === 'pct' || u === 'pp' ? v * 100 : v).toFixed(u === 'd' || u === 'n' ? 0 : 2))
  const lines = [['Group', 'Measure', 'Unit', 'Better', ...names], ...rows.map(r => [r.group, r.label, unit(r.unit), r.better ?? '', ...cos.map(c => num(r.of(c), r.unit))])]
  return csv(lines)
}

/** A short tag for each chart line's end (the chart leaves about seven letters): the name's first word, or, where two
 * names share it (Tata Motors, Tata Steel), each one's initials (TM, TS), numbered if those still clash. */
export function chartTags(names: string[]): string[] {
  const first = names.map(n => n.split(/\s+/)[0].slice(0, 7))
  const tags = first.map((t, i) => first.indexOf(t) === first.lastIndexOf(t) ? t
    : names[i].split(/\s+/).filter(Boolean).map(w => w[0].toUpperCase()).join('').slice(0, 4))
  return tags.map((t, i) => tags.indexOf(t) === tags.lastIndexOf(t) ? t : `${t} ${tags.slice(0, i + 1).filter(x => x === t).length}`)
}
