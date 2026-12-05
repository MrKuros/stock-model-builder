import { useEffect, useState, type ReactNode } from 'react'
import { api, money, postJson, type ModelSummary } from './lib'
import { Notice } from './ui/Notice'
import { alertRows, checkAlerts } from './Alerts'
import { slugOf } from './Shell'
import { pending } from './attach'
import { navigate, pathOf } from './route'
import { basisLabel, pendingResults } from './FeedResults'

interface Filing { company: string; symbol: string | null; code?: string | null; subject: string; text: string; link: string; published: string | null; exchange: 'NSE' | 'BSE'; rating?: boolean }
interface Deal { kind: 'bulk' | 'block'; date: string | null; symbol: string; company: string; client: string; side: string; quantity: number; price: number; value_cr: number }
interface News { source: 'SEBI' | 'RBI'; title: string; link: string; published: string | null }
/** One item of NSE's per-topic feeds (backend/feeds.py TOPICS); `of` is the name of your company it belongs to.
 * 'integrated': results in SEBI's combined format, linked to their XBRL file, listed with Results filed. */
interface Topical { topic: keyof typeof TOPICS | 'integrated'; company: string; of: string; symbol: string | null; text: string; link: string; published: string | null; consolidated?: boolean | null }
interface Today { announcements: Filing[]; filings?: Topical[]; deals: Deal[]; regulators: News[]; problems: string[]; links: { deals_history: string; nse_feed: string; bse_feed: string } }

/** NSE's per-topic feeds, in plain words, in the order they're shown. */
const TOPICS = {
  results: 'Results filed', annual_report: 'Annual report published', board_meeting: 'Board meeting announced',
  corporate_action: 'Dividend, split or bonus', shareholding: 'Shareholding pattern', voting: 'AGM / voting results',
  related_party: 'Related-party deals', buyback: 'Buyback update', deviation: 'Use of issue money (deviation statement)',
  pledge_reason: 'Why promoter shares were pledged',
}

/** A list's first five items, the rest one click away. */
function More({ n, children }: { n: number; children: ReactNode[] }) {
  return <>
    <ul className="today-list">{children.slice(0, 5)}</ul>
    {n > 5 && <details className="fold today-more"><summary>{n - 5} more</summary><ul className="today-list">{children.slice(5)}</ul></details>}
  </>
}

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
      checkAlerts({ rows: alertRows(models), today: { announcements: x.announcements, deals: x.deals, filings: x.filings } }) // filing, rating, deal, results and annual-report alerts
    }).catch(e => setError((e as Error).message)).finally(() => setBusy(false))
  }
  useEffect(load, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!companies.length) return null
  const filed = t?.filings ?? []
  const quiet = t && !t.announcements.length && !filed.length && !t.deals.length
  const model = (f: Topical) => models.find(x => x.company === f.of)
  // Results tracking opens and reads the filing there (FeedResults), so you see the review step it lands in
  const update = (f: Topical) => { const m = model(f); if (!m) return; pendingResults.push({ company: m.company, url: f.link }); navigate(pathOf(slugOf(m.id), 'tracking')) }
  const docs = (f: Topical) => { const m = models.find(x => x.company === f.of); return m ? pathOf(slugOf(m.id), 'documents', '', null, 'add') : null }
  return (
    <section className="today" aria-labelledby="today-h" aria-busy={busy}>
      <div className="today-head">
        <h2 id="today-h">Today in your companies</h2>
        <button type="button" className="link small" disabled={busy} onClick={load}>{busy ? 'Checking…' : 'Check again'}</button>
      </div>
      <p className="small muted">The latest NSE and BSE filings, last 30 days by kind, and yesterday’s large deals, each linked to the original.</p>
      {error && <Notice kind="error">{error}</Notice>}
      {t?.problems.length ? <p className="small muted">Not available just now: {t.problems.join(' ')}</p> : null}
      {quiet && <p className="small">No new filings or large deals in your {companies.length} compan{companies.length === 1 ? 'y' : 'ies'} in the exchanges’ latest feeds.</p>}
      {t && t.announcements.length > 0 && <div className="today-block">
        <h3>Filings <span className="small muted">{t.announcements.length}</span></h3>
        <More n={Math.min(t.announcements.length, 20)}>{t.announcements.slice(0, 20).map((a, i) => <li key={i}>
          <span className="today-meta"><span className="tag">{a.exchange}</span>{a.rating && <span className="tag flag" title="A credit-rating filing">Rating</span>}{when(a.published)}</span>
          <span><b>{a.company}</b>{a.subject ? ` · ${a.subject}` : ''}<span className="small muted today-text">{a.text}</span></span>
          {a.link && <a className="small" href={a.link} target="_blank" rel="noopener noreferrer">Filing</a>}
        </li>)}</More>
      </div>}
      {filed.length > 0 && <div className="today-block">
        <h3>Filed with NSE, by kind <span className="small muted">{filed.length}</span></h3>
        {(Object.keys(TOPICS) as (keyof typeof TOPICS)[]).map(k => {
          const rows = filed.filter(f => f.topic === k || (k === 'results' && f.topic === 'integrated'))
          return rows.length > 0 && <section key={k} aria-labelledby={`today-${k}`}>
            <h4 id={`today-${k}`} className="today-kind">{TOPICS[k]} <span className="muted">{rows.length}</span></h4>
            <ul className="today-list">{rows.slice(0, 10).map((f, i) => {
              const add = k === 'annual_report' ? docs(f) : null
              const what = [basisLabel(f.consolidated), f.text].filter(Boolean).join(' · ')
              const b = model(f)?.basis, use = f.consolidated != null && !!b && f.consolidated === (b === 'consolidated')
              return <li key={i}>
                <span className="today-meta">{f.published ? when(f.published) : 'Date not given'}</span>
                <span><b>{f.company}</b>{use && <> <span className="tag you" title={`${f.of}’s model uses ${b} figures`}>Use this one</span></>}
                  {what && <span className="small muted today-text">{what}</span>}</span>
                <span className="alert-act">
                  <a className="small" href={f.link} target="_blank" rel="noopener noreferrer">{k === 'annual_report' ? 'Report' : 'Filing'}</a>
                  {add && <a className="small" href={add} title={`Attach this annual report to ${f.of}’s documents`}
                    onClick={e => { // a plain click: Documents opens and attaches this file; a new tab just opens Documents
                      if (/\.pdf$/i.test(f.link) && !(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey)) pending.doc = { url: f.link, kind: 'annual', title: f.text, slug: decodeURIComponent(add.split('/')[2]) }
                    }}>Add to Documents</a>}
                  {f.topic === 'integrated' && model(f) && <button type="button" className="link small" onClick={() => update(f)}
                    aria-label={`Update ${f.of}’s model with these results`}
                    title={`Read these results’ figures and add the new quarter or year to ${f.of}’s model`}>Update model with these results</button>}
                </span>
              </li>
            })}</ul>
          </section>
        })}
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
