import { useState, type ReactNode } from 'react'
import { useHref } from './route'
import { useAi } from './Sources'
import {
  NAMES, SCENARIOS, api, fmt, fy, money, postJson, qfy, rs, signed, when,
  type LineKind, type ModelDoc, type Parsed, type Projection, type QStatus, type Quarters, type QuarterLine, type QuarterTrack, type Scenario, type ThesisNote, type Tracking, type TrackProposal,
} from './lib'
import { T } from './Term'
import { TableWrap } from './ui/Table'
import { LenderTerms, ago, growth, lenderLines } from './Statements'
export { ResultsReview } from './Guidance'

const HOSTED = import.meta.env.VITE_DEMO === '1'

/** Tracking new results (5.3): your saved forecast against what was reported, by rules. Nothing here changes a number
 * by itself: a missed input becomes a proposal you accept or keep; the note is rewritten only when you press the button. */

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const DAYS = new Set(['dso', 'dio', 'dpo'])
const show = (k: string, x: number | null | undefined) => (DAYS.has(k) ? `${fmt(x, 'days')} days` : fmt(x, 'pct'))
const diffOf = (k: string, d: number) => signed(d, DAYS.has(k) ? 'days' : 'pp')
const errOf = (e: number | null) => signed(e, 'pct')
const sh = (x: number) => (x < 0 ? `−Rs ${rs(-x)}` : `Rs ${rs(x)}`)
const range = (v: Record<Scenario, number | null> | null | undefined) =>
  v && v.bear != null && v.bull != null ? `${sh(Math.min(v.bear, v.bull))}–${sh(Math.max(v.bear, v.bull))}` : 'n/a'
const needs = (x: number | null | undefined) => (x == null ? 'outside −30% to +80%' : fmt(x, 'pct'))

/** Results recorded after you last marked the model reviewed. Both are compared as times: the browser writes UTC
 * ("...Z"), the server local time without a zone (which the browser also reads as local). */
export const unreviewed = (doc: ModelDoc, t: Tracking | null | undefined) =>
  !!t && (!doc.reviewed_at || Date.parse(doc.reviewed_at) < Date.parse(t.was.recorded_at))

/** The newest forecast that some reported year now covers, and that year's scores. */
export function latestScored(t: Tracking | null | undefined) {
  const r = t?.records.slice().reverse().find(x => x.years.length)
  return r ? { rec: r, year: r.years[r.years.length - 1] } : null
}

/** {year: forecast line} for every reported year a saved forecast covered: the newest forecast for each year wins
 * (the pencil marks drawn over the reported bars on Fundamentals and Forecast). */
export function forecastOf(t: Tracking | null | undefined, key: string): Record<string, number> {
  const out: Record<string, number> = {}
  for (const r of t?.records ?? []) for (const y of r.years) {
    const l = y.lines.find(x => x.key === key)
    if (l) out[y.year] = l.forecast
  }
  return out
}

export const Q_WORD: Record<QStatus, string> = { ahead: 'Ahead of run-rate', in_line: 'In line with run-rate', behind: 'Behind run-rate' }
// a margin or ratio is a share already: its gap is in basis points; an amount's in percent of the run-rate
const RATIO = new Set(['ebitda_margin', 'nim', 'credit_cost', 'cost_income', 'gnpa_pct'])
const gapOf = (key: string, g: number | null) => signed(g, RATIO.has(key) ? 'bps' : 'pct')
const TERM: Record<string, ReactNode> = { ebitda_margin: <T k="ebitda_margin" />, pat: <T k="pat" />, nii: <T k="nii" />, ppop: <T k="ppop" />,
  nim: <T k="nim" />, credit_cost: <T k="credit_cost" />, cost_income: <T k="cost_income" />, gnpa_pct: <T k="gnpa">GNPA %</T> }

/** "H1 FY27 behind FY27E run-rate: revenue −2.1%, PAT −8.0%", for the answer line, Summary and the coverage list. */
export function quarterWords(q: Pick<QuarterTrack, 'quarter' | 'period' | 'year' | 'status'> & { rev?: number | null; pat?: number | null; nii?: number | null; lines?: QuarterLine[] }): string {
  const part = (label: string, g: number | null | undefined) => g == null ? null : Math.abs(g) < 0.0005 ? `${label} on forecast` : `${label} ${signed(g, 'pct')}` // never "0.0%"
  // a lender's overall status reads NII and PAT (lender.quarter_track)
  const nii = q.nii ?? q.lines?.find(l => l.key === 'nii')?.gap
  const bits = [nii != null ? part('NII', nii) : part('revenue', q.rev), part('PAT', q.pat)].filter(Boolean)
  // the overall status reads revenue and PAT (model.quarter_track); a margin outside tolerance is said too
  const m = q.lines?.find(l => l.key === 'ebitda_margin')
  const margin = m && m.gap != null && m.status && m.status !== 'in_line' ? `; EBITDA margin ${gapOf('ebitda_margin', m.gap)} ${m.status === 'behind' ? 'behind' : 'ahead'}` : ''
  const where = q.status === 'ahead' ? 'ahead of' : q.status === 'behind' ? 'behind' : q.status === 'in_line' ? 'in line with' : 'vs'
  return `${q.period} ${fy(q.year)} ${where} ${fy(q.year)}E run-rate${bits.length ? `: ${bits.join(', ')}` : ''}${margin}`
}

/** Results tracking, first: the quarters filed in the current forecast year (YTD) against the base case's FY E,
 * seasonally adjusted by last year's same quarters. Rules only; nothing changes an input. */
export function QuarterCard({ q }: { q: QuarterTrack }) {
  const href = useHref()
  const fyq = fy(q.year)
  const lender = q.lines.some(l => l.key === 'nii')
  return (
    <section className="provenance trk" id="quarter" aria-labelledby="q-h" tabIndex={-1}>
      <h2 id="q-h">{q.period} {fyq} vs {fyq}E run-rate <span className="cnt">{q.quarters} quarter{q.quarters > 1 ? 's' : ''} to {qfy(q.through)}</span></h2>
      <p className="serif">{q.status ? <b>{Q_WORD[q.status]}.</b> : null} Run-rate = base-case {fyq}E × the share of last year the same
        {q.quarters > 1 ? ` ${q.quarters} quarters` : ' quarter'} made{q.basis === 'straight' ? <> (last year’s quarters aren’t all filed, so {q.quarters} of 4 is used)</> : null}.</p>
      <TableWrap label={`${q.period} ${fyq} against the ${fyq}E run-rate`}>
        <table className="mini-t trk-t">
          <thead><tr><th scope="col">Rs cr</th><th scope="col" className="r">{q.period} actual</th><th scope="col" className="r">Run-rate</th>
            <th scope="col" className="r">Variance</th><th scope="col" className="r"><T k="yoy" /> vs {fyq}E</th><th scope="col">Status</th></tr></thead>
          <tbody>{q.lines.map(l => {
            const pct = RATIO.has(l.key)
            return <tr key={l.key} className={l.status === 'behind' ? 'miss' : undefined}>
              <th scope="row">{TERM[l.key] ?? l.label}{lender && pct && <span className="muted small"> latest quarter</span>}</th>
              <td className="r num">{pct ? fmt(l.ytd, 'pct') : money(l.ytd)}</td>
              <td className="r num ours">{pct ? `${fmt(l.need, 'pct')} (${l.vs ? `${fy(l.vs)} end` : `${fyq}E`})` : money(l.need)}</td>
              <td className="r num">{gapOf(l.key, l.gap)}</td>
              <td className="r num">{l.yoy == null ? '–' : `${fmt(l.yoy, 'pct')} vs ${fmt(l.fy_growth, 'pct')}`}</td>
              <td>{l.status ? (l.status === 'behind' ? <b>Behind</b> : l.status === 'ahead' ? 'Ahead' : 'In line') : '–'}</td>
            </tr>
          })}</tbody>
        </table>
      </TableWrap>
      <p className="small-note">Assumptions unchanged; to revise, open <a href={href('forecast', 'growth')}>Forecast</a>.</p>
      <details className="fold"><summary>When a line reads in line</summary>
        {lender
          ? <p className="small-note">NII within 2%, PPOP and PAT within 5%, provisions within 10% of the run-rate; NIM within 15 bps,
              credit cost within 25 bps and cost-to-income within 200 bps of {fyq}E, each the latest quarter’s, annualised. GNPA % is set
              against the last year end (the model doesn’t forecast it), within 25 bps. Where higher is worse (provisions, credit cost,
              cost-to-income, GNPA), above the forecast reads Behind. The overall reading follows NII and PAT.</p>
          : <p className="small-note">Revenue within 2%, PAT within 5%, EBITDA margin within 100 bps of the run-rate. Quarterly PAT is
              the owners’ share as filed.</p>}
      </details>
    </section>
  )
}

/** Results tracking: the latest quarter against the one before and the same quarter a year earlier, as filed. With the
 * year so far against the forecast (QuarterCard) under it, this is the variance sheet: Print gives the two on one A4
 * page (styles/print.css hides the rest of the page). */
export function VarianceSheet({ name, quarters, lender }: { name: string; quarters: Quarters; lender?: Parsed['q_ratios'] | true }) {
  const { dates, rows: q } = quarters
  const i = dates.length - 1, p = ago(dates, i, 1), y = ago(dates, i, 4)
  const at = (k: string, j: number) => (j < 0 ? null : q[k]?.[j] ?? null)
  const opm = (j: number) => { const o = at('op_profit', j), s = at('sales', j); return o != null && s ? o / s : null }
  // a lender (lender: its q_ratios, or true without them) on its own lines: NII, provisions, NIM, asset quality
  const lines: [string, ReactNode, LineKind, (j: number) => number | null][] = lender
    ? lenderLines(quarters, lender === true ? null : lender)
    : [['sales', 'Revenue', 'num', j => at('sales', j)], ['op_profit', 'EBITDA', 'num', j => at('op_profit', j)],
       ['opm', 'EBITDA margin', 'pct', opm], ['net_profit', 'PAT', 'num', j => at('net_profit', j)]]
  // a margin or ratio moves in basis points (1 bp = 0.01%); an amount in percent of the earlier quarter
  const change = (kind: LineKind, a: number | null, b: number | null) =>
    kind === 'pct' ? (a != null && b != null ? signed(a - b, 'bps') : '–') : signed(growth(a, b), 'pct')
  const show = (kind: LineKind, v: number | null) => (kind === 'pct' ? fmt(v, 'pct') : money(v))
  const col = (j: number) => (j < 0 ? 'not filed' : qfy(dates[j]))
  return (
    <section className="provenance trk var-sheet" id="variance" aria-labelledby="var-h" tabIndex={-1}>
      <p className="var-print-head"><b>{name}</b> · Quarterly variance sheet · printed {when(new Date().toISOString())}</p>
      <div className="var-top">
        <h2 id="var-h">Latest quarter: {qfy(dates[i])} <span className="cnt">vs the quarter before and a year earlier</span></h2>
        <button type="button" className="btn" onClick={() => window.print()}>Print variance sheet</button>
      </div>
      <TableWrap label={`${qfy(dates[i])} against ${col(p)} and ${col(y)}`}>
        <table className="mini-t trk-t">
          <thead><tr><th scope="col">Rs cr</th><th scope="col" className="r">{qfy(dates[i])}</th><th scope="col" className="r">{col(p)}</th>
            <th scope="col" className="r">QoQ</th><th scope="col" className="r">{col(y)}</th><th scope="col" className="r"><T k="yoy" /></th></tr></thead>
          <tbody>{lines.map(([k, label, kind, f]) => <tr key={k}><th scope="row">{label}</th>
            <td className="r num">{show(kind, f(i))}</td><td className="r num">{show(kind, f(p))}</td><td className="r num">{change(kind, f(i), f(p))}</td>
            <td className="r num">{show(kind, f(y))}</td><td className="r num">{change(kind, f(i), f(y))}</td></tr>)}</tbody>
        </table>
      </TableWrap>
      <p className="small-note">As filed, Rs crore. QoQ: against the quarter before. YoY: against the same quarter a year earlier. {lender ? 'Ratio' : 'Margin'} changes in
        basis points (100 bps = 1%). Growth off a loss is left blank.</p>
      {lender && <LenderTerms />}
    </section>
  )
}

/** Accepting moves base to the proposed value and bull and bear by the same step (so their spread stays), fades too. */
function accept(setDoc: SetDoc, p: TrackProposal) {
  const step = p.proposed! - p.current
  const floor = (x: number) => (p.key === 'growth' || p.key === 'ebitda_margin' ? x : Math.max(0, x))
  setDoc(d => ({
    ...d,
    scenarios: Object.fromEntries(SCENARIOS.map(s => [s, { ...d.scenarios[s], [p.key]: {
      start: floor(d.scenarios[s][p.key].start + step), end: d.scenarios[s][p.key].end == null ? null : floor(d.scenarios[s][p.key].end! + step) } }])) as ModelDoc['scenarios'],
    assumption_sources: Object.fromEntries(SCENARIOS.map(s => [s, { ...d.assumption_sources[s], [p.key]: 'history' }])),
  }))
}
function keep(setDoc: SetDoc, p: TrackProposal) {
  setDoc(d => {
    const t = d.track ?? []
    return t.length ? { ...d, track: [...t.slice(0, -1), { ...t[t.length - 1], kept: [...t[t.length - 1].kept, p.key] }] } : d
  })
}

/** The rules' proposals after new results: one line each, with Use and Keep. */
export function TrackProposals({ t, setDoc }: { t: Tracking; setDoc: SetDoc }) {
  const href = useHref()
  const [done, setDone] = useState<string | null>(null)
  const odd = t.proposals.filter(p => p.proposed == null), props = t.proposals.filter(p => p.proposed != null)
  const unusual = odd.length > 0 && <p className="small-note">{odd.map(p => `${p.label}: actual ${show(p.key, p.actual)} vs forecast ${show(p.key, p.forecast)}`).join('; ')};
    {' '}{fy(odd[0].year)} is an outlier year for {odd.length > 1 ? 'these drivers' : 'this driver'}, so no default change is proposed. Exclude it under <a href={href('risks', 'unusual')}>Outlier years</a>.</p>
  if (!props.length) return <>{done && <p className="small-note" role="status">{done}</p>}{unusual}</>
  return (
    <div className="src-upgrade trk-props" role="group" aria-label="Drivers the new results suggest revising">
      <p className="small"><b>{props.length} driver{props.length === 1 ? '' : 's'} to revise.</b> Nothing changes until you choose.</p>
      <ul>
        {props.map(p => (
          <li key={p.key}>
            <p className="small">{p.label}: {fy(p.year)} actual <span className="num">{show(p.key, p.actual)}</span> vs forecast
              {' '}<span className="pencil-num">{show(p.key, p.forecast)}</span>. Updated 3-year default incl. {fy(p.year)}:{' '}
              <span className="pencil-num">{show(p.key, p.proposed!)}</span>.</p>
            <div className="prop-actions">
              <button type="button" onClick={() => { accept(setDoc, p); setDone(`${p.label}: base now ${show(p.key, p.proposed!)}; bear and bull shifted by the same step.`) }}>
                Use {show(p.key, p.proposed!)}</button>
              <button type="button" onClick={() => { keep(setDoc, p); setDone(`${p.label}: kept at ${show(p.key, p.current)}.`) }}>
                Keep mine ({show(p.key, p.current)})</button>
            </div>
          </li>
        ))}
      </ul>
      <p className="small-note">“Use” sets the base case and shifts bear and bull by the same step; still editable in Forecast.{done ? ` ${done}` : ''}</p>
      {unusual}
    </div>
  )
}

/** Overview, right under the verdict: what came in against your forecast and what that changed. Full while you
 * haven't reviewed the model since the results; afterwards one line. */
export function Changed({ doc, setDoc, projection, full, answerOnly }: { doc: ModelDoc; setDoc: SetDoc; projection: Projection | null; full?: boolean; answerOnly?: boolean }) {
  const href = useHref()
  const t = projection?.tracking
  const s = latestScored(t)
  if (!t || !s) return null
  const { year } = s
  const lender = doc.company.kind === 'lender'
  const rev = year.lines.find(l => l.key === (lender ? 'advances' : 'revenue')), pat = year.lines.find(l => l.key === 'pat')
  const fresh = unreviewed(doc, t)
  // rounded before the word is chosen, so a tiny miss never reads "0.0% below"
  const vs = (e: number | null) => { const r = e == null ? 0 : +(e * 100).toFixed(1); return e == null ? '' : r === 0 ? 'in line with' : `${Math.abs(r).toFixed(1)}% ${r > 0 ? 'ahead of' : 'below'}` }
  const head = rev ? `${fy(year.year)} ${lender ? 'advances' : 'revenue'} ${vs(rev.err)} forecast` : `${fy(year.year)} results reported`
  if (answerOnly) return <>New results: {head}{pat ? `; PAT ${vs(pat.err)} forecast` : ''}.</>
  if (!fresh && !full) return (
    <p className="trk-line"><span className="label">Latest results</span> {head}{pat ? `; PAT ${vs(pat.err)} forecast` : ''}.{' '}
      <a className="go" href={href('tracking', 'by-input')}>Variance by driver</a></p>
  )
  const was = t.was, now = t.now
  const newFlags = now.flags.filter(f => !was.flags.some(x => x.id === f.id)), gone = was.flags.filter(f => !now.flags.some(x => x.id === f.id))
  return (
    <section className="provenance trk" id="changed" aria-labelledby="changed-h" tabIndex={-1}>
      <h2 id="changed-h">Actual vs forecast: {fy(year.year)}{t.was.made_at ? <span className="cnt">forecast of {when(t.was.made_at)}</span> : null}</h2>
      <TableWrap label={`${year.year}: forecast against reported`}>
        <table className="mini-t">
          <thead><tr><th scope="col">Rs cr</th><th scope="col" className="r">Forecast</th><th scope="col" className="r">Actual</th><th scope="col" className="r">Variance</th></tr></thead>
          <tbody>{year.lines.map(l => <tr key={l.key}><th scope="row">{l.label}</th><td className="r num ours">{money(l.forecast)}</td>
            <td className="r num">{money(l.actual)}</td><td className="r num">{errOf(l.err)}</td></tr>)}</tbody>
        </table>
      </TableWrap>
      <h3 className="h3">Model impact</h3>
      <ul>
        <li>Bear–bull FV range: <b className="num">{range(was.values)}</b> before, <b className="num">{range(now.values)}</b> now
          (base {was.values?.base != null ? sh(was.values.base) : 'n/a'} → <span className="num ours">{now.values.base != null ? sh(now.values.base) : 'n/a'}</span>).</li>
        <li>{lender ? 'Market-implied RoE' : 'Reverse-DCF implied revenue growth'}: {was.implied == null && now.implied == null ? <>{lender ? 'unavailable' : needs(null)}, before or now</> : <><b className="num">{lender ? fmt(was.implied, 'pct') : needs(was.implied)}</b> before, <b className="num">{lender ? fmt(now.implied, 'pct') : needs(now.implied)}</b> now</>}{now.price != null && was.price != null && Math.abs(now.price - was.price) > 0.005 ? ` (CMP Rs ${rs(was.price)} then, Rs ${rs(now.price)} now)` : ''}.</li>
        <li>Red flags: {newFlags.length || gone.length
          ? <>{newFlags.length ? <>new: <b>{newFlags.map(f => f.name).join(', ')}</b>. </> : null}{gone.length ? <>cleared: {gone.map(f => f.name).join(', ')}.</> : null} <a href={href('risks')}>Risks & forensics</a></>
          : <>no change ({now.flags.length} flagged).</>}</li>
        <li>Assumptions unchanged. {s.year.drivers.filter(d => !d.hit).length
          ? <>{s.year.drivers.filter(d => !d.hit).length} of {s.year.drivers.length} drivers missed (outside tolerance).</>
          : <>All drivers within tolerance.</>} <a className="go" href="#by-input">Variance by driver</a></li>
      </ul>
      <TrackProposals t={t} setDoc={setDoc} />
      {doc.note && <Rewrite doc={doc} setDoc={setDoc} />}
      <p className="small-note">Rule-based comparison: the forecast saved before these results vs filed numbers.</p>
    </section>
  )
}

/** "Rewrite the note with the new results": the same writer as the Overview's thesis (AI, words only); the facts it
 * gets now include what came in against the forecast and the value range before and after. */
function Rewrite({ doc, setDoc }: { doc: ModelDoc; setDoc: SetDoc }) {
  const ai = useAi()
  const href = useHref()
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const stale = !doc.note || !doc.track?.length || doc.note.written_at < doc.track[doc.track.length - 1].recorded_at
  const write = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const r = await api<ThesisNote>('/api/note/write', postJson(doc))
      if (r.status === 'written') { setDoc(d => ({ ...d, note: r, reviewed_at: null })); setMsg('Rewritten with the new results and checked. See Research note.') }
      else setMsg(`The new draft failed the rule checks twice; the previous note stays: ${r.checks.filter(c => c.pass === false).map(c => c.name).join(', ')}.`)
    } catch (e) { setMsg((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="trk-note">
      {stale
        ? <p className="small"><b>Note predates these results</b> ({when(doc.note!.written_at)}); its text is stale.</p>
        : <p className="small">Note written after these results.</p>}
      {ai?.available ? <>
        <button type="button" className="btn" onClick={write} disabled={busy} aria-describedby="rewrite-why">
          {busy ? 'Rewriting…' : 'Rewrite the note with the new results'}</button>
        <span id="rewrite-why" className="small-note">AI drafts text only, from computed facts and the variance; every number is rule-checked. About a minute.</span>
      </> : ai && <p className="small-note">{HOSTED ? 'Rewriting the note needs AI drafting, which isn’t available on this shared site.'
        : <>Rewriting the note needs AI drafting, which is off. <a href={href('documents', 'ai')}>Set up AI (LLM_CMD)</a></>}</p>}
      {msg && <p className="small" role="status">{msg}</p>}
    </div>
  )
}

/** Forecast page: each input you assumed against what came in, and how often each has been right across your saved
 * forecasts. */
export function Accuracy({ doc, setDoc, projection }: { doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const t = projection?.tracking
  const s = latestScored(t)
  if (!t || !s) return null
  const lender = doc.company.kind === 'lender'
  const rate = Object.fromEntries(t.hit_rate.map(h => [h.key, h]))
  const n = t.records.filter(r => r.years.length).length
  return (
    <section aria-labelledby="trk-h">
      <h2 id="trk-h">Variance by driver <span className="cnt">{fy(s.year.year)} · forecast saved {s.rec.made_at ? when(s.rec.made_at) : 'before the results'}</span></h2>
      <p className="small">Blue: {fy(s.year.year)} forecast before reporting; black: filed actual.</p>
      <TableWrap label="Variance by driver">
        <table className="mini-t trk-t">
          <thead><tr><th scope="col">Driver</th><th scope="col" className="r">Forecast</th><th scope="col" className="r">Actual</th>
            <th scope="col" className="r">Variance</th><th scope="col">Hit?</th><th scope="col" className="r">Hit rate</th></tr></thead>
          <tbody>{s.year.drivers.map(d => (
            <tr key={d.key} className={d.hit ? undefined : 'miss'}>
              <th scope="row">{d.label}</th><td className="r num ours">{show(d.key, d.forecast)}</td><td className="r num">{show(d.key, d.actual)}</td>
              <td className="r num">{diffOf(d.key, d.diff)}</td><td>{d.hit ? 'Hit' : <b>Missed</b>}</td>
              <td className="r num">{rate[d.key] ? `${rate[d.key].hits} of ${rate[d.key].scored}` : '–'}</td>
            </tr>))}</tbody>
        </table>
      </TableWrap>
      <TrackProposals t={t} setDoc={setDoc} />
      {lender ? <p className="small-note">Assumptions unchanged. Review any missed drivers in Forecast; no automatic revisions are proposed for lenders.</p> : !t.proposals.length && <p className="small-note">No revisions: {s.year.drivers.every(d => d.hit) ? 'all drivers within tolerance.'
        : `the updated default incl. ${fy(s.year.year)} doesn’t move the ${NAMES.base.toLowerCase()} case toward the actual, or it was kept.`}</p>}
      <details className="fold"><summary>Hit tolerance and hit rate</summary>
        <p className="small-note">A driver is a hit within {lender ? '2 pp for loan growth and cost-to-income, 15 bps for NIM, 25 bps for credit cost and fee income/assets, 5 pp for tax and payout.' : '2 pp for revenue growth, 1 pp for margins and % of revenue items, 10 days for working-capital days.'} Hit rate {n === 1 ? 'for this forecast' : `across ${n} saved forecasts and every reported year each covered`}.</p>
        {(doc.track?.length ?? 0) > 1 && <p className="small-note">Saved forecasts: {doc.track!.map(r => `before ${r.new_years.join(', ')}${r.made_at ? ` (${when(r.made_at)})` : ''}`).join('; ')}.</p>}
      </details>
    </section>
  )
}
