import { useState, type ReactNode } from 'react'
import { Next, PageHead, slugOf } from './Shell'
import { pathOf } from './route'
import { api, fmt, postJson, properName, type ModelSummary } from './lib'
import { cohort, latestRows, scorecard, type Basis, type ScoreLine } from './screens'
import { T } from './Term'
import { TableWrap } from './ui/Table'

const HOSTED = import.meta.env.VITE_DEMO === '1'
const short = (n: string) => properName(n).replace(/\s+(ltd\.?|limited)$/i, '')
const nth = (k: number) => `${k}${k % 100 >= 11 && k % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][k % 10] ?? 'th'}`
const show = (l: ScoreLine, v: number | null) => v == null ? '–' : ['nd_ebitda', 'pe', 'ev_ebitda'].includes(l.key) ? fmt(v, 'x') : fmt(v, 'pct')
const TERM: Record<string, ReactNode> = { rev_cagr: <><T k="growth">Revenue</T> <T k="cagr" /> 3Y</>, ebitda_margin: <T k="ebitda_margin" />, roce: <T k="roce" />,
  nd_ebitda: <T k="net_debt">Net debt</T>, pe: <T k="pe" />, ev_ebitda: <T k="ev_ebitda" /> }
type Member = { symbol: string; name: string; ffmc: number | null }

/** Sector scorecard: the company against the other companies in your library from its NSE industry (or sector, or the
 * whole library): the median and its rank on growth, margin, returns, leverage and multiples. Rules only (screens.ts). */
export default function Scorecard({ slug, name, models }: { slug: string; name: string; models: ModelSummary[] | null }) {
  const all = latestRows(models ?? [])
  const self = all.find(r => slugOf(r.id) === slug) ?? null
  const size = (b: Basis) => self ? cohort(all, self, b).length : 0
  const [pick, setPick] = useState<Basis | null>(null)
  const basis: Basis = pick ?? (size('industry') > 1 ? 'industry' : size('sector') > 1 ? 'sector' : 'library')
  const co = short(name)

  if (!self) return <>
    <PageHead page="scorecard" loading={models == null} answer={models == null ? null : <>{co} isn’t in the library list yet: save it, then come back.</>} />
  </>
  const set = cohort(all, self, basis)
  const lines = scorecard(set, self)
  const others = set.filter(r => r.id !== self.id)
  const what = basis === 'industry' ? `${self.industry} (NSE industry)` : basis === 'sector' ? `${self.sector} (NSE sector)` : 'your whole library'
  const ranked = lines.filter(l => l.rank != null && l.of > 1)
  const top = ranked.filter(l => l.rank! <= Math.ceil(l.of / 2)).map(l => l.label), low = ranked.filter(l => l.rank! > Math.ceil(l.of / 2)).map(l => l.label)
  const answer = !others.length ? <>No other company in your library{basis === 'library' ? ' yet' : <> is in {what}</>}: add some to compare {co} with.</>
    : <>Against {others.length} other {others.length === 1 ? 'company' : 'companies'} in {basis === 'library' ? 'your library' : <>your library from {what}</>}: {co} ranks {[
      top.length && `in the top half on ${top.join(', ')}`, low.length && `in the bottom half on ${low.join(', ')}`].filter(Boolean).join('; ') || 'on none of these yet (too few values)'}.</>
  const choices: [Basis, string, number, string | null | undefined][] = [
    ['industry', 'Industry', size('industry'), self.industry], ['sector', 'Sector', size('sector'), self.sector], ['library', 'Whole library', all.length, 'all companies']]

  return <>
    <PageHead page="scorecard" answer={answer} />
    <section className="blk" aria-labelledby="sc-h">
      <div className="strip-head">
        <h2 id="sc-h">{co} against {what}</h2>
        <fieldset className="sc-basis"><legend className="sr">Compare within</legend>
          {choices.map(([b, label, k, v]) => <label key={b} className={basis === b ? 'on' : undefined}>
            <input type="radio" name="sc-basis" checked={basis === b} disabled={!v} onChange={() => setPick(b)} />
            {label}{v && b !== 'library' ? `: ${v}` : ''} <span className="cnt">{v ? k : '–'}</span></label>)}
        </fieldset>
      </div>
      <TableWrap label={`${co}: scorecard against ${what}`} className="sc-wrap">
        <table className="sc-table">
          <thead><tr><th scope="col">Metric</th><th scope="col">{co}</th><th scope="col">Median</th><th scope="col">Rank</th><th scope="col">Better</th></tr></thead>
          <tbody>{lines.map(l => <tr key={l.key}>
            <th scope="row">{TERM[l.key]}{l.key === 'nd_ebitda' && <>/<T k="ebitda" /></>}</th>
            <td className="ours">{show(l, l.value)}</td>
            <td>{l.of > 1 ? show(l, l.median) : '–'}</td>
            <td>{l.rank == null ? (self.lender && !['pe'].includes(l.key) ? 'n/a (lender)' : 'no value') : l.of < 2 ? 'no others' : <><b>{nth(l.rank)}</b> of {l.of}</>}</td>
            <td className="muted">{l.dir === 1 ? '↑ higher' : l.key === 'nd_ebitda' ? '↓ lower' : '↓ cheaper'}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>
      {others.length > 0 && <p className="small sc-after">Compared with: {others.map((r, i) => <span key={r.id}>{i ? ', ' : ''}<a href={pathOf(slugOf(r.id), 'scorecard')}>{short(r.company)}</a></span>)}.</p>}
      <details className="fold"><summary>How this works</summary>
        <p className="small">Companies in your library only: {set.length} {set.length === 1 ? 'company' : 'companies'}, {co} included, each at its latest saved version.
          Reported figures for each company’s latest year (revenue CAGR over 3 years); P/E and EV/EBITDA at CMP on the last reported year, a loss-maker’s left out.
          Rank 1 is the best on the metric’s direction; ties share the better rank. The more companies you add, the more the median means.</p></details>
    </section>
    {!HOSTED && self.sector ? <NotYet sector={self.sector} have={new Set(all.map(r => r.symbol).filter((s): s is string => !!s))} />
      : <p className="small muted">{HOSTED ? 'On the shared site, add more companies by uploading their statements from Add company.' : `${co} has no NSE sector on record (added from an export, or no price fetched yet), so NSE’s list of its sector can’t be shown.`}</p>}
    <Next lead="Compare it with a hand-picked peer set, with filings read for each.">
      <a className="btn" href={pathOf(slug, 'peers')}>Peers & trading comps</a><a className="btn" href="/add">Add company</a></Next>
  </>
}

/** NSE's other companies in the sector (Nifty Total Market list), not in the library: each one Add, by ticker. */
function NotYet({ sector, have }: { sector: string; have: Set<string> }) {
  const [list, setList] = useState<Member[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [all, setAll] = useState(false)
  const go = async () => {
    setBusy(true); setErr(null)
    try { setList((await api<{ members: Member[] }>('/api/nse/sector', postJson({ sector }))).members.filter(m => !have.has(m.symbol))) }
    catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <section className="blk" aria-labelledby="sc-nse-h">
      <h2 id="sc-nse-h">More {sector} companies on NSE</h2>
      {!list ? <p><button type="button" className="btn" onClick={go} disabled={busy}>{busy ? 'Reading NSE’s list…' : `List ${sector} companies not in your library`}</button>
          {err && <span className="bad" role="alert"> Couldn’t read NSE’s list: {err}</span>}</p>
        : !list.length ? <p className="small muted">Every {sector} company on NSE’s Nifty Total Market list is already in your library.</p>
        : <><ul className="sc-nse">{(all ? list : list.slice(0, 20)).map(m => <li key={m.symbol}><span><b>{short(m.name)}</b> <span className="pf-sym">{m.symbol}{m.ffmc ? ` · free-float mcap Rs ${Math.round(m.ffmc).toLocaleString('en-IN')} cr` : ''}</span></span>
            <a className="btn" href={`/add?symbol=${encodeURIComponent(m.symbol)}`} aria-label={`Add ${short(m.name)}`}>Add</a></li>)}</ul>
          {list.length > 20 && !all && <button type="button" className="link" onClick={() => setAll(true)}>Show all {list.length}</button>}</>}
      <p className="small-note">From NSE’s Nifty Total Market list (about 750 companies), largest free-float market cap first. Add builds the model from NSE filings, as Add company does.</p>
    </section>
  )
}
