import { useEffect, useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { EmptyState } from './ui/EmptyState'
import { useWidth } from './Ruler'
import { useHref } from './route'
import { api, fy, money, pc, postJson, type Parsed, type Segment, type SegmentPeriod, type Segments, type SegmentValue, type SotpPart } from './lib'

type Kind = 'annual' | 'quarter'
type Metric = 'revenue' | 'share' | 'growth' | 'result' | 'margin' | 'capital_employed' | 'roce'
const roce = (v: number | null | undefined) => (v != null && v > 5 ? 'over 500%' : pc(v)) // tiny capital employed: not meaningful
const METRICS: { key: Metric; label: string; units: string; f: (v: number | null | undefined) => string }[] = [
  { key: 'revenue', label: 'Revenue', units: 'Rs crore', f: money },
  { key: 'share', label: 'Share of revenue', units: '% of all segments’ revenue', f: pc },
  { key: 'growth', label: 'Growth', units: 'revenue against the same period a year before', f: pc },
  { key: 'result', label: 'Result', units: 'Rs crore, profit before interest and tax (EBIT); a bank’s is after its interest costs', f: money },
  { key: 'margin', label: 'Margin', units: 'result as % of revenue', f: pc },
  { key: 'capital_employed', label: 'Capital employed', units: 'Rs crore, segment assets less segment liabilities', f: money },
  { key: 'roce', label: 'ROCE', units: 'result over capital employed; a quarter’s result × 4', f: roce },
]
const SERIES = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)', 'var(--s5)']
const color = (i: number) => ({ c: SERIES[i % 5], o: i < 5 ? 1 : 0.5 }) // past five: the same colours, lighter
const seen = new Map<string, Segments>() // per symbol ('' for files added without one), while the app is open
const get = (s: Segment, k: string, m: Metric) => (s.values[k] as SegmentValue | undefined)?.[m] ?? null

/** The kept segment results for a symbol, else NSE's (the app on your computer). Sum of the parts reads it too. */
export async function loadSegments(symbol: string, basis?: string | null): Promise<Segments> {
  const kept = seen.get(symbol)
  if (kept && (!basis || kept.basis === basis)) return kept
  const d = await api<Segments>('/api/company/segments', postJson({ symbol, ...(basis ? { basis } : {}) }))
  if (d.published) seen.set(symbol, d)
  return d
}
export const keptSegments = (symbol: string) => seen.get(symbol) ?? null

/** Sum of the parts from the latest year's reported segments: each segment's result as its EBIT (the filing gives no
 * segment depreciation). Null when no year was read. */
export function sotpParts(d: Segments): { parts: SotpPart[]; period: SegmentPeriod } | null {
  const period = d.periods.find(p => p.key === d.latest.annual)
  if (!period) return null
  const parts = d.segments.filter(s => !s.reconciling && get(s, period.key, 'result') != null)
    .map(s => ({ name: s.label, kind: 'segment' as const, ebitda: get(s, period.key, 'result'), multiple: null, value: null,
      source: `Segment result (EBIT), ${fy(period.label)} ${d.basis ? `${d.basis} ` : ''}results` }))
  return parts.length ? { parts, period } : null
}

/** Model · Segments: the company's business segments from its results XBRL filings, by year or quarter. */
export function SegmentsPage({ parsed }: { parsed: Parsed }) {
  const href = useHref()
  const own = parsed.company.source?.symbol ?? ''
  const [sym, setSym] = useState(own)
  const [typed, setTyped] = useState(own)
  const [data, setData] = useState<Segments | null>(() => seen.get(own) ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState<Kind>('annual')
  const [metric, setMetric] = useState<Metric>('revenue')
  const [links, setLinks] = useState('')

  async function run(f: () => Promise<Segments>) {
    setBusy(true); setError(null)
    try { setData(await f()) } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const load = (symbol: string, basis?: string | null) => run(() => { seen.delete(symbol); return loadSegments(symbol, basis) })
  /** Results XBRL files downloaded from NSE or BSE, or links to them on NSE's archive: read on the server, not kept. */
  const keep = (d: Segments) => { seen.set(sym || d.symbol || '', d); return d }
  function upload(files: FileList) {
    const body = new FormData()
    for (const f of Array.from(files)) body.append('files', f)
    if (sym) body.append('symbol', sym)
    void run(async () => keep(await api<Segments>('/api/company/segments/files', { method: 'POST', body })))
  }
  function readLinks() {
    const urls = links.split(/\s+/).filter(Boolean)
    if (urls.length && (sym || typed.trim())) void run(async () => keep(await api<Segments>('/api/company/segments', postJson({ symbol: sym || typed.trim().toUpperCase(), links: urls }))))
  }
  useEffect(() => {
    if (!sym) return
    const kept = seen.get(sym)
    if (kept) setData(kept)
    else { setData(null); void load(sym, parsed.company.kind === 'lender' ? 'standalone' : null) } // a bank: standalone, as its model
  }, [sym]) // eslint-disable-line react-hooks/exhaustive-deps

  const has = (k: Kind) => !!data?.latest[k]
  const view: Kind = has(kind) ? kind : kind === 'annual' ? 'quarter' : 'annual'
  const periods = data?.periods.filter(p => p.kind === view) ?? []
  const latest = periods[0]
  const businesses = data?.segments.filter(s => !s.reconciling) ?? []
  const now = latest ? businesses.filter(s => s.values[latest.key]) : []
  const earlier = businesses.filter(s => !now.includes(s) && periods.some(p => s.values[p.key]))
  const reconciling = data?.segments.filter(s => s.reconciling && periods.some(p => s.values[p.key])) ?? []
  const v = (s: Segment, m: Metric) => (latest ? get(s, latest.key, m) : null)
  const top = [...now].sort((a, b) => (v(b, 'revenue') ?? 0) - (v(a, 'revenue') ?? 0))[0]
  const best = [...now].filter(s => v(s, 'margin') != null && (v(s, 'share') ?? 0) >= 0.05).sort((a, b) => v(b, 'margin')! - v(a, 'margin')!)[0]
  const fast = [...now].filter(s => v(s, 'growth') != null && (v(s, 'share') ?? 0) >= 0.05).sort((a, b) => v(b, 'growth')! - v(a, 'growth')!)[0]
  const name = (s: Segment) => s.label

  const answer = !sym && !data ? <>No NSE symbol for this company yet. Type one below, or add its results XBRL files.</>
    : error && !data ? <>{error}</>
    : data && !data.published && !data.files ? <>The online app doesn’t read NSE’s list for you: add the company’s results XBRL files, or paste links to them on NSE’s archive.</>
    : data?.single ? <>{data.company ?? parsed.company.name} reports a single segment, so there is no split to show.</>
    : data && latest && top ? <>{now.length} segments in {fy(latest.label)}. {name(top)} is the largest: {pc(v(top, 'share'))} of revenue at a {pc(v(top, 'margin'))} margin
        {best && best !== top ? <>; {name(best)} earns the most per rupee ({pc(v(best, 'margin'))})</> : null}
        {fast ? <>; {name(fast)} grew fastest ({pc(v(fast, 'growth'))} on a year before)</> : null}.</>
    : data ? <>No segment results found in the {data.files} results {data.files === 1 ? 'filing' : 'filings'} read{data.symbol ? ` for ${data.symbol}` : ''}.</> : null

  const source = (p: SegmentPeriod) => p.source.url
    ? <a href={p.source.url} target="_blank" rel="noreferrer" title="The results XBRL filing on NSE">{fy(p.label)}</a>
    : <span title={p.source.file ? `Read from your file ${p.source.file}` : undefined}>{fy(p.label)}</span>
  const m = METRICS.find(x => x.key === metric)!
  const row = (s: Segment, ms: Metric = metric) => <tr key={s.key}>
    <th scope="row">{s.label}{s.names.length > 1 && <span className="cell-sub small muted">Also filed as {s.names.filter(n => n !== s.label).join('; ')}</span>}</th>
    {periods.map(p => <td key={p.key} className="num">{METRICS.find(x => x.key === ms)!.f(get(s, p.key, ms))}</td>)}
  </tr>

  const ready = !!(data && latest && now.length > 0)
  const adders = <>
    <div className="feed-row small">
      <label className="btn">Add results XBRL files<input type="file" accept=".xml,text/xml,application/xml" multiple className="sr" disabled={busy}
        onChange={e => { const f = e.target.files; if (f?.length) upload(f); e.target.value = '' }} /></label>
      <span className="muted">From NSE or BSE, one per quarter or year (up to 8); read here and not kept.</span>
    </div>
    <form className="feed-row small" onSubmit={e => { e.preventDefault(); readLinks() }}>
      <label htmlFor="seg-links" className="label">Or links on NSE’s archive</label>
      <input id="seg-links" className="cell-in wide" value={links} onChange={e => setLinks(e.target.value)} placeholder="https://nsearchives.nseindia.in/corporate/xbrl/…xml" spellCheck={false} />
      <button type="submit" className="btn" disabled={busy || !links.trim() || !(sym || typed.trim())}>Read links</button>
      {links.trim() && !(sym || typed.trim()) && <span className="muted">Type the NSE symbol above first: the links are read for that company.</span>}
    </form>
  </>

  return <>
    <PageHead page="segments" loading={busy && !data}
      purpose={<>Each business line as filed in the results: revenue mix, segment profit, margin, return on capital and growth.</>}
      answer={answer}
      actions={sym && data?.published ? <button type="button" className="btn" disabled={busy} onClick={() => load(sym, data.basis)}>{busy ? 'Reading NSE…' : 'Read again'}</button> : undefined} />
    {(!own || sym !== own) && <form className="feed-row" onSubmit={e => { e.preventDefault(); const s = typed.trim().toUpperCase(); if (s) { setSym(s); if (s === sym) void load(s) } }}>
      <label htmlFor="seg-sym" className="label">NSE symbol</label>
      <input id="seg-sym" className="cell-in wide" value={typed} onChange={e => setTyped(e.target.value)} placeholder="ITC" maxLength={20} autoCapitalize="characters" spellCheck={false} />
      <button type="submit" className="btn" disabled={busy || !typed.trim()}>{busy ? 'Reading NSE…' : 'Read filings'}</button>
    </form>}
    {error && data && <Notice kind="error" alert>{error}</Notice>}
    {data?.error && <Notice kind="warn" title="NSE refused part of the request">{data.error} Showing the {data.files} {data.files === 1 ? 'filing' : 'filings'} already fetched.</Notice>}
    {data?.cut && <Notice kind="info">{data.cut}</Notice>}
    {data && !data.published && <Notice kind="info" title="Read from files you add">{data.notice}{' '}
      {data.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noreferrer">{l.label}</a></span>)}</Notice>}
    {data && data.problems.length > 0 && <Notice kind="warn" title="Some files were left out">{data.problems.join(' ')}</Notice>}

    {!ready && adders}

    {!sym && !data ? <EmptyState title="Type the company’s NSE symbol, or add its results XBRL files.">Companies with more than one business report each one’s revenue, profit and capital in their quarterly results; this page reads them.</EmptyState>
    : data && latest && now.length > 0 && <>
      <div className="feed-row">
        <div className="seg" role="group" aria-label="Period">
          <button type="button" aria-pressed={view === 'annual'} disabled={!has('annual')} onClick={() => setKind('annual')}>Years</button>
          <button type="button" aria-pressed={view === 'quarter'} disabled={!has('quarter')} onClick={() => setKind('quarter')}>Quarters</button>
        </div>
        {data.bases.length > 1 && <div className="seg" role="group" aria-label="Basis">
          {data.bases.map(b => <button key={b} type="button" aria-pressed={data.basis === b} disabled={busy} onClick={() => data.basis !== b && load(sym, b)}>{b[0].toUpperCase() + b.slice(1)}</button>)}
        </div>}
        <span className="small muted">{data.basis ? `${data.basis[0].toUpperCase() + data.basis.slice(1)} results` : ''}{data.company ? ` · ${data.company}` : ''}</span>
      </div>

      <section className="blk" aria-labelledby="seg-mix-h">
        <h2 id="seg-mix-h">Revenue mix</h2>
        <MixChart periods={[...periods].reverse()} segs={[...now, ...earlier]} />
      </section>

      <section className="blk" aria-labelledby="seg-now-h">
        <h2 id="seg-now-h">{fy(latest.label)} by segment</h2>
        <TableWrap label={`Segments, ${fy(latest.label)}`} units={`Rs crore · ${fy(latest.label)}, to ${latest.end}`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Segment</th>{METRICS.map(x => <th key={x.key} scope="col" title={x.units}>{x.label}</th>)}</tr></thead>
            <tbody>
              {now.map(s => <tr key={s.key}><th scope="row">{s.label}</th>{METRICS.map(x => <td key={x.key} className="num">{x.f(v(s, x.key))}</td>)}</tr>)}
              {reconciling.filter(s => s.values[latest.key]).map(s => <tr key={s.key} className="muted"><th scope="row">{s.label}</th>
                {METRICS.map(x => <td key={x.key} className="num">{x.key === 'revenue' || x.key === 'result' || x.key === 'capital_employed' ? x.f(v(s, x.key)) : ''}</td>)}</tr>)}
              {latest.totals.revenue != null && <tr className="total"><th scope="row">Total, as filed</th>
                {METRICS.map(x => <td key={x.key} className="num">{x.key === 'revenue' ? money(latest.totals.revenue) : x.key === 'result' ? money(latest.totals.result) : ''}</td>)}</tr>}
            </tbody>
          </table>
        </TableWrap>
        <p className="small muted">{latest.totals.inter ? <>Rs {money(latest.totals.inter)} cr of revenue is sales between segments, so revenue from operations is Rs {money(latest.totals.revenue_ops)} cr.</>
          : 'No sales between segments in this filing.'}</p>
      </section>

      <section className="blk" aria-labelledby="seg-hist-h">
        <h2 id="seg-hist-h">History</h2>
        <div className="chips" role="group" aria-label="Measure">
          {METRICS.map(x => <button key={x.key} type="button" className="chip-b" aria-pressed={metric === x.key} onClick={() => setMetric(x.key)}>{x.label}</button>)}
        </div>
        <TableWrap title={m.label} units={`${m.units} · ${fy(latest.label)} back to ${fy(periods[periods.length - 1].label)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Segment</th>{periods.map(p => <th key={p.key} scope="col">{source(p)}</th>)}</tr></thead>
            <tbody>
              {now.map(s => row(s))}
              {earlier.length > 0 && <><tr className="sub-h"><th scope="rowgroup" colSpan={periods.length + 1}>No longer reported, or renamed beyond matching</th></tr>
                {earlier.map(s => row(s))}</>}
              {reconciling.length > 0 && ['revenue', 'result', 'capital_employed'].includes(metric) && <>
                <tr className="sub-h"><th scope="rowgroup" colSpan={periods.length + 1}>Unallocated and eliminations</th></tr>
                {reconciling.map(s => row(s))}</>}
            </tbody>
          </table>
        </TableWrap>
      </section>
      {data.checks.length > 0 && <Notice kind="warn" title="Checks against the filings’ totals">{data.checks.join(' ')}</Notice>}
      <More title="Add filings yourself">{adders}</More>
      <More title="How segments are read">
        <p className="small">Result is the segment’s profit before interest and tax (EBIT; for a bank, after the interest it pays). Revenue counts
          sales to other segments too. Unallocated items and eliminations reconcile the segments to the company and are not in the mix. History
          columns link each period’s filing on NSE, or name the file you added. A segment renamed between filings is matched by its name and shows
          its other names; one split or merged into others is listed apart rather than joined.</p>
        <p className="small">Each results filing in XBRL (the exchanges’ data format) lists every reportable segment with its revenue, result, assets and
          liabilities. Capital employed is segment assets less segment liabilities, and ROCE (return on capital employed) is the result over it, with a
          quarter’s result multiplied by four. Margin is result over revenue. Growth compares the same period a year before. Mix is each segment’s
          revenue over all segments’ revenue. Names are matched across filings when they have the same words, differ by a misspelling, or one
          name’s words sit inside the other’s and no other segment claims the difference.</p>
      </More>
    </>}
    {ready && <Next lead="Value each segment on its own."><a className="btn" href={href('sotp')}>Sum of the parts</a></Next>}
  </>
}

/** Each period's revenue mix as a stacked bar, oldest to newest. Hover or focus a bar for its figures. */
function MixChart({ periods, segs }: { periods: SegmentPeriod[]; segs: Segment[] }) {
  const [box, w] = useWidth<HTMLDivElement>(640)
  const [hover, setHover] = useState<number | null>(null)
  const H = 220, L = 34, R = 8, T = 8, B = 22, n = periods.length
  const band = (w - L - R) / Math.max(1, n), bw = Math.min(48, band * 0.66)
  const y = (v: number) => T + (1 - v) * (H - T - B)
  const every = Math.max(1, Math.ceil(64 / band))
  const at = hover ?? n - 1
  const words = (i: number) => segs.map(s => [s.label, get(s, periods[i].key, 'share')] as const).filter(([, v]) => v != null)
    .map(([l, v]) => `${l} ${pc(v)}`).join(' · ')
  return <div className="pchart">
    <div className="pchart-top"><p className="key2 small" aria-hidden="true">{segs.map((s, i) => <span key={s.key}><i style={{ borderColor: color(i).c, opacity: color(i).o, borderTopWidth: 8 }} />{s.label}</span>)}</p></div>
    <div ref={box} className="pchart-box">
      <svg width={w} height={H} role="img" aria-label={`Revenue mix, ${fy(periods[0].label)} to ${fy(periods[n - 1].label)}. ${fy(periods[n - 1].label)}: ${words(n - 1)}`}
        onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); const i = Math.floor((e.clientX - r.left - L) / band); setHover(i >= 0 && i < n ? i : null) }}
        onPointerLeave={() => setHover(null)}>
        {[0, 0.25, 0.5, 0.75, 1].map(t => <g key={t}><line className="grid" x1={L} x2={w - R} y1={y(t)} y2={y(t)} /><text className="tx" x={L - 4} y={y(t) + 3} textAnchor="end">{t * 100}%</text></g>)}
        {periods.map((p, i) => {
          let acc = 0
          const x = L + i * band + (band - bw) / 2
          return <g key={p.key} opacity={hover != null && hover !== i ? 0.6 : 1}>
            {segs.map((s, k) => {
              const v = get(s, p.key, 'share')
              if (!v || v <= 0) return null
              const top = y(acc + v), h = y(acc) - top
              acc += v
              return <rect key={s.key} x={x} y={top} width={bw} height={Math.max(0, h - 1)} style={{ fill: color(k).c, opacity: color(k).o }} />
            })}
            {(n - 1 - i) % every ? null : <text className="tx" x={x + bw / 2} y={H - 6} textAnchor="middle">{fy(p.label)}</text>}
          </g>
        })}
      </svg>
    </div>
    <p className="small muted pchart-read" aria-hidden="true">{fy(periods[at].label)}: {words(at)}{hover == null && n > 1 ? '. Hover a bar for its period.' : ''}</p>
  </div>
}
