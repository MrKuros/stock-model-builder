import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { useHref } from './route'
import { dealsOf } from './Deals'
import { CreditRatings } from './Ratings'
import {
  api, clock, dec2, postJson, rs,
  type ActionItem, type CompanyEvents, type EventList, type HoldingChange, type ModelDoc, type Parsed,
} from './lib'

const SYMBOL = /^[A-Z0-9&-]{1,20}$/
const FIRST = 15 // rows shown before "Show all"

/** The company's NSE symbol: the one it was added by, else Market risk's Yahoo ticker (TCS.NS); '' when neither. */
export function nseSymbol(doc: ModelDoc): string {
  const s = doc.company.source
  if (s?.exchange === 'NSE' && s.symbol && SYMBOL.test(s.symbol)) return s.symbol
  const t = dealsOf(doc).market.symbol
  return t && /^[A-Z0-9&-]{1,20}\.NS$/.test(t) ? t.slice(0, -3) : ''
}

/** "14 Oct 2026" from an ISO date (read as a local day, never shifted by the time zone). */
const day = (iso: string | null | undefined) => iso
  ? new Date(iso.length === 10 ? `${iso}T00:00` : iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '–'
const num = (v: number | null | undefined) => (v == null ? '–' : Number.isInteger(v) ? v.toLocaleString('en-IN') : dec2(v))
const shares = (v: number | null | undefined) => (v == null ? '–' : Math.round(v).toLocaleString('en-IN'))
const share = (v: number | null | undefined) => (v == null ? '' : `${v.toFixed(2)}%`)
/** Rs crore from rupees: whole crore from 100 up, two decimals below. */
const crore = (v: number | null | undefined) => (v == null ? '–' : rs(v / 1e7))

/** What one corporate action amounts to, in the words NSE's text gave it. */
function amountOf(i: ActionItem): string {
  switch (i.type) {
    case 'dividend': return i.amount != null ? `Rs ${num(i.amount)} a share` : i.pct != null ? `${num(i.pct)}% of face value` : '–'
    case 'bonus': return `${i.ratio} (new : held)`
    case 'split': return `Face value Rs ${num(i.from_fv)} → Rs ${num(i.to_fv)}`
    case 'rights': return `${i.ratio}${i.price != null ? ` at ${i.premium ? 'a premium of ' : ''}Rs ${num(i.price)}` : ''}`
    case 'buyback': return i.price != null ? `at Rs ${num(i.price)}` : '–'
    default: return '–'
  }
}

function useShowAll(n: number): [number, ReactNode] {
  const [all, setAll] = useState(false)
  return [all ? n : FIRST, n > FIRST && <p className="ev-more"><button type="button" className="link" onClick={() => setAll(x => !x)}>
    {all ? `Show the first ${FIRST}` : `Show all ${n}`}</button></p>]
}

/** NSE refused or didn't answer this list: said once, the other lists stay. A list the shared site doesn't read in
 * full: what it shows instead, and where to read the rest on the exchange. */
const Refused = ({ list }: { list: EventList<unknown> }) => <>
  {list.note && <Notice kind="info" title="Read the full list on the exchange">{list.note}{list.links?.length ? <p className="ev-links">
    {list.links.map(l => <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a>)}</p> : null}</Notice>}
  {list.error && <Notice kind="warn" title="The exchange didn’t answer; try again later.">{list.error}</Notice>}
</>

/** Monitor · Events & disclosures: NSE's corporate actions, board meetings, announcements, insider trades and SAST
 * disclosures for the company's symbol (POST /api/company/events, backend/events.py). Every row links to its filing or
 * keeps NSE's own text. */
export function EventsPage({ parsed, doc }: { parsed: Parsed; doc: ModelDoc }) {
  const href = useHref()
  const own = nseSymbol(doc)
  const [sym, setSym] = useState(own)
  const [typed, setTyped] = useState(own)
  const [data, setData] = useState<CompanyEvents | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tries, setTries] = useState(0) // Try again after a failure, same symbol
  const since = doc.reviewed_at
  useEffect(() => {
    if (!sym) return
    const ctl = new AbortController()
    setBusy(true); setError(null); setData(null)
    api<CompanyEvents>('/api/company/events', postJson({ symbol: sym, since, name: parsed.company.name }, ctl.signal))
      .then(setData)
      .catch(e => { if (!ctl.signal.aborted) setError((e as Error).message) })
      .finally(() => { if (!ctl.signal.aborted) setBusy(false) })
    return () => ctl.abort()
  }, [sym, since, tries, parsed.company.name])

  const bad = typed.trim() !== '' && !SYMBOL.test(typed.trim().toUpperCase())
  const form = <form className="ev-sym" onSubmit={e => { e.preventDefault(); const s = typed.trim().toUpperCase(); if (SYMBOL.test(s)) { setSym(s); setTries(t => t + 1) } }}>
    <div className="field"><label htmlFor="ev-sym" className="field-l">NSE symbol</label>
      <span className="field-box"><input id="ev-sym" className="field-in text" value={typed} maxLength={20} autoComplete="off" placeholder="e.g. TCS"
        aria-invalid={bad || undefined} aria-describedby={[bad ? 'ev-sym-bad' : '', own ? '' : 'ev-sym-h'].filter(Boolean).join(' ') || undefined} onChange={e => setTyped(e.target.value)} /></span>
      {bad && <p className="field-msg" id="ev-sym-bad" role="alert">A symbol has only letters, digits, &amp; and -, such as TCS or M&amp;M.</p>}</div>
    <button type="submit" className={sym ? 'btn' : 'primary'} disabled={busy || bad || !typed.trim() || (typed.trim().toUpperCase() === sym && !!data)}>{busy ? 'Reading NSE…' : error && typed.trim().toUpperCase() === sym ? 'Try again' : 'Load'}</button>
    {!own && <p className="field-hint" id="ev-sym-h">Added from an upload: type its NSE symbol.</p>}
  </form>

  return <>
    <PageHead page="events" loading={busy}
      answer={error ? <>{error}</> : data ? <Answer data={data} /> : !sym ? <>No NSE symbol yet: type it below.</> : null} />
    {form}
    {!sym && <EmptyState title="Type the company’s NSE symbol to read its filings.">
      Dividends, bonuses and splits back to 2005, board meetings, announcements, and insider and substantial-shareholder trades, all from NSE.
    </EmptyState>}
    {error && <Notice kind="error" title="NSE didn’t answer; try again later.">{error}</Notice>}
    {data && <>
      <Actions list={data.actions} />
      <Meetings list={data.meetings} />
      <Announcements list={data.announcements} since={data.since} />
      <CreditRatings symbol={data.symbol} name={parsed.company.name} />
      <Insider data={data} />
      {data.site_api ? <p className="small muted">Source: NSE’s corporate filings for {data.symbol}{data.actions.at ? `, read ${clock(data.actions.at)}` : ''}.
        Lists are kept for six hours; when NSE doesn’t answer, the last copy read is shown.</p>
        : <p className="small muted">Source: NSE’s and BSE’s published feeds{data.announcements.at ? `, read ${clock(data.announcements.at)}` : ''}, kept
          for 15 minutes. Each row links to its filing.</p>}
    </>}
    <Next lead={<>Results against the forecast next; the documents behind the model are on <a href={href('documents')}>Documents</a>.</>}>
      <a className="btn" href={href('tracking')}>Results tracking</a></Next>
  </>
}

/** The answer line: what is coming, what is new since the review, and promoters' net buying or selling. */
function Answer({ data }: { data: CompanyEvents }) {
  const act = data.actions.rows.find(r => r.upcoming && r.items.length)
  const bm = data.meetings.rows.find(r => r.upcoming)
  const fresh = data.announcements.rows.filter(r => r.new).length
  const s = data.insider.summary
  const parts: string[] = []
  if (act) parts.push(`${act.items[0].label}${act.items[0].type === 'dividend' ? ` ${amountOf(act.items[0])}` : ''}, ex-date ${day(act.ex_date)}`)
  if (bm) parts.push(`board meeting ${day(bm.date)} (${bm.purpose})`)
  if (!act && !bm && !data.actions.error && !data.meetings.error && !data.actions.note && !data.meetings.note) parts.push('No corporate action or board meeting announced ahead')
  if (data.since) parts.push(`${fresh || 'no'} announcement${fresh === 1 ? '' : 's'} since your review`)
  if (!data.site_api) parts.push(`${data.announcements.rows.length || 'no'} announcement${data.announcements.rows.length === 1 ? '' : 's'} in the exchanges’ latest feeds`)
  if (!data.insider.error && !data.insider.note) parts.push(s.trades ? `promoters ${s.net >= 0 ? 'bought' : 'sold'} a net Rs ${crore(Math.abs(s.net))} crore in the last 12 months`
    : 'no promoter buying or selling filed in the last 12 months')
  if (!parts.length) return <>The exchange didn’t answer; each list below says what is missing. Try again in a few minutes.</>
  const text = parts.join('; ')
  return <>{text.charAt(0).toUpperCase() + text.slice(1)}.</>
}

function Actions({ list }: { list: CompanyEvents['actions'] }) {
  const href = useHref()
  const [n, more] = useShowAll(list.rows.length)
  const up = list.rows.filter(r => r.upcoming).length
  return <section className="blk" aria-labelledby="ev-ca-h" id="actions">
    <h2 id="ev-ca-h">Corporate actions</h2>
    <Refused list={list} />
    {!list.rows.length ? !list.error && <p className="small muted">{list.note ? 'None going ex today.' : 'NSE lists no corporate action for this symbol since 2005.'}</p> : <>
      <TableWrap label="Corporate actions" units={`${up ? `${up} upcoming, then ` : ''}newest first, back to 2005 · Rs a share`}>
        <table className="deal-table ev-table">
          <thead><tr><th scope="col" className="t">Ex-date</th><th scope="col" className="t">Record date</th><th scope="col" className="t">Action</th>
            <th scope="col" className="t">Amount or ratio</th><th scope="col" className="t">As filed</th></tr></thead>
          <tbody>{list.rows.slice(0, n).map((r, i) => <tr key={i} className={r.upcoming ? 'up' : undefined}>
            <th scope="row" className="t">{day(r.ex_date)}{r.upcoming && <> <span className="ev-tag">Upcoming</span></>}</th>
            <td className="t">{r.record_date ? day(r.record_date) : r.book_closure ? <span className="small">Book closure {day(r.book_closure[0])} to {day(r.book_closure[1])}</span> : '–'}</td>
            <td className="t">{r.items.length ? r.items.map((x, j) => <div key={j}>{x.label}</div>) : <span className="muted">Not read: see the text as filed</span>}</td>
            <td className="t">{r.items.map((x, j) => <div key={j}>{amountOf(x)}</div>)}</td>
            <td className="t src">{r.text || '–'}{r.source === 'BSE' && <div className="small">{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">BSE</a> : 'BSE'}</div>}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>{more}
      <p className="small muted">Read by rules from the exchange’s text, shown beside it.</p>
      <details className="fold"><summary>Why a dividend in % stays in %</summary>
        <p className="small muted">NSE’s row carries today’s face value, not the one the dividend was paid on, so a percentage can’t be turned into rupees here.
          <a href={href('dividends', 'declared')}> Dividends</a> converts it at the face value of its day.</p></details></>}
  </section>
}

function Meetings({ list }: { list: CompanyEvents['meetings'] }) {
  const [n, more] = useShowAll(list.rows.length)
  return <section className="blk" aria-labelledby="ev-bm-h" id="meetings">
    <h2 id="ev-bm-h">Board meetings</h2>
    <Refused list={list} />
    {!list.rows.length ? !list.error && !list.note && <p className="small muted">No board meeting intimated in the last two years.</p> : <>
      <TableWrap label="Board meetings" units="upcoming first, then the last two years">
        <table className="deal-table ev-table">
          <thead><tr><th scope="col" className="t">Date</th><th scope="col" className="t">Purpose</th><th scope="col" className="t">Details</th><th scope="col" className="t">Intimation</th></tr></thead>
          <tbody>{list.rows.slice(0, n).map(r => <tr key={r.date} className={r.upcoming ? 'up' : undefined}>
            <th scope="row" className="t">{day(r.date)}{r.upcoming && <> <span className="ev-tag">Upcoming</span></>}</th>
            <td className="t">{r.purpose}</td>
            <td className="t src">{r.detail || '–'}</td>
            <td className="t">{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">Filing</a> : '–'}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>{more}</>}
  </section>
}

function Announcements({ list, since }: { list: CompanyEvents['announcements']; since: string | null }) {
  const [cat, setCat] = useState('')
  const [onlyNew, setOnlyNew] = useState(false)
  const cats = useMemo(() => {
    const c = new Map<string, number>()
    for (const r of list.rows) c.set(r.category, (c.get(r.category) ?? 0) + 1)
    return [...c].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }, [list.rows])
  const fresh = list.rows.filter(r => r.new).length
  const rows = list.rows.filter(r => (!cat || r.category === cat) && (!onlyNew || r.new))
  const [n, more] = useShowAll(rows.length)
  return <section className="blk" aria-labelledby="ev-an-h" id="announcements">
    <h2 id="ev-an-h">Announcements</h2>
    <Refused list={list} />
    {!list.rows.length ? !list.error && <p className="small muted">{list.note ? 'None in the latest feeds.' : 'No announcements in the last two years.'}</p> : <>
      <div className="ev-filter">
        <label htmlFor="ev-cat">Category <select id="ev-cat" className="sel" value={cat} onChange={e => setCat(e.target.value)}>
          <option value="">All ({list.rows.length})</option>
          {cats.map(([c, k]) => <option key={c} value={c}>{c} ({k})</option>)}
        </select></label>
        {since && <label><input type="checkbox" checked={onlyNew} onChange={e => setOnlyNew(e.target.checked)} /> Only new since your review
          ({fresh}, after {day(since)})</label>}
      </div>
      {!rows.length ? <p className="small muted">None match.</p> : <>
        <TableWrap label="Announcements" units={list.note ? "newest first, from the latest feeds" : "newest first, the last two years"}>
          <table className="deal-table ev-table">
            <thead><tr><th scope="col" className="t">Date</th><th scope="col" className="t">Category</th><th scope="col" className="t">Subject</th><th scope="col" className="t">Filing</th></tr></thead>
            <tbody>{rows.slice(0, n).map((r, i) => <tr key={i} className={r.new ? 'up' : undefined}>
              <th scope="row" className="t">{day(r.date)}{r.new && <> <span className="ev-tag">New since your review</span></>}</th>
              <td className="t">{r.category}</td>
              <td className="t src">{r.subject || '–'}</td>
              <td className="t">{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.source} {/\.pdf$/i.test(r.url) ? 'PDF' : 'filing'}</a> : r.source}</td>
            </tr>)}</tbody>
          </table>
        </TableWrap>{more}</>}</>}
  </section>
}

/** Shares held before and after, with the % of capital under each. */
const Holding = ({ r }: { r: HoldingChange }) => <>
  <td>{shares(r.before)}{r.before_pct != null && <div className="small">{share(r.before_pct)}</div>}</td>
  <td>{shares(r.after)}{r.after_pct != null && <div className="small">{share(r.after_pct)}</div>}</td>
</>
const traded = (r: HoldingChange) => r.from && r.to && r.from !== r.to ? `${day(r.from)} to ${day(r.to)}` : day(r.to ?? r.from ?? r.reported)

function Insider({ data }: { data: CompanyEvents }) {
  const pit = data.insider, sast = data.sast, s = pit.summary
  const [n, more] = useShowAll(pit.rows.length)
  const [m, moreSast] = useShowAll(sast.rows.length)
  return <section className="blk" aria-labelledby="ev-in-h" id="insider">
    <h2 id="ev-in-h">Insider trades and substantial acquisitions</h2>
    {!pit.error && !pit.note && <div className="card ev-sum" role="group" aria-label="Promoter trades, last 12 months">
      <p className="kpi"><span className="label">Promoters, net</span><b className="sm">{s.trades ? `${s.net >= 0 ? 'Bought' : 'Sold'} Rs ${crore(Math.abs(s.net))} cr` : 'None'}</b>
        <span className="small">since {day(s.since)}</span></p>
      <p className="kpi"><span className="label">Bought</span><b className="sm">{s.bought ? `Rs ${crore(s.bought)} cr` : '–'}</b><span className="small">by value filed</span></p>
      <p className="kpi"><span className="label">Sold</span><b className="sm">{s.sold ? `Rs ${crore(s.sold)} cr` : '–'}</b><span className="small">by value filed</span></p>
      <p className="kpi"><span className="label">Trades</span><b className="sm">{s.trades}</b><span className="small">net {s.shares_net >= 0 ? '+' : '−'}{shares(Math.abs(s.shares_net))} shares</span></p>
    </div>}
    <h3>Insider trades (SEBI PIT)</h3>
    <Refused list={pit} />
    {!pit.rows.length ? !pit.error && !pit.note && <p className="small muted">No insider trades filed in the last two years.</p> : <>
      <TableWrap label="Insider trades" units="newest first, the last two years · value in Rs crore">
        <table className="deal-table ev-table">
          <thead><tr><th scope="col" className="t">Traded</th><th scope="col" className="t">Person</th><th scope="col" className="t">Category</th><th scope="col" className="t">Type</th>
            <th scope="col">Shares</th><th scope="col">Value</th><th scope="col">Held before</th><th scope="col">Held after</th><th scope="col" className="t">Mode</th><th scope="col" className="t">Filing</th></tr></thead>
          <tbody>{pit.rows.slice(0, n).map((r, i) => <tr key={i}>
            <th scope="row" className="t">{traded(r)}</th>
            <td className="t">{r.person || '–'}</td>
            <td className="t">{r.category ?? '–'}</td>
            <td className="t">{r.type ?? '–'}</td>
            <td>{shares(r.quantity)}</td>
            <td>{crore(r.value)}</td>
            <Holding r={r} />
            <td className="t">{r.mode ?? '–'}</td>
            <td className="t">{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">XBRL</a> : '–'}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>{more}</>}
    <h3>Substantial acquisitions (SAST Reg 29)</h3>
    <Refused list={sast} />
    {!sast.rows.length ? !sast.error && !sast.note && <p className="small muted">No Regulation 29 disclosures filed.</p> : <>
      <TableWrap label="Substantial acquisitions" units="newest first · held before = held after less the change filed">
        <table className="deal-table ev-table">
          <thead><tr><th scope="col" className="t">Traded</th><th scope="col" className="t">Acquirer or seller</th><th scope="col" className="t">Category</th><th scope="col" className="t">Type</th>
            <th scope="col">Shares</th><th scope="col">% of capital</th><th scope="col">Held before</th><th scope="col">Held after</th><th scope="col" className="t">Mode</th><th scope="col" className="t">Filing</th></tr></thead>
          <tbody>{sast.rows.slice(0, m).map((r, i) => <tr key={i}>
            <th scope="row" className="t">{traded(r)}</th>
            <td className="t">{r.person || '–'}</td>
            <td className="t">{r.promoter ? 'Promoter' : 'Not a promoter'}{r.regulation ? <div className="small">{r.regulation}</div> : null}</td>
            <td className="t">{r.type ?? '–'}</td>
            <td>{shares(r.quantity)}</td>
            <td>{r.pct != null ? share(r.pct) : '–'}</td>
            <Holding r={r} />
            <td className="t">{r.mode ?? '–'}</td>
            <td className="t">{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">Filing</a> : '–'}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>{moreSast}</>}
    <p className="small muted">Promoter net: promoter-group buys less sells in insider-trade (PIT) filings, by trade date; pledges and transfers left out; values as filed.</p>
  </section>
}
