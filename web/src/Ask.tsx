import { useEffect, useId, useRef, useState } from 'react'
import { AttachReport, Checks, useAi } from './Sources'
import { inputName } from './Model'
import { path } from './Draft'
import { Next, PageHead, Sheet } from './Shell'
import { navigate, useHref } from './route'
import { docLabel, NAMES, api, postJson, when, type Check, type DocKind, type Drafted, type Kind, type ModelDoc, type Parsed, type Proposal } from './lib'
import { isLender } from './Lender'

/** A page of an attached document: what the answer cites, or a page the rules picked. */
export interface Cite { report: string; file: string; year: string; kind: DocKind; date?: string | null; page: number; quote?: string; company?: string | null }
interface Hit extends Cite { score: number; snippet: string }
export interface Answer {
  id: string; question: string; status: 'answered' | 'partial' | 'failed' | 'not_found'; answer: string | null; citations: Cite[]
  checks: Check[]; rounds: number; asked_at: string; pages: Cite[]; proposal: Proposal | null
}
interface Reply { hits: Hit[]; answer: Answer | null; message: string; missing: string[] }

/** Analyst questions that the filings usually answer; a lender gets its own. */
const SUGGESTED: [string, string][] = [
  ['Guidance', 'What revenue growth and margin guidance has management given for the coming year?'],
  ['Capex plans', 'What are the capex plans and capacity additions, and how will they be funded?'],
  ['Margin drivers', 'What drove the EBITDA margin this year, and what does management expect going forward?'],
  ['Order book', 'What is the order book and order inflow, and how much revenue visibility does it give?'],
  ['Capital allocation', 'What is the dividend payout policy, and how does management prioritise buybacks, acquisitions and debt?'],
  ['Risks', 'Which risks and headwinds does management call out?'],
]
// with no documents attached, only the statements can answer
const SUGGESTED_NUMBERS: [string, string][] = [
  ['Revenue trend', 'How has revenue grown over the reported years?'],
  ['Margins', 'How has the EBITDA margin moved over the years?'],
  ['Debt', 'How have borrowings and interest cover changed?'],
  ['Cash conversion', 'How does cash from operating activities compare with net profit?'],
  ['Returns', 'What were ROE and ROCE in the latest year?'],
  ['Latest quarter', 'What were sales and net profit in the latest quarter?'],
]
const SUGGESTED_LENDER: [string, string][] = [
  ['Loan growth', 'What loan growth does management guide for, and in which segments?'],
  ['NIM', 'What is the NIM outlook and what drives it (deposit costs, repricing, mix)?'],
  ['Asset quality', 'What are GNPA, NNPA and PCR, and what is the credit cost outlook?'],
  ['Deposits', 'How is the CASA ratio and deposit growth trending?'],
  ['Capital', 'What are CAR and CET1, and is a capital raise planned?'],
  ['Risks', 'Which risks and headwinds does management call out?'],
]

const HOSTED = import.meta.env.VITE_DEMO === '1'

const docName = docLabel
const STATUS = { answered: 'Answered from the filings', partial: 'Partly answered from the filings', failed: 'Couldn’t answer from the filings', not_found: 'Couldn’t answer from the filings' }
const shown = (a: Answer) => a.status === 'answered' || a.status === 'partial'

/** The company's saved answers, newest first; `add` puts a new one on top. */
export function useAnswers(slug: string) {
  const [list, setList] = useState<Answer[] | null>(null)
  useEffect(() => {
    let live = true
    api<{ answers: Answer[] }>(`/api/answers/${slug}`).then(r => { if (live) setList(r.answers) }).catch(() => { if (live) setList([]) })
    return () => { live = false }
  }, [slug])
  const add = (a: Answer) => setList(l => [a, ...(l ?? []).filter(x => x.id !== a.id)])
  const remove = async (a: Answer) => {
    await api(`/api/answers/${slug}/${a.id}`, { method: 'DELETE' })
    setList(l => (l ?? []).filter(x => x.id !== a.id))
  }
  return { list, add, remove }
}
type Answers = ReturnType<typeof useAnswers>

interface Props { parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; slug: string }

/** Ask the filings: a question, rules find the pages, AI answers from them only with page citations, rules check every
 * quote and number. Answers are kept per company and never change a number. */
export default function AskPage({ parsed, doc, setDoc, slug }: Props) {
  const href = useHref()
  const ai = useAi()
  const answers = useAnswers(slug)
  const pages = doc.reports.reduce((s, r) => s + r.pages, 0)
  const list = answers.list ?? []
  const ok = list.filter(a => a.status === 'answered').length
  const [open, setOpen] = useState<Cite | null>(null)
  return (
    <>
      <PageHead label="Data · Ask the filings" title="Ask the filings"
        purpose={<>Questions answered from this model’s financial statements and the documents attached to it, with page citations. Rules check that
          every quote is on its page and every number is printed there. Answers never change the model.</>}
        answer={<>The financial statements{doc.reports.length ? <> and {doc.reports.length} document{doc.reports.length > 1 ? 's' : ''} ({pages.toLocaleString('en-IN')} pages)</> : ''} searchable
            {ai && !ai.available && !ai.ask ? ' (AI off: keyword search only)' : ''}.{list.length ? ` ${ok} of ${list.length} question${list.length > 1 ? 's' : ''} answered.` : ''}</>} />
      <section className="blk first" aria-labelledby="ask-h">
        <h2 id="ask-h" className="sr">Ask a question</h2>
        <AskBox parsed={parsed} doc={doc} setDoc={setDoc} slug={slug} answers={answers} onOpen={setOpen} suggest />
      </section>
      {!doc.reports.length && <section className="blk" aria-labelledby="ask-att-h">
        <h2 id="ask-att-h">Add the annual report</h2>
        <p className="small muted">The statements answer questions about the numbers. The annual report, a call transcript or an investor presentation adds
          policy, segments, guidance and management’s explanations.</p>
        <AttachReport years={parsed.years} ai={ai} onReports={f => setDoc(d => ({ ...d, reports: f(d.reports) }))} />
      </section>}
      {list.length > 0 && <section className="blk" id="asked" tabIndex={-1} aria-labelledby="asked-h">
        <h2 id="asked-h">Asked before <span className="small dim">({list.length})</span></h2>
        <ul className="ask-list">{list.map(a => <li key={a.id}>
          <details>
            <summary><span className="aq">{a.question}</span> <span className={`small ${shown(a) ? 'muted' : 'bad'}`}>
              {shown(a) ? `${a.status === 'partial' ? 'partly answered · ' : ''}${a.citations.length} citation${a.citations.length === 1 ? '' : 's'}` : 'not answered'} · {when(a.asked_at)}</span></summary>
            <AnswerCard a={a} doc={doc} setDoc={setDoc} onOpen={setOpen} onDelete={() => answers.remove(a)} />
          </details></li>)}</ul>
      </section>}
      <PageText cite={open} onClose={() => setOpen(null)} />
      {doc.reports.length > 0 && <Next lead="More documents widen what can be answered: transcripts for guidance, annual reports for policy and segments.">
        <a className="btn" href={href('documents', 'add')}>Attach documents</a>
      </Next>}
    </>
  )
}

/** The question box with its latest result; on Documents (no `suggest`) it links to the full page. */
export function AskBox({ parsed, doc, setDoc, slug, answers, onOpen, suggest }: Props & {
  answers: Answers; onOpen: (c: Cite) => void; suggest?: boolean
}) {
  const ai = useAi()
  const href = useHref()
  const id = useId()
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [got, setGot] = useState<Reply | null>(null)
  const box = useRef<HTMLInputElement>(null)
  const ctl = useRef<AbortController | null>(null)
  const on = !!(ai?.available || ai?.ask)
  const run = async (searchOnly: boolean) => {
    const question = q.trim()
    if (busy || question.length < 3) { box.current?.focus(); return }
    setBusy(searchOnly ? 'Searching the pages…' : 'Reading the best-matching pages (about 30 seconds)…')
    setError(null)
    ctl.current = new AbortController()
    try {
      const r = await api<Reply>('/api/ask', postJson({
        slug, question, search_only: searchOnly, company: doc.company, filings: doc.filings, notes: doc.notes,
        excluded_years: doc.excluded_years, reports: doc.reports, n: doc.n,
      }, ctl.current.signal))
      setGot(r)
      if (r.answer) answers.add(r.answer)
    } catch (e) {
      setError((e as Error).name === 'AbortError' ? 'Stopped.' : (e as Error).message)
    } finally {
      setBusy(null)
      window.setTimeout(() => box.current?.focus({ preventScroll: true })) // the button that had focus was swapped for the progress line
    }
  }
  const sugg = !doc.reports.length && !isLender(parsed) ? SUGGESTED_NUMBERS : isLender(parsed) ? SUGGESTED_LENDER : SUGGESTED
  return (
    <div className="ask">
      <form className="ask-form" onSubmit={e => { e.preventDefault(); run(!on) }}>
        <label htmlFor={`${id}-q`} className="ask-l">Your question, answered from the financial statements{doc.reports.length === 1 ? ` and the ${docName(doc.reports[0])}` : doc.reports.length ? ` and ${doc.reports.length} documents` : ''}</label>
        <div className="ask-row">
          <input id={`${id}-q`} ref={box} type="text" value={q} maxLength={400} onChange={e => setQ(e.target.value)} autoComplete="off"
            placeholder={isLender(parsed) ? 'e.g. What is the credit cost guidance?' : 'e.g. What capex is planned for next year?'} />
          {busy ? <span className="chk-run" role="status">{busy} <button type="button" className="link" onClick={() => ctl.current?.abort()}>Stop</button></span>
            : <>
              <button type="submit" className="primary">{on ? 'Ask' : 'Search pages'}</button>
              {on && <button type="button" className="link" onClick={() => run(true)}>Keyword search only</button>}
            </>}
        </div>
        {ai && !on && <p className="small muted">{HOSTED
          ? 'AI answers are unavailable on this shared site right now, so this finds the pages and passages that use your words.'
          : <>AI is off (<code>LLM_CMD</code> isn’t set), so this finds the pages that use your words; no answer is written.</>}
          {' '}<a href={href('documents', 'ai')}>{HOSTED ? 'Available features' : 'How to turn it on'}</a></p>}
      </form>
      {suggest && <div className="ask-sugg" role="group" aria-label="Suggested questions">
        {sugg.map(([k, text]) => <button key={k} type="button" className="chip" title={text}
          onClick={() => { setQ(text); box.current?.focus() }}>{k}</button>)}
      </div>}
      {error && <p className="error" role="alert">{error}</p>}
      <div aria-live="polite">
        {got && (got.answer ? <div className="ask-now"><AnswerCard a={got.answer} doc={doc} setDoc={setDoc} onOpen={onOpen} /></div>
          : <Hits r={got} onOpen={onOpen} />)}
        {got?.missing.length ? <p className="small muted">Not searched (the document text is unavailable; attach it again): {got.missing.join(', ')}.</p> : null}
      </div>
    </div>
  )
}

/** Keyword search: the pages rules found, best first, each with its best line. */
function Hits({ r, onOpen }: { r: Reply; onOpen: (c: Cite) => void }) {
  if (!r.hits.length) return <p className="small" role="status">{r.message}</p>
  return (
    <div className="ask-hits">
      <p className="small muted">{r.message || 'Pages that best match your words, best first.'}</p>
      <ol>{r.hits.map(h => <li key={`${h.report}-${h.page}`}>
        <button type="button" className="link" onClick={() => onOpen(h)}>{docName(h)}, p.{h.page}</button>
        <span className="serif snip">{h.snippet}</span></li>)}</ol>
    </div>
  )
}

/** One answer: the words, each citation (opens its page), the rule checks, and a guided driver figure as a proposal. */
function AnswerCard({ a, doc, setDoc, onOpen, onDelete }: {
  a: Answer; doc: ModelDoc; setDoc: Props['setDoc']; onOpen: (c: Cite) => void; onDelete?: () => void // onDelete: in the list, under its question
}) {
  const href = useHref()
  const failed = a.checks.find(c => c.pass === false)
  const passed = a.checks.filter(c => c.pass).length
  return (
    <article className={`ask-card${a.status === 'answered' ? '' : ' is-bad'}`} aria-label={`Answer: ${a.question}`}>
      <p className="label">{STATUS[a.status]} <span className="ai-tag">AI reads · rules check</span></p>
      {!onDelete && <p className="aq-h">{a.question}</p>}
      {shown(a) ? <p className="serif ans">{a.answer}</p>
        : <p className="small">{a.status === 'not_found' ? 'The best-matching pages don’t answer this. Try narrower words, or attach the document that would.'
          : <>The answer failed the rules twice{failed ? `: ${failed.detail}` : ''} It isn’t shown as an answer.</>}</p>}
      {a.status === 'partial' && <p className="small">Not all of it is on the {a.pages.length} pages read: try other words, or attach the
        document that would answer the rest.</p>}
      {shown(a) && <ol className="ask-cites">{a.citations.map((c, i) => <li key={i}>
        <button type="button" className="link" onClick={() => onOpen(c)} aria-label={`Open ${docName(c)} page ${c.page}`}>{docName(c)}, p.{c.page}</button>
        {c.quote && <q className="quote">{c.quote}</q>}</li>)}</ol>}
      {shown(a) && a.proposal && <Driver p={a.proposal} doc={doc} setDoc={setDoc} toForecast={href('forecast', 'draft')} />}
      <div className="ask-foot small">
        {a.checks.length > 0 && <details><summary>{failed ? <span className="bad-t">✗ {failed.name}</span> : <span className="ok-t">✓ {passed} rule checks passed</span>}
          {a.rounds > 1 ? ' on the retry' : ''}</summary><Checks checks={a.checks} /></details>}
        {a.pages.length > 0 && <details><summary>Pages read ({a.pages.length})</summary><ul className="ask-pages">{a.pages.map(c => <li key={`${c.report}-${c.page}`}>
          <button type="button" className="link" onClick={() => onOpen(c)}>{docName(c)}, p.{c.page}</button></li>)}</ul></details>}
        <span className="muted">Asked {when(a.asked_at)}</span>
        {onDelete && <button type="button" className="link" onClick={() => { if (window.confirm('Delete this question and its answer?')) onDelete() }}>Delete</button>}
      </div>
    </article>
  )
}

/** A driver figure management gave: as a proposal for the Forecast review (Use / Keep mine there), never applied here. */
function Driver({ p, doc, setDoc, toForecast }: { p: Proposal; doc: ModelDoc; setDoc: Props['setDoc']; toForecast: string }) {
  const kind: Kind = p.unit === 'days' ? 'days' : p.unit === 'num' ? 'num' : 'pct'
  const lender = doc.company.kind === 'lender'
  const v = p.value as Drafted
  const sent = doc.proposals.find(x => x.id === p.id)
  const bad = p.status === 'rejected' || p.checks.some(c => c.pass === false)
  const send = () => {
    setDoc(d => ({ ...d, proposals: [...d.proposals.filter(x => x.id !== p.id), { ...p, round: new Date().toISOString() }] }))
    navigate(toForecast)
  }
  return (
    <div className="ask-drv">
      <p><b>{inputName(p.field, p.field, lender)}</b>: {NAMES.base} <span className="num ai-num">{path(v.base, kind, lender)}</span>
        {v.bull.start !== v.base.start && <span className="small muted"> (Bull {path(v.bull, kind, lender)}, Bear {path(v.bear, kind, lender)})</span>} from p.{p.source.page}</p>
      {bad ? <p className="small bad">Not usable as an input: {p.checks.find(c => c.pass === false)?.detail}</p>
        : sent ? <p className="small">Sent to Forecast{sent.status !== 'proposed' ? ` · ${sent.status === 'approved' ? 'used' : 'kept yours'}` : ''}. <a href={toForecast}>Review</a></p>
        : <p className="small"><button type="button" className="btn" onClick={send}>Propose as an input</button>{' '}
          <span className="muted">Rules re-check it; you Use it or keep yours on Forecast.</span></p>}
    </div>
  )
}

/** The cited page's text, the quote marked where it can be found as written. */
export function PageText({ cite, onClose }: { cite: Cite | null; onClose: () => void }) {
  const [page, setPage] = useState<{ text: string; pages: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (!cite) return
    let live = true
    setPage(null); setError(null)
    api<{ text: string; pages: number }>(`/api/reports/${cite.report}/${cite.page}`).then(r => { if (live) setPage(r) })
      .catch(e => { if (live) setError((e as Error).message) })
    return () => { live = false }
  }, [cite])
  let body: React.ReactNode = page?.text
  if (page && cite?.quote) {
    const words = cite.quote.trim().split(/\s+/).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    const m = new RegExp(words.join('\\s+'), 'i').exec(page.text)
    if (m) body = <>{page.text.slice(0, m.index)}<mark id="ask-mark">{m[0]}</mark>{page.text.slice(m.index + m[0].length)}</>
  }
  useEffect(() => { document.getElementById('ask-mark')?.scrollIntoView({ block: 'center' }) }, [page])
  return (
    <Sheet open={!!cite} title={cite ? `${cite.company ? `${cite.company}: ` : ''}${docName(cite)}, page ${cite.page}${page ? ` of ${page.pages}` : ''}` : ''} onClose={onClose} full>
      {cite && <p className="small muted">{cite.file}{cite.quote ? ' · the cited quote is marked' : ''}</p>}
      {error ? <p className="error" role="alert">{error}</p> : !page ? <p className="small" role="status">Loading the page…</p>
        : <pre className="page-text" tabIndex={0}>{body}</pre>}
    </Sheet>
  )
}

/** Open the floating Ask panel from anywhere on a company's pages (the Documents link, the finder). */
export const openAsk = () => window.dispatchEvent(new Event('ask:open'))

/** Ask the filings, floating: a button on every company page (or the A key) opens a panel over the bottom right corner.
 * It is not a modal: the page stays readable and usable beside it. Esc or Close closes it (the button hides while it is open); the question and the latest answer
 * stay while you move between pages. Every question asked is on the Ask the filings page. */
export function AskDock({ parsed, doc, setDoc, slug }: Props) {
  const href = useHref()
  const ai = useAi()
  const answers = useAnswers(slug)
  const [open, setOpen] = useState(false)
  const [cite, setCite] = useState<Cite | null>(null)
  const panel = useRef<HTMLElement>(null)
  const fab = useRef<HTMLButtonElement>(null)
  const id = useId()
  useEffect(() => {
    const show = () => setOpen(true)
    window.addEventListener('ask:open', show)
    return () => window.removeEventListener('ask:open', show)
  }, [])
  useEffect(() => { if (open) window.setTimeout(() => panel.current?.querySelector<HTMLElement>('input, a, button:not(.ask-x)')?.focus()) }, [open])
  // the button is hidden while the panel is open: focus it once it is back
  const close = () => { setOpen(false); window.setTimeout(() => fab.current?.focus()) }
  const n = answers.list?.length ?? 0
  return (
    <>
      <button ref={fab} type="button" className="ask-fab" hidden={open} aria-expanded={open} aria-controls={`${id}-p`}
        aria-keyshortcuts="A" title="Ask the filings (A)" onClick={() => setOpen(true)}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8.5 14.5h-6v-13h6l3 3v2.5M8.5 1.5v3h3M4.5 6.5h4M4.5 9h2.5" fill="none" stroke="currentColor" strokeWidth="1.2" />
          <circle cx="11.25" cy="11.25" r="2.25" fill="none" stroke="currentColor" strokeWidth="1.2" /><path d="M13 13l1.75 1.75" stroke="currentColor" strokeWidth="1.2" /></svg>
        <span>Ask the filings</span><kbd aria-hidden="true">A</kbd>
      </button>
      <section ref={panel} id={`${id}-p`} className="ask-dock" hidden={!open} aria-labelledby={`${id}-h`}
        onKeyDown={e => { if (e.key === 'Escape' && !cite) { e.stopPropagation(); close() } }}>
        <div className="ask-dock-h">
          <h2 id={`${id}-h`}>Ask the filings</h2>
          <button type="button" className="tbtn ask-x" onClick={close} aria-label="Close Ask the filings">Close</button>
        </div>
        <p className="small muted">Answers come only from the financial statements{doc.reports.length ? ` and ${doc.reports.length === 1 ? 'the attached document' : `the ${doc.reports.length} attached documents`}` : ''}, with page citations checked by rules. Answers never change the model.</p>
        <AskBox parsed={parsed} doc={doc} setDoc={setDoc} slug={slug} answers={answers} onOpen={setCite} suggest />
        {n > 0 && <p className="small"><a href={href('ask', 'asked')} onClick={() => setOpen(false)}>All {n} question{n === 1 ? '' : 's'} asked</a></p>}
        {!doc.reports.length && <details className="fold ask-add"><summary>Add the annual report for policy, segments and guidance</summary>
          <AttachReport years={parsed.years} ai={ai} onReports={f => setDoc(d => ({ ...d, reports: f(d.reports) }))} />
        </details>}
      </section>
      <PageText cite={cite} onClose={() => setCite(null)} />
    </>
  )
}
