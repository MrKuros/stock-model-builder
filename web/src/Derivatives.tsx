import { pathOf } from './route'
import { api, postJson, px, signed } from './lib'
import { useCached, when } from './Risk'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

/** One underlying's futures and options readings (backend/derivatives.py summary): percentages are fractions, OI in shares. */
export interface FoSummary {
  symbol: string; index: boolean; underlying: number | null; banned: boolean; expiries: string[]
  future: { expiry: string; days: number; price: number | null; prev_close: number | null; lot: number | null; change_pct: number | null
    basis: number | null; basis_pct: number | null; annualised: number | null } | null
  futures_oi: number | null; futures_oi_change: number | null; oi_change_pct: number | null
  reading: { key: string; label: string; text: string } | null
  options: { expiry: string; days: number; call_oi: number; put_oi: number; pcr: number | null; max_pain: number | null
    call_wall: { strike: number; oi: number } | null; put_wall: { strike: number; oi: number } | null } | null
}
interface Ban { date: string | null; symbols: string[]; source: string; error: string | null }
interface Reply { error: string | null; date?: string; source?: string; ban?: Ban }
type CompanyReply = Reply & { symbol: string; fo?: boolean; summary?: FoSummary | null }
type LibraryReply = Reply & { rows?: FoSummary[]; not_fo?: string[]; indices?: FoSummary[] }

/** A count of shares in Indian units: 2.21 crore, 4.5 lakh. */
const qty = (v: number | null | undefined) => v == null ? '–' : Math.abs(v) >= 1e7 ? `${(v / 1e7).toFixed(2)} crore`
  : Math.abs(v) >= 1e5 ? `${(v / 1e5).toFixed(2)} lakh` : Math.round(v).toLocaleString('en-IN')
const strike = (v: number | null | undefined) => v == null ? '–' : v.toLocaleString('en-IN', { maximumFractionDigits: 2 })
const short = (d: string) => when(d).slice(0, -5) // 29 Dec 2026 -> 29 Dec
const pcr = (v: number | null | undefined) => v == null ? '–' : v.toFixed(2)

function Source({ r }: { r: Reply }) {
  return <p className="small-note">From NSE’s <a href={r.source} target="_blank" rel="noreferrer">F&amp;O bhavcopy of {when(r.date!)}</a> (every future and
    option, published each trading day after the close) and its <a href={r.ban!.source} target="_blank" rel="noreferrer">ban list</a>
    {r.ban!.date && <> for {when(r.ban!.date)}</>}. Open interest is counted in shares, as NSE’s file gives it.
    {r.ban!.error && <> The ban list couldn’t be read: {r.ban!.error}</>}</p>
}

/** What the readings mean, in plain words: shown under both views. */
function Explain() {
  return <details className="fold">
    <summary>What these readings mean</summary>
    <ul className="small ix-explain">
      <li><b>Future</b>: a contract to buy or sell the share (or index) on a set day, the <b>expiry</b>. The near future is the one that expires first.</li>
      <li><b>Basis</b>: the near future’s price against the share price. Above it is a <b>premium</b>, below a <b>discount</b>.
        Annualised spreads that gap over the days left, as a yearly rate: usually close to the cost of borrowing money. A discount can mean heavy selling in futures.</li>
      <li><b>Open interest (OI)</b>: contracts still open, not yet closed or expired. A rise means new positions; a fall means people are closing theirs.</li>
      <li><b>Reading</b>: the near future’s price change against the change in open interest, for one day.
        Price up and OI up: <b>long build-up</b> (new buyers). Price down and OI up: <b>short build-up</b> (new sellers).
        Price up and OI down: <b>short covering</b> (sellers closing). Price down and OI down: <b>long unwinding</b> (buyers closing). A one-day reading, not a forecast.</li>
      <li><b>Put-call ratio (PCR)</b>: open put options over open call options on the nearest expiry. A put gains when the price falls, a call when it rises.
        Above 1 means more puts are open than calls.</li>
      <li><b>Max pain</b>: the strike price at which option buyers, all together, would get the least if the price ended there at expiry.</li>
      <li><b>Highest call OI and put OI strikes</b>: the strikes with the most open calls and puts. Traders often read them as a ceiling (resistance) and a
        floor (support). This is a rough reading only.</li>
      <li><b>F&amp;O ban</b>: when open positions in a share pass 95% of the limit NSE allows, it goes into a ban. Traders may then only close positions, not open new ones.</li>
    </ul>
  </details>
}

/** Price & market risk · Futures & options: a company's F&O readings, or a plain line that it isn't in F&O. */
export function FoCompany({ symbol }: { symbol: string }) {
  const r = useCached<CompanyReply>(`fo ${symbol}`, () => api<CompanyReply>('/api/derivatives/company', postJson({ symbol })))
  const s = r?.summary, f = s?.future, o = s?.options
  return <section className="blk" aria-labelledby="rk-fo-h">
    <h2 id="rk-fo-h">Futures &amp; options (F&amp;O){r?.date && <span className="small muted"> · {when(r.date)}</span>}</h2>
    {!r ? <p className="small muted" role="status">Reading NSE’s F&amp;O file…</p>
      : r.error ? <Notice kind="error">Couldn’t read NSE’s F&amp;O file: {r.error}</Notice>
      : !s ? <p className="small">{symbol} is not in NSE’s futures and options (F&amp;O) segment: no futures or options trade on it, so there are no F&amp;O readings.</p>
      : <>
        {s.banned && <Notice kind="warn" title={`${symbol} is in the F&O ban period`}>Its open positions passed 95% of the limit NSE allows. Until they fall,
          traders may only close futures and options positions in it, not open new ones.</Notice>}
        {s.reading && <p><b>{s.reading.label}.</b> {s.reading.text} <span className="small muted">A one-day reading, not a forecast.</span></p>}
        <TableWrap className="narrow" label="Futures and options readings" units="Rs; open interest in shares">
          <table className="deal-table kv"><tbody>
            {f && <>
              <tr><th scope="row">Near future <span className="small muted">{short(f.expiry)}, {f.days} days left</span></th><td>{f.price == null ? '–' : px(f.price)}
                <span className="small muted"> {signed(f.change_pct, 'pct')} on the day</span></td></tr>
              <tr><th scope="row">Share price</th><td>{s.underlying == null ? '–' : px(s.underlying)}</td></tr>
              <tr><th scope="row">{f.basis == null || f.basis >= 0 ? 'Premium' : 'Discount'} to the share price</th>
                <td>{f.basis == null ? '–' : `Rs ${px(f.basis)}`} <span className="small muted">({signed(f.basis_pct, 'pct')}; {signed(f.annualised, 'pct')} a year)</span></td></tr>
              <tr><th scope="row">Futures OI, all months</th><td>{qty(s.futures_oi)}
                <span className="small muted"> {(s.futures_oi_change ?? 0) >= 0 ? '+' : '−'}{qty(Math.abs(s.futures_oi_change ?? 0))} ({signed(s.oi_change_pct, 'pct')})</span></td></tr>
              {f.lot != null && <tr><th scope="row">Lot size <span className="small muted">shares a contract</span></th><td>{f.lot.toLocaleString('en-IN')}</td></tr>}
            </>}
            {o && <>
              <tr><th scope="row">Put-call ratio <span className="small muted">options of {short(o.expiry)}</span></th><td>{pcr(o.pcr)}
                <span className="small muted"> ({qty(o.put_oi)} puts, {qty(o.call_oi)} calls)</span></td></tr>
              <tr><th scope="row">Max pain</th><td>{strike(o.max_pain)}</td></tr>
              <tr><th scope="row">Highest call OI <span className="small muted">(often read as a ceiling)</span></th>
                <td>{strike(o.call_wall?.strike)}{o.call_wall && <span className="small muted"> ({qty(o.call_wall.oi)})</span>}</td></tr>
              <tr><th scope="row">Highest put OI <span className="small muted">(often read as a floor)</span></th>
                <td>{strike(o.put_wall?.strike)}{o.put_wall && <span className="small muted"> ({qty(o.put_wall.oi)})</span>}</td></tr>
            </>}
            <tr><th scope="row">Expiries open</th><td className="txt">{s.expiries.map(short).join(', ')}</td></tr>
          </tbody></table>
        </TableWrap>
      </>}
    {r && !r.error && <><Explain /><Source r={r} /></>}
  </section>
}

/** Market today · Futures & options: the index futures, the library's F&O companies and NSE's ban list. */
export function FoLibrary({ lib }: { lib: Map<string | null, string> }) {
  const syms = [...lib.keys()].filter((s): s is string => !!s).sort()
  const r = useCached<LibraryReply>(`fo library ${syms.join(',')}`, () => api<LibraryReply>('/api/derivatives/library', postJson({ symbols: syms })))
  const ok = r && !r.error ? r : null
  return <section className="blk" aria-labelledby="mk-fo">
    <h2 id="mk-fo">Futures &amp; options{ok?.date && <span className="small muted"> · {when(ok.date)}</span>}</h2>
    <p className="small muted">How the index futures and your library’s F&amp;O companies traded in NSE’s futures and options segment, and which shares are in the F&amp;O ban.</p>
    {!r ? <p className="small muted" role="status">Reading NSE’s F&amp;O file…</p>
      : r.error ? <Notice kind="error">Couldn’t read NSE’s F&amp;O file: {r.error}</Notice>
      : ok && <>
        <FoTable label="Index futures" rows={ok.indices ?? []} lib={lib} />
        {syms.length ? <FoTable label="Your library’s F&O companies" rows={ok.rows ?? []} lib={lib}
          empty="None of your library’s companies trade in F&O." /> : <p className="small muted">Add companies to your library to see their F&amp;O readings here.</p>}
        {!!ok.not_fo?.length && <p className="small muted">Not in F&amp;O: {ok.not_fo.join(', ')}.</p>}
        <h3 className="rk-h3">In the F&amp;O ban{ok.ban?.date && <span className="small muted"> · for {when(ok.ban.date)}</span>}</h3>
        <p className="small">{ok.ban?.error ? `NSE’s ban list couldn’t be read: ${ok.ban.error}` : ok.ban?.symbols.length
          ? ok.ban.symbols.map((s, i) => <span key={s}>{i ? ', ' : ''}{lib.get(s) ? <a href={pathOf(lib.get(s)!, 'market', '', null, 'rk-fo-h')}>{s}</a> : s}</span>)
          : 'No shares are in the ban.'}</p>
        <Explain />
        <Source r={ok} />
      </>}
  </section>
}

function FoTable({ label, rows, lib, empty }: { label: string; rows: FoSummary[]; lib: Map<string | null, string>; empty?: string }) {
  return <>
    <h3 className="rk-h3">{label}</h3>
    {!rows.length ? <p className="small muted">{empty ?? 'None.'}</p> : <TableWrap label={label} units="Near future; options on the nearest expiry">
      <table className="deal-table ix-table">
        <thead><tr><th scope="col" className="txt">Underlying</th><th scope="col">Future</th><th scope="col">Change</th><th scope="col">Basis a year</th>
          <th scope="col">OI change</th><th scope="col" className="txt">Reading</th><th scope="col">PCR</th><th scope="col">Max pain</th>
          <th scope="col">Top call OI</th><th scope="col">Top put OI</th></tr></thead>
        <tbody>{rows.map(s => { const slug = lib.get(s.symbol), f = s.future, o = s.options
          return <tr key={s.symbol}>
            <th scope="row" className="txt">{slug ? <a href={pathOf(slug, 'market', '', null, 'rk-fo-h')}>{s.symbol}</a> : s.symbol}
              {s.banned && <span className="small bad"> banned</span>}
              {f && <span className="small muted"> {short(f.expiry)}</span>}</th>
            <td>{f?.price == null ? '–' : px(f.price)}</td>
            <td className={f?.change_pct != null && f.change_pct <= -0.0005 ? 'bad' : undefined}>{signed(f?.change_pct, 'pct')}</td>
            <td>{signed(f?.annualised, 'pct')}</td>
            <td>{signed(s.oi_change_pct, 'pct')}</td>
            <td className="txt" title={s.reading?.text}>{s.reading?.label ?? '–'}</td>
            <td>{pcr(o?.pcr)}</td>
            <td>{strike(o?.max_pain)}</td><td>{strike(o?.call_wall?.strike)}</td><td>{strike(o?.put_wall?.strike)}</td>
          </tr> })}</tbody>
      </table>
    </TableWrap>}
  </>
}
