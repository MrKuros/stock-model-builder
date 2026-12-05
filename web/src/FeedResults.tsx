import { useEffect, useState, type ReactNode } from 'react'
import { api, fy, postJson, qfy, type Company, type Filing, type ModelDoc, type Parsed } from './lib'
import { Notice } from './ui/Notice'
import { useHref } from './route'

/** A feed item's link to open on its company's Results tracking page: Today's "Update model with these results"
 * puts it here and goes there, and that page reads it (once). */
export const pendingResults: { company: string; url: string }[] = []

/** One item of NSE's integrated-filing feed (backend/feeds.py results_of): text is "Original" or "Revision · why";
 * consolidated: group (true) or company-only (false) results, read from the start of the file; null when unknown. */
interface Item { company: string; text: string; link: string; published: string | null; consolidated?: boolean | null }
interface Read { filing: Filing; company: Company | null; why: string | null }
interface Applied { doc: ModelDoc | null; years: string[]; quarter: string | null }

/** A results filing's basis in plain words (Today lists them too). */
export const basisLabel = (consolidated?: boolean | null) =>
  consolidated == null ? '' : consolidated ? 'Group (consolidated)' : 'Company only (standalone)'

const when = (iso: string | null) => iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : 'Date not given'

/** Results this company just filed with NSE (its integrated-filing feed), each with "Update model with these
 * results": the server reads the filing's XBRL file as it reads an upload, then the same step as Check for new
 * results adds its quarter or year (your assumptions stay; the forecast it replaces is recorded) and the model goes
 * back to draft for review below. A filing that adds no period (one you have, the other basis, a half year) is
 * attached for its checks, and the reason is said. */
export function FeedResults({ company, doc, setDoc, onResults }: {
  company: Company; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; onResults: (p: Parsed, d: ModelDoc) => void
}) {
  const href = useHref()
  const basis = company.source?.basis // the filing on this basis is the one that updates the model
  const [items, setItems] = useState<Item[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null) // the link being read
  const [msg, setMsg] = useState<ReactNode>(null)
  const [error, setError] = useState<string | null>(null)

  const update = async (url: string) => {
    if (busy) return
    setBusy(url); setError(null); setMsg(null)
    try {
      const r = await api<Read>('/api/results/filing', postJson({ url, company }))
      const a = r.company && await api<Applied>('/api/track/apply', postJson({ doc, company: r.company, filings: [r.filing] }))
      if (a?.doc) {
        const nd = a.doc
        const p = await api<Parsed>('/api/company', postJson({ company: nd.company, filings: nd.filings, notes: nd.notes, excluded_years: nd.excluded_years }))
        onResults({ ...p, company: nd.company }, nd)
        setMsg(<>Updated with {a.years.length ? `${a.years.map(fy).join(', ')} results` : `${qfy(a.quarter!)} results`}. Your assumptions haven’t changed; review what the new numbers say below.</>)
        return
      }
      setDoc(d => ({ ...d, filings: [...d.filings.filter(x => x.id !== r.filing.id), r.filing] }))
      setMsg(<>{r.why ?? 'These results add no new period to the model.'} The filing is attached so you can see its numbers and checks on <a href={href('documents')}>Documents</a>.</>)
    } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }

  useEffect(() => {
    let live = true
    api<{ items: Item[]; problem: string | null }>('/api/results/latest', postJson({ company: { symbol: company.source?.symbol || null, name: company.name } }))
      .then(x => { if (live) { setItems(x.items); setProblem(x.problem) } }).catch(() => { /* the panel stays hidden: nothing to offer */ })
    const i = pendingResults.findIndex(x => x.company === company.name) // from Today's button
    if (i >= 0) update(pendingResults.splice(i, 1)[0].url)
    return () => { live = false }
  }, [company.name]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!items.length && !busy && !msg && !error) return problem ? <p className="small muted">NSE’s list of results just filed isn’t available now: {problem}</p> : null
  return (
    <section className="blk" aria-labelledby="feed-res-h" aria-busy={!!busy}>
      <h2 id="feed-res-h">Results just filed with NSE</h2>
      <p className="small muted">From NSE’s feed of results filings (the last few days). Updating reads the filing’s figures (its XBRL file) and
        adds the new quarter or year; your assumptions stay as they are. A company with subsidiaries files twice: group (consolidated) and
        company only (standalone). Each is labelled{basis ? <>, and “Use this one” marks the {basis} filing your model uses</> : null}.</p>
      {error && <Notice kind="error">{error}</Notice>}
      {busy && <p className="chk-run" role="status">Reading the filing from NSE…</p>}
      {msg && !busy && <p className="small" role="status">{msg}</p>}
      {items.length > 0 && <ul className="today-list">{items.map(f => {
        const label = basisLabel(f.consolidated)
        const use = f.consolidated != null && !!basis && f.consolidated === (basis === 'consolidated')
        const what = [label, f.text].filter(Boolean).join(' · ')
        return <li key={f.link}>
          <span className="today-meta">{when(f.published)}</span>
          <span><b>{f.company}</b>{use && <> <span className="tag you" title={`Your model uses ${basis} figures`}>Use this one</span></>}
            {what && <span className="small muted today-text">{what}</span>}</span>
          <span className="alert-act">
            <a className="small" href={f.link} target="_blank" rel="noopener noreferrer">Filing</a>
            <button type="button" className="btn" disabled={!!busy} onClick={() => update(f.link)}
              aria-label={`Update the model with ${f.company}’s results${what ? ` (${what})` : ''}${use ? ', the basis your model uses' : ''}`}>Update model with these results</button>
          </span>
        </li>
      })}</ul>}
    </section>
  )
}
