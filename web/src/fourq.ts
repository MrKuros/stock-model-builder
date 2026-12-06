/** Summary's four questions: is the price below the estimate, is the business healthy, what could go wrong, what
 * changed. Each answer is a mark (green, amber, red, or none when the data isn't there), a word that says the same
 * thing as the colour, and one plain sentence. Rules only, on numbers the model already has; no advice. */
import { fmt, fy, rs, type Forensic, type Severity } from './lib'

export type Mark = 'green' | 'amber' | 'red' | 'none'
export interface Answer { mark: Mark; word: string; text: string }

/** The rules of thumb, in one place. General cut-offs for every company, never one company's numbers. Each pair is
 * [green up to / from here, amber up to / from here]; past the second number is red. Where the forensic rules in the
 * backend already have a cut-off, the same number is used, so this card and Risks & forensics agree. */
export const RULES = {
  // net debt / EBITDA, the years of operating profit it takes to repay net debt (model.ND_EBITDA): lenders are
  // comfortable under 2; past 3.5 loan terms start to bite
  netDebtEbitda: [2, 3.5],
  // share of the last 5 years with positive free cash flow: 4 of 5 is steady, under half is a business that eats cash
  fcfPositive: [0.8, 0.5],
  // return on capital employed (RoCE), or return on equity (RoE) for an insurer: 15% is good; under 10% is about what
  // the money costs, so growth adds little value
  returns: [0.15, 0.10],
  // a bank's or NBFC's gross bad loans (GNPA) as a share of loans (lender.GNPA_LEVEL)
  gnpa: [0.03, 0.06],
  // a bank's core capital ratio (CET1) as filed (lender.CET1_LOW); RBI's minimum with buffer is 8%
  cet1: [0.11, 0.09],
  // an NBFC's capital ratio (CRAR) (lender.CRAR_LOW); RBI's minimum is 15%
  crar: [0.165, 0.15],
  // return on assets (RoA) for a lender: 1% is the usual mark of a sound bank, under 0.5% is thin
  roa: [0.01, 0.005],
  // an insurer's solvency, times what IRDAI requires (insurer.SOLVENCY_LOW); 1.5 is IRDAI's control level
  solvency: [1.7, 1.5],
  // a general insurer's combined ratio, claims and costs per rupee of premium (insurer.COMBINED_LEVEL)
  combined: [1.05, 1.10],
  // results against the forecast: up to 2% short is in line; more than 10% short is well behind
  results: [0.02, 0.10],
} as const satisfies Record<string, readonly [number, number]>

/** A value against [good, bad]: green, amber or red. lower = smaller is better (debt, bad loans). */
export function level(x: number, [good, bad]: readonly [number, number], lower = false): Mark {
  if (lower) return x <= good ? 'green' : x <= bad ? 'amber' : 'red'
  return x >= good ? 'green' : x >= bad ? 'amber' : 'red'
}

/** Several checks into one mark: none with fewer than two known; red when two or more are red; amber when any is
 * amber or red; else green. ponytail: one red among greens reads amber, so a single weak year doesn't paint it red. */
export function combine(marks: Mark[]): Mark {
  const known = marks.filter(m => m !== 'none')
  if (known.length < 2) return 'none'
  if (known.filter(m => m === 'red').length >= 2) return 'red'
  return known.some(m => m !== 'green') ? 'amber' : 'green'
}

const pc = (v: number) => fmt(v, 'pct')
const pos = (v: number | null | undefined) => (v != null && v > 0 ? v : null)
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
/** "a, b and c" */
const list = (xs: string[]) => (xs.length > 1 ? `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}` : xs[0] ?? '')

/** 1. Is the price below the estimate? Price against the base estimate, and the bear–bull range around it. */
export function priceAnswer(price: number | null, v: { bear: number | null; base: number | null; bull: number | null }, mid = 'base'): Answer {
  const base = pos(v.base), bear = pos(v.bear), bull = pos(v.bull)
  if (base == null) return { mark: 'none', word: 'No estimate', text: 'The model gives no positive fair value yet, so there is nothing to compare the price with.' }
  if (price == null) return { mark: 'none', word: 'No price', text: `No current price entered. The ${mid} estimate is Rs ${rs(base)} a share.` }
  const P = `The price, Rs ${rs(price)},`, B = `the ${mid} estimate, Rs ${rs(base)},`
  const range = bear != null && bull != null ? `Rs ${rs(bear)} to Rs ${rs(bull)}` : null
  // the gap measured from the price, as everywhere else on the site ("31% downside"), so the two never disagree
  const off = `${Math.round(Math.abs(base / price - 1) * 100)}%`
  if (bear != null && price < bear) return { mark: 'green', word: 'Below range', text: `${P} is below the whole estimate range (${range ?? `from Rs ${rs(bear)}`}); ${B} is ${off} above it.` }
  if (price <= base) return { mark: 'green', word: 'Below', text: `${P} is below ${B} which is ${off} above it${range ? ` (range ${range})` : ''}.` }
  if (bull == null || price <= bull) return { mark: 'amber', word: 'Above', text: `${P} is inside the estimate range${range ? ` (${range})` : ''}; ${B} is ${off} below it.` }
  return { mark: 'red', word: 'Above range', text: `${P} is above the whole estimate range (${range ?? `up to Rs ${rs(bull)}`}); ${B} is ${off} below it.` }
}

const HEALTH: Record<Mark, string> = { green: 'Strong', amber: 'Mixed', red: 'Weak', none: 'Not known' }
type Check = [Mark, string]
function health(checks: Check[], missing: string[]): Answer {
  const mark = combine(checks.map(c => c[0]))
  const said = list(checks.map(c => c[1]))
  const gap = missing.length ? `${cap(list(missing))} not available.` : ''
  return { mark, word: HEALTH[mark], text: mark === 'none' ? `Not enough figures to judge. ${said ? `${cap(said)}.` : ''} ${gap}`.trim()
    : `${cap(said)}.${gap ? ` ${gap}` : ''}` }
}

/** 2. Is the business healthy? A company: debt, free cash flow and returns from its reported years. */
export function companyHealth(x: { ndEbitda: number | null | undefined; fcf: (number | null | undefined)[]; roce: number | null | undefined; year: string }): Answer {
  const checks: Check[] = [], missing: string[] = []
  const nd = x.ndEbitda
  if (nd == null) missing.push('net debt to operating profit')
  else checks.push(nd <= 0 ? ['green', 'no net debt (more cash than borrowings)']
    : [level(nd, RULES.netDebtEbitda, true), `net debt equal to ${nd.toFixed(1)} years of operating profit (EBITDA)`])
  const f = x.fcf.slice(-5).filter((v): v is number => v != null)
  if (f.length < 3) missing.push('free cash flow history')
  else {
    const k = f.filter(v => v > 0).length
    checks.push([level(k / f.length, RULES.fcfPositive), `free cash flow positive in ${k} of the last ${f.length} years`])
  }
  if (x.roce == null) missing.push('return on capital')
  else checks.push([level(x.roce, RULES.returns), `a ${pc(x.roce)} return on capital (RoCE) in ${fy(x.year)}`])
  return health(checks, missing)
}

/** 2, for a bank or NBFC: bad loans, capital and return on assets. CET1 when filed (banks), else CRAR (NBFCs). */
export function lenderHealth(x: { gnpa: number | null | undefined; cet1: number | null | undefined; crar: number | null | undefined; roa: number | null | undefined; year: string }): Answer {
  const checks: Check[] = [], missing: string[] = []
  if (x.gnpa == null) missing.push('bad loans (GNPA)')
  else checks.push([level(x.gnpa, RULES.gnpa, true), `bad loans (GNPA) at ${pc(x.gnpa)} of loans`])
  if (x.cet1 != null) checks.push([level(x.cet1, RULES.cet1), `capital (CET1) at ${pc(x.cet1)}`])
  else if (x.crar != null) checks.push([level(x.crar, RULES.crar), `capital (CRAR) at ${pc(x.crar)}`])
  else missing.push('the capital ratio')
  if (x.roa == null) missing.push('return on assets')
  else checks.push([level(x.roa, RULES.roa), `a ${pc(x.roa)} return on assets (RoA) in ${fy(x.year)}`])
  return health(checks, missing)
}

/** 2, for an insurer: solvency, the combined ratio (general insurers only) and return on equity. */
export function insurerHealth(x: { solvency: number | null | undefined; combined: number | null | undefined; roe: number | null | undefined; life: boolean; year: string }): Answer {
  const checks: Check[] = [], missing: string[] = []
  if (x.solvency == null) missing.push('solvency')
  else checks.push([level(x.solvency, RULES.solvency), `solvency at ${x.solvency.toFixed(2)} times the required level`])
  if (!x.life) {
    if (x.combined == null) missing.push('the combined ratio')
    else checks.push([level(x.combined, RULES.combined, true), `claims and costs at ${pc(x.combined)} of premiums (combined ratio)`])
  }
  if (x.roe == null) missing.push('return on equity')
  else checks.push([level(x.roe, RULES.returns), `a ${pc(x.roe)} return on equity (RoE) in ${fy(x.year)}`])
  return health(checks, missing)
}

const RISK: Partial<Record<Severity, [Mark, string]>> = { high: ['red', 'Serious'], medium: ['amber', 'Watch'], low: ['green', 'Minor'] }
/** 3. What could go wrong? The forensic flags by severity, the top two named, and the promoter pledge when known. */
export function riskAnswer(fs: Forensic[] | null | undefined, title: (f: Forensic) => string = f => f.title): Answer {
  if (!fs?.length) return { mark: 'none', word: 'Not checked', text: 'The red-flag checks haven’t run on this model yet.' }
  const by = (s: Severity) => fs.filter(f => f.severity === s)
  const high = by('high'), medium = by('medium'), low = by('low')
  const n = high.length + medium.length + low.length
  const worst = high.length ? 'high' : medium.length ? 'medium' : low.length ? 'low' : null
  const [mark, word] = worst ? RISK[worst]! : ['green', 'None found'] as const
  const counts = list([[high.length, 'high'], [medium.length, 'medium'], [low.length, 'low']].filter(([k]) => k).map(([k, w]) => `${k} ${w}`))
  // mid-sentence: "weak cash conversion", but acronyms keep their capitals ("RoE", "GNPA")
  const top = [...high, ...medium].slice(0, 2).map(title).map(t => /^[A-Z][a-z]/.test(t) ? t[0].toLowerCase() + t.slice(1) : t)
  const ran = fs.length - by('not_checked').length
  const flags = !n ? `No red flags in the ${ran} check${ran === 1 ? '' : 's'} that could run.`
    : `${n} red flag${n === 1 ? '' : 's'} (${counts})${top.length ? `: ${list(top)}` : ''}.`
  const p = fs.find(f => f.key === 'pledge')
  const pledge = !p ? '' : p.value != null ? ` Promoters have pledged ${pc(p.value)} of their shares.` : ' Promoter pledge not known yet (needs the annual report).'
  return { mark, word, text: flags + pledge }
}

/** 4. What changed? New full-year results not yet reviewed come first; else the latest quarters against the forecast's
 * run-rate (the backend's status: ahead, in line, behind); else nothing new since the model was saved. */
export function changeAnswer(x: {
  annual?: { year: string; label: string; err: number | null } | null
  quarter?: { name: string; status: 'ahead' | 'behind' | 'in_line' | null; gaps: [string, number | null][] } | null
  latest: string; saved: string | null
}): Answer {
  const words = (gs: [string, number | null][]) => {
    const known = gs.filter((g): g is [string, number] => g[1] != null)
    const on = known.filter(g => Math.abs(g[1]) < 0.0005).map(g => g[0]) // lines exactly on forecast, said once together
    const off = known.filter(g => Math.abs(g[1]) >= 0.0005).map(([l, g]) => `${l} ${pc(Math.abs(g))} ${g >= 0 ? 'ahead' : 'behind'}`)
    return list([...off, ...(on.length ? [`${list(on)} on forecast`] : [])])
  }
  const [inLine, far] = RULES.results
  if (x.annual) {
    const e = x.annual.err
    const mark: Mark = e == null ? 'none' : e >= -inLine ? 'green' : e >= -far ? 'amber' : 'red'
    const word = e == null ? 'New results' : e >= inLine ? 'Ahead' : e >= -inLine ? 'In line' : e >= -far ? 'Behind' : 'Well behind'
    return { mark, word, text: `New ${fy(x.annual.year)} results, not yet reviewed${e == null ? '.' : `: ${x.annual.label.toLowerCase()} ${pc(Math.abs(e))} ${e >= 0 ? 'ahead of' : 'behind'} the forecast.`}` }
  }
  const q = x.quarter
  if (q?.status) {
    const worst = Math.min(0, ...q.gaps.map(g => g[1] ?? 0))
    const [mark, word]: [Mark, string] = q.status === 'ahead' ? ['green', 'Ahead'] : q.status === 'in_line' ? ['green', 'In line']
      : worst < -far ? ['red', 'Well behind'] : ['amber', 'Behind']
    const said = words(q.gaps)
    return { mark, word, text: `Latest results (${q.name}) against the forecast${said ? `: ${said}` : `: ${word.toLowerCase()}`}.` }
  }
  return { mark: 'none', word: 'Nothing new', text: `No results newer than the model${x.saved ? ` (saved ${x.saved})` : ''}; latest filed: ${x.latest}.` }
}
