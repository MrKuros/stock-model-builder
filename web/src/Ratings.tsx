import { useEffect, useState } from 'react'
import { Sev } from './Shell'
import { useHref } from './route'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { api, clock, postJson } from './lib'

/** POST /api/company/ratings (backend/ratings.py): the company's credit-rating filings, each letter read by rules. */
export interface Rating {
  agency: string; instrument: string; grade: string; scale: 'long' | 'short'; rating: string; outlook: string | null
  watch: 'negative' | 'positive' | 'developing' | null; action: string | null; previous: string | null; page: number | null
}
export interface RatingFiling { date: string; category: string; subject: string; url: string | null; source: 'NSE' | 'BSE'; ratings: Rating[]; note: string | null }
export interface DatedRating extends Rating { date: string; url: string | null; source: 'NSE' | 'BSE' }
export interface RatingSignal extends DatedRating { kind: 'downgrade' | 'negative outlook' | 'watch' | 'below investment grade'; text: string }
export interface CompanyRatings {
  symbol: string; site_api: boolean; filings: RatingFiling[]; current: DatedRating[]; history: DatedRating[]; signals: RatingSignal[]
  error: string | null; note: string | null; links: { label: string; url: string }[]; at: string | null
}

const day = (iso: string) => new Date(iso.length === 10 ? `${iso}T00:00` : iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)
/** The filing's PDF opened at the letter's page. */
const letter = (r: { url: string | null; page: number | null; source: string }) => r.url
  ? <a href={r.page ? `${r.url}#page=${r.page}` : r.url} target="_blank" rel="noopener noreferrer">{r.source} filing{r.page ? `, p. ${r.page}` : ''}</a> : '–'
const action = (r: Rating) => r.action ? cap(r.action) + (r.previous && /graded/.test(r.action) ? ` from ${r.previous}` : '') : '–'
const outlook = (r: Rating) => [r.outlook, r.watch && `on watch, ${r.watch}`].filter(Boolean).join('; ') || '–'
const SIGNAL: Record<RatingSignal['kind'], string> = {
  downgrade: 'Downgraded', 'negative outlook': 'Negative outlook', watch: 'On watch with negative implications', 'below investment grade': 'Below investment grade',
}

/** The ratings for a symbol, loaded once per symbol and name; `reload` asks again. */
export function useRatings(symbol: string, name: string) {
  const [data, setData] = useState<CompanyRatings | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tries, setTries] = useState(0)
  useEffect(() => {
    if (!symbol) { setData(null); return }
    const ctl = new AbortController()
    setBusy(true); setError(null); setData(null)
    api<CompanyRatings>('/api/company/ratings', postJson({ symbol, name }, ctl.signal))
      .then(setData)
      .catch(e => { if (!ctl.signal.aborted) setError((e as Error).message) })
      .finally(() => { if (!ctl.signal.aborted) setBusy(false) })
    return () => ctl.abort()
  }, [symbol, name, tries])
  return { data, busy, error, reload: () => setTries(t => t + 1) }
}

const Intro = () => <p className="small muted">A credit rating is an agency’s view of how safely the company will repay its loans and bonds.
  AAA is the safest; BBB- is the lowest <i>investment grade</i>, and below it lenders see a real risk of not being repaid; D means a default.
  Short-term debt goes from A1+ down to A4. The outlook says where a rating may move next; a <i>watch</i> means a change may come soon.</p>

/** Events & disclosures · Credit ratings: the latest rating from each agency for each kind of debt, what lights the
 * Risks check, every rating action read, and the filings no rule could read, each linked to its filing. */
export function CreditRatings({ symbol, name }: { symbol: string; name: string }) {
  const { data, busy, error, reload } = useRatings(symbol, name)
  const unread = data?.filings.filter(f => !f.ratings.length) ?? []
  return <section className="blk" aria-labelledby="ev-cr-h" id="ratings" aria-busy={busy}>
    <h2 id="ev-cr-h">Credit ratings</h2>
    <Intro />
    {busy && <p className="small" role="status">Reading the rating filings and their letters… The first time takes a few seconds a letter.</p>}
    {error && <Notice kind="error" title="The rating filings couldn’t be read." action={<button type="button" className="btn" onClick={reload}>Try again</button>}>{error}</Notice>}
    {data && <>
      {data.note && <Notice kind="info" title="Read the full list on the exchange">{data.note}<p className="ev-links">
        {data.links.map(l => <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a>)}</p></Notice>}
      {data.error && <Notice kind="warn" title="The exchange didn’t answer; try again later.">{data.error}</Notice>}
      {data.signals.length > 0 && <Notice kind="warn" title="Worth a look">
        <ul className="cr-signals">{data.signals.map((s, i) => <li key={i}>{SIGNAL[s.kind]}: {s.text} ({day(s.date)}, {letter(s)})</li>)}</ul></Notice>}
      {!data.current.length ? !data.error && <p className="small muted">{data.filings.length
        ? 'No rating was read from the filings below; open them to read the ratings.'
        : data.site_api ? 'No credit-rating filing in the last two years.' : 'No credit-rating filing in the exchanges’ latest feeds.'}</p> : <>
        <TableWrap label="Credit ratings, latest" units="the latest rating from each agency for each kind of debt">
          <table className="deal-table ev-table">
            <thead><tr><th scope="col" className="t">Agency</th><th scope="col" className="t">Rated</th><th scope="col" className="t">Rating</th>
              <th scope="col" className="t">Outlook</th><th scope="col" className="t">Last action</th><th scope="col" className="t">Filed</th><th scope="col" className="t">Letter</th></tr></thead>
            <tbody>{data.current.map((r, i) => <tr key={i} className={data.signals.some(s => s.agency === r.agency && s.instrument === r.instrument) ? 'cr-lit' : undefined}>
              <th scope="row" className="t">{r.agency}</th>
              <td className="t">{r.instrument}</td>
              <td className="t"><b>{r.rating.replace(/\/.*/, '')}</b></td>
              <td className="t">{outlook(r)}</td>
              <td className="t">{action(r)}</td>
              <td className="t">{day(r.date)}</td>
              <td className="t">{letter(r)}</td>
            </tr>)}</tbody>
          </table>
        </TableWrap>
        <details className="fold">
          <summary>Every rating action read <span className="small muted">{data.history.length}</span></summary>
          <TableWrap label="Rating actions" units="newest first">
            <table className="deal-table ev-table">
              <thead><tr><th scope="col" className="t">Filed</th><th scope="col" className="t">Agency</th><th scope="col" className="t">Rated</th>
                <th scope="col" className="t">Rating</th><th scope="col" className="t">Action</th><th scope="col" className="t">Letter</th></tr></thead>
              <tbody>{data.history.map((r, i) => <tr key={i}>
                <th scope="row" className="t">{day(r.date)}</th><td className="t">{r.agency}</td><td className="t">{r.instrument}</td>
                <td className="t">{r.rating}{r.watch && <div className="small">On watch, {r.watch}</div>}</td><td className="t">{action(r)}</td><td className="t">{letter(r)}</td>
              </tr>)}</tbody>
            </table>
          </TableWrap>
        </details></>}
      {unread.length > 0 && <details className="fold">
        <summary>Filings not read by the rules <span className="small muted">{unread.length}</span></summary>
        <ul className="cr-unread">{unread.map((f, i) => <li key={i}><span className="small">{day(f.date)}</span> {f.subject}
          <div className="small muted">{f.note} {f.url && <a href={f.url} target="_blank" rel="noopener noreferrer">{f.source} filing</a>}</div></li>)}</ul>
      </details>}
      <p className="small muted">Read by rules from each rating filing’s letter (the agency, what is rated, the rating, the outlook and the action), with the
        page cited. An upgrade or downgrade is read from the rating scale: AAA, AA+, AA … BBB- … D; A1+, A1 … A4. International agencies’ ratings
        (S&amp;P, Moody’s, Fitch) are listed, not read. {data.at ? `Filings list read ${clock(data.at)}.` : ''}</p>
    </>}
  </section>
}

/** Risks · Credit rating check: lit by a downgrade in the last 12 months, a negative outlook, a watch with negative
 * implications or a rating below investment grade; each with its filing and the letter's page. */
export function RatingCheck({ symbol, name }: { symbol: string; name: string }) {
  const href = useHref()
  const { data, busy, error } = useRatings(symbol, name)
  return <section className="blk" id="rating-check" tabIndex={-1} aria-labelledby="rc-h" aria-busy={busy}>
    <h2 id="rc-h">Credit rating check {data && <span className="cnt">{data.signals.length}</span>}</h2>
    <p className="why">From the company’s rating filings on the exchange, not its statements: lit by a downgrade in the last 12 months, a negative
      outlook, a watch with negative implications, or a rating below investment grade (lower than BBB-, or A3 for short-term debt).</p>
    {!symbol ? <p className="small">Needs the company’s NSE symbol. <a href={href('events')}>Set it on Events &amp; disclosures</a>.</p>
      : busy ? <p className="small" role="status">Reading the rating filings…</p>
      : error ? <Notice kind="warn" title="The rating filings couldn’t be read.">{error}</Notice>
      : data && (data.signals.length ? <ol className="risk-cards">{data.signals.map((s, i) => <li key={i} className={`risk-card cr-card s-${s.kind === 'downgrade' || s.kind === 'below investment grade' ? 'high' : 'medium'}`}>
          <div className="rk-main">
            <p className="rk-head"><Sev level={s.kind === 'downgrade' || s.kind === 'below investment grade' ? 'high' : 'medium'} /> <b>{SIGNAL[s.kind]}</b></p>
            <p className="rk-fact serif">{s.text}.</p>
            <p className="small">Filed {day(s.date)} · {letter(s)}</p>
          </div>
        </li>)}</ol>
        : <p className="small"><Sev level="ok" /> {data.current.length
          ? `Clear: ${data.current.length} rating${data.current.length === 1 ? '' : 's'} from ${new Set(data.current.map(r => r.agency)).size} agenc${new Set(data.current.map(r => r.agency)).size === 1 ? 'y' : 'ies'}, none downgraded, on a negative outlook or watch, or below investment grade.`
          : data.site_api ? 'No credit rating read from the last two years of filings.' : 'Not checked here: this shared site sees only rating filings made today.'}</p>)}
    {symbol && <p className="small"><a href={href('events', 'ratings')}>All credit ratings</a></p>}
  </section>
}
