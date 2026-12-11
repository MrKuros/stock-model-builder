import { useEffect, useState } from 'react'
import { PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, fmt, postJson, rs, signed, type Bands, type ModelDoc, type ModelSummary } from './lib'
import { nseSymbol, viewSearch } from './library'
import { saveTags, useTags } from './Tags'
import { LineChart, nth, useCached, when } from './Risk'
import { T } from './Term'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

/** One index on one day, from NSE's daily indices file (backend/indices.py). change_pct and dy are fractions. */
export interface IndexRow {
  name: string; group: string; date: string | null; close: number | null; change: number | null; change_pct: number | null
  pe: number | null; pb: number | null; dy: number | null
}
export interface IndicesToday {
  error: string | null; date: string; source: string; groups: { key: string; label: string }[]; indices: IndexRow[]
  match?: { name: string; why: string; benchmark: string }
}
type Key = 'pe' | 'pb' | 'dy'
interface Stat { current: number | null; points: number; median: number | null; mean: number | null; sd: number | null; min: number | null; max: number | null; p5: number | null; p95: number | null; percentile: number | null }
interface History {
  error: string | null; name: string; group: string; years: number; date: string; source: string; complete: boolean; read: number; months: number
  missing: string[]; dates: string[]; close: (number | null)[]; pe: (number | null)[]; pb: (number | null)[]; dy: (number | null)[]; stats: Record<Key, Stat>
}

const NAME: Record<Key, string> = { pe: 'P/E', pb: 'P/B', dy: 'Dividend yield' }
/** P/E and P/B as 20.9x, a yield as 1.3%. */
export const val = (k: Key, v: number | null | undefined) => (k === 'dy' ? fmt(v, 'pct') : fmt(v, 'x'))
/** NSE's page of daily reports (bhavcopy, 52-week highs and lows, indices): where to look when a file can't be read here. */
export const NSE_REPORTS = 'https://www.nseindia.in/all-reports'
export const indexHref = (name: string) => `/indices/${encodeURIComponent(name)}`
const GROUP_NOTE: Record<string, string> = {
  broad: 'The market by size: the largest companies (Nifty 50), the next ones, mid caps and small caps.',
  sectoral: 'One industry each: banks, IT, pharma, metals and so on.',
  thematic: 'A theme that cuts across industries: consumption, infrastructure, PSUs, digital, defence.',
  strategy: 'Companies picked by a rule, such as quality, value, momentum, low volatility or equal weights.',
  other: 'Volatility, government bonds and derivatives: no P/E, P/B or dividend yield.',
}
export const today = () => api<IndicesToday>('/api/indices', postJson({}))

/** Indices (Library): every Nifty index on the latest trading day with its valuation, grouped; /indices/<name> is one
 * index over time. From NSE's published daily file (backend/indices.py). */
export default function Indices({ sub, models }: { sub: string; models: ModelSummary[] | null }) {
  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [sub])
  return <main id="main" className="page indices" tabIndex={-1}>{sub ? <IndexDetail name={sub} models={models} /> : <IndexList />}</main>
}

function IndexList() {
  const [tries, setTries] = useState(0) // Try again asks afresh: a new cache key
  const d = useCached<IndicesToday>(`indices today${tries ? ` ${tries}` : ''}`, today)
  const n50 = d?.indices?.find(r => r.name === 'Nifty 50')
  const ok = d && !d.error ? d : null
  return <>
    <PageHead label="Library" title="Indices"
      purpose={<>Every Nifty index on the last trading day with its <T k="pe" />, <T k="pb" /> and dividend yield. Open one to see its history.</>}
      loading={!d} answer={d?.error ? null : n50 && ok && <>Nifty 50 at {rs(n50.close ?? 0)} ({signed(n50.change_pct, 'pct')}) on {when(ok.date)}: P/E {val('pe', n50.pe)},
        P/B {val('pb', n50.pb)}, dividend yield {val('dy', n50.dy)}.</>} />
    {d?.error && <Notice kind="error" title="NSE’s indices file couldn’t be read." action={<button type="button" className="btn" onClick={() => setTries(t => t + 1)}>Try again</button>}>
      {d.error} The file is also on <a href={NSE_REPORTS} target="_blank" rel="noreferrer">NSE’s daily reports page</a>.</Notice>}
    {ok && <>
      <nav className="chips ix-jump" aria-label="Index groups">
        {ok.groups.map(g => <a key={g.key} className="chip-b" href={`#ix-${g.key}`}>{g.label} <span className="cnt">{ok.indices.filter(r => r.group === g.key).length}</span></a>)}
      </nav>
      {ok.groups.map(g => <Group key={g.key} id={g.key} label={g.label} rows={ok.indices.filter(r => r.group === g.key)} />)}
      <p className="small-note">From NSE’s <a href={ok.source} target="_blank" rel="noreferrer">daily indices file of {when(ok.date)}</a> (one file each trading day,
        after the close). Groups are set by rules on each index’s name.</p>
    </>}
    <Explain />
  </>
}

/** What an index's P/E, P/B and yield mean, in plain words. */
function Explain() {
  return <details className="fold">
    <summary>What these numbers mean</summary>
    <ul className="small ix-explain">
      <li><b>P/E</b> (price to earnings): the combined market value of the index’s companies divided by their combined profit over the last four quarters.
        A P/E of 20 means investors pay Rs 20 for each rupee of yearly profit. Higher means more expensive, or more growth expected.</li>
      <li><b>P/B</b> (price to book): market value divided by book value (what shareholders put in plus profits kept). Banks are often judged on it.</li>
      <li><b>Dividend yield</b>: dividends paid over the last year as a share of market value. 1.3% means Rs 1.30 a year for every Rs 100 invested.</li>
      <li>NSE works out all three from the companies in each index, weighted by their free-float market value (the shares that trade freely).</li>
    </ul>
  </details>
}

function Group({ id, label, rows }: { id: string; label: string; rows: IndexRow[] }) {
  const other = id === 'other'
  return <section className="blk" aria-labelledby={`ix-${id}`}>
    <h2 id={`ix-${id}`}>{label}</h2>
    <p className="small muted">{GROUP_NOTE[id]}</p>
    <TableWrap label={`${label} indices`} units="Close and change; valuation on the close">
      <table className="deal-table ix-table">
        <thead><tr><th scope="col" className="txt">Index</th><th scope="col">Close</th><th scope="col">Change</th>
          {!other && <><th scope="col"><T k="pe" /></th><th scope="col"><T k="pb" /></th><th scope="col">Div. yield</th></>}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.name}>
          <th scope="row" className="txt">{other ? r.name : <a href={indexHref(r.name)}>{r.name}</a>}</th>
          <td>{r.close == null ? '–' : rs(r.close)}</td>
          <td className={r.change_pct != null && r.change_pct <= -0.0005 ? 'bad' : undefined}>{signed(r.change_pct, 'pct')}</td>
          {!other && <><td>{val('pe', r.pe)}</td><td>{val('pb', r.pb)}</td><td>{val('dy', r.dy)}</td></>}
        </tr>)}</tbody>
      </table>
    </TableWrap>
  </section>
}

const YEARS = [1, 3, 5, 10]
const runs = new Map<string, History>() // what was read this session, per index and window

/** One index: today's valuation, and its P/E, P/B and yield at each month end over 1-10 years against their median. */
function IndexDetail({ name, models }: { name: string; models: ModelSummary[] | null }) {
  const [years, setYears] = useState(5)
  const [h, setH] = useState<History | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [pick, setPick] = useState<Key>('pe')
  const [busy, setBusy] = useState(true)
  const [tries, setTries] = useState(0) // Try again reads afresh
  const [missing, setMissing] = useState(false) // the server knows no such index (404): trying again won't help
  useEffect(() => {
    const k = `${name}|${years}`
    let live = true
    setErr(null)
    setH(runs.get(k) ?? null)
    setBusy(true)
    ;(async () => {
      // the server reads a few month-end files a call (each one kept): ask again until all are read, NSE refuses, or 8 calls
      for (let i = 0; i < 8; i++) {
        const got = runs.get(k)
        if (got && (got.complete || got.error)) break
        try {
          const r = await api<History>('/api/indices/history', postJson({ name, years }))
          runs.set(k, r)
          if (!live) return
          setH(r)
        } catch (e) { if (live) { setErr((e as Error).message); setMissing((e as { status?: number }).status === 404) } break }
      }
      if (live) setBusy(false)
    })()
    return () => { live = false }
  }, [name, years, tries])
  const st = h?.stats
  const pe = st?.pe
  return <>
    <p className="ix-back"><a className="back" href="/indices">← All indices</a></p>
    <PageHead label="Indices" title={h?.name ?? name}
      purpose={<>Where today’s <T k="pe" />, <T k="pb" /> and dividend yield sit against this index’s own history, at each month end.</>}
      loading={!h && !err} answer={pe && pe.current != null && <>{h!.close.at(-1) != null && <>Closed at {rs(h!.close.at(-1)!)}; </>}P/E {val('pe', pe.current)} on {when(h!.date)}
        {pe.percentile != null ? <>, the {nth(pe.percentile)} percentile of its month ends over {h!.years} {h!.years === 1 ? 'year' : 'years'} (median {val('pe', pe.median)}).</> : '.'}</>} />
    {err && <Notice kind="error" action={missing ? <a className="btn" href="/indices">All indices</a>
      : <button type="button" className="btn" onClick={() => setTries(t => t + 1)}>Try again</button>}>
      {err}{!missing && <> The daily files are also on <a href={NSE_REPORTS} target="_blank" rel="noreferrer">NSE’s daily reports page</a>.</>}</Notice>}
    {h?.error && <Notice kind="warn">NSE stopped answering after {h.read} of {h.months + 1} files: {h.error} What was read is shown.</Notice>}
    {!(err && !h) && <div className="chips ix-win" role="group" aria-labelledby="ix-win-l"><span className="ix-win-l" id="ix-win-l">History</span>
      {YEARS.map(y => <button key={y} type="button" className="chip-b" aria-pressed={y === years} onClick={() => setYears(y)}>{y}Y</button>)}
    </div>}
    {busy && !err && <p className="small muted" role="status">Reading NSE’s month-end files, one a second{h ? `: ${h.read} of about ${h.months + 1}` : ''}…</p>}
    {h && st && <>
      <section className="blk" aria-labelledby="ix-st-h">
        <h2 id="ix-st-h">Today against its own history</h2>
        <TableWrap label="Valuation against its history" units={`Month ends, ${when(h.dates[0])} to ${when(h.date)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col" className="txt">Measure</th><th scope="col">Today</th><th scope="col">Percentile</th><th scope="col">Median</th>
              <th scope="col">Average ± 1 SD</th><th scope="col">5th–95th percentile</th><th scope="col">Low – high</th></tr></thead>
            <tbody>{(['pe', 'pb', 'dy'] as Key[]).map(k => { const s = st[k]; return <tr key={k}>
              <th scope="row" className="txt">{k === 'dy' ? NAME[k] : <T k={k} />}</th><td><b>{val(k, s.current)}</b></td>
              <td>{s.percentile != null ? nth(s.percentile) : 'too few month ends'}</td><td>{val(k, s.median)}</td>
              <td>{s.mean != null && s.sd != null ? `${val(k, s.mean - s.sd)} – ${val(k, s.mean + s.sd)}` : '–'}</td>
              <td>{s.p5 != null ? `${val(k, s.p5)} – ${val(k, s.p95)}` : '–'}</td><td>{s.min != null ? `${val(k, s.min)} – ${val(k, s.max)}` : '–'}</td></tr> })}</tbody>
          </table>
        </TableWrap>
        <p className="small muted">Percentile: the share of month ends at or below today. On P/E or P/B, the 80th means it was cheaper 80% of the time (on yield, dearer).</p>
      </section>
      <Bands h={h} pick={pick} setPick={setPick} />
      <p className="small-note">From NSE’s published daily indices files: the last trading day of each month and the latest day ({h.read} files,{' '}
        <a href={h.source} target="_blank" rel="noreferrer">latest file</a>).{h.missing.length > 0 && ` ${h.missing.length} month${h.missing.length === 1 ? '' : 's'} had no figure (the index didn’t exist yet, or no file was found).`}</p>
    </>}
    {!(missing && err) && <Constituents name={name} models={models} />}
  </>
}

function Bands({ h, pick, setPick }: { h: History; pick: Key; setPick: (k: Key) => void }) {
  const s = h.stats[pick]
  const sd = s.mean != null && s.sd != null ? [s.mean - s.sd, s.mean + s.sd] as [number, number] : undefined
  const fmtY = (v: number) => val(pick, v)
  const vals = h[pick]
  return <section className="blk" aria-labelledby="ix-band-h">
    <h2 id="ix-band-h">{NAME[pick]} over time</h2>
    <div className="pchart-top"><div className="chips" role="group" aria-label="Measure">
      {(['pe', 'pb', 'dy'] as Key[]).map(k => <button key={k} type="button" className="chip-b" aria-pressed={k === pick} onClick={() => setPick(k)}>{NAME[k]}</button>)}
    </div></div>
    {vals.filter(v => v != null).length < 2 ? <p className="small muted">{NAME[pick]}: NSE gives too few month-end figures for this index to draw.</p> : <>
      {s.median != null && <h3 className="rk-h3">Median {fmtY(s.median)}{sd && <>, average ± 1 SD {fmtY(sd[0])} to {fmtY(sd[1])}</>}, today {val(pick, s.current)}</h3>}
      <LineChart dates={h.dates} step="month" label={`${h.name} ${NAME[pick]} with its median and average ± 1 standard deviation`} fmtY={fmtY} band={sd}
        lines={[{ key: 'm', cls: 'mx', values: vals, main: true }, ...(s.median != null ? [{ key: 'med', cls: 'med', values: h.dates.map(() => s.median), tag: 'Median' }] : [])]} />
    </>}
    <h3 className="rk-h3">Index level</h3>
    <LineChart dates={h.dates} step="month" label={`${h.name} closing level`} fmtY={v => rs(v)} lines={[{ key: 'px', cls: 'px', values: h.close, main: true }]} />
  </section>
}

/** Price & market risk: the company's P/E, P/B and dividend yield beside its sectoral index (its NSE industry matched
 * by rules, else the Nifty 500) and the Nifty 50, from NSE's latest daily indices file. */
export function IndexCompare({ b, doc }: { b: Bands; doc: ModelDoc }) {
  const industry = doc.company.source?.industry ?? null
  const d = useCached<IndicesToday>(`indices ${industry ?? ''}`, () => api<IndicesToday>('/api/indices', postJson({ company: { industry } })))
  const co = doc.company, last = co.hist.at(-1)
  const shares = doc.valuation.shares ?? co.market?.shares ?? null
  const mcap = b.price != null && shares ? b.price * shares : null // Rs crore
  const ours: Record<Key, number | null> = { pe: b.multiples?.pe?.current ?? null, pb: b.multiples?.pb?.current ?? null,
    dy: mcap && last?.dividend != null && last.dividend >= 0 ? last.dividend / mcap : null }
  const m = d?.match
  const find = (n?: string) => d?.indices?.find(r => r.name === n)
  const idx = find(m?.name), bench = m?.name === m?.benchmark ? undefined : find(m?.benchmark)
  const vs = (k: Key, r?: IndexRow) => ours[k] != null && r?.[k] ? signed(ours[k]! / r[k]! - 1, 'pct') : '–'
  return <section className="blk" aria-labelledby="rk-ix-h">
    <h2 id="rk-ix-h">Against its index</h2>
    {!d ? <p className="small muted">Reading NSE’s indices file…</p> : d.error || !idx ? <Notice kind="warn">Couldn’t read NSE’s indices file: {d.error ?? 'no matching index'}</Notice> : <>
      <TableWrap className="narrow" label="Valuation against its index and the Nifty 50" units={`indices on ${when(d.date)}`}>
        <table className="deal-table">
          <thead><tr><th scope="col" className="txt">Measure</th><th scope="col">{co.name.replace(/\s+(ltd\.?|limited)$/i, '')}</th>
            <th scope="col"><a href={indexHref(idx.name)}>{idx.name}</a></th><th scope="col">Against it</th>
            {bench && <th scope="col"><a href={indexHref(bench.name)}>{bench.name}</a></th>}</tr></thead>
          <tbody>{(['pe', 'pb', 'dy'] as Key[]).map(k => <tr key={k}>
            <th scope="row" className="txt">{k === 'dy' ? NAME[k] : <T k={k} />}</th><td><b>{val(k, ours[k])}</b></td>
            <td>{val(k, idx[k])}</td><td>{vs(k, idx)}</td>{bench && <td>{val(k, bench[k])}</td>}</tr>)}</tbody>
        </table>
      </TableWrap>
      <p className="small muted">Index: {m!.why}. “Against it” is the company’s figure over the index’s, minus one: +30% means 30% above the index.
        Not exactly like for like: NSE’s index figures use the last four quarters’ profit, this company’s P/E and P/B use its last reported year
        (as in the bands above), and its yield is that year’s dividends over today’s market value.</p>
    </>}
  </section>
}

// ---------- members: NSE's published list of each index's companies (indices.members and constituents) ----------

interface Members { error: string | null; members: Record<string, string[]>; read: number; total: number; complete: boolean }
interface Constituent { name: string; industry: string; symbol: string; series: string; isin: string }
interface ConstituentList { error: string | null; name: string; source: string; rows: Constituent[]; missing?: boolean }

/** The server reads a few lists a call (each one kept a day): ask again until all are read or NSE refuses. */
async function membersOf(companies: string[]): Promise<Members> {
  let r = await api<Members>('/api/indices/members', postJson({ companies }))
  for (let i = 0; i < 4 && !r.complete && !r.error; i++) r = await api<Members>('/api/indices/members', postJson({ companies }))
  return r
}

/** "In indices: Nifty 50, Nifty 100, Nifty Bank…" for one NSE symbol, each a link to that index. */
export function IndexMembers({ symbol }: { symbol: string }) {
  const d = useCached<Members>(`members ${symbol}`, () => membersOf([symbol]))
  if (!d) return <p className="small muted" role="status">Reading NSE’s lists of each index’s companies…</p>
  const names = d.members?.[symbol] ?? []
  return <>
    <p><b>In indices:</b>{' '}
      {names.length ? names.map((n, i) => <span key={n}>{i > 0 && ', '}<a href={indexHref(n)}>{n}</a></span>)
        : d.error && !d.read ? 'not known yet' : `none of the ${d.total} Nifty indices read here`}
      {!d.complete && names.length > 0 && ', and maybe more'}.</p>
    <p className="small muted">An index is a basket of companies NSE picks by size or industry. Index funds and ETFs that follow it must hold these shares,
      so joining or leaving one can move the price. From NSE’s published list of each index’s companies.{d.error && ` NSE stopped answering after ${d.read} of ${d.total} lists: ${d.error}`}</p>
  </>
}

/** Coverage, Screens and Search filtered by an index: one members request a page load for every NSE symbol in the
 * library (not one a company), kept while the page is open. members is null while it loads, or when NSE refused every
 * list (the index then filters nothing); note says so in plain words. A company without an NSE symbol is in no index. */
const NONE: Record<string, string[]> = {} // one object, so a memo on it holds
export function useIndexFilter(models: ModelSummary[] | null, index: string): { members: Record<string, string[]> | null; note: string | null } {
  const syms = [...new Set((models ?? []).map(nseSymbol).filter((s): s is string => !!s && /^[A-Z0-9&-]{1,20}$/.test(s)))].sort()
  const d = useCached<Members>(index && syms.length ? `members ${syms.join(',')}` : null, () => membersOf(syms))
  if (!index || !models) return { members: null, note: null }
  if (!syms.length) return { members: NONE, note: `None of your companies has an NSE symbol, so none is in ${index}.` }
  if (!d) return { members: null, note: `Reading NSE’s list of the companies in ${index}…` }
  if (d.error && !d.read) return { members: null, note: `Couldn’t read NSE’s list of the companies in ${index}, so every company is shown. ${d.error}` }
  return { members: d.members, note: d.complete ? null
    : `Only ${d.read} of NSE’s ${d.total} index lists were read, so a company in ${index} may be missing. ${d.error ?? 'Reload the page to read the rest.'}` }
}

const SHOW = 100 // rows shown before "Show all"

/** One index's companies from NSE's list, yours marked, with Open model or Model this; Keep as a list saves the ones
 * you model as a list named after the index, for Coverage, Screens and Search. */
function Constituents({ name, models }: { name: string; models: ModelSummary[] | null }) {
  const [tries, setTries] = useState(0) // Try again asks afresh: a new cache key
  const d = useCached<ConstituentList>(`constituents ${name}${tries ? ` ${tries}` : ''}`, () => api<ConstituentList>('/api/indices/constituents', postJson({ name }))
    .catch(e => { if ((e as { status?: number }).status !== 404) throw e; return { error: (e as Error).message, missing: true } as ConstituentList })) // 404: NSE lists no companies for it
  const book = useTags()
  const [all, setAll] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const lib = new Map((models ?? []).map(m => [nseSymbol(m) ?? '', slugOf(m.id)] as const))
  if (!d) return <p className="small muted" role="status">Reading NSE’s list of the companies in this index…</p>
  if (d.error || !d.rows) return <section className="blk" aria-labelledby="ix-co-h"><h2 id="ix-co-h">Companies in this index</h2>
    <p className="mk-empty">{d.error ?? 'NSE’s list of this index’s companies couldn’t be read.'}{' '}
      {!d.missing && <button type="button" className="link" onClick={() => setTries(t => t + 1)}>Try again</button>}</p></section>
  const yours = d.rows.filter(r => lib.has(r.symbol)), rest = d.rows.filter(r => !lib.has(r.symbol))
  const rows = [...yours, ...rest], shown = all ? rows : rows.slice(0, SHOW)
  const slugs = yours.map(r => lib.get(r.symbol)!)
  const keep = () => book && saveTags({ ...book, lists: { ...book.lists, [d.name]: slugs } })
    .then(() => setMsg(`Saved the list “${d.name}” with the ${slugs.length} you model. Press again after NSE changes the index.`))
    .catch(e => setMsg(`Not saved: ${(e as Error).message}`))
  return <section className="blk" aria-labelledby="ix-co-h">
    <h2 id="ix-co-h">Companies in this index</h2>
    <p className="small">{d.rows.length} companies. {yours.length ? `You model ${yours.length} of them, listed first.` : 'You model none of them yet.'}
      {' '}NSE reviews the list twice a year (March and September).</p>
    {slugs.length > 0 && <p className="small ix-act"><a className="btn" href={`/${viewSearch({ tag: '', list: '', index: d.name, sector: '', industry: '', group: 'none' })}`}>Filter your library by this index</a>
      {book && !book.damaged && <button type="button" className="link" onClick={() => void keep()} aria-describedby="ix-keep-why">Keep as a list</button>}</p>}
    {slugs.length > 0 && <details className="fold"><summary>Filter or list: which to use</summary>
      <p className="small">The filter reads NSE’s current list of the index, so it keeps up when NSE changes it.</p>
      {book && !book.damaged && <p className="small" id="ix-keep-why">Keep as a list saves the ones you model as the list “{d.name}”, to filter Coverage, Screens and Search by it.
        It doesn’t change when NSE does: press it again after NSE changes the index.</p>}</details>}
    {msg && <p className="small" role="status">{msg}</p>}
    <TableWrap label={`Companies in ${d.name}`} units="As NSE lists them">
      <table className="deal-table ix-table ix-co">
        <thead><tr><th scope="col" className="txt">Company</th><th scope="col" className="txt">Your library</th><th scope="col" className="txt">Symbol</th>
          <th scope="col" className="txt">NSE sector</th></tr></thead>
        <tbody>{shown.map(r => { const slug = lib.get(r.symbol); return <tr key={r.symbol}>
          <th scope="row" className="txt">{r.name}</th>
          <td className="txt">{slug ? <a href={pathOf(slug, 'summary')}><b>Open model</b></a>
            : <a href={`/add?symbol=${encodeURIComponent(r.symbol)}`} aria-label={`Model ${r.name}`}>Model this</a>}</td>
          <td className="txt">{r.symbol}</td><td className="txt">{r.industry}</td></tr> })}</tbody>
      </table>
    </TableWrap>
    {rows.length > SHOW && <p className="mk-more"><button type="button" className="btn" aria-expanded={all} onClick={() => setAll(!all)}>{all ? `Show the first ${SHOW}` : `Show all ${rows.length}`}</button></p>}
    <p className="small-note">From NSE’s <a href={d.source} target="_blank" rel="noreferrer">published list of the companies in {d.name}</a>, read when you open this page and kept a day.</p>
  </section>
}
