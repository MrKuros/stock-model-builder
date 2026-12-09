import { useEffect, useState } from 'react'
import { TableWrap } from './ui/Table'
import { api, fmt, money, postJson, type FundOut, type Opened, type PortfolioRisk, type PortfolioView } from './lib'

const pc = (v: number | null | undefined) => fmt(v, 'pct')
const rs = (v: number | null | undefined) => (v == null ? '–' : `Rs ${money(v)}`)

/** Portfolio: value at risk across the holdings, from the daily prices uploaded on each company's Price & market risk page. */
export function PortfolioRiskSection({ p }: { p: PortfolioView }) {
  const [out, setOut] = useState<PortfolioRisk | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const held = p.holdings.filter(h => h.weight)
  async function run() {
    setBusy(true); setNote(null); setOut(null)
    try {
      const missing: string[] = []
      const holdings = (await Promise.all(held.map(async h => {
        const o = h.id ? await api<Opened>(`/api/models/${h.id}`).catch(() => null) : null
        const s = o?.doc?.deals?.prices
        if (!s) { missing.push(h.name ?? h.symbol); return null }
        return { name: h.name ?? h.symbol, weight: h.weight!, series: s, value: h.value ?? 0 }
      }))).filter((x): x is NonNullable<typeof x> => !!x)
      if (missing.length) setNote(`No prices for ${missing.join(', ')}: upload them on each company's Price & market risk page. They are left out and the weights rescaled.`)
      if (!holdings.length) return
      // the Rs amounts are on the part of the portfolio that has prices, not the whole of it
      const covered = holdings.reduce((a, h) => a + h.value, 0)
      setOut(await api<PortfolioRisk>('/api/risk/portfolio', postJson({ holdings: holdings.map(({ value: _, ...h }) => h), value: covered })))
    } catch (e) { setNote((e as Error).message) } finally { setBusy(false) }
  }
  return <section className="blk" id="risk" aria-labelledby="pr-h">
    <h2 id="pr-h">Value at risk</h2>
    <p className="why">The one-day loss the portfolio exceeds on 5% (or 1%) of days, worked out three ways.</p>
    <p><button type="button" className="btn" disabled={busy || !held.length} onClick={run}>{busy ? 'Calculating…' : 'Calculate value at risk'}</button></p>
    {note && <p className="small" role="status">{note}</p>}
    {out?.error && <p className="error" role="alert">{out.error}</p>}
    {out && !out.error && <>
      <p className="small muted">{out.days} common trading days, {out.from} to {out.to}. Volatility {pc(out.vol)} a year.</p>
      <TableWrap label="Value at risk">
        <table className="deal-table">
          <thead><tr><th scope="col">One day</th><th scope="col">Historical</th><th scope="col">Normal</th><th scope="col">Monte Carlo</th><th scope="col">Expected shortfall (historical)</th></tr></thead>
          <tbody>{([95, 99] as const).map(l => <tr key={l}><th scope="row">{l}% VaR</th>
            {(['historical', 'parametric', 'monte_carlo'] as const).map(k => <td key={k}>{pc(out[`var${l}_${k}`])}<br /><span className="small muted">{rs(out[`var${l}_${k}_rs`])}</span></td>)}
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
      <ul>{out.stress.map(s => <li key={s.days}>Worst {s.days}-day fall: <b>{pc(s.return)}</b> ({rs(s.rs)}), {s.from} to {s.to}</li>)}</ul>
    </>}
    <details className="fold"><summary>How value at risk is worked out</summary>
      <p className="small">Three ways: from the portfolio’s own history, from a normal distribution with the holdings’ volatilities and correlations, and from
        10,000 simulated days. From the daily prices uploaded for each company.</p></details>
  </section>
}

type Flow = { date: string; amount: string; index: string }
const KEY = 'stock-model-builder:fund-flows:v1'  // old app name kept on purpose: a new key would empty saved data
const load = (): { flows: Flow[]; nav: string; navDate: string; navIndex: string } => {
  try { const v = JSON.parse(localStorage.getItem(KEY) ?? ''); if (v && Array.isArray(v.flows)) return v } catch { /* none saved */ }
  return { flows: [{ date: '', amount: '', index: '' }], nav: '', navDate: '', navIndex: '' }
}

/** Portfolio: a fund's returns from its cash flows (fund.py). Kept in this browser. */
export function FundReturnsSection() {
  const [st, setSt] = useState(load)
  const [out, setOut] = useState<FundOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(st)) } catch { /* storage unavailable: not kept */ } }, [st])
  const num = (s: string) => { const n = Number(s.replace(/,/g, '').trim()); return s.trim() && Number.isFinite(n) ? n : null }
  async function run() {
    setError(null); setOut(null)
    const flows = st.flows.filter(f => f.date && num(f.amount) != null).map(f => ({ date: f.date, amount: num(f.amount)!, index: num(f.index) }))
    try {
      setOut(await api<FundOut>('/api/fund', postJson({ flows, nav: num(st.nav), nav_date: st.navDate || null, index: num(st.navIndex) })))
    } catch (e) { setError((e as Error).message) }
  }
  // the NAV is a value on a date after the flows: the server refuses one dated before the last flow
  const last = st.flows.map(f => f.date).filter(Boolean).sort().at(-1) ?? ''
  const early = !!st.navDate && !!last && st.navDate < last
  const edit = (i: number, k: keyof Flow, v: string) => setSt(s => ({ ...s, flows: s.flows.map((f, j) => j === i ? { ...f, [k]: v } : f) }))
  return <section className="blk" id="fund" aria-labelledby="fund-h">
    <h2 id="fund-h">Fund returns</h2>
    <p className="why">Returns of a private-equity or venture fund (or any investment) from its dated cash flows and the value still held.</p>
    <TableWrap label="Fund cash flows and value still held">
      <table className="deal-table deal-edit fund-t">
        <thead><tr><th scope="col">Date</th><th scope="col">Amount (− call, + distribution)</th><th scope="col">Nifty that day (optional)</th><td /></tr></thead>
        <tbody>{st.flows.map((f, i) => <tr key={i}>
          <td><input className="cell-in" type="date" aria-label={`Flow ${i + 1} date`} value={f.date} onChange={e => edit(i, 'date', e.target.value)} /></td>
          <td><input className="cell-in" inputMode="decimal" aria-label={`Flow ${i + 1} amount`} value={f.amount} onChange={e => edit(i, 'amount', e.target.value)} /></td>
          <td><input className="cell-in" inputMode="decimal" aria-label={`Flow ${i + 1} index level`} value={f.index} onChange={e => edit(i, 'index', e.target.value)} /></td>
          <td><button type="button" className="link small" onClick={() => setSt(s => ({ ...s, flows: s.flows.filter((_, j) => j !== i) }))} aria-label={`Remove flow ${i + 1}`}>Remove</button></td>
        </tr>)}
          <tr className="fund-nav-h"><th scope="rowgroup" colSpan={4}>Value still held (NAV), on its date</th></tr>
          <tr>
            <td><input className="cell-in" type="date" aria-label="NAV date" min={last || undefined} value={st.navDate} aria-invalid={early || undefined}
              aria-describedby={early ? 'fund-nav-msg' : undefined} onChange={e => setSt(s => ({ ...s, navDate: e.target.value }))} /></td>
            <td><input className="cell-in" inputMode="decimal" aria-label="Value still held (NAV)" value={st.nav} onChange={e => setSt(s => ({ ...s, nav: e.target.value }))} /></td>
            <td><input className="cell-in" inputMode="decimal" aria-label="Nifty on the NAV date" value={st.navIndex} onChange={e => setSt(s => ({ ...s, navIndex: e.target.value }))} /></td><td /></tr>
        </tbody>
      </table>
    </TableWrap>
    {early && <p id="fund-nav-msg" className="field-msg">Date the NAV on or after the last cash flow ({last}).</p>}
    <p><button type="button" className="btn" onClick={() => setSt(s => ({ ...s, flows: [...s.flows, { date: '', amount: '', index: '' }] }))}>Add a cash flow</button>
      {' '}<button type="button" className="primary" onClick={run}>Calculate returns</button></p>
    {error && <p className="error" role="alert">{error}</p>}
    {out?.error && <p className="error" role="alert">{out.error}</p>}
    {out && !out.error && <TableWrap label="Fund returns"><table className="deal-table"><tbody>
      <tr><th scope="row">Paid in · distributed · still held</th><td>{money(out.paid_in)} · {money(out.distributed)} · {money(out.nav)}</td></tr>
      <tr className="tot"><th scope="row">IRR</th><td>{pc(out.irr)}</td></tr>
      <tr><th scope="row">TVPI (total value / paid in)</th><td>{out.tvpi.toFixed(2)}x</td></tr>
      <tr><th scope="row">DPI (distributed / paid in)</th><td>{out.dpi.toFixed(2)}x</td></tr>
      <tr><th scope="row">RVPI (still held / paid in)</th><td>{out.rvpi.toFixed(2)}x</td></tr>
      <tr><th scope="row">Public market equivalent (Kaplan–Schoar)</th><td>{out.pme == null ? 'add the Nifty level on every date' : `${out.pme.toFixed(2)}: ${out.pme >= 1 ? 'beat' : 'lagged'} the Nifty`}</td></tr>
    </tbody></table></TableWrap>}
    <details className="fold"><summary>How to fill it in</summary>
      <p className="small">Capital calls are negative, distributions positive; then the value still held on its date. Add the Nifty’s level on each date to compare
        with the index (public market equivalent). Kept in this browser.</p></details>
  </section>
}
