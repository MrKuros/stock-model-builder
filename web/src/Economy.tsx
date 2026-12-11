import { useState } from 'react'
import { api, clock, noNegZero } from './lib'
import { Notice } from './ui/Notice'
import { PageHead } from './ui/PageHead'
import { LineChart, useCached } from './Risk'

export interface EcoPoint { date: string; value: number }
export interface EcoSeries {
  key: 'cpi' | 'wpi' | 'iip' | 'gdp' | 'repo' | 'gsec10'; name: string; meaning: string; frequency: string; unit: string
  latest: EcoPoint & { period: string; since?: string }; points: EcoPoint[]; release: string
  bases: { base: string; from: string; to: string }[]; source: 'MoSPI' | 'RBI'; link: string | null; cite: string | null
}
export interface EconomyData { series: EcoSeries[]; problems: string[]; fetched: string; error: string | null }

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const month = (iso: string) => `${MON[+iso.slice(5, 7) - 1]} ${iso.slice(0, 4)}`
const day = (iso: string) => `${+iso.slice(8, 10)} ${month(iso)}`
/** A rate with a typographic minus, never −0: 2 decimals for the latest figure, 1 on a chart's axis. */
const pct = (v: number, d = 2) => `${noNegZero(v.toFixed(d)).replace('-', '−')}%`
const mi = (iso: string) => +iso.slice(0, 4) * 12 + +iso.slice(5, 7) - 1
const monthEnd = (i: number) => new Date(Date.UTC(Math.floor(i / 12), i % 12 + 1, 0)).toISOString().slice(0, 10)
/** One point a month, with a month that has no figure left empty: the chart breaks there (the months between RBI's
 * latest handbook and today's yield) instead of drawing a straight line across. */
function monthly(pts: EcoPoint[]) {
  const out: { date: string; value: number | null }[] = []
  for (const p of pts) {
    for (let i = out.length ? mi(out[out.length - 1].date) + 1 : mi(p.date); i < mi(p.date); i++) out.push({ date: monthEnd(i), value: null })
    out.push(p)
  }
  return out
}

/** GET /api/economy once a session (backend/economy.py); errors come back as `error` and are asked again next time. */
export const useEconomy = (tries = 0) => useCached<EconomyData>(tries ? `economy ${tries}` : 'economy', () => api<Omit<EconomyData, 'error'>>('/api/economy').then(d => ({ ...d, error: null })))
/** One series of the answer, if it came. */
export const ecoSeries = (d: EconomyData | null, key: EcoSeries['key']) => d?.series?.find(s => s.key === key) ?? null

/** The source in one closed line, the full citation and link inside; the RBI rate's last change stays in view. */
function Source({ s }: { s: EcoSeries }) {
  if (s.source === 'RBI') return <details className="eco-src small muted"><summary>Source: RBI{s.latest.since && <> · last changed {day(s.latest.since)}</>}</summary>{s.cite}.</details>
  const bases = s.bases.length > 1 ? ` Base year ${s.bases[s.bases.length - 1].base} from ${month(s.bases[s.bases.length - 1].from)}, base ${s.bases[0].base} before.` : ''
  return <details className="eco-src small muted"><summary>Source: MoSPI</summary>
    {s.release}.{bases}{s.link && <> <a href={s.link} target="_blank" rel="noopener noreferrer">Open on eSankhyiki</a></>}</details>
}

/** Economy: India's main economic numbers from MoSPI and RBI, the latest and about ten years back, each with a plain
 * meaning, a small chart and its source. Two of them feed the DCF's inputs on Valuation. */
export default function Economy() {
  const [tries, setTries] = useState(0) // Try again asks afresh: a new cache key
  const data = useEconomy(tries)
  const series = data?.series ?? []
  const cpi = ecoSeries(data, 'cpi'), gsec = ecoSeries(data, 'gsec10'), repo = ecoSeries(data, 'repo')
  return (
    <main id="main" className="page eco-page" tabIndex={-1} aria-busy={!data}>
      <PageHead label="Library" title="Economy" purpose={<>India’s main economic numbers over ten years, from MoSPI (the statistics ministry) and RBI (the central bank).</>}
        loading={!data} answer={cpi && gsec && <>CPI inflation {pct(cpi.latest.value)} ({cpi.latest.period}); the 10-year bond yield, a DCF’s risk-free rate,
          {' '}{pct(gsec.latest.value)} ({gsec.latest.period}){repo && <>; repo rate {pct(repo.latest.value)}</>}.</>} />

      {data?.error && <Notice kind="error" title="The economy figures couldn’t be read." action={<button type="button" className="btn" onClick={() => setTries(t => t + 1)}>Try again</button>}>
        {data.error} The figures are also on <a href="https://esankhyiki.mospi.gov.in/" target="_blank" rel="noopener noreferrer">MoSPI’s eSankhyiki</a> and <a href="https://www.rbi.org.in/" target="_blank" rel="noopener noreferrer">RBI’s site</a>.</Notice>}
      {data && !data.error && data.problems.length > 0 && <Notice kind="warn" title="Some figures are missing.">{data.problems.join(' ')}</Notice>}

      {!data?.error && <section aria-labelledby="eco-h">
        <h2 id="eco-h" className="sr">Latest figures</h2>
        {!data && <div className="skel-block" aria-hidden="true" />}
        {series.length > 0 && <ul className="eco-list">{series.map(s => { const pts = s.frequency === 'quarterly' ? s.points : monthly(s.points); return <li key={s.key} className="eco-card" id={`eco-${s.key}`}>
          <h3>{s.name}</h3>
          <p className="eco-now"><b className="num">{pct(s.latest.value)}</b> <span className="small muted">{s.latest.period}</span></p>
          <p className="small">{s.meaning}</p>
          {pts.length > 1 && <LineChart dates={pts.map(p => p.date)} label={s.name} step={s.frequency === 'quarterly' ? 'quarter' : 'month'} fmtY={v => pct(v, 1)}
            lines={[{ key: s.key, cls: 'px', values: pts.map(p => p.value), main: true }]} />}
          <Source s={s} />
        </li> })}</ul>}
        {data && !data.error && <p className="small muted eco-read">Read {clock(data.fetched)}. Figures are fetched from MoSPI and RBI when this page opens and kept a few
          hours; the charts show {series.some(s => s.frequency === 'quarterly') ? 'months, and quarters for GDP' : 'months'}.</p>}
      </section>}

      <details className="fold eco-terms" id="eco-use">
        <summary>How they feed a valuation</summary>
        <dl>
          <div><dt>Risk-free rate</dt><dd>A DCF starts the cost of equity from the return on a loan with no default risk. In India that is usually the
            10-year government bond yield. On a company’s Valuation page you can use today’s yield with one click.</dd></div>
          <div><dt>Terminal growth</dt><dd>The growth a DCF assumes for ever after the forecast years. It should not run far above inflation plus the
            economy’s real growth; below inflation, the business shrinks once price rises are taken out. Valuation shows the latest CPI inflation beside it.</dd></div>
          <div><dt>Base year</dt><dd>Price and output indexes are measured against a base year. When MoSPI moves to a new base, this page uses the new
            series from its first month and the old one before.</dd></div>
        </dl>
      </details>
    </main>
  )
}
