import { useEffect, useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { Chip } from './ui/Chip'
import { EmptyState } from './ui/EmptyState'
import { useWidth } from './Ruler'
import { niceTicks } from './Chart'
import { useHref } from './route'
import { checkAlerts } from './Alerts'
import { api, postJson, type HoldingKey, type HoldingQuarter, type HoldingRule, type Parsed, type Shareholding } from './lib'

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const q = (d: string) => `${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`
const p2 = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(2)}%`)
const pp = (v: number | null | undefined) => (v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)} pp`)
const ALL = 200 // "Load all quarters": every filing NSE lists
const PUBLIC: HoldingKey[] = ['fpi', 'mf', 'insurance', 'banks', 'other_dii', 'retail', 'corporate', 'others']
const DII: HoldingKey[] = ['mf', 'insurance', 'banks', 'other_dii']
const sum = (r: HoldingQuarter, ks: HoldingKey[]) => (r.shares ? +ks.reduce((a, k) => a + r.shares![k], 0).toFixed(2) : null)
/** The chart's five lines: promoter, FPI, DII (MF + insurance + banks + other DIIs), retail, the rest. */
const LINES: { name: string; color: string; of: (r: HoldingQuarter) => number | null }[] = [
  { name: 'Promoter', color: 'var(--s1)', of: r => r.shares?.promoter ?? r.promoter },
  { name: 'FPIs', color: 'var(--s2)', of: r => r.shares?.fpi ?? null },
  { name: 'DIIs', color: 'var(--s3)', of: r => sum(r, DII) },
  { name: 'Retail', color: 'var(--s4)', of: r => r.shares?.retail ?? null },
  { name: 'Corporate & others', color: 'var(--s5)', of: r => sum(r, ['corporate', 'others']) },
]
const STATUS = { flagged: ['high', 'Flagged'], clear: ['ok', 'Clear'], not_tested: ['not_checked', 'Not tested'] } as const
const seen = new Map<string, Shareholding>() // per symbol, while the app is open: a page switch doesn't ask NSE again
/** Promoter-stake and pledge alerts, on the filings just read (newest first). */
const holdingAlerts = (symbol: string, d: Shareholding) => symbol && checkAlerts({ facts: { [symbol]: { holding: d.quarters.map(r => (
  { date: r.date, promoter: r.shares?.promoter ?? r.promoter, pledge: r.pledge ? { pledged_pct_promoter: r.pledge.pledged_pct_promoter } : null })) } } })
/** Keep the read in brief with the company's model (no new version), for Screens, Compare and the alerts on Coverage:
 * only the company's own shareholding (a symbol typed to look at another company's is not kept). */
const keep = (slug: string, own: string, d: Shareholding) => {
  if (d.snapshot && (!own || !d.symbol || d.symbol === own))
    api('/api/models/holding', postJson({ slug, holding: d.snapshot })).catch(() => { /* the page still shows it; the next read keeps it */ })
}

/** Diligence · Shareholding: NSE's quarterly shareholding pattern for the company's symbol, holders above 1%,
 * promoter pledge and three fixed rules. Every column links the XBRL filing it was read from. */
export function OwnershipPage({ parsed, slug }: { parsed: Parsed; slug: string }) {
  const href = useHref()
  const own = parsed.company.source?.symbol ?? ''
  const [sym, setSym] = useState(own)
  const [typed, setTyped] = useState(own)
  const [data, setData] = useState<Shareholding | null>(() => seen.get(own) ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function load(symbol: string, quarters?: number) {
    setBusy(true); setError(null)
    try {
      const d = await api<Shareholding>('/api/company/shareholding', postJson({ symbol, ...(quarters ? { quarters } : {}) }))
      seen.set(symbol, d); setData(d); holdingAlerts(symbol, d); keep(slug, own, d)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  /** Shareholding XBRL files downloaded from NSE or BSE, read on the server in memory (the online app's way in). */
  async function upload(files: FileList) {
    const body = new FormData()
    for (const f of Array.from(files)) body.append('files', f)
    if (sym) body.append('symbol', sym)
    setBusy(true); setError(null)
    try {
      const d = await api<Shareholding>('/api/company/shareholding/files', { method: 'POST', body })
      setData(d); holdingAlerts(d.symbol || sym, d); keep(slug, own, d)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  useEffect(() => {
    if (!sym) return
    const kept = seen.get(sym)
    if (kept) setData(kept)
    else { setData(null); void load(sym) }
  }, [sym]) // eslint-disable-line react-hooks/exhaustive-deps

  const latest = data?.quarters[0]
  const flagged = data?.rules.filter(r => r.status === 'flagged') ?? []
  const pl = latest?.pledge
  const answer = !sym && !data ? <>No NSE symbol for this company yet. Type one below to read its shareholding filings.</>
    : error && !data ? <>{error}</>
    : data && latest ? <>Promoters held {p2(latest.shares?.promoter ?? latest.promoter)} at {q(latest.date)}
        {data.change ? <> ({pp(data.change.promoter)} on a year); FPIs {p2(latest.shares!.fpi)} ({pp(data.change.fpi)}), DIIs {p2(sum(latest, DII))}</> : null}
        {pl ? <>; {(pl.pledged_shares ?? 0) > 0 ? `${p2(pl.pledged_pct_promoter)} of the promoter holding pledged` : (pl.encumbered_shares ?? 0) > 0 ? `${p2(pl.encumbered_pct_promoter)} of the promoter holding encumbered` : 'no promoter shares pledged'}</> : null}.
        {' '}{flagged.length ? `${flagged.length} of ${data.rules.length} rules flagged.` : 'No rule flagged.'}</>
    : data && !data.published ? <>The online app doesn’t read exchange data for you: add {data.symbol}’s shareholding XBRL files, or open its filings on NSE or BSE.</>
    : data ? <>NSE lists no shareholding filings for {data.symbol}.</> : null
  const symbolForm = <form className="feed-row" onSubmit={e => { e.preventDefault(); const s = typed.trim().toUpperCase(); if (s) { setSym(s); if (s === sym) void load(s) } }}>
    <label htmlFor="own-sym" className="label">NSE symbol</label>
    <input id="own-sym" className="cell-in wide" value={typed} onChange={e => setTyped(e.target.value)} placeholder="TCS" maxLength={20} autoCapitalize="characters" spellCheck={false} />
    <button type="submit" className="btn" disabled={busy || !typed.trim()}>{busy ? 'Reading NSE…' : 'Read filings'}</button>
  </form>

  const read = data?.quarters.filter(r => r.read) ?? []
  const cols = data ? [...data.quarters].reverse() : [] // oldest to newest, for the chart
  const more = data ? data.missing + data.older > 0 : false
  return <>
    <PageHead page="ownership" loading={busy && !data}
      purpose={<>Who owns {parsed.company.name}, quarter by quarter, from its shareholding filings on NSE: promoter and promoter group, FPIs, DIIs and retail; holders above 1%; promoter pledge; and three rules.</>}
      answer={answer}
      actions={data && more ? <button type="button" className="btn" disabled={busy} onClick={() => load(sym, ALL)}
        title="Fetches every quarter's XBRL NSE lists (about 1 MB each, one a second); each is kept once fetched">{busy ? 'Reading NSE…' : `Load all quarters (${data.with_xbrl})`}</button> : undefined} />
    {(!own || sym !== own) && symbolForm}
    {error && data && <Notice kind="error" alert>{error}</Notice>}
    {data?.error && <Notice kind="warn" title="NSE refused part of the request">{data.error} Showing the {data.read} {data.read === 1 ? 'quarter' : 'quarters'} already fetched; the rest are listed with promoter and public % only.</Notice>}
    {data?.cut && <Notice kind="info">{data.cut}</Notice>}
    {data && !data.published && <Notice kind="info" title="Read from files you add">{data.notice}{' '}
      {data.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noreferrer">{l.label}</a></span>)}</Notice>}
    <p className="feed-row small"><label className="btn">Add shareholding XBRL files<input type="file" accept=".xml,text/xml,application/xml" multiple className="sr" disabled={busy}
      onChange={e => { const f = e.target.files; if (f?.length) void upload(f); e.target.value = '' }} /></label>
      <span className="muted">Downloaded from NSE or BSE, one per quarter (up to 8); read here and not kept.</span></p>
    {!sym && !data ? <EmptyState title="Type the company's NSE symbol to read its shareholding, or add its shareholding XBRL files.">Shareholding patterns are filed with the exchange every quarter; this page reads them by symbol (TCS, M&M, BAJAJ-AUTO).</EmptyState>
    : data && latest && <>
      <div className="card wb-hero" role="group" aria-label={`Shareholding at ${q(latest.date)}`}>
        <p className="kpi"><span className="label">Promoter & group</span><b className="sm">{p2(latest.shares?.promoter ?? latest.promoter)}</b><span className="small">{data.change ? `${pp(data.change.promoter)} on a year` : q(latest.date)}</span></p>
        {latest.shares && <>
          <p className="kpi"><span className="label">FPIs</span><b className="sm">{p2(latest.shares.fpi)}</b><span className="small">{data.change ? `${pp(data.change.fpi)} on a year` : ''}</span></p>
          <p className="kpi"><span className="label">DIIs</span><b className="sm">{p2(sum(latest, DII))}</b><span className="small">{data.change ? `${pp(DII.reduce((a, k) => a + data.change![k], 0))} on a year` : ''}</span></p>
          <p className="kpi"><span className="label">Retail</span><b className="sm">{p2(latest.shares.retail)}</b><span className="small">{data.change ? `${pp(data.change.retail)} on a year` : ''}</span></p>
        </>}
        <p className="kpi"><span className="label">Pledged</span><b className="sm">{pl ? p2(pl.pledged_pct_promoter) : '–'}</b><span className="small">of the promoter holding</span></p>
      </div>

      <section className="blk" aria-labelledby="own-rules-h">
        <h2 id="own-rules-h">Rules</h2>
        <ul className="risk-cards">{data.rules.map(r => <RuleCard key={r.key} r={r} />)}</ul>
      </section>

      <section className="blk" aria-labelledby="own-hist-h">
        <h2 id="own-hist-h">Shareholding pattern by quarter</h2>
        <HoldingChart rows={cols} />
        {/* newest first: the latest quarter and its change on a year are in view without scrolling */}
        <TableWrap title="Shareholding pattern" units={`% of shares · ${q(latest.date)} back to ${q(cols[0].date)} · ${read.length} of ${data.quarters.length} quarters read in full`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Category</th>
              {data.change && <th scope="col">Change vs {q(data.year_ago!)}</th>}
              {data.quarters.map(r => <th key={r.date} scope="col">{r.xbrl ? <a href={r.xbrl} target="_blank" rel="noreferrer" title={`The XBRL filed ${r.filed ?? ''}${r.revised ? ' (revised)' : ''}`}>{q(r.date)}</a>
                : r.file ? <span title={`Read from your file ${r.file}`}>{q(r.date)}<span className="cell-sub small muted">{r.file}</span></span> : q(r.date)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">{data.categories[0].label}</th>{data.change && <td className="num">{pp(data.change.promoter)}</td>}{data.quarters.map(r => <td key={r.date} className="num">{p2(r.shares?.promoter ?? r.promoter)}</td>)}</tr>
              <tr className="total"><th scope="row">Public</th>{data.change && <td />}{data.quarters.map(r => <td key={r.date} className="num">{p2(r.public)}</td>)}</tr>
              {data.categories.filter(c => PUBLIC.includes(c.key)).map(c =>
                <tr key={c.key}><th scope="row" title={c.hint}>&nbsp;&nbsp;{c.label}</th>{data.change && <td className="num">{pp(data.change[c.key])}</td>}{data.quarters.map(r => <td key={r.date} className="num">{p2(r.shares?.[c.key])}</td>)}</tr>)}
              <tr><th scope="row">Promoter holding pledged</th>{data.change && <td />}{data.quarters.map(r => <td key={r.date} className="num">{p2(r.pledge?.pledged_pct_promoter)}</td>)}</tr>
            </tbody>
          </table>
        </TableWrap>
        <p className="small muted">Columns link each quarter’s XBRL filing on NSE, or name the file you added. Before 2018 NSE has no XBRL, so those quarters give promoter and public % only{more ? <>; quarters not read yet show “–” until <b>Load all quarters</b></> : null}. Others includes shares held by neither promoters nor the public (depository receipts, employee trusts).</p>
      </section>

      <section className="blk" aria-labelledby="own-hold-h">
        <h2 id="own-hold-h">Holders above 1%</h2>
        {!data.holders ? <p className="small">The latest filing wasn’t read, so its named holders aren’t known.</p> : <>
          <TableWrap title={`At ${q(data.holders.date)}`} units={data.holders.previous ? `% of shares · change against ${q(data.holders.previous)}` : '% of shares · the filing before wasn’t read'}>
            <table className="deal-table">
              <thead><tr><th scope="col" className="txt">Holder</th><th scope="col" className="txt">Category</th><th scope="col">{q(data.holders.date)}</th>
                {data.holders.previous && <><th scope="col">{q(data.holders.previous)}</th><th scope="col">Change</th></>}</tr></thead>
              <tbody>{data.holders.rows.map(h => <tr key={h.name + h.category}>
                <th scope="row">{h.name}</th><td className="txt" style={{ textAlign: 'left' }}>{h.category}</td>
                <td className="num">{h.pct == null ? 'below 1%' : p2(h.pct)}</td>
                {data.holders!.previous && <><td className="num">{p2(h.previous)}</td><td className="num">{h.pct == null ? 'no longer named' : pp(h.change)}</td></>}
              </tr>)}</tbody>
            </table>
          </TableWrap>
          <p className="small muted">Filings name every promoter-group holder and public holders of 1% or more; a holder below 1% isn’t named, so a “–” before means not named then. Names are matched as filed.</p>
        </>}
      </section>

      <section className="blk" aria-labelledby="own-pledge-h">
        <h2 id="own-pledge-h">Promoter pledge</h2>
        {!pl ? <p className="small">The latest filing’s pledge figures weren’t read.</p>
          : <TableWrap className="narrow" label={`Promoter pledge at ${q(latest.date)}`} units={`at ${q(latest.date)}`}>
            <table className="deal-table kv"><tbody>
              <tr><th scope="row">Any promoter shares {pl.combined ? 'pledged or otherwise encumbered' : 'pledged'}?</th><td>{(pl.pledged_shares ?? 0) > 0 ? 'Yes' : 'No'}</td></tr>
              <tr><th scope="row">{pl.combined ? 'Pledged or encumbered' : 'Pledged'}, % of the promoter holding</th><td className="num">{p2(pl.pledged_pct_promoter)}</td></tr>
              <tr><th scope="row">{pl.combined ? 'Pledged or encumbered' : 'Pledged'}, % of all shares</th><td className="num">{p2(pl.pledged_pct_total)}</td></tr>
              {!pl.combined && <tr><th scope="row">Encumbered in all (pledge, non-disposal undertakings, other), % of the promoter holding</th><td className="num">{p2(pl.encumbered_pct_promoter)}</td></tr>}
              {pl.ndu_pct_promoter != null && <tr><th scope="row">&nbsp;&nbsp;Under non-disposal undertakings</th><td className="num">{p2(pl.ndu_pct_promoter)}</td></tr>}
              {pl.other_pct_promoter != null && <tr><th scope="row">&nbsp;&nbsp;Other encumbrances</th><td className="num">{p2(pl.other_pct_promoter)}</td></tr>}
            </tbody></table>
          </TableWrap>}
        {pl?.combined && <p className="small muted">Filings before 2025 give pledged and otherwise encumbered shares as one figure.</p>}
      </section>

      <More title="What each category holds">
        <dl className="small">{data.categories.map(c => <div key={c.key}><dt><b>{c.label}</b></dt><dd>{c.hint}.</dd></div>)}</dl>
        <p className="small">Every % is the holding’s number of shares over all shares in the filing. The filings: {data.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noreferrer">{l.label}</a></span>)}.</p>
      </More>
    </>}
    <Next lead="Pledges and governance sit beside the forensic checks on the reported numbers."><a className="btn" href={href('risks')}>Risks & forensics</a></Next>
  </>
}

function RuleCard({ r }: { r: HoldingRule }) {
  const [sev, word] = STATUS[r.status]
  return <li className="risk-card" id={`a-own-${r.key}`}>
    <div className="rk-main">
      <p className="rk-head"><Chip sev={sev}>{word}</Chip> <b>{r.title}</b></p>
      <p className="rk-fact">{r.detail}</p>
    </div>
    <p className="rk-why">{r.rule}</p>
  </li>
}

/** Five lines over the quarters, oldest to newest: promoter (from the list of filings where a quarter's XBRL isn't
 * read), FPIs, DIIs, retail and the rest. Hover a quarter for its figures. */
function HoldingChart({ rows }: { rows: HoldingQuarter[] }) {
  const [box, w] = useWidth<HTMLDivElement>(640)
  const [hover, setHover] = useState<number | null>(null)
  const H = 240, L = 8, R = 8, T = 16, B = 22, n = rows.length
  const vals = LINES.map(l => rows.map(l.of))
  const ticks = niceTicks(0, Math.max(10, ...vals.flat().filter((v): v is number => v != null)))
  const hi = ticks[ticks.length - 1]
  const x = (i: number) => L + (n < 2 ? (w - L - R) / 2 : (i / (n - 1)) * (w - L - R))
  const y = (v: number) => T + (1 - v / (hi || 1)) * (H - T - B)
  const path = (vs: (number | null)[]) => vs.map((v, i) => (v == null ? '' : `${i && vs[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join('')
  const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor((w - L - R) / 64))))
  const at = hover ?? n - 1
  return <div className="pchart">
    <div className="pchart-top"><p className="key2 small" aria-hidden="true">{LINES.map(l => <span key={l.name}><i style={{ borderColor: l.color }} />{l.name}</span>)}</p></div>
    <div ref={box} className="pchart-box">
      <svg width={w} height={H} role="img"
        aria-label={`Shareholding, % of shares, ${q(rows[0].date)} to ${q(rows[n - 1].date)}: ${LINES.map((l, k) => `${l.name} ${p2(vals[k][0])} to ${p2(vals[k][n - 1])}`).join('; ')}`}
        onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); const i = Math.round(((e.clientX - r.left - L) / (w - L - R)) * (n - 1)); setHover(i >= 0 && i < n ? i : null) }}
        onPointerLeave={() => setHover(null)}>
        {ticks.map(t => <g key={t}><line className="grid" x1={L} x2={w - R} y1={y(t)} y2={y(t)} /><text className="tx" x={L} y={y(t) - 3}>{t}%</text></g>)}
        {rows.map((r, i) => ((n - 1 - i) % every ? null : <text key={r.date} className="tx" x={x(i)} y={H - 6} textAnchor={i === 0 && n > 1 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{q(r.date)}</text>))}
        {LINES.map((l, k) => <g key={l.name}>
          <path d={path(vals[k])} style={{ fill: 'none', stroke: l.color, strokeWidth: 1.8, strokeLinejoin: 'round' }} />
          {vals[k].map((v, i) => v != null && (i === 0 || vals[k][i - 1] == null) && (i === n - 1 || vals[k][i + 1] == null)
            ? <circle key={i} cx={x(i)} cy={y(v)} r="2.5" style={{ fill: l.color }} /> : null)}
        </g>)}
        {hover != null && <g className="hov"><line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} /></g>}
      </svg>
    </div>
    <p className="small muted pchart-read" aria-hidden="true">{q(rows[at].date)}: {LINES.map((l, k) => `${l.name} ${p2(vals[k][at])}`).join(' · ')}{hover == null ? '. Hover for a quarter.' : ''}</p>
  </div>
}
