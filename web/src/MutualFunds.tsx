import { useEffect, useId, useRef, useState } from 'react'
import { api, fmt, postJson, rs } from './lib'
import { PriceChart } from './ui/PriceChart'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'
import type { Kept } from './Funds'

const HOSTED = import.meta.env.VITE_DEMO === '1'
const AMFI = 'https://www.amfiindia.com/' // AMFI's linking policy: links to its home page only

/** A scheme in AMFI's NAV file (backend/mfnav.py parse) */
export interface Scheme {
  code: string; name: string; house: string | null; type: string | null; category: string | null; plan: string | null
  option: string | null; option_text: string | null; isin: string | null; isin_reinvest: string | null; nav: number | null; date: string | null
}
interface Ret { period: string; months: number; from: string | null; ret: number | null; annualised: boolean; index_ret: number | null; median: number | null; peers: number; rank: number | null }
interface Returns extends Scheme {
  returns: Ret[]; since_launch: { date: string; nav: number; ret: number; annualised: boolean } | null
  benchmark: string | null; error: string | null; peers_note?: string
}
interface Series {
  dates: string[]; nav: number[]; index: (number | null)[]; benchmark: string | null; volatility: number | null
  drawdown: { depth: number; peak: string | null; trough: string | null } | null; rolling: { date: string; ret: number }[]; error: string | null
}
type Got = Returns | { code: string; error: string }

const pc = (v: number | null | undefined) => fmt(v, 'pct')
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const when = (d: string | null) => (d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}` : '–')
const full = (g: Got | undefined): g is Returns => !!g && 'returns' in g
const kind = (s: Scheme) => [s.plan, s.option].filter(Boolean).join(' · ') || s.option_text || '–'
/** A scheme's name as fund houses' portfolio files and AMFI both write it: no plan, option, brackets or punctuation. */
const norm = (s: string) => s.toLowerCase().replace(/\(.*?\)/g, ' ')
  .replace(/\b(mutual|fund|scheme|plan|option|direct|regular|growth|idcw|the|an)\b/g, ' ').replace(/[^a-z0-9]/g, '')

const params = () => new URLSearchParams(location.search)
const remember = (scheme: string | null, compare: string[]) => {
  const q = new URLSearchParams()
  if (scheme) q.set('scheme', scheme)
  if (compare.length) q.set('compare', compare.join(','))
  try { history.replaceState(history.state, '', `/funds${q.toString() ? `?${q}` : ''}${location.hash}`) } catch { /* ignore */ }
}

/** Mutual funds: find any scheme in AMFI's daily NAV file, its returns against a benchmark and its category, its NAV
 * a month apart over 1 to 5 years, the holdings from a portfolio file you added, and up to four side by side. Read
 * by the app on your computer only (AMFI's terms: personal use); the hosted site links to AMFI instead. */
export default function MutualFunds({ kept }: { kept: Kept[] }) {
  const id = useId()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ results: Scheme[]; as_of: string | null } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(() => (params().get('scheme') ?? '').match(/^\d{1,7}$/)?.[0] ?? null)
  const [compare, setCompare] = useState<string[]>(() => (params().get('compare') ?? '').split(',').filter(c => /^\d{1,7}$/.test(c)).slice(0, 4))
  const [got, setGot] = useState<Record<string, Got>>({})
  const asked = useRef(new Set<string>())

  useEffect(() => remember(open, compare), [open, compare])
  // each scheme's returns once per visit: the card and the comparison share them
  useEffect(() => {
    const want = [...new Set([open, ...compare].filter((c): c is string => !!c && !asked.current.has(c)))]
    if (!want.length || HOSTED) return
    want.forEach(c => asked.current.add(c))
    api<{ schemes: Got[] }>('/api/mf/returns', postJson({ codes: want }))
      .then(r => setGot(g => ({ ...g, ...Object.fromEntries(r.schemes.map(s => [s.code, s])) })))
      .catch(e => setGot(g => ({ ...g, ...Object.fromEntries(want.map(c => [c, { code: c, error: (e as Error).message }])) })))
  }, [open, compare])
  // search as you type (a pause of a third of a second), the latest answer only
  useEffect(() => {
    const text = q.trim()
    if (HOSTED || text.length < 3) { setHits(null); return }
    const ctl = new AbortController()
    const t = window.setTimeout(() => {
      setBusy(true); setError(null)
      api<{ results: Scheme[]; as_of: string | null }>('/api/mf/search', postJson({ q: text }, ctl.signal))
        .then(setHits).catch(e => { if ((e as Error).name !== 'AbortError') setError((e as Error).message) })
        .finally(() => setBusy(false))
    }, 350)
    return () => { window.clearTimeout(t); ctl.abort() }
  }, [q])

  const pick = (s: Scheme) => { setOpen(s.code); window.setTimeout(() => document.getElementById(`${id}-card`)?.focus(), 0) }
  const toggle = (code: string) => setCompare(c => (c.includes(code) ? c.filter(x => x !== code) : c.length >= 4 ? c : [...c, code]))

  if (HOSTED) return <section className="mf mf-off" aria-labelledby={`${id}-h`}>
    <h2 id={`${id}-h`}>Scheme NAVs and returns</h2>
    <Notice kind="info">AMFI publishes every scheme’s NAV for investors, and its terms allow that data for personal use only. So this
      online app doesn’t read it. Run the app on your computer to search schemes, see returns and compare them, or look a scheme up
      on <a href={AMFI} target="_blank" rel="noopener noreferrer">amfiindia.com</a> (Net Asset Value menu). Fund portfolio files still work below.</Notice>
  </section>

  const card = open ? got[open] : undefined
  return <>
    <section className="pane mf" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Find a scheme</h2>
      <label className="field mf-find" htmlFor={`${id}-q`}>
        <span className="field-l">Scheme name, scheme code or ISIN</span>
        <span className="field-box"><input id={`${id}-q`} className="field-in" type="text" role="searchbox" value={q} maxLength={80} autoComplete="off" spellCheck={false}
          placeholder="e.g. parag parikh flexi, or INF879O01027" aria-describedby={`${id}-hint`} onChange={e => setQ(e.target.value)} /></span>
        <span className="field-hint" id={`${id}-hint`}>Every scheme in AMFI’s NAV file for today (about 14,000). Type three letters or more.</span>
      </label>
      <div aria-live="polite" className="small muted">{busy ? 'Reading AMFI’s NAV file…' : hits && !hits.results.length ? `No scheme matches “${q.trim()}”. Try fewer words, the scheme code or the ISIN.` : hits ? `${hits.results.length === 25 ? 'The first 25' : hits.results.length} match${hits.results.length === 1 ? '' : 'es'}${hits.as_of ? `, NAVs of ${when(hits.as_of)}` : ''}.` : ''}</div>
      {error && <Notice kind="error" alert>{error}</Notice>}
      {hits && hits.results.length > 0 && <ul className="mf-hits">{hits.results.map(s => <li key={s.code}>
        <button type="button" className="link" aria-current={open === s.code || undefined} onClick={() => pick(s)}>{s.name}</button>
        <span className="small muted">{s.house} · {kind(s)} · {s.nav != null ? `NAV Rs ${rs(s.nav)}` : 'no NAV'} {s.date && `(${when(s.date)})`}</span>
        <button type="button" className="chip-b mf-cmp" aria-pressed={compare.includes(s.code)} disabled={!compare.includes(s.code) && compare.length >= 4}
          onClick={() => toggle(s.code)}>{compare.includes(s.code) ? 'In comparison' : 'Compare'}</button>
      </li>)}</ul>}
      <p className="small muted">NAVs from <a href={AMFI} target="_blank" rel="noopener noreferrer">AMFI</a> (the Association of Mutual Funds in India), kept a few days at most.</p>
    </section>

    {open && <section className="pane mf-card" aria-labelledby={`${id}-card-h`} id={`${id}-card`} tabIndex={-1}>
      {!card ? <p className="small muted" aria-live="polite">Reading AMFI’s NAV history: one file a day for six start dates (a second apart), quicker once read…</p>
        : !full(card) ? <Notice kind="error">{card.error}</Notice>
          : <SchemeCard s={card} kept={kept} headingId={`${id}-card-h`} inCompare={compare.includes(card.code)}
            onCompare={() => toggle(card.code)} full={compare.length >= 4} />}
    </section>}

    {compare.length > 0 && <Compare codes={compare} got={got} onRemove={toggle} onOpen={c => setOpen(c)} />}
  </>
}

function SchemeCard({ s, kept, headingId, inCompare, onCompare, full: isFull }: {
  s: Returns; kept: Kept[]; headingId: string; inCompare: boolean; onCompare: () => void; full: boolean
}) {
  const [years, setYears] = useState(1)
  const [series, setSeries] = useState<Series | { error: string } | null>(null)
  useEffect(() => {
    setSeries(null)
    const ctl = new AbortController()
    api<Series>('/api/mf/series', postJson({ code: s.code, years }, ctl.signal)).then(setSeries)
      .catch(e => { if ((e as Error).name !== 'AbortError') setSeries({ error: (e as Error).message }) })
    return () => ctl.abort()
  }, [s.code, years])
  const key = norm(s.name)
  const tops = kept.flatMap(k => (k.tops ?? []).filter(t => norm(t.scheme) === key).map(t => ({ from: `${k.fund_house ?? 'Fund house'}${k.month ? `, ${k.month}` : ''}`, t })))
  const mine = kept.flatMap(k => k.holders.flatMap(h => h.schemes.filter(x => norm(x.scheme) === key).map(x => ({ name: h.name, symbol: h.symbol, x }))))
  const ok = series && 'dates' in series && series.dates.length > 1 ? series : null
  const roll = ok?.rolling ?? []
  const sorted = roll.map(r => r.ret).sort((a, b) => a - b)
  return <>
    <div className="mf-head">
      <div>
        <h2 id={headingId}>{s.name}</h2>
        <p className="small muted">{s.house} · {s.category ?? 'Category not given'} · {kind(s)}{s.type ? ` · ${s.type}` : ''}</p>
      </div>
      <button type="button" className="chip-b" aria-pressed={inCompare} disabled={!inCompare && isFull} onClick={onCompare}>{inCompare ? 'In comparison' : 'Add to comparison'}</button>
    </div>
    <dl className="kv-grid">
      <div><dt>NAV, {when(s.date)}</dt><dd>Rs {s.nav != null ? rs(s.nav) : '–'}</dd></div>
      <div><dt>ISIN</dt><dd>{s.isin ?? '–'}{s.isin_reinvest && <span className="small muted"> · reinvest {s.isin_reinvest}</span>}</dd></div>
      <div><dt>AMFI scheme code</dt><dd>{s.code}</dd></div>
      <div><dt>Benchmark here</dt><dd>{s.benchmark ?? 'None (not an equity scheme)'}</dd></div>
    </dl>
    {s.error && <Notice kind="warn">{s.error}</Notice>}
    {s.option === 'IDCW' && <Notice kind="warn">This is the IDCW option: its NAV drops by each payout, so these returns leave out the money paid out.
      Open the Growth option of the same scheme for the fund’s full return.</Notice>}

    <TableWrap label="Returns" units={`To ${when(s.date)} · from 1 year, a yearly rate (CAGR)`}>
      <table className="deal-table">
        <thead><tr><th scope="col">Period</th><th scope="col" className="num">Scheme</th><th scope="col" className="num">{s.benchmark ?? 'Benchmark'}</th>
          <th scope="col" className="num">Category median</th><th scope="col" className="num">Rank in category</th></tr></thead>
        <tbody>{s.returns.map(r => <tr key={r.period}>
          <th scope="row" title={r.from ? `From the NAV of ${when(r.from)}` : 'The scheme is younger than this'}>{r.period}</th>
          <td className="num">{pc(r.ret)}</td><td className="num">{pc(r.index_ret)}</td><td className="num">{pc(r.median)}</td>
          <td className="num">{r.rank != null ? `${r.rank} of ${r.peers + 1}` : '–'}</td></tr>)}
          {s.since_launch && <tr><th scope="row">Since launch</th><td className="num">{pc(s.since_launch.ret)}</td>
            <td colSpan={3} className="small muted">First NAV Rs {rs(s.since_launch.nav)} on {when(s.since_launch.date)}{s.since_launch.annualised ? ', a yearly rate' : ''}</td></tr>}
        </tbody>
      </table>
    </TableWrap>
    <p className="small muted">Category median and rank: among {s.peers_note ?? 'schemes in this category'} (rank 1 is the best return).
      {s.benchmark && ` ${s.benchmark} is NSE’s price index: it leaves out the shares’ dividends (about 1 to 1.5% a year), which the NAV includes.`}</p>

    <h3 className="rk-h3">NAV, one point a month</h3>
    <div className="chips" role="group" aria-label="Years shown">
      {[1, 3, 5].map(y => <button key={y} type="button" className="chip-b" aria-pressed={years === y} onClick={() => setYears(y)}>{y}Y</button>)}
    </div>
    {!series ? <p className="small muted" aria-live="polite">Reading {12 * years} days’ NAVs from {s.house ?? 'the fund house'} (one file a second{years > 1 ? '; a minute or two the first time' : ''})…</p>
      : 'error' in series && !('dates' in series) ? <Notice kind="warn">{series.error}</Notice>
        : !ok ? <p className="small muted">Not enough NAV history for a chart.</p>
          : <>
            {ok.error && <Notice kind="warn">Part of the history wasn’t read: {ok.error}</Notice>}
            <PriceChart prices={{ dates: ok.dates, close: ok.nav, index: ok.index }} marks={[]} line="NAV" bench={ok.benchmark ?? 'Benchmark'} point="a month’s NAV" />
            <dl className="kv-grid">
              <div><dt>Volatility (yearly)</dt><dd>{pc(ok.volatility)}</dd></div>
              <div><dt>Largest fall (max drawdown)</dt><dd>{pc(ok.drawdown?.depth)}{ok.drawdown?.trough && <span className="small muted"> {when(ok.drawdown.peak)} to {when(ok.drawdown.trough)}</span>}</dd></div>
              <div><dt>Rolling 1-year returns</dt><dd>{roll.length > 1 ? `${pc(sorted[0])} to ${pc(sorted[sorted.length - 1])}` : '–'}
                {roll.length > 1 && <span className="small muted"> median {pc(sorted[Math.floor(sorted.length / 2)])}, {Math.round(100 * roll.filter(r => r.ret > 0).length / roll.length)}% above zero, {roll.length} periods</span>}</dd></div>
            </dl>
            {years === 1 && <p className="small muted">Rolling returns and volatility mean more over 3 or 5 years.</p>}
          </>}

    <h3 className="rk-h3">Holdings</h3>
    {tops.length === 0 ? <p className="small">Add {s.house ?? 'the fund house'}’s monthly portfolio file below to see what this scheme holds.</p>
      : tops.slice(0, 1).map(({ from, t }) => <TableWrap key={from} label="Largest holdings" units={`${from} · % of NAV`}>
        <table className="deal-table"><thead><tr><th scope="col">Holding</th><th scope="col">Industry or rating</th><th scope="col" className="num">% of NAV</th></tr></thead>
          <tbody>{t.holdings.map((h, i) => <tr key={i}><th scope="row">{h.name}</th><td className="small">{h.industry || '–'}</td><td className="num">{pc(h.pct_nav)}</td></tr>)}</tbody></table>
      </TableWrap>)}
    {tops.length > 0 && (mine.length ? <p className="small">Your companies it holds: {mine.map((m, i) => <span key={i}>{i ? ', ' : ''}<b>{m.name}</b>{m.symbol && ` (${m.symbol})`} {pc(m.x.pct_nav)} of NAV</span>)}.</p>
      : <p className="small muted">It holds none of the companies in your library.</p>)}
  </>
}

function Compare({ codes, got, onRemove, onOpen }: { codes: string[]; got: Record<string, Got>; onRemove: (c: string) => void; onOpen: (c: string) => void }) {
  const cols = codes.map(c => got[c])
  const periods = cols.find(full)?.returns.map(r => r.period) ?? ['1M', '3M', '6M', '1Y', '3Y', '5Y']
  const cell = (g: Got | undefined, f: (s: Returns) => string) => (!g ? 'Reading…' : full(g) ? f(g) : g.error)
  return <section className="pane mf-compare" aria-labelledby="mf-cmp-h">
    <h2 id="mf-cmp-h">Compare schemes <span className="small muted">({codes.length} of 4)</span></h2>
    <TableWrap label="Schemes side by side" units="Returns from 1 year are yearly rates (CAGR)">
      <table className="deal-table">
        <thead><tr><th scope="col">Scheme</th>{codes.map((c, i) => <th scope="col" key={c}>
          <span className="mf-cmp-h"><span><button type="button" className="link" onClick={() => onOpen(c)}>{full(cols[i]) ? (cols[i] as Returns).name : c}</button>
            {full(cols[i]) && <span className="small muted mf-cmp-kind">{kind(cols[i] as Returns)}</span>}</span>
          <button type="button" className="mf-x" onClick={() => onRemove(c)} aria-label={`Remove ${full(cols[i]) ? (cols[i] as Returns).name : c} from the comparison`}>
            <span aria-hidden="true">×</span></button></span></th>)}</tr></thead>
        <tbody>
          <tr><th scope="row">Fund house</th>{cols.map((g, i) => <td key={i}>{cell(g, s => s.house ?? '–')}</td>)}</tr>
          <tr><th scope="row">Category</th>{cols.map((g, i) => <td key={i} className="small">{cell(g, s => s.category ?? '–')}</td>)}</tr>
          <tr><th scope="row">Plan · option</th>{cols.map((g, i) => <td key={i}>{cell(g, kind)}</td>)}</tr>
          <tr><th scope="row">NAV</th>{cols.map((g, i) => <td key={i} className="num">{cell(g, s => (s.nav != null ? `Rs ${rs(s.nav)}` : '–'))}</td>)}</tr>
          {periods.map(p => <tr key={p}><th scope="row">{p}</th>{cols.map((g, i) => <td key={i} className="num">{cell(g, s => {
            const r = s.returns.find(x => x.period === p)
            return r?.ret == null ? '–' : `${pc(r.ret)}${r.rank != null ? ` (#${r.rank})` : ''}`
          })}</td>)}</tr>)}
          <tr><th scope="row">Since launch</th>{cols.map((g, i) => <td key={i} className="num">{cell(g, s => (s.since_launch ? `${pc(s.since_launch.ret)} from ${when(s.since_launch.date)}` : 'Over 5 years old'))}</td>)}</tr>
          <tr><th scope="row">Benchmark 1Y</th>{cols.map((g, i) => <td key={i} className="num">{cell(g, s => {
            const r = s.returns.find(x => x.period === '1Y')
            return s.benchmark ? `${pc(r?.index_ret)} ${s.benchmark}` : '–'
          })}</td>)}</tr>
        </tbody>
      </table>
    </TableWrap>
    <p className="small muted">(#n): the scheme’s rank in its category for that period, 1 the best.</p>
  </section>
}

/** The words on this page, in plain English (Funds puts it at the end of the page). */
export function Words() {
  return <details className="fold mf-words">
    <summary>What these words mean</summary>
    <dl>
      <dt>NAV (net asset value)</dt><dd>The value of one unit of a scheme: everything the fund owns, less what it owes, divided by the units. Fund houses work it out every working day.</dd>
      <dt>Direct and Regular plans</dt><dd>The same fund with the same holdings. Direct is bought from the fund house itself; Regular through a distributor, who is paid from the fund’s yearly fee. So the Regular plan’s NAV grows a little slower.</dd>
      <dt>Growth and IDCW options</dt><dd>Growth keeps every gain inside the NAV. IDCW (income distribution cum capital withdrawal, once called “dividend”) pays money out now and then, and the NAV drops by what it pays.</dd>
      <dt>CAGR</dt><dd>Compound annual growth rate: the steady yearly return that turns the starting NAV into today’s. Shown from 1 year; shorter periods show the plain change.</dd>
      <dt>Benchmark</dt><dd>An NSE index of the kind of shares the scheme buys: the index its name carries (for an index fund), else Nifty 100 for large caps, Midcap 150, Smallcap 250, LargeMidcap 250, or Nifty 500 for other equity schemes.</dd>
      <dt>Category median and rank</dt><dd>SEBI puts each scheme in one category (large cap, flexi cap, liquid…). The median is the middle return of that category’s schemes with the same plan and option; rank 1 is the best.</dd>
      <dt>Volatility</dt><dd>How much the NAV swings: the spread of its monthly returns, scaled to a year.</dd>
      <dt>Max drawdown</dt><dd>The largest fall from a high to a later low in the years shown.</dd>
      <dt>Rolling 1-year returns</dt><dd>The 1-year return measured from each month in turn: shows how steady the returns have been.</dd>
    </dl>
  </details>
}
