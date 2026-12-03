import { useEffect, useState } from 'react'
import { api, money, postJson, type ModelSummary } from './lib'
import { Notice } from './ui/Notice'
import { alertRows, checkAlerts } from './Alerts'

interface Filing { company: string; symbol: string | null; code?: string | null; subject: string; text: string; link: string; published: string | null; exchange: 'NSE' | 'BSE'; rating?: boolean }
interface Deal { kind: 'bulk' | 'block'; date: string | null; symbol: string; company: string; client: string; side: string; quantity: number; price: number; value_cr: number }
interface News { source: 'SEBI' | 'RBI'; title: string; link: string; published: string | null }
interface Today { announcements: Filing[]; deals: Deal[]; regulators: News[]; problems: string[]; links: { deals_history: string; nse_feed: string; bse_feed: string } }

const when = (iso: string | null) => iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : ''
const day = (iso: string | null) => iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : ''

/** Today in your companies: the exchanges' latest filings and yesterday's bulk and block deals in the companies you
 * cover, and SEBI's and RBI's latest press releases. Read from what the exchanges and regulators publish as feeds
 * and files (backend/feeds.py), each item linked to its original; nothing is kept. */
export function TodayPanel({ models }: { models: ModelSummary[] }) {
  const companies = models.map(m => ({ symbol: m.symbol || null, name: m.company }))
  const key = companies.map(c => c.symbol ?? c.name).sort().join('|')
  const [t, setT] = useState<Today | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const load = () => {
    if (!companies.length) return
    setBusy(true); setError(null)
    api<Today>('/api/feeds/today', postJson({ companies })).then(x => {
      setT(x)
      checkAlerts({ rows: alertRows(models), today: { announcements: x.announcements, deals: x.deals } }) // filing, rating and deal alerts
    }).catch(e => setError((e as Error).message)).finally(() => setBusy(false))
  }
  useEffect(load, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!companies.length) return null
  const quiet = t && !t.announcements.length && !t.deals.length
  return (
    <section className="today" aria-labelledby="today-h" aria-busy={busy}>
      <div className="today-head">
        <h2 id="today-h">Today in your companies</h2>
        <button type="button" className="link small" disabled={busy} onClick={load}>{busy ? 'Checking…' : 'Check again'}</button>
      </div>
      <p className="small muted">From what NSE and BSE publish: their latest announcements and NSE’s bulk and block deals of the last session.
        Credit-rating filings come first. Each links to the original filing.</p>
      {error && <Notice kind="error">{error}</Notice>}
      {t?.problems.length ? <p className="small muted">Not available just now: {t.problems.join(' ')}</p> : null}
      {quiet && <p className="small">No new filings or large deals in your {companies.length} compan{companies.length === 1 ? 'y' : 'ies'} in the exchanges’ latest feeds.</p>}
      {t && t.announcements.length > 0 && <div className="today-block">
        <h3>Filings <span className="small muted">{t.announcements.length}</span></h3>
        <ul className="today-list">{t.announcements.slice(0, 20).map((a, i) => <li key={i}>
          <span className="today-meta"><span className="tag">{a.exchange}</span>{a.rating && <span className="tag flag" title="A credit-rating filing">Rating</span>}{when(a.published)}</span>
          <span><b>{a.company}</b>{a.subject ? ` · ${a.subject}` : ''}<span className="small muted today-text">{a.text}</span></span>
          {a.link && <a className="small" href={a.link} target="_blank" rel="noopener noreferrer">Filing</a>}
        </li>)}</ul>
      </div>}
      {t && t.deals.length > 0 && <div className="today-block">
        <h3>Large deals <span className="small muted">{t.deals.length}</span></h3>
        <ul className="today-list">{t.deals.map((d, i) => <li key={i}>
          <span className="today-meta"><span className="tag">{d.kind}</span>{day(d.date)}</span>
          <span><b>{d.company}</b> · {d.client} <b className={d.side === 'Buy' ? 'pos' : 'neg'}>{d.side.toLowerCase()}s</b> {money(d.quantity)} shares
            at Rs {d.price.toLocaleString('en-IN')}<span className="small muted"> · Rs {d.value_cr.toLocaleString('en-IN')} cr</span></span>
        </li>)}</ul>
        <p className="small muted">Older deals: <a href={t.links.deals_history} target="_blank" rel="noopener noreferrer">NSE’s bulk and block deals history</a>.</p>
      </div>}
      {t && t.regulators.length > 0 && <details className="fold today-block">
        <summary>SEBI and RBI press releases <span className="small muted">{t.regulators.length}</span></summary>
        <ul className="today-list">{t.regulators.map((n, i) => <li key={i}>
          <span className="today-meta"><span className="tag">{n.source}</span>{day(n.published)}</span>
          <a href={n.link} target="_blank" rel="noopener noreferrer">{n.title}</a>
        </li>)}</ul>
      </details>}
    </section>
  )
}
