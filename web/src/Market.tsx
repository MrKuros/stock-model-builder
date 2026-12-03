import { useEffect } from 'react'
import { PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, fmt, money, postJson, px, signed, type Eod, type ModelSummary } from './lib'
import { useCached, when } from './Risk'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

/** One share in a list (backend/market.py lists): change_pct and delivery fractions, turnover Rs crore. */
interface Row {
  symbol: string; series: string; close: number | null; prev_close: number | null; change_pct: number | null
  turnover: number | null; delivery: number | null; high52?: number; low52?: number; high52_on?: string | null; low52_on?: string | null
}
interface Near { count: number; rows: Row[] }
interface Today {
  error: string | null; date: string; source: string; high_low_source: string; etf_source: string; note: string | null
  breadth: { advances: number; declines: number; unchanged: number; total: number }
  gainers: Row[]; losers: Row[]; turnover: Row[]; delivery: Row[]; near_high: Near | null; near_low: Near | null
  floors: { move: number; delivery: number }; near: number; top: number
}

const quote = (s: string) => `https://www.nseindia.in/get-quotes/equity?symbol=${encodeURIComponent(s)}`
/** A library row's NSE symbol: the one it was added by, else its Yahoo ticker's (TCS.NS); a BSE code is no NSE symbol. */
export const nseSymbol = (m: Pick<ModelSummary, 'symbol' | 'ticker'>) =>
  m.symbol && !/^\d+$/.test(m.symbol) ? m.symbol.toUpperCase() : m.ticker?.toUpperCase().endsWith('.NS') ? m.ticker.slice(0, -3).toUpperCase() : null

type EodReply = { error: string | null; date: string | null; source: string | null; rows: Record<string, Omit<Eod, 'source'>> }
const asked = new Map<string, { at: number; p: Promise<EodReply> }>()
/** The library rows with NSE's official close, delivery % and turnover on the last trading day: one request for the
 * whole library, one published file behind it (server market_eod). Asked again after 30 minutes or for new symbols;
 * null when there's nothing to add (no NSE symbols, or NSE didn't answer). */
export async function withEod(ms: ModelSummary[]): Promise<ModelSummary[] | null> {
  const syms = [...new Set(ms.map(nseSymbol).filter((s): s is string => !!s))].sort()
  if (!syms.length) return null
  const key = syms.join(','), seen = asked.get(key)
  if (!seen || Date.now() - seen.at > 30 * 60e3)
    asked.set(key, { at: Date.now(), p: api<EodReply>('/api/market/eod', postJson({ symbols: syms })).catch(e => ({ error: (e as Error).message, date: null, source: null, rows: {} })) })
  const r = await asked.get(key)!.p
  if (r.error || !r.source) { asked.delete(key); return null }
  return ms.map(m => { const e = r.rows[nseSymbol(m) ?? '']; return e ? { ...m, eod: { ...e, source: r.source! } } : m })
}

/** Market today (Library): the whole NSE cash market on the last trading day, from NSE's published daily files. */
export default function Market({ models }: { models: ModelSummary[] | null }) {
  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [])
  const d = useCached<Today>('market today', () => api<Today>('/api/market/today', postJson({})))
  const ok = d && !d.error ? d : null
  const lib = new Map((models ?? []).map(m => [nseSymbol(m), slugOf(m.id)] as const))
  const b = ok?.breadth
  const sections: [string, string, Row[], string, number?][] = ok ? [
    ['gainers', 'Top gainers', ok.gainers, `The biggest rises in price over the day before, among shares that traded at least Rs ${ok.floors.move} crore.`],
    ['losers', 'Top losers', ok.losers, `The biggest falls, with the same Rs ${ok.floors.move} crore floor.`],
    ['turnover', 'Most traded', ok.turnover, 'The highest turnover: the value of all shares bought and sold that day.'],
    ['delivery', 'Highest delivery %', ok.delivery, `Shares where most of what traded was taken for delivery, among shares that traded at least Rs ${ok.floors.delivery} crore.`],
    ...ok.near_high ? [['high', 'Near 52-week high', ok.near_high.rows, `Closed at, above or within ${fmt(ok.near, 'pct')} of the highest price of the past year. Most traded first.`, ok.near_high.count] as [string, string, Row[], string, number]] : [],
    ...ok.near_low ? [['low', 'Near 52-week low', ok.near_low.rows, `Closed at, below or within ${fmt(ok.near, 'pct')} of the lowest price of the past year. Most traded first.`, ok.near_low.count] as [string, string, Row[], string, number]] : [],
  ] : []
  return <main id="main" className="page mkt-day" tabIndex={-1}>
    <PageHead label="Library" title="Market today"
      purpose={<>Every share on NSE’s main board on the last trading day: what rose and fell most, what traded most, where buyers took delivery, and what is near its 52-week high or low.
        Shares in your library link to their model.</>}
      loading={!d} answer={b && ok && <>On {when(ok.date)}, {b.advances.toLocaleString('en-IN')} shares rose, {b.declines.toLocaleString('en-IN')} fell
        and {b.unchanged.toLocaleString('en-IN')} closed unchanged.</>} />
    {d?.error && <Notice kind="error" alert>Couldn’t read NSE’s daily file: {d.error}</Notice>}
    {ok?.note && <Notice kind="warn">{ok.note}</Notice>}
    <Explain />
    {ok && <>
      <nav className="ix-jump" aria-label="Lists">
        {sections.map(([k, label, , , n]) => <a key={k} className="chip-b" href={`#mk-${k}`}>{label}{n != null && <span className="cnt">{n}</span>}</a>)}
      </nav>
      {sections.map(([k, label, rows, note, n]) => <List key={k} id={k} label={label} note={note} rows={rows} count={n} lib={lib} near={k === 'high' ? 'high' : k === 'low' ? 'low' : null} />)}
      <p className="small-note">From NSE’s <a href={ok.source} target="_blank" rel="noreferrer">full bhavcopy of {when(ok.date)}</a> and
        its <a href={ok.high_low_source} target="_blank" rel="noreferrer">52-week high and low file</a>, published each trading day after the close.
        Main-board shares only (series EQ and BE); exchange-traded funds (from <a href={ok.etf_source} target="_blank" rel="noreferrer">NSE’s ETF list</a>) and rights entitlements are left out.</p>
    </>}
  </main>
}

function Explain() {
  return <details className="fold" open>
    <summary>What these numbers mean</summary>
    <ul className="small ix-explain">
      <li><b>Close</b>: NSE’s official closing price, the average price of the last half hour of trading. It can differ a little from the last traded price.</li>
      <li><b>Change</b>: the close against the day before’s close.</li>
      <li><b>Turnover</b>: the value of all shares traded that day, in Rs crore (1 crore = 10 million).</li>
      <li><b>Delivery %</b>: the share of traded shares actually delivered to the buyer, not bought and sold again the same day.
        A high delivery % means more buyers are keeping the shares rather than trading within the day.
        BE-series shares must always be delivered, so NSE shows no figure for them.</li>
      <li><b>52-week high and low</b>: the highest and lowest prices of the past year, adjusted by NSE for bonus issues, splits and rights.</li>
      <li>Small, thinly traded shares can jump on a few trades, so gainers, losers and delivery count only shares above a turnover floor.</li>
    </ul>
  </details>
}

function List({ id, label, note, rows, count, lib, near }: { id: string; label: string; note: string; rows: Row[]; count?: number; lib: Map<string | null, string>; near: 'high' | 'low' | null }) {
  return <section className="blk" aria-labelledby={`mk-${id}`}>
    <h2 id={`mk-${id}`}>{label}{count != null && <span className="small muted"> · {count.toLocaleString('en-IN')} shares{count > rows.length ? `, top ${rows.length} shown` : ''}</span>}</h2>
    <p className="small muted">{note}</p>
    {!rows.length ? <p className="small muted">None today.</p> : <TableWrap label={label} units="Rs; turnover Rs crore">
      <table className="deal-table ix-table">
        <thead><tr><th scope="col" className="txt">Symbol</th><th scope="col">Close</th><th scope="col">Change</th><th scope="col">Turnover</th>
          <th scope="col">Delivery %</th>{near && <th scope="col">52-week {near}</th>}<th scope="col" className="txt">Your library</th></tr></thead>
        <tbody>{rows.map(r => {
          const slug = lib.get(r.symbol)
          return <tr key={`${r.symbol}-${r.series}`}>
            <th scope="row" className="txt"><a href={quote(r.symbol)} target="_blank" rel="noreferrer" title={`${r.symbol} on NSE`}>{r.symbol}</a>
              {r.series !== 'EQ' && <span className="small muted"> {r.series}</span>}</th>
            <td>{r.close == null ? '–' : px(r.close)}</td>
            <td className={r.change_pct != null && r.change_pct <= -0.0005 ? 'bad' : undefined}>{signed(r.change_pct, 'pct')}</td>
            <td>{r.turnover == null ? '–' : money(r.turnover)}</td>
            <td>{r.delivery == null ? '–' : fmt(r.delivery, 'pct')}</td>
            {near && <td>{(near === 'high' ? r.high52 : r.low52) == null ? '–' : px((near === 'high' ? r.high52 : r.low52)!)}</td>}
            <td className="txt">{slug ? <a href={pathOf(slug, 'summary')}>Open model</a>
              : <a href={`/add?symbol=${encodeURIComponent(r.symbol)}`} aria-label={`Add ${r.symbol} to your library`}>Add to library</a>}</td>
          </tr>
        })}</tbody>
      </table>
    </TableWrap>}
  </section>
}
