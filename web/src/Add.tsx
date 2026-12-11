import CompanyImport from './CompanyImport'
import { ipoTarget } from './Ipos'
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { PageHead, latestOf, slugOf } from './Shell'
import { lookHref, navigate, pathOf } from './route'
import { api, clock, postJson, when, type ModelSummary, type Parsed, type Report, type WatchList } from './lib'
import { pendingMerge, sameCompany, streamFetch } from './Fetch'
import { keepFixes, parseWorkbook, WorkbookReview } from './WorkbookReview'
import type { WorkbookFixes } from './lib'

const HOSTED = import.meta.env.VITE_DEMO === '1'

export interface AddOpts { keep?: boolean; name?: string }
/** Saves a new company: keep = Replace (today's version is kept first), name = the saved company it replaces. */
export type OnAdd = (p: Parsed, reports?: Report[], opts?: AddOpts) => Promise<void>

interface Step { text: string; detail?: string }
type Mode = 'new' | 'separate' | 'replace'
export interface Build {
  symbol: string | null; mode: Mode; steps: Step[]; notes: string[]; error: string | null; started: number
  state: 'running' | 'stopped' | 'failed' | 'adding' | 'choose' | 'done'; fail: { final?: boolean; lender?: boolean }; name: string | null
  url?: string // the endpoint it streams from: /api/nse/fetch, or US_FETCH for a US company
}
const US_FETCH = '/api/us/fetch'
const LISTED_FETCH = '/api/listed/fetch' // the shared site: an Indian company from Yahoo Finance's statements (backend/listed.py)
const FROM: Record<string, string> = { [US_FETCH]: 'the SEC', [LISTED_FETCH]: 'Yahoo Finance' } // who answers a build
const IDLE: Build = { symbol: null, mode: 'new', steps: [], notes: [], error: null, started: 0, state: 'done', fail: {}, name: null }

/** Adding a company by ticker, held by App so it keeps running while you look at other pages. */
export function useBuild(onAdd: OnAdd) {
  const [b, setB] = useState<Build>(IDLE)
  const ctl = useRef<AbortController | null>(null)
  const got = useRef<{ p: Parsed | null; reports: Report[]; replace?: string }>({ p: null, reports: [] })
  const set = (f: (b: Build) => Build) => setB(x => f(x))
  const finish = async (mode: Mode) => {
    const { p, reports, replace } = got.current
    if (!p) return
    // NSE's years were filled from a saved Excel upload of this company: ask (the guard on Add a company usually asks first)
    if (mode === 'new' && p.company.source?.from === 'your earlier Excel upload') { set(x => ({ ...x, state: 'choose' })); return }
    set(x => ({ ...x, state: 'adding' }))
    try {
      await onAdd(p, reports, replace ? { keep: true, name: replace } : {})
      set(x => ({ ...x, state: 'done' }))
    } catch (e) { set(x => ({ ...x, error: (e as Error).message, state: 'failed' })) }
  }
  const start = (symbol: string, mode: Mode = 'new', replace?: string, url?: string) => {
    ctl.current?.abort()
    const c = new AbortController()
    ctl.current = c
    got.current = { p: null, reports: [], replace }
    setB({ ...IDLE, symbol, mode, url, started: Date.now(), state: 'running' })
    streamFetch({ symbol, separate: mode !== 'new' }, c.signal, e => {
      if (e.step) set(x => ({ ...x, steps: [...x.steps, { text: e.step! }] }))
      if (e.detail) set(x => ({ ...x, steps: x.steps.map((s, i) => (i === x.steps.length - 1 ? { ...s, detail: e.detail } : s)) }))
      if (e.note) set(x => ({ ...x, notes: [...x.notes, e.note!] }))
      if (e.company) { got.current.p = e.company; set(x => ({ ...x, name: e.company!.company.name })) }
      if (e.documents && got.current.p) {
        const pc = got.current.p.company
        got.current.p = { ...got.current.p, company: { ...pc, source: pc.source && { ...pc.source, documents: e.documents } } }
      }
      if (e.report) got.current.reports.push(e.report)
      if (e.error) set(x => ({ ...x, error: e.error!, fail: { final: e.final, lender: e.lender }, state: 'failed' }))
      if (e.done) finish(mode)
    }, url).catch(e => {
      if ((e as Error).name === 'AbortError') return
      set(x => ({ ...x, error: (e as Error).message, state: 'failed' }))
    })
  }
  return {
    b, start,
    stop: () => { ctl.current?.abort(); set(x => ({ ...x, state: 'stopped' })) },
    retry: () => b.symbol && start(b.symbol, b.mode, got.current.replace, b.url),
    take: () => finish('separate'), // a stopped run as it is, or the merged one after "choose"
    hasNumbers: () => !!got.current.p,
    clear: () => { ctl.current?.abort(); setB(IDLE) },
  }
}
export type BuildApi = ReturnType<typeof useBuild>

/** Seconds since `from`, ticking while `on`. */
function useSeconds(from: number, on: boolean) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { if (!on) return; const t = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(t) }, [on])
  const s = Math.max(0, Math.round((now - from) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

const SYMBOL = /^[A-Z0-9&-]{1,20}$/
type Option = { key: string; kind: 'open'; name: string; href: string } | { key: string; kind: 'add'; name: string; symbol: string; exchange?: 'BSE' }

/** One box for a name or an NSE symbol. Your saved companies come first (they open); an NSE match, when highlighted,
 * shows Build model and Watch price on its own row. ↑ ↓ pick, Enter builds, W watches (after picking with the arrows). */
export function SearchBox({ models, onBuild, onWatch, busy }: {
  models: ModelSummary[] | null; onBuild: (symbol: string, name: string) => void; onWatch: (symbol: string, name?: string) => void; busy?: boolean
}) {
  const id = useId()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ symbol: string; name: string; exchange?: 'BSE' }[]>([])
  const [error, setError] = useState<string | null>(null)
  const [searching, setSearching] = useState(false)
  const [asked, setAsked] = useState<string | null>(null) // the text NSE has answered for
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [arrowed, setArrowed] = useState(false) // W watches only after picking with the arrows (otherwise it's typing)
  const text = q.trim()
  useEffect(() => { // ask NSE once typing pauses
    setHits([])
    setError(null)
    if (text.length < 2) return
    const ctl = new AbortController()
    const t = window.setTimeout(() => {
      setSearching(true)
      api<{ results: { symbol: string; name: string; exchange?: 'BSE' }[]; error: string | null }>('/api/nse/search', postJson({ q: text }, ctl.signal))
        .then(r => { setHits(r.results); setError(r.error); setAsked(text) })
        .catch(e => { if (e.name !== 'AbortError') setError((e as Error).message) })
        .finally(() => setSearching(false))
    }, 300)
    return () => { window.clearTimeout(t); ctl.abort() }
  }, [text])

  const low = text.toLowerCase()
  const saved = text.length < 1 ? [] : latestOf(models).filter(m => m.company.toLowerCase().includes(low) || m.symbol?.toLowerCase() === low).slice(0, 4)
  const typed = text.toUpperCase()
  const none = asked === text && !error && !hits.length // NSE answered: nothing by that name or symbol
  const options: Option[] = [
    ...saved.map(m => ({ key: `o-${m.id}`, kind: 'open' as const, name: m.company, href: pathOf(slugOf(m.id), 'summary') })),
    ...hits.map(h => ({ key: `a-${h.symbol}`, kind: 'add' as const, name: h.name, symbol: h.symbol, exchange: h.exchange })),
    ...(SYMBOL.test(typed) && !hits.some(h => h.symbol === typed) ? [{ key: `s-${typed}`, kind: 'add' as const, name: none ? `${typed}: not found on NSE, try the symbol anyway` : `${typed} (by symbol)`, symbol: typed }] : []),
  ]
  const shown = open && text.length > 0 && options.length > 0
  const cur = options[shown ? Math.min(active, options.length - 1) : 0]
  const act = (o: Option | undefined, watch = false) => {
    if (!o || busy) return
    setOpen(false)
    if (o.kind === 'open') { navigate(o.href); return }
    setQ('')
    if (watch) onWatch(o.symbol, o.key.startsWith('a-') ? o.name : undefined) // a match from the list carries its name
    else onBuild(o.symbol, o.name)
  }
  const optId = (i: number) => `${id}-o${i}`
  return (
    <div className="addbox">
      <label htmlFor={`${id}-in`} className="add-l">{HOSTED ? 'Company name or NSE symbol' : 'Company name, NSE symbol or BSE scrip code'}</label>
      <div className="add-row">
        <svg className="add-ic" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M10.4 10.4 14 14" stroke="currentColor" strokeWidth="1.8" /></svg>
        <input id={`${id}-in`} type="text" role="combobox" autoComplete="off" spellCheck={false} value={q} disabled={busy}
          placeholder="e.g. Wipro or TCS" aria-expanded={shown} aria-controls={`${id}-list`} aria-autocomplete="list"
          aria-activedescendant={shown ? optId(active) : undefined} aria-describedby={`${id}-hint`}
          onChange={e => { setQ(e.target.value); setOpen(true); setActive(0); setArrowed(false) }}
          onFocus={() => setOpen(true)} onBlur={() => window.setTimeout(() => setOpen(false), 150)}
          onKeyDown={e => {
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
              e.preventDefault(); setOpen(true); setArrowed(true)
              setActive(a => (a + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % Math.max(options.length, 1))
            } else if (e.key === 'Enter') { e.preventDefault(); act(cur) }
            else if ((e.key === 'w' || e.key === 'W') && arrowed && shown && cur?.kind === 'add') { e.preventDefault(); act(cur, true) }
            else if ((e.key === 'l' || e.key === 'L') && arrowed && shown && cur?.kind === 'add') { e.preventDefault(); navigate(lookHref(cur.symbol)) }
            else if (e.key === 'Escape' && shown) { e.preventDefault(); setOpen(false) }
          }} />
        {shown && <ul className="add-list" role="listbox" id={`${id}-list`} aria-label="Matches">
          {options.map((o, i) => (
            <li key={o.key} id={optId(i)} role="option" aria-selected={i === active} className={i === active ? 'on' : undefined}
              onMouseDown={e => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={() => act(o)}>
              <span className="al-main"><b>{o.name}</b><span className="al-sub">{o.kind === 'open' ? 'Yours already · open it' : o.exchange === 'BSE' ? `BSE scrip code ${o.symbol}` : `NSE: ${o.symbol}`}</span></span>
              {i === active && o.kind === 'add'
                ? <span className="al-act">
                    <button type="button" className="primary" tabIndex={-1} onClick={e => { e.stopPropagation(); act(o) }}>Build model</button>
                    <button type="button" className="btn" tabIndex={-1} onClick={e => { e.stopPropagation(); act(o, true) }}>Watch price</button>
                    <a className="btn" tabIndex={-1} href={lookHref(o.symbol)} onClick={e => { e.stopPropagation(); e.preventDefault(); navigate(lookHref(o.symbol)) }}>Quick look</a>
                  </span>
                : o.kind === 'open' && <span className="tag">Open</span>}
            </li>
          ))}
        </ul>}
      </div>
      <p className="small muted" id={`${id}-hint`} aria-live="polite">
        {error ? <span className="bad">{error} </span> : searching ? 'Looking on NSE… ' : text.length >= 2 && none && !saved.length ? `NSE has no listed share called “${text}”. Check the spelling or try the symbol. ` : null}
        <span className="add-keys">Use <kbd>↑</kbd> <kbd>↓</kbd> to pick, <kbd>Enter</kbd> to build, <kbd>W</kbd> to watch, <kbd>L</kbd> for a quick look.</span>
      </p>
      {text.length >= 2 && asked === text && !hits.length && !saved.length && <Unlisted />}
      {HOSTED ? <dl className="add-what">
        <div><dt>Build model</dt><dd>The last four years of statements from Yahoo Finance, CMP, three-statement model, DCF and forensic checks. Seconds.</dd></div>
        <div><dt>Watch price</dt><dd>CMP only, on the watchlist. Build the model later in one click.</dd></div>
        <div><dt>Older years, banks and insurers</dt><dd>Upload the annual report PDF or an Excel export below.</dd></div>
      </dl> : <dl className="add-what">
        <div><dt>Build model</dt><dd>Filings, CMP, documents, three-statement model, DCF and forensic checks. About a minute.</dd></div>
        <div><dt>Watch price</dt><dd>CMP only, on the watchlist. Build the model later in one click.</dd></div>
        <div><dt>Banks and insurers</dt><dd>Banks and NBFCs use the lender template; life and general insurers the insurer template, from results filed since FY2025.</dd></div>
      </dl>}
    </div>
  )
}

// the agencies' own pages for finding a company's ratings and their reasons; linked only, nothing is read from them
const AGENCY_SEARCH: [string, string][] = [
  ['CRISIL', 'https://www.crisilratings.com/en/home/our-business/ratings/rating-rationale.html'],
  ['ICRA', 'https://www.icra.in/Rating/AllRatingRationales'], ['CARE', 'https://www.careratings.com/find-ratings'],
  ['India Ratings', 'https://www.indiaratings.co.in/'], ['Acuite', 'https://www.acuite.in/CreditRatings'],
]

/** No listed company by that name: an unlisted one is added from its statements, and its credit ratings are on the
 * rating agencies' sites. */
function Unlisted() {
  return <p className="small add-unlisted" role="note"><b>Not a listed company?</b> Add it from its financial statements: <a href="#upload">upload
    them as an Excel export</a>, then attach its annual report PDF on its Documents page. Its credit ratings, with each agency’s reasons (the
    rating rationale), are on the agencies’ own sites: {AGENCY_SEARCH.map(([n, u], i) => <span key={n}>{i ? ', ' : ''}<a href={u} target="_blank"
    rel="noopener noreferrer">{n}</a></span>)}.</p>
}

/** The progress of adding a company: named steps, a timer, Stop, and what to do when something fails. */
export function BuildCard({ build, onWatch, onUpload, onClose }: { build: BuildApi; onWatch: (s: string) => void; onUpload: () => void; onClose: () => void }) {
  const { b } = build
  const time = useSeconds(b.started, b.state === 'running' || b.state === 'adding')
  const head = useRef<HTMLHeadingElement>(null)
  useEffect(() => { head.current?.focus() }, [b.state === 'failed' || b.state === 'choose' || b.state === 'stopped']) // eslint-disable-line react-hooks/exhaustive-deps
  if (!b.symbol) return null
  const who = b.name ?? b.symbol
  const last = b.steps.length - 1
  const upload = b.url !== US_FETCH && <button type="button" className="link" onClick={onUpload}>{HOSTED ? 'Upload its statements instead' : 'Upload an Excel export instead'}</button>
  return (
    <section className="pane build" aria-labelledby="build-h" aria-busy={b.state === 'running' || b.state === 'adding'}>
      <div className="build-top">
        <h2 id="build-h" ref={head} tabIndex={-1}>{b.state === 'failed' ? `Couldn’t add ${who}` : b.state === 'stopped' ? `Stopped adding ${who}`
          : b.state === 'choose' ? `You already have ${who} from an Excel export` : b.state === 'done' ? `${who} is ready` : `Building ${who}`}</h2>
        {(b.state === 'running' || b.state === 'adding') && <span className="num muted" aria-label={`${time} so far`}>{time}</span>}
      </div>
      <ol className="steps" role="status">
        {b.steps.map((s, i) => {
          const now = i === last && b.state === 'running'
          const miss = i === last && (b.state === 'failed' || b.state === 'stopped') // the step it stopped on isn't done
          return <li key={i} className={now ? 'now' : miss ? 'miss' : 'done'}><span className="tick" aria-hidden="true">{now ? '●' : miss ? '✕' : '✓'}</span>
            <span>{s.text}{s.detail && now && <span className="muted"> {s.detail}</span>}</span>
            <span className="sr">{now ? ' (in progress)' : miss ? ' (not done)' : ' (done)'}</span></li>
        })}
        {b.state === 'running' && <li className="todo"><span className="tick" aria-hidden="true">○</span><span>Build the model and run the checks</span></li>}
        {b.state === 'adding' && <li className="now"><span className="tick" aria-hidden="true">●</span><span>Saving {who} and opening its Summary…</span></li>}
      </ol>
      {b.notes.length > 0 && <ul className="fetch-notes">{b.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
      {b.error && <p className="error" role="alert">{b.fail.lender ? b.error : b.fail.final ? b.error
        : `${b.error.replace(/\.?$/, '.')} Nothing was added.`}</p>}
      {b.state === 'choose' && <p className="small">NSE’s filings are ready. Adding them to the model you have keeps one model: the export fills the years NSE
        lacks and NSE’s filings win where both have a year. Keeping both saves a second company, “{who} (NSE)”.</p>}
      <div className="fetch-act">
        {b.state === 'running' && <><button type="button" className="btn" onClick={build.stop}>Stop</button>{upload}</>}
        {b.state === 'choose' && <>
          <button type="button" className="primary" onClick={build.take}>Add these years to it</button>
          <button type="button" className="btn" onClick={() => build.start(b.symbol!, 'separate')}>Keep both, separately</button>
          <button type="button" className="link" onClick={onClose}>Cancel</button></>}
        {b.state === 'stopped' && build.hasNumbers() && <button type="button" className="primary" onClick={build.take}>Add {who} without the rest</button>}
        {b.state === 'failed' && b.fail.lender
          ? <><button type="button" className="primary" onClick={() => { onWatch(b.symbol!); onClose() }}>Watch price instead</button>
            <button type="button" className="link" onClick={onClose}>Close</button></>
          : (b.state === 'stopped' || b.state === 'failed') && <>
            <button type="button" className={b.fail.final || (b.state === 'stopped' && build.hasNumbers()) ? 'btn' : 'primary'} onClick={build.retry}>Try again</button>
            {upload}<button type="button" className="link" onClick={onClose}>Cancel</button></>}
      </div>
      {b.state === 'stopped' && build.hasNumbers() && <p className="small muted">Its numbers are in; documents not downloaded yet can be attached later on Documents.</p>}
      {b.state === 'running' && <p className="small muted">When it’s done you land on {who}’s Summary. You can keep working meanwhile. If {FROM[b.url ?? ''] ?? 'NSE'} stops answering, {b.url === LISTED_FETCH ? 'try again in a minute' : 'what was fetched is kept and you can try again'}.</p>}
    </section>
  )
}

interface Dup { m: ModelSummary; what: 'upload' | 'ticker'; p?: Parsed; symbol?: string; name: string }

/** "You already have X": on every add path, before anything is saved. */
function Duplicate({ d, onCancel, onPick }: { d: Dup; onCancel: () => void; onPick: (mode: 'merge' | 'separate' | 'replace') => void }) {
  const [mode, setMode] = useState<'merge' | 'separate' | 'replace'>('merge')
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  const yrs = d.p?.years
  const opt = (k: typeof mode, title: string, line: string) => (
    <label className={`radio${mode === k ? ' on' : ''}`}><input type="radio" name="dup" checked={mode === k} onChange={() => setMode(k)} />
      <span><b>{title}</b><span>{line}</span></span></label>
  )
  return (
    <dialog ref={ref} className="dlg dup" aria-labelledby="dup-h" onCancel={onCancel} onClose={onCancel}>
      <p className="label">Before saving</p>
      <h2 id="dup-h">You already have {d.m.company}</h2>
      <p className="dlg-body">Saved {d.m.saved_at ? `${when(d.m.saved_at)} at ${clock(d.m.saved_at).slice(-5)}` : 'earlier'}
        {d.m.symbol ? `, built from NSE (${d.m.symbol})` : ', from an Excel export'}{d.m.reviewed_at ? ' and reviewed by you' : ''}.{' '}
        {d.what === 'upload' ? `This upload has ${yrs?.length ? `${yrs[0]}–${yrs[yrs.length - 1]}` : 'its years'}.` : `This adds ${d.name} from NSE’s filings.`} What should happen?</p>
      <fieldset className="radios"><legend className="sr">What should happen</legend>
        {opt('merge', 'Add these years to it', 'Keeps assumptions, notes and review status. Recommended.')}
        {opt('separate', 'Keep both, separately', 'Saves this as a second company.')}
        {opt('replace', 'Replace it', 'Starts again from this. The current version is kept under Versions.')}
      </fieldset>
      <div className="dlg-act">
        <button type="button" className="primary" onClick={() => onPick(mode)}>Continue</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </dialog>
  )
}

/** /add: by name or symbol (Build model / Watch price), or an Excel export, or the sample. With `first`, the same
 * pieces are the first-run screen on Coverage. */
type AddProps = { models: ModelSummary[] | null; build: BuildApi; onAdd: OnAdd; onWatch: (s: string) => void; watchMsg: ReactNode; first?: boolean }
export default function AddPage(p: AddProps) {
  const ipo = p.first ? null : ipoTarget() // /add?ipo=<SEBI document page>: "Model this IPO" from the IPOs page
  const b = p.build.b
  // a listed company that couldn't be built on the shared site: where its own files are on NSE, for the upload below
  const listed = HOSTED && b.url === LISTED_FETCH && b.state === 'failed' && b.symbol && SYMBOL.test(b.symbol) ? b.symbol : undefined
  const card = (url: string) => b.url === url && b.state !== 'done' && <BuildCard build={p.build} onWatch={p.onWatch} onUpload={toUploadPane} onClose={p.build.clear} />
  // the two ways in by ticker side by side (an Indian and a US company), the upload under them
  return HOSTED || ipo ? <CompanyImport key={ipo?.url} onAdd={p.onAdd} models={p.models} first={p.first} ipo={ipo ?? undefined}
    symbol={listed} lead={HOSTED && !ipo && <div className="add-grid add-lead"><HostedFind {...p} />{!p.first && <UsPane models={p.models} build={p.build} />}
      {card(LISTED_FETCH)}{card(US_FETCH)}</div>} />
    : <LocalAdd {...p} />
}

const toUploadPane = () => { document.getElementById('upload')?.scrollIntoView({ block: 'center' }) }

/** The shared site's Find: a listed company by name or NSE symbol (NSE's published list of listed shares), built from
 * Yahoo Finance's annual statements (backend/listed.py). /add?symbol=TCS ("Add to library" on Market today) starts it. */
function HostedFind({ models, build, onWatch, watchMsg, first }: AddProps) {
  const [have, setHave] = useState<ModelSummary | null>(null)
  const running = build.b.state === 'running' || build.b.state === 'adding'
  const go = (symbol: string, name: string) => {
    const m = latestOf(models).find(x => x.symbol === symbol) ?? latestOf(models).find(x => sameCompany(x.company, name)) ?? null
    setHave(m)
    if (!m) build.start(symbol, 'new', undefined, LISTED_FETCH)
  }
  useEffect(() => {
    const s = first ? null : new URLSearchParams(location.search).get('symbol')?.toUpperCase()
    if (!s || !models) return
    history.replaceState(history.state, '', '/add')
    if (SYMBOL.test(s)) go(s, s)
  }, [models == null]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section className="pane" aria-labelledby="find-h">
      <h2 id="find-h">Find a listed company</h2>
      <SearchBox models={models} onBuild={go} onWatch={onWatch} busy={running} />
      {watchMsg && <p className="small" role="status">{watchMsg}</p>}
      {have && <p className="small" role="status">You already have {have.company.replace(/\.$/, '')}. <a href={pathOf(slugOf(have.id), 'summary')}>Open it</a>,
        or add newer statements below.</p>}
    </section>
  )
}

function LocalAdd({ models, build, onAdd, onWatch, watchMsg, first }: AddProps) {
  const [dup, setDup] = useState<Dup | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<ReactNode>(null)
  const [over, setOver] = useState(false)
  // an analyst's own workbook, read by rules: checked here before it is saved
  const [review, setReview] = useState<{ file: File; p: Parsed; busy: boolean; error: string | null } | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const latest = latestOf(models)
  const running = build.b.state === 'running' || build.b.state === 'adding'

  const ticker = (symbol: string, name: string) => {
    setError(null)
    const m = latest.find(x => x.symbol === symbol) ?? latest.find(x => sameCompany(x.company, name))
    if (m) setDup({ m, what: 'ticker', symbol, name })
    else build.start(symbol)
  }
  useEffect(() => { // /add?symbol=WIPRO: Build model from Watching
    const s = new URLSearchParams(location.search).get('symbol')?.toUpperCase()
    if (!s || HOSTED) return
    history.replaceState(history.state, '', '/add')
    if (SYMBOL.test(s) && models) ticker(s, s)
  }, [models == null]) // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (label: string, f: () => Promise<void>) => {
    if (busy) return
    setBusy(label); setError(null)
    try { await f() } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }
  const save = async (p: Parsed) => {
    const m = latest.find(x => sameCompany(x.company, p.company.name))
    if (m) setDup({ m, what: 'upload', p, name: p.company.name })
    else await onAdd(p)
  }
  const upload = (f: File | undefined) => {
    if (!f) return
    setReview(null)
    run(`Reading ${f.name}…`, async () => {
      let p: Parsed
      try { p = await parseWorkbook(f) } catch (e) {
        const msg = (e as Error).message
        setError(<>{msg}{' '}
          <button type="button" className="link" onClick={() => file.current?.click()}>Choose another file</button></>)
        return
      }
      if (p.import_map) setReview({ file: f, p, busy: false, error: null })
      else await save(p)
    })
  }
  const refix = async (fixes: WorkbookFixes) => {
    if (!review) return
    setReview({ ...review, busy: true, error: null })
    try { const p = await parseWorkbook(review.file, fixes); setReview(r => r && { ...r, p, busy: false }) }
    catch (e) { setReview(r => r && { ...r, busy: false, error: (e as Error).message }) }
  }
  const create = () => review && run('Saving it…', async () => {
    const map = review.p.import_map!
    keepFixes(map.fingerprint, map.fixes ?? {})
    setReview(null)
    await save(review.p)
  })
  const pick = (mode: 'merge' | 'separate' | 'replace') => {
    const d = dup!
    setDup(null)
    if (mode === 'merge') {
      pendingMerge.push({ company: d.m.company, parsed: d.p, symbol: d.symbol })
      navigate(pathOf(slugOf(d.m.id), 'summary'))
    } else if (d.what === 'ticker') build.start(d.symbol!, mode, mode === 'replace' ? d.m.company : undefined)
    else if (mode === 'separate') run('Saving it as a second company…', () => onAdd({ ...d.p!, company: { ...d.p!.company, name: `${d.p!.company.name} (Excel export)` } }))
    else run('Replacing it…', () => onAdd({ ...d.p!, restated: null }, [], { keep: true, name: d.m.company }))
  }
  const toUpload = () => { document.getElementById('upload')?.scrollIntoView({ block: 'center' }); file.current?.focus() }
  const openSample = () => run('Opening the sample…', async () => onAdd(await api<Parsed>('/api/sample')))
  const building = build.b.symbol && build.b.state !== 'done' && <BuildCard build={build} onWatch={onWatch} onUpload={toUpload} onClose={build.clear} />

  return (
    <>
      {!first && <PageHead label="Library" title="Add company" purpose="Find a listed company by name or NSE symbol, a US one by ticker, or upload a financials Excel export." />}
      <div className={first ? 'first-cards three' : 'add-grid'}>
        <section className="pane" aria-labelledby="find-h">
          <h2 id="find-h">{first ? 'Build from an NSE symbol' : 'Find it on NSE'}</h2>
          <SearchBox models={models} onBuild={ticker} onWatch={onWatch} busy={running} />
          {watchMsg && <p className="small" role="status">{watchMsg}</p>}
        </section>
        {!first && <UsPane models={models} build={build} />}
        {!first && building}
        <section className="pane" id="upload" aria-labelledby="up-h" tabIndex={-1}>
          <h2 id="up-h">Upload an Excel export</h2>
          <p className="small">For companies NSE filings don’t cover, or years before FY2019: a 10-year financials export, or your own model with statements by year (forecast columns marked E are left out).</p>
          <label className={`drop${over ? ' is-over' : ''}`} aria-busy={!!busy}
            onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
            onDrop={e => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]) }}>
            <input ref={file} type="file" accept=".xlsx,.xlsm" className="sr" disabled={!!busy} aria-describedby="up-h"
              onChange={e => { upload(e.target.files?.[0]); e.target.value = '' }} />
            <strong>{busy ?? 'Drop the .xlsx here'}</strong>
            {!busy && <span>or <u className="btn">Choose a file</u></span>}
          </label>
          {error && <p className="error" role="alert">{error}</p>}
          {!first && <p className="small">New here? <button type="button" className="link" disabled={!!busy} onClick={openSample}>Open the sample company</button>, a made-up firm with ten clean years.
            {' '}Not listed yet? Model an IPO from its offer document on <a href="/ipos">IPOs</a>.</p>}
        </section>
        {first && <section className="pane sample-card" aria-labelledby="sample-h">
          <h2 id="sample-h">Explore the sample company</h2>
          <p className="small">Ten years of fictional financials, with every page filled in: valuation, forecast, risks, deals and the research tools.</p>
          <p><button type="button" className="btn" disabled={!!busy} onClick={openSample}>{busy === 'Opening the sample…' ? busy : 'Open the sample'}</button></p>
        </section>}
      </div>
      {first && building}
      {review && <section className="pane wb-pane" aria-labelledby="wbp-h">
        <p className="label">Before saving</p>
        <h2 id="wbp-h">Check what we read from {review.file.name}</h2>
        <p className="small">{review.p.company.name} · {review.p.years.length} reported years, {review.p.years[0]}–{review.p.years[review.p.years.length - 1]}.
          {review.p.checks.length > 0 && <> {review.p.checks.length} data check{review.p.checks.length === 1 ? '' : 's'} to look at after saving.</>}</p>
        <WorkbookReview parsed={review.p} busy={review.busy} error={review.error} onFix={refix} />
        <div className="fetch-act">
          <button type="button" className="primary" disabled={review.busy || !!busy} onClick={create}>{busy === 'Saving it…' ? busy : 'Create company'}</button>
          <button type="button" className="link" onClick={() => setReview(null)}>Cancel</button>
        </div>
      </section>}
      {dup && <Duplicate d={dup} onCancel={() => setDup(null)} onPick={pick} />}
    </>
  )
}

const US_TICKER = /^([A-Z][A-Z0-9.-]{0,9}|\d{1,10})$/
/** A US company by ticker (or its SEC number, the CIK): its 10-K and 10-Q figures from the SEC, in US$ million. */
function UsPane({ models, build }: { models: ModelSummary[] | null; build: BuildApi }) {
  const id = useId()
  const [t, setT] = useState('')
  const [have, setHave] = useState<ModelSummary | null>(null)
  const v = t.trim().toUpperCase(), ok = US_TICKER.test(v)
  const running = build.b.state === 'running' || build.b.state === 'adding'
  const go = (e: FormEvent) => {
    e.preventDefault()
    if (!ok || running) return
    const m = latestOf(models).find(x => x.ticker === v) ?? null
    setHave(m)
    if (!m) build.start(v, 'new', undefined, US_FETCH)
  }
  return (
    <section className="pane" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>A US company</h2>
      <p className="small">Built from its 10-K and 10-Q reports at the SEC (free public data), with the price from Yahoo Finance. Amounts are in US$ million. Banks and insurers aren’t supported.</p>
      <form className="add-us" onSubmit={go}>
        <label htmlFor={`${id}-in`} className="add-l">US ticker or CIK number</label>
        <input id={`${id}-in`} value={t} onChange={e => { setT(e.target.value); setHave(null) }} placeholder="AAPL" autoComplete="off"
          spellCheck={false} maxLength={12} aria-invalid={t !== '' && !ok || undefined} aria-describedby={`${id}-e`} />
        <button type="submit" className="btn" disabled={!ok || running}>Build model</button>
      </form>
      <p className="small bad" id={`${id}-e`} role="status">{t.trim() !== '' && !ok ? 'Use a ticker of letters, digits, dots or dashes (AAPL, BRK.B), or the SEC’s CIK number.' : ''}</p>
      {have && <p className="small" role="status">You already have {have.company.replace(/\.$/, '')}. <a href={pathOf(slugOf(have.id), 'tracking')}>Open it</a> and use Check for new results to bring in new filings.</p>}
    </section>
  )
}

/** Follow a symbol's price without a model: POST /api/watch. */
export async function watchSymbol(symbol: string, name?: string): Promise<{ list: WatchList; name: string }> {
  const list = await api<WatchList>('/api/watch', postJson({ symbol, name }))
  return { list, name: list.watch.find(x => x.symbol === symbol)?.name ?? symbol }
}
