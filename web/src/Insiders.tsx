import { useEffect, useRef, useState, type ReactNode } from 'react'
import { PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, clock, dec2, noNegZero, postJson, px, rs, type ModelSummary } from './lib'
import { streamFetch } from './Fetch'
import { nseSymbol } from './Market'
import { latestRows } from './screens'
import { when } from './Risk'
import { T } from './Term'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

const HOSTED = import.meta.env.VITE_DEMO === '1'
const NSE_PIT = 'https://www.nseindia.in/companies-listing/corporate-filings-insider-trading' // NSE's own page of insider-trade filings

/** What backend/insiders.py view() sends. Money in Rs; pct is % of all shares; dates ISO. */
interface Who { symbol: string | null; name: string | null; slug: string | null }
interface Trade extends Who {
  person: string; category: string | null; type: string | null; quantity: number | null; value: number | null; pct: number | null
  from: string | null; to: string | null; reported: string | null; mode: string | null; url: string | null
}
interface Pledge extends Trade { pledge: 'created' | 'released' | 'invoked' }
interface Crossing extends Who {
  person: string; promoter: boolean; type: string | null; before_pct: number; after_pct: number; level: number; up: boolean
  to: string | null; reported: string | null; url: string | null
}
interface Fell extends Who { bought: number; shares: number; first: string; last: string; change: number; basis: 'prices' | 'paid'; trades: number; pct: number | null }
interface Company extends Who {
  read: boolean; at: string | null; net_3m: number; net_6m: number; net_12m: number; pct_3m: number | null; pct_6m: number | null; pct_12m: number | null
  trades_12m: number; pledged: number | null; pledged_before: number | null
}
interface Deal { kind: 'bulk' | 'block'; date: string | null; symbol: string; company: string; client: string; side: string; quantity: number; price: number; value_cr: number }
interface Repeat { client: string; symbols: string[]; deals: Deal[]; value_cr: number }
interface Filing { company: string; subject: string; text: string; link: string; published: string | null; exchange: 'NSE' | 'BSE'; kinds: ('pit' | 'sast' | 'pledge')[] }
interface View {
  companies: Company[]; buys: Trade[]; sells: Trade[]; fell: Fell[]; pledges: Pledge[]; crossings: Crossing[]
  deals: Deal[]; repeats: Repeat[]; filings: Filing[]; site_api: boolean; problems: string[]; deals_history: string
}
type Walk = { state: 'running' | 'done' | 'stopped' | 'failed'; step: string | null; missed: string[]; asked?: number; checked?: number }

const cr = (v: number | null | undefined) => v == null ? '–' : rs(v / 1e7)
/** Rs crore with a sign; an amount that rounds to nothing reads 0, never −0.00 */
const net = (v: number | null | undefined) => { if (v == null) return '–'; const s = rs(Math.abs(v) / 1e7); return /[1-9]/.test(s) ? `${v > 0 ? '+' : '−'}${s}` : '0' }
const pct = (v: number | null | undefined, sign = false) => { if (v == null) return '–'; const s = noNegZero(v.toFixed(2)); return `${sign && +s > 0 ? '+' : ''}${s.replace('-', '−')}%` }
const day = (d: string | null | undefined) => d ? when(d) : '–'
const shares = (v: number | null | undefined) => v == null ? '–' : Math.round(v).toLocaleString('en-IN')
const company = (r: Who) => r.slug ? <a href={pathOf(r.slug, 'events')}>{r.name ?? r.symbol}</a> : <>{r.name ?? r.symbol}</>
const filing = (url: string | null) => url ? <a href={url} target="_blank" rel="noreferrer">Filing</a> : '–'
const KIND: Record<Filing['kinds'][number], string> = { pit: 'Insider trade (PIT)', sast: 'Substantial acquisition (SAST)', pledge: 'Pledge or encumbrance' }

/** Insiders & deals (Library): who is buying and selling the shares of your companies. Promoter and insider trades
 * (SEBI PIT), substantial acquisitions (SAST), pledges, and today's bulk and block deals, across the library. */
export default function Insiders({ models }: { models: ModelSummary[] | null }) {
  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [])
  const rows = latestRows(models ?? [])
  const companies = rows.map(m => ({ symbol: nseSymbol(m), name: m.company, slug: slugOf(m.id) }))
  const key = companies.map(c => c.slug).sort().join('|')
  const [d, setD] = useState<View | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [walk, setWalk] = useState<Walk | null>(null)
  const ctl = useRef<AbortController | null>(null)
  const load = () => {
    setError(null)
    api<View>('/api/insiders', postJson({ companies })).then(setD).catch(e => setError((e as Error).message))
  }
  useEffect(() => { if (models) load() }, [key, !!models]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => ctl.current?.abort(), [])

  const refresh = () => {
    const c = new AbortController()
    ctl.current?.abort()
    ctl.current = c
    const w: Walk = { state: 'running', step: null, missed: [] }
    setWalk({ ...w })
    streamFetch<{ step?: string; failed?: { symbol: string }; error?: string; done?: true; stopped?: boolean; asked?: number; checked?: number }>({}, c.signal, e => {
      if (e.step) w.step = e.step
      if (e.failed) w.missed.push(e.failed.symbol)
      if (e.error) { w.state = 'failed'; w.step = e.error }
      if (e.done) Object.assign(w, { state: e.stopped ? 'failed' : 'done', asked: e.asked, checked: e.checked })
      setWalk({ ...w, missed: [...w.missed] })
    }, '/api/insiders/refresh')
      .then(() => load())
      .catch(e => { if ((e as Error).name !== 'AbortError') { setWalk({ ...w, state: 'failed', step: (e as Error).message }); load() } })
  }
  const stop = () => { ctl.current?.abort(); setWalk(w => w && { ...w, state: 'stopped' }); load() }

  const read = d?.companies.filter(c => c.read) ?? []
  const up = read.filter(c => c.net_12m > 0).length, down = read.filter(c => c.net_12m < 0).length
  const libSlug = new Map(rows.map(m => [nseSymbol(m), slugOf(m.id)] as const))
  const unread = d?.companies.filter(c => !c.read && c.symbol).length ?? 0, nosym = d?.companies.filter(c => !c.symbol).length ?? 0
  const oldest = read.map(c => c.at).filter((x): x is string => !!x).sort()[0]
  const answer = !d ? null : !d.companies.length ? 'Your library is empty: add companies, then see who trades their shares here.'
    : d.site_api ? <>Over the last 12 months, promoters bought more shares than they sold in <b className="num">{up}</b> of your companies and sold more in <b className="num">{down}</b>
      {unread ? <>; insider trades of {unread} {unread === 1 ? 'company hasn’t' : 'companies haven’t'} been read yet</> : ''}
      {nosym ? <>; {nosym} {nosym === 1 ? 'company has no NSE symbol, so its' : 'companies have no NSE symbol, so their'} trades can’t be read</> : ''}.</>
    : <>Today: <b className="num">{d.deals.length}</b> bulk or block {d.deals.length === 1 ? 'deal' : 'deals'} and <b className="num">{d.filings.length}</b> insider, takeover or pledge {d.filings.length === 1 ? 'filing' : 'filings'} in your companies.</>
  const local = d ? d.site_api : !HOSTED
  const jump: [string, string, number][] = d ? [
    ...local ? [['ins-net', 'Net promoter buying', read.length], ['ins-buys', 'Biggest buys', d.buys.length], ['ins-sells', 'Biggest sells', d.sells.length],
      ['ins-fell', 'Bought as the price fell', d.fell.length], ['ins-pledges', 'Pledges', d.pledges.length], ['ins-sast', 'SAST crossings', d.crossings.length]] as [string, string, number][] : [],
    ['ins-deals', 'Today’s bulk & block deals', d.deals.length], ['ins-filings', 'Today’s filings', d.filings.length]] : []

  return <main id="main" className="page mkt-day" tabIndex={-1}>
    <PageHead label="Library" title="Insiders & deals"
      purpose={<>Who buys and sells your companies’ shares: insider trades (<T k="pit" />), stake crossings (<T k="sast" />), <T k="pledge">pledges</T>,
        and today’s <T k="bulk_deal">bulk</T> and <T k="block_deal">block</T> deals.</>}
      loading={!d && !error} answer={answer}
      actions={local && !HOSTED && d && d.companies.some(c => c.symbol) ? (walk?.state === 'running'
        ? <button type="button" className="btn" onClick={stop}>Stop</button>
        : <button type="button" className="btn" onClick={refresh}>Refresh all</button>) : undefined} />
    {error && <Notice kind="error" title="This page couldn’t be loaded." action={<button type="button" className="btn" onClick={load}>Try again</button>}>{error}</Notice>}
    {walk && <p className="small" role="status" aria-live="polite">
      {walk.state === 'running' ? (walk.step ?? 'Starting…')
        : walk.state === 'stopped' ? 'Stopped. What was read so far is shown; the rest keep their last reading.'
        : walk.state === 'failed' ? <span className="warn">{walk.step ?? 'NSE stopped answering.'}{walk.missed.length ? ` Not read: ${walk.missed.join(', ')}.` : ''} Try again in a few minutes.</span>
        : `Done: ${walk.checked ?? 0} ${walk.checked === 1 ? 'company' : 'companies'} read${walk.asked != null && walk.checked ? `, ${walk.asked} asked of NSE (the rest were read in the last 6 hours)` : ''}${walk.missed.length ? `; not read: ${walk.missed.join(', ')}` : ''}.`}</p>}
    {d && local && d.companies.some(c => c.symbol) && <p className="small muted">NSE’s insider-trade and SAST lists, as last read on this computer{oldest ? <>: the oldest reading is from {clock(oldest)}</> : ''}.</p>}
    {d && !local && <Notice kind="info" title="The online app shows only what the exchanges publish as files and feeds">
      Here: today’s bulk and block deal files, and today’s insider, takeover and pledge filings in NSE’s and BSE’s feeds. Each company’s full list of
      insider trades, SAST disclosures and pledges is on <a href={NSE_PIT} target="_blank" rel="noreferrer">NSE’s insider trading page</a>; the app on
      your computer reads those lists for you.</Notice>}
    {d?.problems.length ? <Notice kind="warn">Today’s deal files or filing feeds couldn’t all be read: {d.problems.join(' ')}</Notice> : null}
    {d && <>
      <nav className="ix-jump" aria-label="Lists">{jump.map(([id, label, n]) => <a key={id} className="chip-b" href={`#${id}`}>{label}<span className="cnt">{n}</span></a>)}</nav>
      {local && <>
        <Block id="ins-net" n={d.companies.length} title="Net promoter buying" note="Promoters’ purchases less their sales, biggest 12-month buying first."
          how="By trade date, in Rs crore and as % of all shares (from the share count in the filings). Gifts, pledges and transfers that are not a purchase or a sale are left out. Pledged is from the latest shareholding filing read on each company’s Shareholding page.">
          {!read.length && unread > 0 && <p className="mk-empty">No company’s insider trades have been read on this computer yet. Refresh all, at the top of the page,
            reads NSE’s lists, one request a second.</p>}
          <Grid label="Net promoter buying by company" units="Rs crore; % of all shares" rows={d.companies} id={r => r.slug ?? r.name ?? ''} first={{ k: 'n12', dir: -1 }} cols={[
            { k: 'name', h: 'Company', txt: true, v: r => r.name, show: company },
            { k: 'n3', h: '3 months', v: r => r.read ? r.net_3m : null, show: r => r.read ? net(r.net_3m) : '–' },
            { k: 'n6', h: '6 months', v: r => r.read ? r.net_6m : null, show: r => r.read ? net(r.net_6m) : '–' },
            { k: 'p6', h: '6 months, % of shares', v: r => r.read ? r.pct_6m : null, show: r => r.read ? pct(r.pct_6m, true) : '–' },
            { k: 'n12', h: '12 months', v: r => r.read ? r.net_12m : null, show: r => r.read ? net(r.net_12m) : '–' },
            { k: 'p12', h: '12 months, % of shares', v: r => r.read ? r.pct_12m : null, show: r => r.read ? pct(r.pct_12m, true) : '–' },
            { k: 't12', h: 'Promoter trades, 12 months', v: r => r.read ? r.trades_12m : null, show: r => r.read ? r.trades_12m : '–' },
            { k: 'pl', h: 'Pledged, % of promoter holding', v: r => r.pledged, show: r => r.pledged == null ? '–' : <>{pct(r.pledged)}{r.pledged_before != null && r.pledged_before !== r.pledged && <span className="small muted"> from {pct(r.pledged_before)}</span>}</> },
            { k: 'at', h: 'Read', txt: true, v: r => r.at, show: r => r.at ? clock(r.at) : <span className="muted">{r.symbol ? 'not read yet' : 'no NSE symbol'}</span> },
          ]} />
        </Block>
        {(['buys', 'sells'] as const).map(side => <Block key={side} id={`ins-${side}`} title={side === 'buys' ? 'Biggest insider buys' : 'Biggest insider sells'}
          note={`The largest ${side === 'buys' ? 'purchases' : 'sales'} by promoters, directors, key staff and their families in the last 12 months, by value.`}>
          <Trades rows={d[side]} empty={`No insider ${side === 'buys' ? 'purchase' : 'sale'} in the lists read for your companies.`} />
        </Block>)}
        <Block id="ins-fell" n={d.fell.length} title="Promoters bought in the market while the price fell"
          note="Promoters’ open-market purchases in the last 6 months, in companies whose price fell over that time."
          how="The fall is the close on the last purchase against the close 3 months before the first (from the daily prices saved with the model), or, without saved prices, the price they paid on their last buying day against their first. It shows what they did, not what the price will do.">
          <Grid label="Promoters bought while the price fell" units="Rs crore" rows={d.fell} empty="No promoter bought in the market while the price fell, in the lists read." id={r => `${r.slug}`} first={{ k: 'ch', dir: 1 }} cols={[
            { k: 'name', h: 'Company', txt: true, v: r => r.name, show: company },
            { k: 'ch', h: 'Price change', v: r => r.change, show: r => <span className="bad">{pct(r.change * 100)}</span> },
            { k: 'basis', h: 'Price read from', txt: true, v: r => r.basis, show: r => r.basis === 'prices' ? 'Saved daily prices' : 'Prices they paid' },
            { k: 'bought', h: 'Bought', v: r => r.bought, show: r => cr(r.bought) },
            { k: 'pct', h: '% of shares', v: r => r.pct, show: r => pct(r.pct) },
            { k: 'n', h: 'Purchases', v: r => r.trades },
            { k: 'when', h: 'From – to', txt: true, v: r => r.last, show: r => `${day(r.first)} – ${day(r.last)}` },
          ]} />
        </Block>
        <Block id="ins-pledges" n={d.pledges.length} title="Pledges created, released and invoked"
          note="Pledge filings in the insider-trade lists in the last 12 months."
          how="Created: shares given to a lender as security. Released: given back. Invoked: the lender took (and may sell) them.">
          <Grid label="Pledges" units="% of all shares" rows={d.pledges} empty="No pledge created, released or invoked in the lists read." id={r => `${r.slug}${r.person}${r.to}${r.quantity}`} first={{ k: 'to', dir: -1 }} cols={[
            { k: 'to', h: 'Date', txt: true, v: r => r.to, show: r => day(r.to) },
            { k: 'name', h: 'Company', txt: true, v: r => r.name, show: company },
            { k: 'person', h: 'By', txt: true, v: r => r.person, show: r => <>{r.person}{r.category && <span className="small muted"> · {r.category}</span>}</> },
            { k: 'what', h: 'What', txt: true, v: r => r.pledge, show: r => <span className={r.pledge === 'invoked' ? 'bad' : undefined}>{r.pledge[0].toUpperCase() + r.pledge.slice(1)}</span> },
            { k: 'q', h: 'Shares', v: r => r.quantity, show: r => shares(r.quantity) },
            { k: 'pct', h: '% of shares', v: r => r.pct, show: r => pct(r.pct) },
            { k: 'url', h: 'Filing', txt: true, v: () => null, show: r => filing(r.url) },
          ]} />
        </Block>
        <Block id="ins-sast" n={d.crossings.length} title="Holdings crossing 5%, 10% or 25% (SAST)"
          note="Filings of the last two years where a holder’s stake went past 5%, 10% or 25%, either way."
          how="Crossing 25% means an open offer to the other shareholders. Before is worked out from the stake after and the change filed.">
          <Grid label="SAST crossings" units="% of all shares" rows={d.crossings} empty="No holder crossed 5%, 10% or 25% in the lists read." id={r => `${r.slug}${r.person}${r.to}${r.level}`} first={{ k: 'to', dir: -1 }} cols={[
            { k: 'to', h: 'Date', txt: true, v: r => r.to, show: r => day(r.to) },
            { k: 'name', h: 'Company', txt: true, v: r => r.name, show: company },
            { k: 'person', h: 'Holder', txt: true, v: r => r.person, show: r => <>{r.person}{r.promoter && <span className="small muted"> · promoter</span>}</> },
            { k: 'level', h: 'Crossed', v: r => r.level, show: r => `${r.up ? 'Above' : 'Below'} ${r.level}%` },
            { k: 'b', h: 'Before', v: r => r.before_pct, show: r => pct(r.before_pct) },
            { k: 'a', h: 'After', v: r => r.after_pct, show: r => pct(r.after_pct) },
            { k: 'url', h: 'Filing', txt: true, v: () => null, show: r => filing(r.url) },
          ]} />
        </Block>
      </>}
      <Block id="ins-deals" title="Today’s bulk and block deals in your companies"
        note={<>From NSE’s published deal files for the last trading day. History: <a href={d.deals_history} target="_blank" rel="noreferrer">NSE’s bulk and block deals page</a>.</>}>
        <Grid label="Bulk and block deals" units="Rs; value Rs crore" rows={d.deals} empty="No bulk or block deal in your companies on the last trading day." id={r => `${r.kind}${r.symbol}${r.client}${r.side}${r.quantity}${r.price}`} first={{ k: 'v', dir: -1 }} cols={[
          { k: 'sym', h: 'Company', txt: true, v: r => r.symbol, show: r => { const s = libSlug.get(r.symbol); return s ? <a href={pathOf(s, 'events')}>{r.company}</a> : r.company } },
          { k: 'client', h: 'Client', txt: true, v: r => r.client },
          { k: 'side', h: 'Bought or sold', txt: true, v: r => r.side },
          { k: 'kind', h: 'Deal', txt: true, v: r => r.kind, show: r => r.kind === 'bulk' ? 'Bulk' : 'Block' },
          { k: 'q', h: 'Shares', v: r => r.quantity, show: r => shares(r.quantity) },
          { k: 'p', h: 'Price', v: r => r.price, show: r => px(r.price) },
          { k: 'v', h: 'Value', v: r => r.value_cr, show: r => dec2(r.value_cr) },
          { k: 'date', h: 'Date', txt: true, v: r => r.date, show: r => day(r.date) },
        ]} />
        <h3 className="rk-h3">Clients in two or more of your companies</h3>
        {d.repeats.length ? <ul className="small ins-list">{d.repeats.map(x => <li key={x.client}><b>{x.client}</b>: {x.symbols.join(', ')} · Rs {dec2(x.value_cr)} crore in {x.deals.length} deals</li>)}</ul>
          : <p className="mk-empty">None today: no client traded more than one of your companies in the deal files.</p>}
      </Block>
      <Block id="ins-filings" n={d.filings.length} title="Today’s insider, takeover and pledge filings"
        note="The latest insider-trade, SAST and pledge filings in your companies."
        how="From NSE’s own feeds of each, and from NSE’s and BSE’s announcement feeds. Trading-window closures are left out.">
        {d.filings.length ? <ul className="small ins-list">{d.filings.map(f => <li key={f.link + f.exchange}>
          <a href={f.link} target="_blank" rel="noreferrer">{f.company}</a> ({f.exchange}{f.published ? `, ${clock(f.published)}` : ''}): {f.kinds.map(k => KIND[k]).join(', ')}.
          <span className="muted"> {(f.text || f.subject).slice(0, 220)}</span></li>)}</ul>
          : <p className="mk-empty">None in the feeds right now. The feeds carry only the latest filings, so earlier ones are on each company’s Events &amp; disclosures page.</p>}
      </Block>
    </>}
    <Explain />
  </main>
}

/** A list with its one-line note; `how` (the method) folds away at the end, and isn't shown over an empty list (n = 0). */
function Block({ id, title, note, how, n, children }: { id: string; title: string; note: ReactNode; how?: ReactNode; n?: number; children: ReactNode }) {
  return <section className="blk" aria-labelledby={id}>
    <h2 id={id}>{title}</h2>
    <p className="small muted">{note}</p>
    {children}
    {how && n !== 0 && <details className="fold"><summary>How this works</summary><p className="small">{how}</p></details>}
  </section>
}

function Trades({ rows, empty }: { rows: Trade[]; empty: string }) {
  return <Grid label="Insider trades" units="Rs crore; % of all shares" rows={rows} empty={empty} id={r => `${r.slug}${r.person}${r.to}${r.quantity}${r.value}`} first={{ k: 'v', dir: -1 }} cols={[
    { k: 'to', h: 'Date', txt: true, v: r => r.to, show: r => day(r.to) },
    { k: 'name', h: 'Company', txt: true, v: r => r.name, show: company },
    { k: 'person', h: 'By', txt: true, v: r => r.person, show: r => <>{r.person}{r.category && <span className="small muted"> · {r.category}</span>}</> },
    { k: 'v', h: 'Value', v: r => r.value, show: r => cr(r.value) },
    { k: 'q', h: 'Shares', v: r => r.quantity, show: r => shares(r.quantity) },
    { k: 'pct', h: '% of shares', v: r => r.pct, show: r => pct(r.pct) },
    { k: 'mode', h: 'How', txt: true, v: r => r.mode },
    { k: 'url', h: 'Filing', txt: true, v: () => null, show: r => filing(r.url) },
  ]} />
}

interface Col<R> { k: string; h: ReactNode; v: (r: R) => number | string | null; show?: (r: R) => ReactNode; txt?: boolean }
/** A sortable table: click a heading to sort by it, again to reverse; empty values always last. */
function Grid<R>({ label, units, rows, cols, id, first, empty = 'None.' }: { label: string; units: string; rows: R[]; cols: Col<R>[]; id: (r: R) => string; first: { k: string; dir: 1 | -1 }; empty?: string }) {
  const [sort, setSort] = useState(first)
  if (!rows.length) return <p className="mk-empty">{empty}</p>
  const col = cols.find(c => c.k === sort.k) ?? cols[0]
  const sorted = [...rows].sort((a, b) => {
    const x = col.v(a), y = col.v(b)
    if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1
    return (typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number)) * sort.dir
  })
  return <TableWrap label={label} units={units}>
    <table className="deal-table ix-table ins-table">
      <thead><tr>{cols.map(c => { const on = sort.k === c.k
        return <th key={c.k} scope="col" className={c.txt ? 'txt' : undefined} aria-sort={on ? (sort.dir === 1 ? 'ascending' : 'descending') : undefined}>
          <button type="button" className="scr-sort" onClick={() => setSort({ k: c.k, dir: on ? (sort.dir === 1 ? -1 : 1) : c.txt ? 1 : -1 })}>
            {c.h}<span aria-hidden="true">{on ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}</span></button></th> })}</tr></thead>
      <tbody>{sorted.map((r, i) => <tr key={`${id(r)}-${i}`}>{cols.map((c, j) => {
        const v = c.show ? c.show(r) : c.v(r) ?? '–'
        return j === 0 ? <th key={c.k} scope="row" className={c.txt ? 'txt' : undefined}>{v}</th> : <td key={c.k} className={c.txt ? 'txt' : undefined}>{v}</td>
      })}</tr>)}</tbody>
    </table>
  </TableWrap>
}

function Explain() {
  return <details className="fold">
    <summary>What these words mean</summary>
    <ul className="small ix-explain">
      <li><b>Promoter</b>: the founders or parent company who control the business, and their families and group companies.</li>
      <li><b>Insider trade (SEBI PIT)</b>: SEBI’s Prohibition of Insider Trading rules make promoters, directors, key staff and their families report each trade in
        the company’s shares within two trading days. NSE lists these reports for each company.</li>
      <li><b>SAST</b>: SEBI’s Substantial Acquisition of Shares and Takeovers rules. Anyone whose holding reaches 5% must say so, and then report every change of 2% or more.
        Reaching 25% means making an open offer to buy shares from the other owners.</li>
      <li><b>Pledge</b>: shares given to a lender as security for a loan. If the loan isn’t repaid, the lender can sell them (it “invokes” the pledge),
        so a large pledge can mean forced selling later.</li>
      <li><b>Bulk deal</b>: one client buying or selling more than 0.5% of a company’s shares in a day, in the normal market.
        <b> Block deal</b>: one large trade, Rs 10 crore or more, agreed in a separate 15-minute window. NSE publishes both lists after each trading day.</li>
      <li><b>Refresh all</b> asks NSE for each company in turn, one request a second, and skips lists read in the last 6 hours.
        A company’s Events &amp; disclosures page reads the same lists.</li>
      <li>Promoters may buy for many reasons (to raise their stake, use spare cash, signal confidence) and sell for many too (taxes, loans, other businesses).
        These lists show what they did; they are not a forecast.</li>
    </ul>
  </details>
}
