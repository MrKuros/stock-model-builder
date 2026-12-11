import { useEffect, useId, useRef, useState } from 'react'
import { PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, docLabel, postJson, properName, DOC_KINDS, type DocKind, type ModelSummary } from './lib'
import { Checks, useAi } from './Sources'
import { PageText, type Answer, type Cite } from './Ask'
import { latestRows } from './screens'
import { marks, type SearchHit } from './search'
import { EmptyState } from './ui/EmptyState'
import { PickOptions, pickOf, pickTo, useTags } from './Tags'
import { inIndex, listed, readView, tagged, viewSearch } from './library'
import { useIndexFilter } from './Indices'

/** What POST /api/search sends back: the local app's backend/search.py, or this browser's library on the shared
 * site (demo-documents.ts searchLibrary). Without words: only what the filters can offer. */
interface Reply {
  query: string; terms: string[]; hits: SearchHit[]; matches: Record<string, number>; every: Record<string, number>
  documents: Record<string, number>; years: string[]; searched: { companies: number; documents: number; pages: number }
  missing: string[]; answer: Answer & { citations: Cite[]; pages: Cite[] } | null; message: string; ms: number
}
/** Questions people ask across a coverage list; each fills the box with the words to search. */
const SUGGESTED: [string, string][] = [
  ['Price hikes', 'price hike increase'], ['Capex plans', 'capex capacity expansion guidance'], ['Order book', 'order book inflow'],
  ['Rural demand', 'rural demand'], ['Raw material costs', 'raw material inflation'], ['Lithium', 'lithium battery'],
]
const HOSTED = import.meta.env.VITE_DEMO === '1'
const name = (s: string) => properName(s).replace(/\s+(ltd\.?|limited)$/i, '')
const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString('en-IN')} ${n === 1 ? one : many}`
/** The sector a company is filed under: NSE's sector from its last quote, else its NSE industry. */
const sectorOf = (m: ModelSummary) => m.sector || m.industry || null

/** Search filings: one question over every company's attached annual reports, call transcripts and presentations,
 * best pages grouped by company, each with its passage (the words marked) and a link to the page's text; with AI on,
 * an answer across companies whose every quote and number rules check, as on Ask the filings. */
export default function SearchPage({ models }: { models: ModelSummary[] | null }) {
  const id = useId()
  const ai = useAi()
  const box = useRef<HTMLInputElement>(null)
  const ctl = useRef<AbortController | null>(null)
  const [q, setQ] = useState('')
  const [kind, setKind] = useState<DocKind | ''>('')
  const [year, setYear] = useState('')
  const [company, setCompany] = useState('')
  const [sector, setSector] = useState('')
  const [on, setOn] = useState(() => { const v = readView(location.search); return { tag: v.tag, list: v.list, index: v.index } }) // ?tag=, ?list=, ?index= (Coverage links here)
  const book = useTags()
  const ix = useIndexFilter(models, on.index)
  const [lib, setLib] = useState<Reply | null>(null) // the library as the page opened (documents per company, years)
  const [got, setGot] = useState<Reply | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [hint, setHint] = useState<string | null>(null) // words too short to search
  const [open, setOpen] = useState<Cite | null>(null)
  const aiOn = !!(ai?.available || ai?.ask)

  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
    api<Reply>('/api/search', postJson({})).then(setLib).catch(e => setError((e as Error).message))
  }, [])
  useEffect(() => { // the address keeps the tag or list, so it can be bookmarked
    if (location.pathname !== '/search') return
    const url = `/search${viewSearch({ ...on, sector: '', industry: '', group: 'none' }, location.search)}${location.hash}`
    if (url !== location.pathname + location.search + location.hash) history.replaceState(history.state, '', url)
  }, [on])

  const cos = latestRows(models ?? []).filter(m => lib?.documents[slugOf(m.id)]).sort((a, b) => name(a.company).localeCompare(name(b.company)))
  // a tag, list or index, then a sector, narrow the companies searched; a company picked searches only it
  const group = book && (on.tag || on.list) ? (on.tag ? tagged(book, on.tag) : listed(book, on.list)) : ix.members && on.index ? inIndex(ix.members, on.index, cos) : null
  const inGroup = group ? cos.filter(m => group.has(slugOf(m.id))) : cos
  const sectors = [...new Set(inGroup.map(sectorOf).filter((s): s is string => !!s))].sort()
  const slugs = company ? [company] : group || sector ? inGroup.filter(m => !sector || sectorOf(m) === sector).map(m => slugOf(m.id)) : null

  const run = async (answer: boolean, query = q) => {
    const words = query.trim()
    if (words.length < 2) { setHint(words ? 'Type at least two letters to search.' : 'Type the words to find first.'); box.current?.focus(); return }
    setHint(null)
    ctl.current?.abort()
    if (slugs && !slugs.length) { setGot(null); setBusy(null); return } // the tag or list has no documents: nothing to search (said below the filters)
    const c = ctl.current = new AbortController()
    setBusy(answer ? 'Reading the best pages across companies (about 30 seconds)…' : 'Searching…')
    setError(null)
    try {
      setGot(await api<Reply>('/api/search', postJson({ query: words, kind: kind || null, year: year || null, slugs, answer }, c.signal)))
    } catch (e) {
      if (!c.signal.aborted) setError((e as Error).message)
    } finally {
      if (ctl.current === c) setBusy(null)
    }
  }
  // a filter changed after a search: the same words again, keyword results only
  const filters = `${kind}|${year}|${company}|${sector}|${pickOf(on)}|${slugs?.length ?? ''}`
  const ran = useRef(filters)
  useEffect(() => {
    if (ran.current === filters) return
    ran.current = filters
    if (got?.query) void run(false, got.query)
  }, [filters]) // eslint-disable-line react-hooks/exhaustive-deps

  const only = latestRows(models ?? []).length === 1 ? latestRows(models!)[0] : null // one company: its Documents page is the next step
  const docs = lib ? Object.values(lib.documents).reduce((s, n) => s + n, 0) : 0
  const withDocs = lib ? Object.values(lib.documents).filter(Boolean).length : 0
  // a tag or list picked: the headline counts its companies and documents, not the whole library's
  const what = on.tag ? `tagged “${on.tag}”` : on.list ? `in the list “${on.list}”` : `in ${on.index}`
  const inDocs = inGroup.reduce((n, m) => n + (lib?.documents[slugOf(m.id)] ?? 0), 0)
  const groups: { slug: string; company: string; hits: SearchHit[] }[] = []
  for (const h of got?.hits ?? []) { // a company's pages come together, best company first
    if (groups.at(-1)?.slug !== h.slug) groups.push({ slug: h.slug, company: h.company, hits: [] })
    groups.at(-1)!.hits.push(h)
  }
  const full = groups.filter(g => got?.every[g.slug]).length
  const answerLine = !lib ? null : !docs ? <>No company in your library has documents attached yet.</>
    : !got && group ? (inGroup.length ? <>{plural(inGroup.length, 'company', 'companies')} {what} with {plural(inDocs, 'document')} to search.</>
      : <>No company {what} has documents attached.</>)
    : !got ? <>{plural(withDocs, 'company', 'companies')} with {plural(docs, 'document')} ({plural(lib.searched.pages, 'page')}) to search.</>
    : !groups.length ? <>No page uses “{got.query}”{got.searched.companies < withDocs ? ' in the companies and documents picked' : ''}.</>
    : !full ? <><b>{plural(groups.length, 'company', 'companies')}</b> {groups.length === 1 ? 'uses' : 'use'} some of your words; none uses them all.
      {' '}<span className="muted small">{plural(got.searched.documents, 'document')}, {plural(got.searched.pages, 'page')} searched in {(got.ms / 1000).toFixed(2)} s.</span></>
    : <><b>{plural(full, 'company', 'companies')}</b> {full === 1 ? 'uses' : 'use'} all your words{groups.length > full ? <>; {(groups.length - full).toLocaleString('en-IN')} more {groups.length - full === 1 ? 'uses' : 'use'} some of them</> : ''}.
      {' '}<span className="muted small">{plural(got.searched.documents, 'document')}, {plural(got.searched.pages, 'page')} searched in {(got.ms / 1000).toFixed(2)} s.</span></>

  return (
    <main id="main" className="page srch-page" tabIndex={-1}>
      <PageHead label="Library" title="Search filings" loading={!lib && !error} answer={answerLine}
        purpose={<>Search the annual reports, call transcripts and presentations attached to every company in your library at once.</>} />
      {error && <p className="notice-bar inline bad" role="alert">{error}</p>}

      {lib && !docs ? <EmptyState title="Attach documents to search them."
        action={only ? <a className="primary" href={pathOf(slugOf(only.id), 'documents')}>Attach documents to {name(only.company)}</a> : <a className="btn" href="/">Open a company</a>}>
        Search filings reads the annual reports, call transcripts and presentations attached to each company. Open a company, then use Attach documents on its
        Documents page.</EmptyState>
        : <section className="blk first" aria-labelledby={`${id}-h`}>
          <h2 id={`${id}-h`} className="sr">Search</h2>
          <form className="ask-form" role="search" onSubmit={e => { e.preventDefault(); void run(false) }}>
            <label htmlFor={`${id}-q`} className="ask-l">Words to find in every company’s documents</label>
            <div className="ask-row">
              <input id={`${id}-q`} ref={box} type="search" value={q} maxLength={400} onChange={e => { setQ(e.target.value); setHint(null) }} autoComplete="off"
                placeholder="e.g. price hike, capex guidance FY27, lithium" aria-describedby={hint ? `${id}-hint` : undefined} />
              {busy ? <span className="chk-run" role="status">{busy} <button type="button" className="link" onClick={() => { ctl.current?.abort(); setBusy(null) }}>Stop</button></span>
                : <>
                  <button type="submit" className="primary">Search</button>
                  {aiOn && <button type="button" className="btn" onClick={() => void run(true)}>Answer across companies</button>}
                </>}
            </div>
            {hint && <p id={`${id}-hint`} className="small bad" role="status">{hint}</p>}
            <div className="ask-sugg" role="group" aria-label="Suggested searches">
              {SUGGESTED.map(([k, words]) => <button key={k} type="button" className="chip" onClick={() => { setQ(words); void run(false, words) }}>{k}</button>)}
            </div>
            <div className="srch-filter" role="group" aria-label="Filters">
              <div className="field"><label className="field-l" htmlFor={`${id}-k`}>Document</label>
                <select id={`${id}-k`} className="sel" value={kind} onChange={e => setKind(e.target.value as DocKind | '')}>
                  <option value="">All kinds</option>
                  {(Object.keys(DOC_KINDS) as DocKind[]).map(k => <option key={k} value={k}>{DOC_KINDS[k]}s</option>)}</select></div>
              <div className="field"><label className="field-l" htmlFor={`${id}-y`}>Year</label>
                <select id={`${id}-y`} className="sel" value={year} onChange={e => setYear(e.target.value)}>
                  <option value="">All years</option>
                  {(lib?.years ?? []).map(y => <option key={y} value={y}>{y}</option>)}</select></div>
              <div className="field"><label className="field-l" htmlFor={`${id}-c`}>Company</label>
                <select id={`${id}-c`} className="sel" value={company} onChange={e => { setCompany(e.target.value); if (e.target.value) setSector('') }}>
                  <option value="">All companies</option>
                  {inGroup.map(m => <option key={m.id} value={slugOf(m.id)}>{name(m.company)} ({lib?.documents[slugOf(m.id)]})</option>)}</select></div>
              {book && <div className="field"><label className="field-l" htmlFor={`${id}-g`}>Tag, list or index</label>
                <select id={`${id}-g`} className="sel" value={pickOf(on)} onChange={e => { setOn(pickTo(e.target.value)); setCompany(''); setSector('') }}>
                  <option value="">Every company</option><PickOptions b={book} value={pickOf(on)} indices /></select>
                {ix.note && <span className="field-hint" role="status">{ix.note}</span>}</div>}
              {sectors.length > 0 && <div className="field"><label className="field-l" htmlFor={`${id}-s`}>Sector</label>
                <select id={`${id}-s`} className="sel" value={sector} onChange={e => { setSector(e.target.value); if (e.target.value) setCompany('') }}>
                  <option value="">All sectors</option>
                  {sectors.map(s => <option key={s} value={s}>{s}</option>)}</select></div>}
            </div>
            {group && !inGroup.length && <p className="small muted" role="status">No company {what} has documents attached, so there is nothing to search.</p>}
            {ai && !aiOn && <p className="small muted">{HOSTED ? 'AI answers are unavailable on this shared site right now, so' : <>AI is off (<code>LLM_CMD</code> isn’t set), so</>} this
              lists the pages that use your words; no answer is written.</p>}
          </form>
        </section>}

      <div aria-live="polite" className="srch-out">
        {got?.message && <p className="small muted">{got.message}</p>}
        {got?.answer && <AcrossAnswer a={got.answer} onOpen={setOpen} />}
        {got && got.query && !groups.length && <p className="small muted"><span className="sr">No page uses “{got.query}”. </span>Try other words (order book, capex, margin), or clear a filter.</p>}
        {groups.length > 0 && <section className="blk" aria-labelledby={`${id}-r`}>
          <h2 id={`${id}-r`}>Companies, best match first</h2>
          <ol className="srch-list">{groups.map(g => {
            const all = got!.every[g.slug] ?? 0, any = got!.matches[g.slug]
            return <li key={g.slug} className="srch-co">
              <div className="srch-co-h">
                <h3><a href={pathOf(g.slug, 'ask')}>{name(g.company)}</a></h3>
                <span className="small muted">{all ? `${plural(all, 'page')} with all your words${any > all ? `, ${any - all} with some` : ''}` : `${plural(any, 'page')} with some of your words`}</span>
              </div>
              <ol className="srch-hits">{g.hits.map(h => <li key={`${h.report}-${h.page}`}>
                <button type="button" className="link" onClick={() => setOpen({ ...h, company: name(h.company) })}>{docLabel(h)}, p.{h.page}</button>
                <span className="serif snip">{marks(h.snippet, got!.terms).map((m, i) => m.hit ? <mark key={i}>{m.text}</mark> : m.text)}</span></li>)}</ol>
              {any > g.hits.length && <p className="small"><a href={pathOf(g.slug, 'ask')}>Ask {name(g.company)}’s filings</a> for the other {plural(any - g.hits.length, 'page')}.</p>}
            </li>
          })}</ol>
        </section>}
        {groups.length > 0 && <details className="fold"><summary>How results are ordered</summary>
          <p className="small">Pages that use all your words come first, and rarer words count for more. A search finds what was said; it is not a recommendation.</p></details>}
        {got && got.missing.length > 0 && <p className="small muted">Not searched (the document’s text is no longer on this {HOSTED ? 'browser' : 'computer'}; attach it
          again): {got.missing.join('; ')}.</p>}
      </div>
      <PageText cite={open} onClose={() => setOpen(null)} />
    </main>
  )
}

const STATUS = { answered: 'Answered from the filings', partial: 'Partly answered from the filings', failed: 'Couldn’t answer from the filings', not_found: 'Couldn’t answer from the filings' }

/** The answer across companies: each citation names its company and opens its page; the rule checks below it. */
function AcrossAnswer({ a, onOpen }: { a: Reply['answer'] & {}; onOpen: (c: Cite) => void }) {
  const ok = a.status === 'answered' || a.status === 'partial'
  const failed = a.checks.find(c => c.pass === false)
  const open = (c: Cite) => onOpen({ ...c, company: c.company ? name(c.company) : null })
  return (
    <article className={`ask-card${a.status === 'answered' ? '' : ' is-bad'}`} aria-label={`Answer: ${a.question}`}>
      <p className="label">{STATUS[a.status]} <span className="ai-tag">AI reads · rules check</span></p>
      {ok ? <p className="serif ans">{a.answer}</p>
        : <p className="small">{a.status === 'not_found' ? 'The best pages don’t answer this. The pages below still use your words.'
          : <>The answer failed the rules{failed ? `: ${failed.detail}` : '.'} It isn’t shown as an answer.</>}</p>}
      {ok && <ol className="ask-cites">{a.citations.map((c, i) => <li key={i}>
        <button type="button" className="link" onClick={() => open(c)}>{c.company ? `${name(c.company)} · ` : ''}{docLabel(c)}, p.{c.page}</button>
        {c.quote && <q className="quote">{c.quote}</q>}</li>)}</ol>}
      <div className="ask-foot small">
        {a.checks.length > 0 && <details><summary>{failed ? <span className="bad-t">✗ {failed.name}</span> : <span className="ok-t">✓ {a.checks.filter(c => c.pass).length} rule checks passed</span>}
          {a.rounds > 1 ? ' on the retry' : ''}</summary><Checks checks={a.checks} /></details>}
        <details><summary>Pages read ({a.pages.length})</summary><ul className="ask-pages">{a.pages.map(c => <li key={`${c.report}-${c.page}`}>
          <button type="button" className="link" onClick={() => open(c)}>{c.company ? `${name(c.company)} · ` : ''}{docLabel(c)}, p.{c.page}</button></li>)}</ul></details>
        <span className="muted">Not saved: ask again any time. Answers never change a model.</span>
      </div>
    </article>
  )
}
