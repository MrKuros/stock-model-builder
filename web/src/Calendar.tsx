import { useEffect, useState } from 'react'
import { api, postJson, properName, type ModelSummary } from './lib'
import { Notice } from './ui/Notice'
import { slugOf } from './Shell'
import { pathOf } from './route'
import { checkAlerts, targetOf } from './Alerts'

interface Item { symbol: string | null; name: string; date: string; days: number; kind: 'ex' | 'meeting'; what: string; record_date: string | null; dividend: boolean; url: string | null }
interface Cal { items: Item[]; unread: string[]; problems: string[]; days: number; site_api: boolean; links: { label: string; url: string }[] }

const day = (iso: string) => new Date(`${iso}T00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
const until = (n: number) => (n === 0 ? 'today' : n === 1 ? 'tomorrow' : `in ${n} days`)

/** Coverage · Coming up: ex-dates and board meetings in the next 60 days for the companies covered (POST /api/calendar).
 * On your computer: NSE's lists as the Events and Dividends pages last read them, never fetched here. On the shared
 * site: BSE's published feed of actions going ex today. Each row links its company's page. */
export function CalendarPanel({ models }: { models: ModelSummary[] }) {
  const companies = models.map(m => ({ symbol: m.symbol || null, name: m.company }))
  const key = companies.map(c => c.symbol ?? c.name).sort().join('|')
  const [c, setC] = useState<Cal | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (!companies.length) return
    setError(null)
    api<Cal>('/api/calendar', postJson({ companies })).then(x => {
      setC(x)
      const facts: Record<string, { exdates: { ex_date: string; days: number; what: string }[] }> = {}
      for (const it of x.items) {
        const m = modelOf(it)
        if (m && it.kind === 'ex') (facts[targetOf(m).key] ??= { exdates: [] }).exdates.push({ ex_date: it.date, days: it.days, what: it.what })
      }
      if (Object.keys(facts).length) checkAlerts({ facts }) // "an ex-date is coming" alerts
    }).catch(e => setError((e as Error).message))
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const modelOf = (it: Item) => models.find(m => it.symbol && m.symbol === it.symbol) ?? models.find(m => m.company === it.name)
  if (!companies.length) return null
  return (
    <section className="today" id="calendar" tabIndex={-1} aria-labelledby="cal-h" aria-busy={!c && !error}>
      <div className="today-head"><h2 id="cal-h">Coming up: ex-dates and board meetings</h2></div>
      <p className="small muted">{c && !c.site_api
        ? 'From BSE’s published feed of corporate actions going ex today. This shared site doesn’t read the exchanges’ calendars ahead; the app on your computer lists the next 60 days.'
        : `The next ${c?.days ?? 60} days, from NSE’s lists as each company’s Events or Dividends page last read them. The ex-date is the first day a share trades without its dividend: buy before it to get the dividend.`}</p>
      {error && <Notice kind="error">{error}</Notice>}
      {c?.problems.length ? <p className="small muted">Not available just now: {c.problems.join(' ')}</p> : null}
      {c && !c.items.length && <p className="small">Nothing coming up in {c.site_api ? `the next ${c.days} days` : 'today’s feed'} for your companies{c.site_api && c.unread.length ? ' whose lists have been read' : ''}.</p>}
      {c && c.items.length > 0 && <ul className="today-list">{c.items.map((it, i) => {
        const m = modelOf(it), slug = m && slugOf(m.id)
        return <li key={i}>
          <span className="today-meta"><span className="tag">{it.kind === 'ex' ? 'Ex-date' : 'Board meeting'}</span>{day(it.date)}</span>
          <span><b>{slug ? <a href={pathOf(slug, it.kind === 'ex' ? 'dividends' : 'events')}>{properName(it.name)}</a> : properName(it.name)}</b> · {it.what}
            <span className="small muted"> · {until(it.days)}{it.record_date ? `, record date ${day(it.record_date)}` : ''}</span></span>
          {it.url && <a className="small" href={it.url} target="_blank" rel="noopener noreferrer">Filing</a>}
        </li>
      })}</ul>}
      {c?.site_api && c.unread.length > 0 && <p className="small muted">Not read yet for {c.unread.length} compan{c.unread.length === 1 ? 'y' : 'ies'} ({c.unread.join(', ')}):
        open its Events & disclosures or Dividends page to read NSE’s lists.</p>}
      {c && <p className="small muted">Every listed company: {c.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a></span>)}.</p>}
    </section>
  )
}
