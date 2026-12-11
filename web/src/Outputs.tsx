import { useEffect, useRef, useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { PriceAxis, type AxisRow } from './ui/PriceAxis'
import { EffectBar } from './ui/EffectBar'
import { useWidth } from './Ruler'
import { T } from './Term'
import { useHref } from './route'
import { SEV_WORD, api, fmt, fy, money, postJson, rs, type LineKind, type MonteCarloOut, type ModelDoc, type Parsed, type Projection, type Row } from './lib'

const pc = (v: number | null | undefined) => fmt(v, 'pct')
type Stats = NonNullable<MonteCarloOut['dcf']['values']>

/** A histogram of draws drawn at its measured width (text stays 11px on a phone), with the base case (blue) and CMP or
 * the hurdle (amber, dashed) marked, and the 5th, 50th and 95th percentiles under it. */
function Histogram({ s, marks, label, format }: { s: Stats; marks: { at: number; name: string; cls: 'base' | 'cmp' }[]; label: string; format: (v: number) => string }) {
  const [box, W] = useWidth<HTMLElement>()
  const H = 150, max = Math.max(...s.hist.counts, 1), n = s.hist.counts.length, L = 8, R = 8
  const x = (v: number) => L + ((v - s.hist.lo) / (s.hist.width * n)) * (W - L - R)
  const inside = (v: number) => v >= s.hist.lo && v <= s.hist.lo + s.hist.width * n
  return <figure className="mc-fig" ref={box}>
    <svg className="mc-hist" width={W} height={H + 22} viewBox={`0 0 ${W} ${H + 22}`} role="img"
      aria-label={`${label}: 5th percentile ${format(s.p5)}, median ${format(s.p50)}, 95th ${format(s.p95)}`}>
      {s.hist.counts.map((c, i) => <rect key={i} x={L + (i * (W - L - R)) / n + 1} y={H - (c / max) * (H - 18)} width={Math.max(1, (W - L - R) / n - 2)} height={(c / max) * (H - 18)} className="mc-bar" />)}
      {[s.p5, s.p50, s.p95].map((v, i) => <text key={i} x={x(v)} y={H + 16} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} className="mc-tick">{format(v)}</text>)}
      {marks.filter(m => inside(m.at)).map(m => <g key={m.name}>
        <line x1={x(m.at)} x2={x(m.at)} y1={14} y2={H} className={`mc-line ${m.cls}`} />
        <text x={x(m.at) + (x(m.at) > W - 80 ? -4 : 4)} y={11} textAnchor={x(m.at) > W - 80 ? 'end' : 'start'} className="mc-mark-t">{m.name} {format(m.at)}</text></g>)}
    </svg>
  </figure>
}

// the server's bounds (server.monte_carlo): anything outside is refused in the box, not clamped silently
const SPREADS: { k: keyof Opts; label: string; unit: '%' | 'x' | ''; min: number; max: number; hint?: string }[] = [
  { k: 'growth_sd', label: 'Revenue growth', unit: '%', min: 0, max: 0.2, hint: '± a year' }, { k: 'margin_sd', label: 'EBITDA margin', unit: '%', min: 0, max: 0.2 },
  { k: 'wacc_sd', label: 'WACC', unit: '%', min: 0, max: 0.05 }, { k: 'g_sd', label: 'Terminal growth', unit: '%', min: 0, max: 0.03 },
  { k: 'exit_sd', label: 'LBO exit multiple', unit: 'x', min: 0, max: 10 }, { k: 'ebitda_sd', label: 'LBO EBITDA path', unit: '%', min: 0, max: 0.5 },
  { k: 'hurdle', label: 'LBO hurdle IRR', unit: '%', min: -0.5, max: 1 }, { k: 'paths', label: 'Draws', unit: '', min: 100, max: 5000 },
]
const DEFAULT_OPTS = { growth_sd: 0.02, margin_sd: 0.015, wacc_sd: 0.01, g_sd: 0.005, exit_sd: 1.0, ebitda_sd: 0.10, hurdle: 0.20, paths: 2000 }
type Opts = typeof DEFAULT_OPTS

/** Valuation · Monte Carlo: fair value and the LBO's IRR as distributions; runs on open and again on every change. */
export function MonteCarloPage({ parsed, doc, projection }: { parsed: Parsed; doc: ModelDoc; projection: Projection | null }) {
  const href = useHref()
  const [opts, setOpts] = useState(DEFAULT_OPTS)
  const [out, setOut] = useState<MonteCarloOut | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const seq = useRef(0)
  async function run(o: Opts) {
    const me = ++seq.current
    setBusy(true); setError(null)
    try {
      const { company, scenarios, n, valuation, filings, notes, excluded_years, peers, deals } = doc
      const r = await api<MonteCarloOut>('/api/montecarlo', postJson({ company, scenarios, n, valuation, filings, notes, excluded_years, peers, deals, mc: o }))
      if (me === seq.current) setOut(r)
    } catch (e) { if (me === seq.current) setError((e as Error).message) } finally { if (me === seq.current) setBusy(false) }
  }
  useEffect(() => { run(opts) }, [opts]) // eslint-disable-line react-hooks/exhaustive-deps -- on open, then on each change of a spread
  const v = out?.dcf.values, price = projection?.valuation.price ?? null
  const edited = SPREADS.filter(s => opts[s.k] !== DEFAULT_OPTS[s.k]).length
  return <>
    <PageHead page="montecarlo"
      purpose={<>Thousands of draws around {parsed.company.name}’s base case instead of three scenarios: the spread of fair value and of the <T k="lbo" />’s <T k="irr" />.</>}
      loading={!out && busy}
      answer={error && !out ? <>{error}</> : !out ? <>Set the spreads to run it.</> : v ? <>Fair value: {out.dcf.failed > 0
        ? <>{(out.dcf.inputs.paths - out.dcf.failed).toLocaleString('en-IN')} of {out.dcf.inputs.paths.toLocaleString('en-IN')} draws gave a value; half of those fall</> : <>half the draws fall</>} between Rs {rs(v.p25)} and Rs {rs(v.p75)} (median Rs {rs(v.p50)})
        {price != null && v.above != null && <>; {pc(v.above)} of them are above CMP</>}.</> : <>No draw gave a value.</>}
      status={[edited ? { kind: 'edited', text: `${edited} spread${edited === 1 ? '' : 's'} changed` } : { kind: 'default', text: 'Default spreads' }]} />
    <div className="wb in-cells">
      <aside className="card wb-in" aria-labelledby="mc-in-h">
        <h2 id="mc-in-h">Spreads</h2>
        <p className="why small">One standard deviation around the base case. Each change runs the draws again.</p>
        <fieldset className="wb-g"><legend className="label">DCF</legend>
          {SPREADS.slice(0, 4).map(s => <Field key={s.k} id={`mc-${s.k}`} label={s.label} hint={s.hint} unit={s.unit} value={opts[s.k]} defaultValue={DEFAULT_OPTS[s.k]}
            min={s.min} max={s.max} step={0.0025} onCommit={x => x != null && setOpts(o => ({ ...o, [s.k]: x }))} />)}
        </fieldset>
        <fieldset className="wb-g"><legend className="label">LBO</legend>
          {SPREADS.slice(4).map(s => <Field key={s.k} id={`mc-${s.k}`} label={s.label} hint={s.hint} unit={s.unit} value={opts[s.k]} defaultValue={DEFAULT_OPTS[s.k]}
            min={s.min} max={s.max} signed={s.k === 'hurdle'} step={s.unit === '%' ? 0.01 : s.unit === 'x' ? 0.25 : 500}
            onCommit={x => x != null && setOpts(o => ({ ...o, [s.k]: s.k === 'paths' ? Math.round(x) : x }))} />)}
        </fieldset>
        <p className="wb-foot"><button type="button" className="primary" disabled={busy} onClick={() => run(opts)}>{busy ? 'Running…' : 'Run again'}</button>
          {edited > 0 && <button type="button" className="link" onClick={() => setOpts(DEFAULT_OPTS)}>Reset spreads</button>}</p>
        {error && <Notice kind="error" alert>{error}</Notice>}
      </aside>
      <div className="wb-out" aria-busy={busy}>
        {v && out && <section className="blk" aria-labelledby="mc-v-h">
          <h2 id="mc-v-h">Fair value per share</h2>
          <Histogram s={v} label="Fair value per share" format={x => `Rs ${rs(x)}`} marks={[...(out.base_value != null ? [{ at: out.base_value, name: 'Base', cls: 'base' as const }] : []),
            ...(price != null ? [{ at: price, name: 'CMP', cls: 'cmp' as const }] : [])]} />
          <TableWrap label="Fair value percentiles, Rs per share" units="Rs per share">
            <table className="deal-table">
              <thead><tr><th scope="col">Percentile</th><th scope="col">5th</th><th scope="col">25th</th><th scope="col">Median</th><th scope="col">75th</th><th scope="col">95th</th><th scope="col">Mean</th><th scope="col">Base case</th></tr></thead>
              <tbody><tr><th scope="row">Rs per share</th><td>{rs(v.p5)}</td><td>{rs(v.p25)}</td><td><b>{rs(v.p50)}</b></td><td>{rs(v.p75)}</td><td>{rs(v.p95)}</td><td>{rs(v.mean)}</td>
                <td>{out.base_value != null ? rs(out.base_value) : '–'}</td></tr></tbody>
            </table>
          </TableWrap>
          {/* the share of draws above CMP is in the answer line */}
          {out.dcf.failed > 0 && <p className="small">{out.dcf.failed} of {out.dcf.inputs.paths} draws gave no value (WACC too close to growth, or cash burn).</p>}
        </section>}
        {out?.lbo?.irr && <section className="blk" aria-labelledby="mc-l-h">
          <h2 id="mc-l-h">LBO IRR</h2>
          <Histogram s={out.lbo.irr} label="LBO IRR" format={pc} marks={[...(out.lbo.base_irr != null ? [{ at: out.lbo.base_irr, name: 'Base', cls: 'base' as const }] : []),
            { at: out.lbo.inputs.hurdle, name: 'Hurdle', cls: 'cmp' as const }]} />
          <TableWrap label="LBO IRR percentiles" units="IRR">
            <table className="deal-table">
              <thead><tr><th scope="col">Percentile</th><th scope="col">5th</th><th scope="col">Median</th><th scope="col">95th</th><th scope="col">Above the {pc(out.lbo.inputs.hurdle)} hurdle</th></tr></thead>
              <tbody><tr><th scope="row">IRR</th><td>{pc(out.lbo.irr.p5)}</td><td><b>{pc(out.lbo.irr.p50)}</b></td><td>{pc(out.lbo.irr.p95)}</td><td>{pc(out.lbo.irr.above)}</td></tr></tbody>
            </table>
          </TableWrap>
          {(out.lbo.wipeouts > 0 || out.lbo.unbuilt > 0) && <p className="small">
            {out.lbo.wipeouts > 0 && <>{out.lbo.wipeouts} of {out.lbo.paths} draws wipe out the equity (counted at −100%). </>}
            {out.lbo.unbuilt > 0 && <>{out.lbo.unbuilt} of {out.lbo.paths} draws can’t build the deal (left out).</>}</p>}
        </section>}
        <More title="Method">
          <p className="small">Each draw moves growth, margin, WACC and terminal growth by a normal shock with the spread as its standard deviation, every
            forecast year together, and reprices the DCF; the LBO draws scale its EBITDA path and move its exit multiple. The draws are seeded, so the
            same inputs repeat the same answer. See <a href={href('valuation')}>DCF valuation</a> and <a href={href('lbo')}>LBO</a> for the base cases.</p>
        </More>
      </div>
    </div>
    {v && <EffectBar narrow>Median fair value <b>Rs {rs(v.p50)}</b> · half between Rs {rs(v.p25)} and Rs {rs(v.p75)}</EffectBar>}
    <Next lead="The drivers behind the base case."><a className="btn" href={href('forecast')}>Forecast</a> <a className="btn" href={href('lbo')}>LBO</a></Next>
  </>
}

/** The report card's ten-year lines: label, kind, the value from a reported year. */
const TEN: [string, LineKind, (r: Row) => number | null | undefined][] = [
  ['Revenue', 'num', r => r.revenue], ['EBITDA', 'num', r => r.ebitda],
  ['EBITDA margin', 'pct', r => (r.ebitda != null && r.revenue ? r.ebitda / r.revenue : null)], ['Net profit', 'num', r => r.pat],
  ['Free cash flow', 'num', r => r.fcf], ['ROE', 'pct', r => r.roe], ['ROCE', 'pct', r => r.roce], ['Net debt / EBITDA', 'x', r => r.nd_ebitda],
]
const RANK = { high: 0, medium: 1, low: 2 } as Record<string, number>

const TONE: Record<string, AxisRow['tone']> = { DCF: 'ours', 'Trading comps': 'clear', 'Precedent transactions': 'watch', 'Historical multiples': 'ink', Market: 'ink' }

/** Monitor & publish · Tear sheet: one printable page with the headline numbers; print it or save it as PDF. */
export function TearSheetPage({ parsed, doc, projection }: { parsed: Parsed; doc: ModelDoc; projection: Projection | null }) {
  const p = projection, v = p?.valuation, d = p?.deals, q = p?.quality
  const name = parsed.company.name, last = parsed.years[parsed.years.length - 1]
  const h = parsed.company.hist[parsed.company.hist.length - 1]
  const bars = d?.football.bars ?? []
  const lboR = d?.lbo && !d.lbo.error ? d.lbo : null
  const credit = q?.credit[q.credit.length - 1]
  // the last ten reported years, with the filings' cash-flow capex where read (parsed.hist), and the top three warning signs
  const hs = (parsed.hist ?? parsed.company.hist).slice(-10), ys = parsed.years.slice(-10)
  const risks = (parsed.forensic ?? []).filter(f => f.severity in RANK).sort((a, b) => RANK[a.severity] - RANK[b.severity]).slice(0, 3)
  const day = (s: string | Date) => new Date(s).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
  // what the file was, never a review it didn't get (B2): review status comes only from doc.reviewed_at
  const from = (parsed.company.source?.from ?? 'the company’s statements').replace(/^reviewed\s+/i, '')
  const basis = parsed.company.source?.basis // unknown for an upload: left out, never a leading ' · '
  const status = doc.reviewed_at ? `Reviewed ${day(doc.reviewed_at)}` : 'Draft, not yet reviewed'
  return <div className="tear">
    <PageHead page="tearsheet" purpose={<>{name} on one A4 page: valuation, ten years of figures, the top risks, the <T k="football" />, credit, the <T k="lbo" /> and <T k="comps">trading comps</T>.</>}
      answer={<>Ready to print: {bars.length} valuation method{bars.length === 1 ? '' : 's'} on the football field{lboR ? ', the LBO' : ''}; {status.toLowerCase()}.</>}
      actions={<button type="button" className="primary" onClick={() => window.print()}>Print or save as PDF</button>} />
    <article className="tear-page" aria-label={`${name} tear sheet`}>
      <header><h1>{name}</h1><p className="small">{[basis && basis[0].toUpperCase() + basis.slice(1), `${fy(last)} reported`, 'base case', status, day(new Date())].filter(Boolean).join(' · ')}</p></header>
      <div className="tear-grid">
        <section><h2>Valuation</h2><table className="deal-table kv"><tbody>
          <tr><th scope="row">CMP</th><td>{v?.price != null ? `Rs ${rs(v.price)}` : 'not entered'}</td></tr>
          {(['bear', 'base', 'bull'] as const).map(s => <tr key={s}><th scope="row">DCF {s}</th><td>{v?.scenarios[s]?.per_share != null ? `Rs ${rs(v.scenarios[s].per_share!)}` : '–'}</td></tr>)}
          <tr><th scope="row">WACC · terminal growth</th><td>{pc(v?.wacc)} · {pc(v?.g)}</td></tr>
          {d?.exit.scenarios.base && <tr><th scope="row">Perpetuity implies</th><td>{fmt(d.exit.scenarios.base.implied_multiple, 'x')} EBITDA</td></tr>}
        </tbody></table></section>
        <section><h2>{fy(last)} numbers, Rs crore</h2><table className="deal-table kv"><tbody>
          <tr><th scope="row">Revenue · EBITDA</th><td>{money(h.revenue)} · {money(h.ebitda)}</td></tr>
          <tr><th scope="row">Net profit</th><td>{money(h.pat)}</td></tr>
          {credit && <tr><th scope="row">Net debt / EBITDA</th><td>{fmt(credit.nd_ebitda, 'x')}</td></tr>}
          {credit && <tr><th scope="row">EBITDA / interest</th><td>{fmt(credit.ebitda_cover, 'x')}</td></tr>}
          {q?.piotroski && <tr><th scope="row">Piotroski · Altman Z</th><td>{q.piotroski.score}/{q.piotroski.tested} · {q.altman ? q.altman.z.toFixed(2) : '–'}</td></tr>}
        </tbody></table></section>
      </div>
      {bars.length > 0 && <section><h2>Football field, Rs per share</h2>
        <PriceAxis size="full" price={v?.price} rows={bars.map(b => ({ label: b.label, lo: b.low, hi: b.high, mid: b.mid, tone: TONE[b.group] ?? 'ink' }))} />
      </section>}
      <section><h2>Ten years at a glance, Rs crore</h2>
        <TableWrap label="Ten years at a glance">
          <table className="deal-table tear-ten">
            <thead><tr><th scope="col">Rs cr</th>{ys.map(y => <th scope="col" key={y}>{fy(y)}</th>)}</tr></thead>
            <tbody>{TEN.map(([label, kind, get]) => <tr key={label}><th scope="row">{label}</th>
              {hs.map((r, i) => <td key={ys[i]}>{fmt(get(r), kind)}</td>)}</tr>)}</tbody>
          </table>
        </TableWrap>
      </section>
      <section><h2>Top risks</h2>
        {risks.length ? <ul className="tear-risks">{risks.map(f => <li key={f.key}><b>{SEV_WORD[f.severity]}: {f.title}.</b> {f.fact}.</li>)}</ul>
          : <p className="small">No warning signs on the {(parsed.forensic ?? []).filter(f => f.severity !== 'not_checked').length} forensic rules tested.</p>}
      </section>
      <div className="tear-grid">
        {lboR && <section><h2>LBO</h2><table className="deal-table kv"><tbody>
          <tr><th scope="row">Entry · exit</th><td>{fmt(lboR.inputs.entry_multiple, 'x')} · {fmt(lboR.inputs.exit_multiple, 'x')}, {lboR.returns.years} years</td></tr>
          <tr><th scope="row">Debt at entry</th><td>{fmt(lboR.leverage_at_entry, 'x')} EBITDA</td></tr>
          <tr><th scope="row">IRR · MOIC</th><td>{pc(lboR.returns.irr)} · {lboR.returns.moic != null ? `${lboR.returns.moic.toFixed(2)}x` : '–'}</td></tr>
        </tbody></table></section>}
        {(d?.comps ?? []).some(c => c.n > 0) && <section><h2>Trading comps (median)</h2><table className="deal-table kv"><tbody>
          {d!.comps.filter(c => c.n > 0 && ['ev_ebitda', 'ntm_ev_ebitda', 'pe'].includes(c.key)).map(c => <tr key={c.key}><th scope="row">{c.label}</th>
            <td>{fmt(c.median, 'x')} → {c.implied.median != null ? `Rs ${rs(c.implied.median)}` : '–'}</td></tr>)}
        </tbody></table></section>}
      </div>
      <p className="small muted">Built from {from}. {status}. Rules-based calculations; see the model for inputs and sources.</p>
    </article>
  </div>
}
