import { NAMES, fmt, gap, money, type ModelDoc, type Parsed, type Projection, type Scenario } from './lib'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

const CASES: Scenario[] = ['bear', 'base', 'bull']
const same = (a: number[] | undefined, b: number[]) => !!a && a.length === b.length && a.every((x, i) => Math.abs(x - b[i]) < 1e-12)

/** The Analyst case: an imported workbook's own forecast years (its E columns), valued at the same WACC and terminal
 * growth as the three cases, beside the base case year by year. "Use as … case" copies its drivers in, year by year;
 * the rule defaults are never replaced without that click, and the effect bar undoes it. */
export function AnalystPanel({ parsed, doc, setDoc, projection }: {
  parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; projection: Projection | null
}) {
  const a = projection?.analyst
  if (!a) return null
  const span = `${a.years[0]}–${a.years[a.years.length - 1]}`
  if (a.error && !a.rows) return <section className="blk" id="analyst" aria-labelledby="an-h">
    <h2 id="an-h">Analyst case</h2>
    <Notice kind="info">{a.error}</Notice>
  </section>
  const drivers = a.drivers!, rows = a.rows!
  const base = projection!.scenarios.base, years = projection!.years
  const at = (t: number) => years.indexOf(a.years[t]) // the base case's same year, -1 when beyond its horizon
  const lastRev = parsed.company.hist[parsed.company.hist.length - 1].revenue as number
  const num = (i: number, k: string) => base[i][k] as number // projected rows always carry these lines
  const baseGrowth = (t: number) => { const i = at(t); return i < 0 ? null : num(i, 'revenue') / (i ? num(i - 1, 'revenue') : lastRev) - 1 }
  const baseMargin = (t: number) => { const i = at(t); return i < 0 ? null : num(i, 'ebitda') / num(i, 'revenue') }
  const basePat = (t: number) => { const i = at(t); return i < 0 ? null : base[i].pat }
  const value = a.per_share ?? null, ours = projection!.valuation.scenarios.base.per_share
  const inUse = CASES.filter(s => Object.entries(drivers).every(([k, xs]) => same(doc.scenarios[s][k]?.path, xs)))
  const fromBase = Object.entries(a.source ?? {}).filter(([, w]) => w !== 'analyst').map(([k]) => k)
  const labels = Object.fromEntries(parsed.drivers.map(([k, label]) => [k, label]))
  const use = (s: Scenario) => setDoc(d => ({
    ...d,
    scenarios: { ...d.scenarios, [s]: { ...d.scenarios[s], ...Object.fromEntries(Object.entries(drivers).map(([k, xs]) =>
      [k, { start: xs[0], end: xs.length > 1 ? xs[xs.length - 1] : null, path: xs }])) } },
    assumption_sources: { ...d.assumption_sources, [s]: { ...d.assumption_sources[s], ...Object.fromEntries(Object.keys(drivers).map(k => [k, 'analyst'])) } },
  }))
  const line = (label: string, f: (t: number) => number | null | undefined, kind: 'pct' | 'num', cls?: string) =>
    <tr className={cls}><th scope="row">{label}</th>{a.years.map((y, t) => { const x = f(t); return <td key={y} className="num">{x == null ? '–' : kind === 'pct' ? fmt(x, 'pct') : money(x)}</td> })}</tr>
  return (
    <section className="blk" id="analyst" aria-labelledby="an-h">
      <h2 id="an-h">Analyst case <span className="cnt">your workbook’s forecast, {span}</span></h2>
      <p>{value != null && value > 0
        ? <>On the analyst’s own years, fair value is <span className="num">Rs {money(value)}</span>/share
          {ours != null && ours > 0 && <> against the base case’s <span className="num ours">Rs {money(ours)}</span> ({gap(ours, value)})</>}.</>
        : projection!.valuation.shares == null
          ? <>No value per share yet: enter the share count under Assumptions, and the analyst’s years are valued like the three cases.</>
          : <>No fair value on the analyst’s years: {(a.error ?? 'its final year’s free cash flow is not positive.').replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}</>}
        {' '}<span className="small muted">Same WACC and terminal growth as the three cases; its years are projected by this model’s engine,
          so revenue and net profit come out as the analyst’s.</span></p>
      <TableWrap title="The analyst’s years against the base case" units="Rs crore, % of revenue">
        <table>
          <thead><tr><th scope="col">Line</th>{a.years.map(y => <th scope="col" key={y} className="num">{y}</th>)}</tr></thead>
          <tbody>
            {line('Revenue growth · analyst', t => drivers.growth[t], 'pct')}
            {line('Revenue growth · base case', baseGrowth, 'pct', 'muted')}
            {line('EBITDA margin · analyst', t => drivers.ebitda_margin[t], 'pct')}
            {line('EBITDA margin · base case', baseMargin, 'pct', 'muted')}
            {line('Net profit · analyst', t => rows[t].pat, 'num')}
            {line('Net profit · base case', basePat, 'num', 'muted')}
            {line('Free cash flow to firm · analyst', t => rows[t].fcff, 'num')}
          </tbody>
        </table>
      </TableWrap>
      {(fromBase.length > 0 || (a.dropped?.length ?? 0) > 0) && <p className="small muted">
        {fromBase.length > 0 && <>Not in the workbook’s forecast, so taken from the base case: {fromBase.map(k => labels[k] ?? k).join(', ').toLowerCase()}. </>}
        {a.dropped?.map(x => <span key={`${x.key}${x.year}`}>{x.label} of {fmt(x.value, 'pct')} in {x.year} is outside what the model allows, so the base case’s is used. </span>)}
      </p>}
      <div className="fetch-act">
        {CASES.map(s => <button key={s} type="button" className={s === 'base' ? 'btn' : 'link'} disabled={inUse.includes(s)} onClick={() => use(s)}>
          {inUse.includes(s) ? `In use as the ${NAMES[s].toLowerCase()} case` : `Use as the ${NAMES[s].toLowerCase()} case`}</button>)}
      </div>
      <p className="small muted">Copies the analyst’s drivers into that case, year by year{doc.n > a.years.length ? `; its last year holds for the ${doc.n - a.years.length} later year${doc.n - a.years.length === 1 ? '' : 's'} you project` : ''}.
        Undo puts the case back; editing a driver on Forecast replaces its path.</p>
    </section>
  )
}
