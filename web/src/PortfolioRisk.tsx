import { useEffect, useState, type ReactNode } from 'react'
import { TableWrap } from './ui/Table'
import { T } from './Term'
import { slugOf } from './Shell'
import { pathOf } from './route'
import { api, fmt, money, postJson, type FundOut, type Opened, type PortfolioRisk, type PortfolioView } from './lib'

const pc = (v: number | null | undefined) => fmt(v, 'pct')
const rs = (v: number | null | undefined) => (v == null ? '–' : `Rs ${money(v)}`)

/** Portfolio: value at risk across the holdings, from the daily prices uploaded on each company's Price & market risk page. */
export function PortfolioRiskSection({ p }: { p: PortfolioView }) {
  const [out, setOut] = useState<PortfolioRisk | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<ReactNode>(null)
  const held = p.holdings.filter(h => h.weight)
  async function run() {
    setBusy(true); setNote(null); setOut(null)
    try {
      const missing: { name: string; id: string | null }[] = []
      const holdings = (await Promise.all(held.map(async h => {
        const o = h.id ? await api<Opened>(`/api/models/${h.id}`).catch(() => null) : null
        const s = o?.doc?.deals?.prices
        if (!s) { missing.push({ name: h.name ?? h.symbol, id: h.id }); return null }
        return { name: h.name ?? h.symbol, weight: h.weight!, series: s, value: h.value ?? 0 }
      }))).filter((x): x is NonNullable<typeof x> => !!x)
      // each name links to its Price & market risk page, where its daily prices are uploaded
      if (missing.length) setNote(<>No daily prices for {missing.map((m, i) => <span key={m.name}>{i ? ', ' : ''}{m.id ? <a href={pathOf(slugOf(m.id), 'market')}>{m.name}</a> : m.name}</span>)}:
        upload them on each company’s Price & market risk page. {holdings.length ? 'They are left out and the weights rescaled.' : 'Nothing to work out yet.'}</>)
      if (!holdings.length) return
      // the Rs amounts are on the part of the portfolio that has prices, not the whole of it
      const covered = holdings.reduce((a, h) => a + h.value, 0)
      setOut(await api<PortfolioRisk>('/api/risk/portfolio', postJson({ holdings: holdings.map(({ value: _, ...h }) => h), value: covered })))
    } catch (e) { setNote(<span className="bad">{(e as Error).message}</span>) } finally { setBusy(false) }
  }
  return <section className="blk" id="risk" aria-labelledby="pr-h">
    <h2 id="pr-h">Value at risk</h2>
    <p className="why">The one-day loss the portfolio exceeds on 5% (or 1%) of days, worked out three ways.</p>
    <div className="pf-act"><button type="button" className="btn" disabled={busy || !held.length} onClick={run} aria-describedby={held.length ? undefined : 'pr-why'}>
      {busy ? 'Calculating…' : 'Calculate value at risk'}</button>
      {!held.length && <span id="pr-why" className="small muted">Needs at least one holding with a CMP.</span>}</div>
    {note && <p className="small pf-msg" role="status">{note}</p>}
    {out?.error && <p className="error" role="alert">{out.error}</p>}
    {out && !out.error && <>
      <p className="small muted">{out.days} common trading days, {out.from} to {out.to}. Volatility {pc(out.vol)} a year.</p>
      <TableWrap label="Value at risk">
        <table className="deal-table">
          <thead><tr><th scope="col">One day</th><th scope="col">Historical</th><th scope="col">Normal</th><th scope="col">Monte Carlo</th><th scope="col">Expected shortfall (historical)</th></tr></thead>
          <tbody>{([95, 99] as const).map(l => <tr key={l}><th scope="row">{l}% VaR</th>
            {(['historical', 'parametric', 'monte_carlo'] as const).map(k => <td key={k}>{pc(out[`var${l}_${k}`])}<span className="pf-sub">{rs(out[`var${l}_${k}_rs`])}</span></td>)}
            <td>{pc(out[`es${l}_historical`])}</td></tr>)}</tbody>
        </table>
      </TableWrap>
      <h3 className="h3">Where the risk comes from</h3>
      <TableWrap label="Risk contribution and correlation">
        <table className="deal-table">
          <thead><tr><th scope="col">Holding</th><th scope="col">Weight</th><th scope="col">Share of risk</th>{out.names.map(n => <th scope="col" key={n}>{n.slice(0, 14)}</th>)}</tr></thead>
          <tbody>{out.names.map((n, i) => <tr key={n}><th scope="row">{n}</th><td>{pc(out.weights[i])}</td><td><b>{pc(out.contribution[i])}</b></td>
            {out.correlation[i].map((c, j) => <td key={j}>{c == null ? '–' : c.toFixed(2)}</td>)}</tr>)}</tbody>
        </table>
      </TableWrap>
      <h3 className="h3">Worst stretches in this history</h3>
      <ul className="pf-notes">{out.stress.map(s => <li key={s.days}>Worst {s.days}-day fall: <b>{pc(s.return)}</b> ({rs(s.rs)}), {s.from} to {s.to}</li>)}</ul>
    </>}
    <details className="fold"><summary>How value at risk is worked out</summary>
      <p className="small">Three ways: from the portfolio’s own history, from a normal distribution with the holdings’ volatilities and correlations, and from
        10,000 simulated days. From the daily prices uploaded for each company.</p></details>
  </section>
}

type Flow = { date: string; amount: string; index: string }
type Saved = { flows: Flow[]; nav: string; navDate: string; navIndex: string }
const KEY = 'stock-model-builder:fund-flows:v1'  // old app name kept on purpose: a new key would empty saved data
const BLANK: Flow = { date: '', amount: '', index: '' }
const load = (): Saved => {
  try { const v = JSON.parse(localStorage.getItem(KEY) ?? ''); if (v && Array.isArray(v.flows) && v.flows.length) return v } catch { /* none saved */ }
  return { flows: [BLANK], nav: '', navDate: '', navIndex: '' }
}
/** "-10,00,000", "Rs 5,000" or "−2.5" as a number; null when empty or not a number. */
const amt = (s: string) => {
  const t = s.replace(/^\s*(rs\.?|₹)/i, '').replace(/[,\s]/g, '').replace(/^[−–]/, '-')
  return t && Number.isFinite(Number(t)) ? Number(t) : null
}
const notNum = (s: string) => s.trim() !== '' && amt(s) == null
const DAY = /^\d{4}-\d{2}-\d{2}$/
const BIG = 1e13  // Rs 10 lakh crore: more than any fund holds, so a typing slip
const kind = (f: Flow) => { const a = amt(f.amount); return a == null || a === 0 ? '' : a < 0 ? 'Capital call' : 'Distribution' }

/** Portfolio: a fund's returns from its cash flows (fund.py). Kept in this browser. */
export function FundReturnsSection() {
  const [st, setSt] = useState(load)
  const [out, setOut] = useState<FundOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(st)) } catch { /* storage unavailable: not kept */ } }, [st])
  // any edit makes the last results stale, so they go until Calculate is pressed again
  const change = (f: (s: Saved) => Saved) => { setSt(f); setOut(null); setError(null) }
  const edit = (i: number, k: keyof Flow, v: string) => change(s => ({ ...s, flows: s.flows.map((f, j) => j === i ? { ...f, [k]: v } : f) }))
  const drop = (i: number) => change(s => ({ ...s, flows: s.flows.length > 1 ? s.flows.filter((_, j) => j !== i) : [BLANK] }))
  async function run() {
    setError(null); setOut(null)
    const flows: { date: string; amount: number; index: number | null }[] = [], bad: string[] = []
    st.flows.forEach((f, i) => {
      if (!f.date && !f.amount.trim() && !f.index.trim()) return  // a blank row is left out
      const a = amt(f.amount), x = amt(f.index)
      if (!DAY.test(f.date)) bad.push(`Flow ${i + 1}: enter its date.`)
      else if (a == null || a === 0) bad.push(`Flow ${i + 1}: enter the amount (negative for money paid in, positive for money paid out).`)
      else if (Math.abs(a) > BIG) bad.push(`Flow ${i + 1}: the amount is too large; check the zeros.`)
      else if (f.index.trim() && !(x! > 0)) bad.push(`Flow ${i + 1}: the Nifty level must be a number above 0.`)
      else flows.push({ date: f.date, amount: a, index: f.index.trim() ? x : null })
    })
    const nav = amt(st.nav), navIndex = amt(st.navIndex)
    if (notNum(st.nav) || (nav != null && nav < 0)) bad.push('The value still held must be a number, 0 or more.')
    else if (nav != null && nav > BIG) bad.push('The value still held is too large; check the zeros.')
    if (st.navDate && !DAY.test(st.navDate)) bad.push('Enter a whole date for the value still held.')
    if (notNum(st.navIndex) || (navIndex != null && navIndex <= 0)) bad.push('The Nifty level on the NAV date must be a number above 0.')
    if (!flows.length && !bad.length) bad.push('Add at least one cash flow with a date and an amount.')
    if (bad.length) return setError(bad.join(' '))
    setBusy(true)
    try { setOut(await api<FundOut>('/api/fund', postJson({ flows, nav, nav_date: st.navDate || null, index: navIndex }))) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  // the NAV is a value on a date after the flows: the server refuses one dated before the last flow
  const last = st.flows.map(f => f.date).filter(Boolean).sort().at(-1) ?? ''
  const early = !!st.navDate && !!last && st.navDate < last
  // data-l: the column's name, shown above the input when a phone stacks the row
  const cell = (l: string, input: ReactNode) => <td data-l={l}>{input}</td>
  return <section className="blk" id="fund" aria-labelledby="fund-h">
    <h2 id="fund-h">Fund returns</h2>
    <p className="why">Returns of a private-equity or venture fund (or any investment) from its dated cash flows and the value still held.</p>
    <div className="pf-grid-wrap">
      <table className="pf-grid fund-t">
        <thead><tr><th scope="col">Cash flow</th><th scope="col">Date</th><th scope="col">Amount, Rs <span className="pf-sub">− paid in · + paid out</span></th>
          <th scope="col">Nifty 50 that day <span className="pf-sub">optional, for PME</span></th><th scope="col"><span className="sr">Remove</span></th></tr></thead>
        <tbody>{st.flows.map((f, i) => <tr key={i}>
          <th scope="row">Flow {i + 1}{kind(f) && <span className="pf-sub">{kind(f)}</span>}</th>
          {cell('Date', <input className="pf-in" type="date" min="1900-01-01" max="2200-12-31" aria-label={`Flow ${i + 1} date`} value={f.date} onChange={e => edit(i, 'date', e.target.value)} />)}
          {cell('Amount, Rs', <input className="pf-in num" inputMode="decimal" placeholder="-10,00,000" aria-label={`Flow ${i + 1} amount`} aria-invalid={notNum(f.amount) || undefined}
            value={f.amount} onChange={e => edit(i, 'amount', e.target.value)} />)}
          {cell('Nifty 50', <input className="pf-in num" inputMode="decimal" aria-label={`Flow ${i + 1} index level`} aria-invalid={notNum(f.index) || undefined}
            value={f.index} onChange={e => edit(i, 'index', e.target.value)} />)}
          <td className="pf-x-cell"><button type="button" className="pf-x" onClick={() => drop(i)} aria-label={`Remove flow ${i + 1}`}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg></button></td>
        </tr>)}</tbody>
        <tfoot><tr>
          <th scope="row">Value still held<span className="pf-sub">NAV, on its date</span></th>
          {cell('NAV date', <input className="pf-in" type="date" min={last || '1900-01-01'} max="2200-12-31" aria-label="NAV date" value={st.navDate} aria-invalid={early || undefined}
            aria-describedby={early ? 'fund-nav-msg' : undefined} onChange={e => change(s => ({ ...s, navDate: e.target.value }))} />)}
          {cell('Value, Rs', <input className="pf-in num" inputMode="decimal" aria-label="Value still held (NAV)" aria-invalid={notNum(st.nav) || undefined}
            value={st.nav} onChange={e => change(s => ({ ...s, nav: e.target.value }))} />)}
          {cell('Nifty 50', <input className="pf-in num" inputMode="decimal" aria-label="Nifty on the NAV date" aria-invalid={notNum(st.navIndex) || undefined}
            value={st.navIndex} onChange={e => change(s => ({ ...s, navIndex: e.target.value }))} />)}
          <td className="pf-x-cell" />
        </tr></tfoot>
      </table>
    </div>
    {early && <p id="fund-nav-msg" className="field-msg">Date the NAV on or after the last cash flow ({last}).</p>}
    <div className="pf-act">
      <button type="button" className="btn pf-plus" onClick={() => change(s => ({ ...s, flows: [...s.flows, BLANK] }))}>Add a cash flow</button>
      <button type="button" className="primary" onClick={run} disabled={busy}>{busy ? 'Calculating…' : 'Calculate returns'}</button>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {out?.error && <p className="error" role="alert">{out.error}</p>}
    {out && !out.error && <div className="pf-fund-out" aria-live="polite">
      <dl className="pf-kpis">
        <Kpi k={<T k="irr" />} v={pc(out.irr)} tone="ours" sub={out.irr != null ? 'A year, from each flow’s date' : out.distributed + out.nav > 0 ? 'No yearly rate fits these flows' : 'Needs money back: a distribution or a value still held'} />
        <Kpi k="TVPI" v={`${out.tvpi.toFixed(2)}x`} sub="Total value ÷ paid in" />
        <Kpi k="DPI" v={`${out.dpi.toFixed(2)}x`} sub="Distributed ÷ paid in" />
        <Kpi k="RVPI" v={`${out.rvpi.toFixed(2)}x`} sub="Still held ÷ paid in" />
        <Kpi k={<>Public market equivalent</>} v={out.pme == null ? '–' : out.pme.toFixed(2)}
          sub={out.pme == null ? 'Add the Nifty level on every date, the NAV date too' : `Kaplan–Schoar: ${out.pme >= 1 ? 'ahead of' : 'behind'} the Nifty 50`} />
      </dl>
      <p className="small muted">Paid in Rs {money(out.paid_in)} · distributed Rs {money(out.distributed)} · still held Rs {money(out.nav)}.</p>
    </div>}
    <details className="fold"><summary>How to fill it in</summary>
      <p className="small">Capital calls (money you paid in) are negative, distributions (money paid back to you) positive; then the value still held on its date.
        Add the Nifty’s level on each date to compare with the index: the public market equivalent (PME) is above 1 when the fund did better than the
        same money in the Nifty 50. Blank rows are left out. Kept in this browser.</p></details>
  </section>
}

function Kpi({ k, v, sub, tone = '' }: { k: ReactNode; v: string; sub?: ReactNode; tone?: string }) {
  return <div className="pf-kpi"><dt>{k}</dt><dd className={`num ${tone}`}>{v}</dd>{sub && <dd className="small muted">{sub}</dd>}</div>
}
