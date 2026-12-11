import { useRef, useState } from 'react'
import MutualFunds, { Words } from './MutualFunds'
import { api, money, type ModelSummary } from './lib'
import { PageHead, latestOf } from './Shell'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

interface SchemeHolding { scheme: string; quantity: number | null; value_cr: number | null; pct_nav: number | null }
interface Holder { symbol: string | null; name: string; isin: string; schemes: SchemeHolding[]; shares: number; value_cr: number }
interface Top { scheme: string; holdings: { name: string; isin: string; industry: string; pct_nav: number | null }[] }
interface Read { fund_house: string | null; month: string | null; file: string; schemes: number; holdings: number; holders: Holder[]; tops?: Top[]; note: string | null }
export interface Kept extends Read { at: string } // tops: files added before top holdings were kept have none

const KEY = 'fund-holdings' // per browser: the portfolios uploaded, holdings of your companies and each scheme's ten largest
const load = (): Kept[] => { try { const v = JSON.parse(localStorage.getItem(KEY) ?? '[]'); return Array.isArray(v) ? v : [] } catch { return [] } }
const store = (k: Kept[]) => { try { localStorage.setItem(KEY, JSON.stringify(k)) } catch { /* storage blocked: shown this visit only */ } }
const label = (p: Read) => `${p.fund_house ?? 'Fund house'}${p.month ? `, ${p.month}` : ''}`
const pct = (x: number | null) => x == null ? '–' : `${(x * 100).toFixed(2)}%`

/** Mutual funds: any scheme's NAV, returns and comparison (MutualFunds.tsx), and which schemes hold the companies you
 * cover, from the monthly portfolio disclosures fund houses publish (SEBI requires one a month) and you upload. Read
 * by rules (backend/funds.py); kept in this browser: holdings of your companies and each scheme's largest ten. */
export default function Funds({ models }: { models: ModelSummary[] | null }) {
  const latest = latestOf(models)
  const [kept, setKept] = useState<Kept[]>(load)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const upload = async (files: File[]) => {
    setError(null)
    let next = kept
    for (const f of files) {
      setBusy(`Reading ${f.name}…`)
      try {
        const body = new FormData()
        body.append('file', f)
        body.append('companies', JSON.stringify(latest.map(m => ({ symbol: m.symbol ?? null, name: m.company }))))
        const r = await api<Read>('/api/funds/holders', { method: 'POST', body })
        // the same fund house and month again replaces it
        next = [...next.filter(k => !(k.fund_house === r.fund_house && k.month === r.month)), { ...r, at: new Date().toISOString() }]
      } catch (e) { setError(`${f.name}: ${(e as Error).message}`) }
    }
    setKept(next); store(next); setBusy(null)
  }
  const remove = (k: Kept) => { const next = kept.filter(x => x !== k); setKept(next); store(next) }
  // by company, across the portfolios kept
  const by = new Map<string, { name: string; symbol: string | null; rows: { from: string; s: SchemeHolding }[] }>()
  for (const k of kept) for (const h of k.holders) {
    const id = h.symbol ?? h.name
    const e = by.get(id) ?? { name: h.name, symbol: h.symbol, rows: [] }
    e.rows.push(...h.schemes.map(s => ({ from: label(k), s })))
    by.set(id, e)
  }
  const companies = [...by.entries()].map(([id, e]) => ({ id, ...e, value: e.rows.reduce((t, r) => t + (r.s.value_cr ?? 0), 0),
    shares: e.rows.reduce((t, r) => t + (r.s.quantity ?? 0), 0) })).sort((a, b) => b.value - a.value)
  return (
    <main id="main" className="page funds-page" tabIndex={-1}>
      <PageHead label="Library" title="Mutual funds" purpose={<>Any scheme’s NAV and returns against its benchmark and category, and which schemes hold the companies you cover.</>} />
      <MutualFunds kept={kept} />

      <section className="pane funds-up" aria-labelledby="fu-h">
        <h2 id="fu-h">Fund holdings: add a fund house’s monthly portfolio</h2>
        <p className="small">Add the month’s portfolio file from the fund house’s website to see which schemes hold your companies.</p>
        <label className="drop compact" aria-busy={!!busy}>
          <input ref={input} type="file" multiple accept=".xlsx,.xls" className="sr" disabled={!!busy}
            onChange={e => { void upload([...e.target.files ?? []]); e.target.value = '' }} />
          <strong>{busy ?? 'Choose portfolio files (.xlsx)'}</strong>
        </label>
        {error && <Notice kind="error" alert>{error}</Notice>}
        {kept.length > 0 && <ul className="funds-kept">{kept.map(k => <li key={`${k.fund_house}${k.month}`}>
          <span><b>{label(k)}</b> <span className="small muted">{k.schemes} schemes, {k.holdings.toLocaleString('en-IN')} holdings read · {k.holders.length} of your companies held · {k.file}</span>
            {k.note && <span className="small muted"> · {k.note}</span>}</span>
          <button type="button" className="btn" onClick={() => remove(k)} aria-label={`Remove ${label(k)}`}>Remove</button></li>)}</ul>}
        <details className="pf-how small"><summary>Where to get the file, and what is kept</summary>
          <p className="small">SEBI requires each fund house to publish its portfolio every month, usually a spreadsheet with a sheet per scheme;{' '}
            <a href="https://www.amfiindia.com/" target="_blank" rel="noopener noreferrer">AMFI</a>’s portfolio disclosure page links every fund house’s files.
            Any fund house’s format is read: schemes, ISINs, quantities, market values and % of NAV.</p>
          <p className="small">Kept in this browser: the holdings of the {latest.length} compan{latest.length === 1 ? 'y' : 'ies'} in your library, and each scheme’s ten largest holdings for its card above.</p>
        </details>
      </section>

      {kept.length > 0 && <section aria-labelledby="fh-h">
        <h2 id="fh-h">Your companies in these portfolios</h2>
        {companies.length === 0 ? <p className="mk-empty">None of the schemes in these files hold a company in your library.</p>
          : <TableWrap label="Schemes holding your companies" units="Rs crore · shares">
            <table>
              <thead><tr><th scope="col">Company</th><th scope="col" className="num">Schemes</th><th scope="col" className="num">Shares held</th><th scope="col" className="num">Market value</th><th scope="col">Largest holder</th></tr></thead>
              <tbody>{companies.map(c => {
                const top = [...c.rows].sort((a, b) => (b.s.value_cr ?? 0) - (a.s.value_cr ?? 0))[0]
                return [
                  <tr key={c.id}>
                    <th scope="row"><button type="button" className="link" aria-expanded={open === c.id} onClick={() => setOpen(open === c.id ? null : c.id)}>{c.name}</button>
                      {c.symbol && <span className="small muted"> {c.symbol}</span>}</th>
                    <td className="num">{c.rows.length}</td><td className="num">{money(c.shares)}</td><td className="num">{money(c.value)}</td>
                    <td className="small">{top.s.scheme} <span className="muted">({pct(top.s.pct_nav)} of its NAV)</span></td>
                  </tr>,
                  open === c.id && <tr key={`${c.id}-d`} className="funds-detail"><td colSpan={5}>
                    <table><thead><tr><th scope="col">Scheme</th><th scope="col">Portfolio</th><th scope="col" className="num">Shares</th><th scope="col" className="num">Value</th><th scope="col" className="num">% of NAV</th></tr></thead>
                      <tbody>{c.rows.sort((a, b) => (b.s.value_cr ?? 0) - (a.s.value_cr ?? 0)).map((r, i) => <tr key={i}>
                        <td>{r.s.scheme}</td><td className="small muted">{r.from}</td><td className="num">{r.s.quantity == null ? '–' : money(r.s.quantity)}</td>
                        <td className="num">{r.s.value_cr == null ? '–' : money(r.s.value_cr)}</td><td className="num">{pct(r.s.pct_nav)}</td></tr>)}</tbody></table>
                  </td></tr>,
                ]
              })}</tbody>
            </table>
          </TableWrap>}
      </section>}
      <Words />
    </main>
  )
}
