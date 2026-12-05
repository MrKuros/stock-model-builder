import { ExitCheck, ExitField, xm } from './Deals'
import { AnalystPanel } from './AnalystCase'
import type { ReactNode } from 'react'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { PriceAxis } from './ui/PriceAxis'
import { Notice } from './ui/Notice'
import { EffectBar } from './ui/EffectBar'
import { Bridge, RulerSection, avg, baseCagr, last3Of, subjectOf, verdictWords } from './Note'
import { Next, PageHead } from './ui/PageHead'
import { useHref } from './route'
import { shortHistory } from './Model'
import { T, def } from './Term'
import { ecoSeries, useEconomy } from './Economy'
import {
  NAMES, copyBase, dec2, drifted, fmt, fy, gap, money, noNegZero, verdict, type Cagr, type ModelDoc, type Multiple, type Parsed, type Projection,
  type Intrinsic, type Scenario, type ValInputs, type Valuation,
} from './lib'

const ORDER: Scenario[] = ['bear', 'base', 'bull']
/** A rate as a default chip shows it: 0.0912345 -> 0.0912 (9.12%). */
const r4 = (x: number) => Math.round(x * 10000) / 10000

/** Rs per share: whole rupees from 100 up, paise below (a Rs 12 stock needs them). */
const rs = (v: number) => (Math.abs(v) >= 100 ? money(v) : dec2(v))
export { Field } // moved to ui/Field; importable from here until the pages import it from ui/

interface Props { parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; projection: Projection | null }

/** "No fair value" with the fix right there: the page's answer when a scenario can't be valued. */
function NoValue({ parsed, projection }: { parsed: Parsed; projection: Projection | null }) {
  const href = useHref()
  const { answer, fix } = verdictWords(parsed, projection)
  return <>{answer}{fix && <> <a className="primary" href={href(fix.page, fix.anchor)}>{fix.label}</a></>}</>
}

/** Valuation: CMP against bear/base/bull fair value, sensitivity (both grids), multiples, TV share, then the WACC
 * inputs and the EV-to-equity bridge, folded. */
export default function ValuationPage({ parsed, doc, setDoc, projection }: Props) {
  const href = useHref()
  const { company, years: histYears } = parsed
  const { active, n, valuation: inputs } = doc
  const defaults = parsed.valuation, market = company.market
  const proj = projection?.scenarios[active].length === n ? projection : null
  const v = proj?.valuation ?? null
  const asOf = histYears[histYears.length - 1], next = proj?.years[0]
  const onChange = (f: (p: ValInputs) => ValInputs) => setDoc(d => ({ ...d, valuation: f(d.valuation) }))
  const set = (k: keyof ValInputs) => (x: number | null) => onChange(p => ({ ...p, [k]: x }))
  const req = (k: keyof ValInputs) => (x: number | null) => { if (x != null) set(k)(x) }
  const buildUp = v ? v.wacc_build : null
  const nEdited = (Object.keys(defaults) as (keyof ValInputs)[]).filter(k => inputs[k] !== defaults[k]).length
  const price = v?.price ?? null
  const sa = v?.scenarios[active], shown = sa?.per_share ?? null
  const name = subjectOf(company)
  const our = `${NAMES[active].toLowerCase()}-case fair value`
  const values = v ? { bear: v.scenarios.bear.per_share, base: shown, bull: v.scenarios.bull.per_share } : null
  const k = verdict(price, values).kind
  const P = price != null ? <span className="num mkt">Rs {rs(price)}</span> : null
  const V = shown != null ? <span className="num ours">Rs {rs(shown)}</span> : null
  const pe = sa?.multiples?.price_next.pe
  const at = <><T k="cmp" /> {P}{pe != null && proj ? <> ({pe.toFixed(1)}x {fy(proj.years[0])} <T k="pe" />)</> : null}</>
  const answer: ReactNode = !v ? null
    // the scenario you're on, not the base: its own reason and the way to fix it
    : (shown == null || shown <= 0) && active !== 'base' && !v.error && v.shares != null
      ? <>No {NAMES[active].toLowerCase()}-case fair value: {(sa?.error ?? 'its inputs gave an error.').replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}{' '}
        <a className="primary" href={href('forecast', 'capex_pct')}>Fix the forecast</a></>
    : shown == null || shown <= 0 ? <NoValue parsed={parsed} projection={projection} />
    : price == null ? <>{our.replace(/^./, c => c.toUpperCase())} {V}/share. No CMP: enter one in the assumptions.</>
    : k === 'dear' ? <>{at} is above all three fair values: {gap(price, shown)} to {our} of {V}.</>
    : k === 'cheap' ? <>{at} is below all three fair values: {gap(price, shown)} to {our} of {V}.</>
    : k === 'fix' ? <>{at}: {gap(price, shown)} to {our} of {V}. The bear or bull case has no fair value, so there is no full range.</>
    : <>{at} is within the bear–bull range: {gap(price, shown)} to {our} of {V}.</>
  const short = shortHistory(histYears.length)
  const grids = v && v.steps && sa?.per_share != null && v.shares != null
  const cells = grids ? [...sa!.grid.flat(), ...sa!.grid_gm.flat()].filter((x): x is number => x != null) : []
  const peerMed = doc.peers?.approved_at ? proj?.peers?.median ?? null : null
  const m = sa?.multiples
  const ttm = v?.ttm ?? null
  const ttmTo = ttm && `TTM to ${new Date(ttm.end).toLocaleDateString('en-IN', { month: 'short', year: 'numeric', timeZone: 'UTC' })}`
  const tv = sa?.tv_share
  const warnings = (v as (Valuation & { warnings?: string[] }) | null)?.warnings ?? []
  const valued = v && !v.error && shown != null && v.shares != null
  // ponytail: practical bounds for typed DCF inputs; the engine itself only refuses WACC at or below TG (v.error)
  const pctF = { unit: '%' as const, step: 0.0025 }
  // today's 10-year bond yield and the latest CPI inflation, from the Economy page's sources: shown, used only on a click
  const eco = useEconomy(), g10 = ecoSeries(eco, 'gsec10'), cpi = ecoSeries(eco, 'cpi')
  const rf10 = g10 ? Math.round(g10.latest.value * 1e4) / 1e6 : null

  return (
    <>
      <PageHead page="valuation"
        purpose={<><T k="fcff" /> discounted at <T k="wacc" />, with a Gordon-growth <T k="tv" />: fair value per share by scenario, its sensitivity, and the
          multiples it implies. What CMP implies: <a href={href('reverse-dcf')}>Reverse DCF</a>.</>}
        loading={!v} answer={answer && <>{answer}{short}</>} status={[nEdited ? { kind: 'edited', text: `${nEdited} input${nEdited > 1 ? 's' : ''} edited` } : { kind: 'default', text: 'Default inputs' }]} />
      {warnings.length > 0 && <Notice kind="warn" title="Check these inputs">{warnings.map((w, i) => <p key={i}>{w}</p>)}</Notice>}
      {v?.error && <Notice kind="error" title="No DCF value">{v.error}</Notice>}
      {parsed.share_gap && shown != null && shown > 0 && <Notice kind="warn" action={<a href={href('documents', 'data')}>Data note</a>}>Share count up {fmt(parsed.share_gap.gap, 'pct')} since the last
        balance sheet (IPO/QIP?). The proceeds aren’t in net debt yet, so fair value per share is understated.</Notice>}

      <div className="wb">
        <section className="card wb-in" id="how" aria-labelledby="how-h" tabIndex={-1}>
          <div className="wb-h"><h2 id="how-h">Assumptions</h2>
            {nEdited > 0 && <button type="button" className="link small" onClick={() => onChange(() => defaults)}>Reset all to defaults</button>}</div>
          <p className="small muted">Common to all three scenarios. Drivers (growth, margins) are on <a href={href('forecast')}>Forecast</a>.</p>
          <div className="wb-g"><p className="label">Market</p>
            <Field id="v-price" label={<T k="cmp" />} hint={company.source?.symbol
              ? `NSE, ${new Date(company.source.price_at ?? company.source.fetched_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}`
              : company.source?.exchange === 'SEC' ? 'Yahoo Finance' : company.source?.exchange === 'Uploaded statements' ? 'Blank if unlisted' : 'From the export'} unit="Rs" value={inputs.price} nullable positive
              defaultValue={inputs.price == null ? market?.price ?? null : undefined} fallback="Not set" onCommit={set('price')} />
            <Field id="v-shares" label="Shares" hint="Crore" unit="cr" value={inputs.shares} nullable positive
              defaultValue={inputs.shares == null && market?.shares != null ? Math.round(market.shares * 100) / 100 : undefined} fallback="Not set" onCommit={set('shares')} />
          </div>
          <div className="wb-g"><p className="label">Cost of capital (<T k="wacc" />)</p>
            <Field id="v-rf" label={<T k="rf">Risk-free (Rf)</T>} {...pctF} min={0} max={0.25} value={inputs.rf} defaultValue={defaults.rf} onCommit={req('rf')}
              hint={company.currency !== 'USD' && g10 && rf10 != null && <>Today’s 10-year government bond yield: <b className="num">{g10.latest.value.toFixed(2)}%</b> (RBI, {g10.latest.period}).{' '}
                {inputs.rf !== rf10 ? <button type="button" className="link" onClick={() => set('rf')(rf10)}>Use it as Rf</button> : <a href="/economy#eco-gsec10">Economy</a>}</>} />
            <Field id="v-erp" label={<T k="erp">ERP</T>} {...pctF} min={0} max={0.2} value={inputs.erp} defaultValue={defaults.erp} onCommit={req('erp')} />
            <Field id="v-beta" label={<T k="beta" />} unit="" step={0.05} min={0} max={5} value={inputs.beta} defaultValue={defaults.beta} onCommit={req('beta')} />
            <Field id="v-kd" label={<T k="kd">Kd, pre-tax</T>} {...pctF} min={0} max={0.5} value={inputs.kd} nullable
              defaultValue={inputs.kd == null && v ? r4(v.kd) : undefined} defaultSource="interest rate" onCommit={set('kd')} />
            <Field id="v-wacc" label="WACC override" {...pctF} min={0.01} max={0.5} value={inputs.wacc_override} nullable
              defaultValue={inputs.wacc_override == null && buildUp != null ? r4(buildUp) : undefined} defaultSource="CAPM build-up" onCommit={set('wacc_override')} />
          </div>
          {v && <p className="wacc-sum small"><T k="ke" /> {fmt(v.ke, 'pct')} = {fmt(inputs.rf, 'pct')} + {inputs.beta} × {fmt(inputs.erp, 'pct')}; post-tax Kd {fmt(v.kd_after_tax, 'pct')}
            {' '}at {fmt(v.tax, 'pct')} tax; weights {fmt(v.we, 'pct')} equity ({v.price && v.shares ? 'market' : 'book'}), {fmt(1 - v.we, 'pct')} debt.{' '}
            <b>WACC <span className="num ours">{fmt(v.wacc, 'pct')}</span></b>{inputs.wacc_override != null && <> (override; build-up {fmt(buildUp, 'pct')})</>}.</p>}
          <div className="wb-g"><p className="label">Terminal value</p>
            <Field id="v-g" label={<T k="tg">Terminal growth</T>} {...pctF} min={-0.05} max={0.15} value={inputs.g} defaultValue={defaults.g} onCommit={req('g')}
              hint={cpi && <>Latest CPI inflation: <b className="num">{cpi.latest.value.toFixed(2)}%</b> ({cpi.latest.period}, MoSPI). Terminal growth below
                inflation means the business shrinks once price rises are taken out. <a href="/economy#eco-cpi">Economy</a></>} />
            <ExitField doc={doc} setDoc={setDoc} deals={projection?.deals} />
          </div>
          <label className="vcheck">
            <input type="checkbox" checked={inputs.mid_year} onChange={e => onChange(p => ({ ...p, mid_year: e.target.checked }))} />
            Mid-year discounting
          </label>
        </section>

        <div className="wb-out">
          {valued && <section className="card v-hero" aria-labelledby="line-h">
            <h2 id="line-h">CMP vs fair value <span className="cnt">Rs per share</span></h2>
            <PriceAxis size="full" price={price} bear={values!.bear} base={values!.base} bull={values!.bull} cmpHref={href('valuation', 'v-price')} />
            {drifted(doc.scenarios) && <p className="small muted">Bear and bull no longer sit at base ∓/±3 pp revenue growth and ∓/±1.5 pp EBITDA
              margin (a scenario was edited). <button type="button" className="link" onClick={() => copyBase(setDoc, doc.scenarios)}>Re-seed from base</button></p>}
          </section>}

          <AnalystPanel parsed={parsed} doc={doc} setDoc={setDoc} projection={proj ? projection : null} />

          {valued && <section className="blk" id="sure" aria-labelledby="sure-h">
            <h2 id="sure-h"><T k="sens">Sensitivity</T></h2>
            {grids && price != null
              ? <p className="small"><b>{cells.filter(x => x >= price).length} of {cells.length}</b> cells are at or above CMP (WACC × TG and revenue growth × EBITDA
                margin, around {our}).</p>
              : <p className="small muted">No CMP to compare the grid with.</p>}
            {grids && <div className="sens-grids">
              <Grid id="sens-wacc" title="WACC × terminal growth" rowsName="WACC" colsName="TG"
                grid={sa!.grid} rows={v.steps!.wacc.map(d => fmt(v.wacc + d, 'pct'))} cols={v.steps!.g.map(d => fmt(v.g + d, 'pct'))} price={price} />
              <Grid id="sens-gm" title="Revenue growth × EBITDA margin" rowsName="Growth Δpp" colsName="Margin Δpp"
                grid={sa!.grid_gm} rows={v.steps!.growth.map(pp)} cols={v.steps!.margin.map(pp)} price={price} />
            </div>}
            {grids && price != null && <p className="small muted grid-key"><span className="gk hit">▲ Rs</span> ≥ CMP ·{' '}
              <span className="gk">Rs</span> &lt; CMP · shade deepens with distance from CMP · boxed: current inputs</p>}
          </section>}

          {valued && m && <section className="blk" id="yardsticks" aria-labelledby="yard-h">
            <h2 id="yard-h">Multiples</h2>
            <TableWrap title="Implied multiples" units={ttm ? "x" : `last reported year ${fy(asOf)} · x`}>
              <table className="deal-table">
                <thead><tr><th scope="col">Multiple</th><th scope="col">At CMP{ttm && <>, {fy(asOf)}</>}</th>{ttm && <th scope="col">At CMP, {ttmTo}</th>}<th scope="col" className="ours">At {NAMES[active].toLowerCase()} FV</th><th scope="col">Peer median</th></tr></thead>
                <tbody>{MULTS.map(([key]) => (
                  <tr key={key}><th scope="row"><T k={key} /></th><td className="mkt">{xm(m.price_last[key], price != null)}</td>
                    {ttm && <td className="mkt">{key === 'pb' ? '–' : xm(ttm[key], price != null)}</td>}<td className="ours">{xm(m.value_last[key])}</td>
                    <td>{peerMed ? xm(peerMed[key], false) : '–'}</td></tr>))}</tbody>
              </table>
            </TableWrap>
            <p className="small">{peerMed && m.price_last.pe != null && peerMed.pe != null
              ? <>{name} trades at a {m.price_last.pe < peerMed.pe ? 'discount' : 'premium'} to the peer median on P/E ({fmt(m.price_last.pe, 'x')} vs {fmt(peerMed.pe, 'x')}); on DCF, CMP is {k === 'dear' ? 'above the bull case' : k === 'cheap' ? 'below the bear case' : k === 'fix' ? 'not comparable to a full range (bear or bull case has no value)' : 'within the bear–bull range'}. </>
              : <>No peer set yet, so no peer median. </>}
              {ttm && <>{ttmTo}: the last four reported quarters' net profit and EBITDA, with net debt at the {fy(asOf)} balance sheet
                {ttm.moved_out && <>, as reported: it still includes the business the {fy(asOf)} columns leave out</>}
                {ttm.ev_sales != null && <>; EV/Sales {fmt(ttm.ev_sales, 'x')}</>}. </>}
              <a className="go" href={href('peers')}>{peerMed ? 'Peers & trading comps' : 'Choose peers'}</a></p>
            {v.multiples && next && <details className="fold"><summary>Historical multiples (own range)</summary>
              <Multiples v={v} active={active} asOf={asOf} next={next} /></details>}
          </section>}

          {valued && tv != null && tv >= 0 && tv <= 1 && <section className="blk" aria-labelledby="from-h">
            <h2 id="from-h">Explicit period vs terminal value</h2>
            <p className="small">{tv > 0.6 ? <>Terminal value is {Math.round(tv * 100)}% of EV: fair value is highly sensitive to WACC and terminal growth.</>
              : <>Terminal value is {Math.round(tv * 100)}% of EV; most value sits in the explicit forecast.</>}</p>
            <div className="two-bar" role="img" aria-label={`PV of FCFF ${fy(proj!.years[0])}–${fy(proj!.years[n - 1])} ${Math.round((1 - tv) * 100)}%, PV of TV ${Math.round(tv * 100)}%`}>
              <span style={{ width: `${(1 - tv) * 100}%` }}>PV of FCFF, {n}Y {Math.round((1 - tv) * 100)}%</span>
              <span>PV of TV {Math.round(tv * 100)}%</span>
            </div>
          </section>}

          {v && !v.error && v.shares != null && <details className="fold" id="bridge">
            <summary><span><b>EV to equity bridge</b> · by scenario, and the base-case build-up</span></summary>
            <TableWrap label="By scenario: EV to equity value to per share" units="Rs crore; per share in Rs">
              <table className="deal-table">
                <thead><tr><th scope="col">Scenario</th><th scope="col">EV</th><th scope="col">Equity value</th><th scope="col">FV/share</th><th scope="col">Upside/(downside)</th></tr></thead>
                <tbody>{ORDER.map(s => {
                  const x = v.scenarios[s]
                  return <tr key={s} className={s === active ? 'is-active' : undefined}><th scope="row">{NAMES[s]}</th><td>{money(x.ev)}</td><td>{money(x.equity)}</td>
                    <td className="ours">{x.per_share == null ? '–' : rs(x.per_share)}</td><td>{price != null && x.per_share != null && x.per_share > 0 ? signed(x.per_share / price - 1) : '–'}</td></tr>
                })}</tbody>
              </table>
            </TableWrap>
            {v.scenarios.base.per_share != null && proj && <Bridge v={v} value={v.scenarios.base.per_share} price={price} years={proj.years} />}
            <p className="small muted">Equity value = EV − borrowings{v.lease ? ' incl. lease liabilities' : ''} Rs {money(v.borrowings)} cr + cash Rs {money(v.cash)} cr +
              investments Rs {money(v.investments)} cr ({fy(asOf)}){v.nci > 0 && <> − minority interest (NCI share of PAT, {fmt(v.nci, 'pct')}, applied to equity value)</>}. TV: final-year FCFF growing at
              {' '}{fmt(v.g, 'pct')} in perpetuity. FCFF = EBIT × (1 − t) + D&A − capex − Δ working capital.</p>
          </details>}

          {valued && proj && <OtherMethods x={v.intrinsic} active={active} price={price} years={proj.years}
            first={{ label: 'DCF (free cash flow)', values: { bear: v.scenarios.bear.per_share, base: v.scenarios.base.per_share, bull: v.scenarios.bull.per_share } }} />}

          <ExitCheck deals={projection?.deals} active={doc.active} />
        </div>
      </div>
      {valued && <EffectBar narrow>{NAMES[active]} FV <span className="num ours">Rs {rs(shown!)}</span>{price != null && <> · {gap(price, shown!)} vs CMP <span className="num mkt">Rs {rs(price)}</span></>} · WACC {fmt(v!.wacc, 'pct')} · TG {fmt(v!.g, 'pct')}</EffectBar>}
      <Next lead="Fair value moves with revenue growth and EBITDA margin; edit the drivers in Forecast."><a className="btn" href={href('forecast')}>Forecast</a></Next>
    </>
  )
}


/** Upside/(downside) in the accounting style of the column head: 12% or (83%). */
export const signed = (g: number) => { const t = noNegZero((Math.abs(g) * 100).toFixed(0)); return g < 0 && t !== '0' ? `(${t}%)` : `${t}%` }
const pp = (d: number) => (d === 0 ? 'base' : `${d > 0 ? '+' : '−'}${Math.abs(d * 100)}`)

/** A 5 × 5 grid: cells at or above CMP get ▲ and an outline; the current cell is boxed and labelled "base". */
export function Grid({ id, title, rowsName, colsName, grid, rows, cols, price }: {
  id: string; title: string; rowsName: string; colsName: string; grid: (number | null)[][]; rows: string[]; cols: string[]; price: number | null
}) {
  const mid = Math.floor(rows.length / 2)
  const all = grid.flat().filter((x): x is number => x != null)
  const up = price == null ? 0 : all.filter(x => x >= price).length
  return (
    <figure className="grid-f">
      <figcaption id={id}><b>{title}</b>{price != null && <span className="small"> {up}/{all.length} ≥ CMP.</span>}
        <span className="small muted"> FV/share, Rs.</span></figcaption>
      <div className="table-wrap sens-wrap" tabIndex={0} role="region" aria-labelledby={id}>
        <table className="sens-table">
          <thead><tr><th scope="col" className="g-corner">{rowsName} ↓<br />{colsName} →</th>{cols.map(c => <th scope="col" key={c}>{c}</th>)}</tr></thead>
          <tbody>{grid.map((row, k) => (
            <tr key={rows[k]}><th scope="row">{rows[k]}</th>
              {row.map((val, i) => {
                const cur = k === mid && i === mid, hit = val != null && price != null && val >= price
                // ponytail: shade depth linear in the gap to the price, capped at ±50%
                const g = val != null && price ? Math.min(1, Math.abs(val / price - 1) / 0.5) : 0
                const style = val == null || price == null ? undefined : { background: `color-mix(in srgb, var(${hit ? '--ours-soft' : '--market-soft'}) ${Math.round(45 + g * 55)}%, var(--panel))` }
                return <td key={i} className={`${cur ? 'is-current' : ''}${hit ? ' hit' : ''}`} style={style}>
                  {hit && <span aria-hidden="true">▲ </span>}{val == null ? '–' : rs(val)}
                  {cur && <span className="ours-tag" aria-hidden="true">now</span>}{cur && <span className="sr"> (current inputs)</span>}
                  {hit && <span className="sr"> (at or above CMP)</span>}
                </td>
              })}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </figure>
  )
}

/** Reverse DCF: the implied view only. The ruler, then one table: each driver one step either way and the break-even
 * level at which base-case fair value equals CMP. */
export function PricedIn({ parsed, doc, projection }: Props) {
  const href = useHref()
  const v = projection?.valuation ?? null
  const sv = v?.scenarios.base, value = sv?.per_share ?? null, price = v?.price ?? null
  const best = (cs: Cagr[] = []) => (cs.length ? cs.reduce((a, b) => (b.value > a.value ? b : a)) : null)
  const b5 = best(parsed.cagrs?.['5'])
  const implied = sv?.implied_growth ?? null, l3 = last3Of(parsed)
  const P = price != null ? <span className="num mkt">Rs {rs(price)}</span> : null
  const ours = baseCagr(parsed, projection)
  const answer: ReactNode = !v ? null
    : value == null || value <= 0 ? <NoValue parsed={parsed} projection={projection} />
    : price == null ? <>No CMP, so nothing to solve for.</>
    : implied == null ? <>No flat revenue growth between −30% and +80% reconciles base-case FV to {P}.</>
    : <><T k="cmp" /> {P} implies {fmt(implied, 'pct')} revenue <T k="cagr" /> over {doc.n} years (other drivers at base){ours != null ? <> vs {fmt(ours, 'pct')} in our base case</> : null}.
      {l3 != null && <> Last 3 years: {fmt(l3, 'pct')}.</>}{b5 && <> Best 5-year CAGR: {fmt(b5.value, 'pct')} ({fy(b5.from)}–{b5.to.slice(-2)}).</>}</>
  return (
    <>
      <PageHead page="reverse-dcf"
        purpose={<><T k="implied">Implied expectations</T>: the driver levels at which base-case fair value equals <T k="cmp" />{P && <> of {P}</>}. Fair value and
          sensitivity: <a href={href('valuation')}>DCF valuation</a>.</>}
        loading={!v} answer={answer} />
      {v && value != null && value > 0 && <>
        <RulerSection parsed={parsed} doc={doc} projection={projection} />
        {price != null && v.note && <Moves parsed={parsed} doc={doc} v={v} value={value} price={price} />}
      </>}
      <Next lead="Test an implied level against the base case."><a className="btn" href={href('forecast', 'growth')}>Forecast</a></Next>
    </>
  )
}

const MOVES: Record<string, [string, string]> = {
  growth: ['Revenue growth', 'YoY'], ebitda_margin: ['EBITDA margin', ''], wacc: ['WACC', ''], g: ['Terminal growth', ''],
}
const stepWords = (s: number) => `${+(s * 100).toFixed(1)} pp`

/** Driver sensitivity: each driver one step lower and higher (one shared scale, centred on base FV), and the break-even
 * level at which FV equals CMP, tagged against the company's own record. */
function Moves({ parsed, doc, v, value, price }: { parsed: Parsed; doc: ModelDoc; v: Valuation; value: number; price: number }) {
  const href = useHref()
  const be = v.note!.breakevens
  const rows = v.note!.impact.filter(d => d.key in MOVES)
  if (!rows.length) return null
  const base = doc.scenarios.base
  const ours = (k: string) => (k === 'wacc' ? v.wacc : k === 'g' ? v.g : avg(base[k]))
  const hist = parsed.hist ?? parsed.company.hist
  const margins = hist.map((h, i) => [h.revenue ? (h.ebitda ?? 0) / h.revenue : null, parsed.years[i]] as const).filter((x): x is readonly [number, string] => x[0] != null)
  const bestM = margins.length ? margins.reduce((a, b) => (b[0] > a[0] ? b : a)) : null
  const b5 = (parsed.cagrs?.['5'] ?? []).reduce<Cagr | null>((a, b) => (!a || b.value > a.value ? b : a), null)
  const vals = rows.flatMap(d => [d.down, d.up]).filter((x): x is number => x != null)
  const lo = Math.min(value, ...vals), hi = Math.max(value, ...vals)
  const w = Math.max(hi - value, value - lo) || 1
  const x = (n: number) => 50 + ((n - value) / w) * 50
  const tag = (k: string, need: number | null): ReactNode => {
    if (need == null) return null
    if (k === 'wacc' || k === 'g') {
      const bps = Math.round((need - ours(k)) * 10000)
      return <span className="tg judge">{bps > 0 ? '+' : bps < 0 ? '−' : ''}{Math.abs(bps)} bps vs base</span>
    }
    const rec = k === 'growth' ? b5?.value : bestM?.[0]
    return rec != null && need > rec ? <span className="tg never" title={k === 'growth' && b5 ? `Best 5-year CAGR: ${fmt(b5.value, 'pct')} (${fy(b5.from)}–${b5.to.slice(-2)})` : bestM ? `Best year: ${fmt(bestM[0], 'pct')} (${fy(bestM[1])})` : undefined}>above track record</span>
      : <span className="tg ok">within track record</span>
  }
  const tryIt = (k: string) => (k === 'wacc' || k === 'g' ? href('valuation', 'how') : href('forecast', k))
  return (
    <section className="blk" aria-labelledby="moves-h" id="moves">
      <h2 id="moves-h">Break-even drivers</h2>
      <p className="why">Each driver flexed one step either way, others at base. Bars centre on base-case FV{' '}
        <span className="num ours">Rs {rs(value)}</span> (blue: higher, grey: lower). Break-even: the flat level at which FV equals CMP{' '}
        <span className="num mkt">Rs {rs(price)}</span>.</p>
      <div className="table-wrap moves-wrap">
        <table className="moves">
          <thead><tr><th scope="col">Driver · base · step</th><th scope="col">FV at −1 step</th><th scope="col"><span className="sr">Bar</span></th>
            <th scope="col">FV at +1 step</th><th scope="col">Break-even</th><th scope="col"><span className="sr">Edit</span></th></tr></thead>
          <tbody>{rows.map(d => {
            const b = be[d.key as keyof typeof be], need = b?.value ?? null
            const ends = [d.down, d.up].filter((y): y is number => y != null)
            const l = Math.min(...ends), r = Math.max(...ends)
            return <tr key={d.key}>
              <th scope="row"><b>{MOVES[d.key][0]}</b><span className="small muted">{fmt(ours(d.key), 'pct')}{MOVES[d.key][1] && ` ${MOVES[d.key][1]}`} · step ±{stepWords(d.step)}</span></th>
              <td data-label="FV at −1 step" className="num">{d.down == null ? 'n/a' : `Rs ${rs(d.down)}`}</td>
              <td className="mv-bar" aria-hidden="true"><span className="mv-track">
                {l < value && <i className="lo" style={{ left: `${x(l)}%`, width: `${x(value) - x(l)}%` }} />}
                {r > value && <i className="hi" style={{ left: `${x(value)}%`, width: `${x(r) - x(value)}%` }} />}
                <i className="mid" /></span></td>
              <td data-label="FV at +1 step" className="num">{d.up == null ? 'n/a' : `Rs ${rs(d.up)}`}</td>
              <td data-label="Break-even">{need != null ? <><span className="num">{fmt(need, 'pct')}</span> {tag(d.key, need)}</>
                : <span className="tg none">none{b?.range ? ` in ${fmt(b.range[0], 'pct')} to ${fmt(b.range[1], 'pct')}` : ''}</span>}</td>
              <td><a className="go" href={tryIt(d.key)}>{d.key === 'wacc' || d.key === 'g' ? 'DCF inputs' : 'Forecast'}</a></td>
            </tr>
          })}</tbody>
        </table>
      </div>
      <p className="small muted">WACC is inversely related to FV, so its bar runs the other way. Payout, other income and interest don’t enter FCFF, so they
        aren’t shown.</p>
    </section>
  )
}

const MULTS: [Multiple, string, string][] = [
  ['pe', 'P/E', def('pe')],
  ['ev_ebitda', 'EV/EBITDA', def('ev_ebitda')],
  ['pb', 'P/B', def('pb')],
]

/** CMP and the active scenario's fair value as P/E, EV/EBITDA and P/B, against the company's own history. */
function Multiples({ v, active, asOf, next }: { v: Valuation; active: Scenario; asOf: string; next: string }) {
  const h = v.multiples!, m = v.scenarios[active].multiples!, ps = v.scenarios[active].per_share
  const years = h.hist.pe.length
  const priced = MULTS.some(([k]) => h.median[k] != null)
  const x = (val: number | null) => (val == null ? '–' : fmt(val, 'x'))
  /** A multiple with a ▲/▼ when it sits outside the history's low–high range. */
  const cell = (k: Multiple, val: number | null, pencil: boolean) => {
    const lo = h.min[k], hi = h.max[k]
    const dir = val == null || lo == null || hi == null ? 0 : val > hi ? 1 : val < lo ? -1 : 0
    return (
      <td className={`${pencil ? 'ours' : ''}${dir ? ' is-out' : ''}`}>
        {x(val)}
        {dir !== 0 && <><span className="mult-flag" aria-hidden="true"> {dir > 0 ? '▲' : '▼'}</span>
          <span className="visually-hidden"> ({dir > 0 ? 'above the historical high' : 'below the historical low'})</span></>}
      </td>
    )
  }
  return (
    <div className="mult">
            <p className="muted small">
        {priced
          ? <>Reference: own multiples at {years} reported year-ends. ▲ / ▼: above the historical high / below the low.</>
          : <>No historical year-end prices, so no own range.</>}{' '}
        EV = market cap + borrowings − cash − investments. Blank where the denominator or value is ≤ 0.
      </p>
      <div className="table-wrap" tabIndex={0} role="region" aria-labelledby="mult-cap">
        <table className="mult-table">
          <caption id="mult-cap" className="visually-hidden">Multiples: history, at CMP and at {NAMES[active].toLowerCase()}-case fair value</caption>
          <thead>
            <tr>
              <td rowSpan={2} />
              <th scope="colgroup" colSpan={2}>History</th>
              <th scope="colgroup" colSpan={2}>CMP{v.price != null && <> Rs {rs(v.price)}</>}</th>
              <th scope="colgroup" colSpan={2} className="ours">
                {NAMES[active]} FV{ps != null && <> Rs {rs(ps)}</>}
              </th>
            </tr>
            <tr>
              <th scope="col">Median</th><th scope="col">Low–high</th>
              <th scope="col">{fy(asOf)}</th><th scope="col">{fy(next)}</th>
              <th scope="col" className="ours">{fy(asOf)}</th><th scope="col" className="ours">{fy(next)}</th>
            </tr>
          </thead>
          <tbody>
            {MULTS.map(([k]) => (
              <tr key={k}>
                <th scope="row"><T k={k} /></th>
                <td>{x(h.median[k])}</td>
                <td>{h.min[k] == null ? '–' : `${x(h.min[k])}–${x(h.max[k])}`}</td>
                {cell(k, m.price_last[k], false)}{cell(k, m.price_next[k], false)}
                {cell(k, m.value_last[k], true)}{cell(k, m.value_next[k], true)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** Other intrinsic methods (model.intrinsic), beside the DCF or a lender's residual income: the dividend discount and a
 * residual income whose excess return fades, by scenario, with how each is worked out; for a non-lender, the
 * cross-checks on the multiples. `first`: the page's own method on the top row, for comparison. */
export function OtherMethods({ x, active, price, years, first }: {
  x: Intrinsic | undefined; active: Scenario; price: number | null; years: string[]; first: { label: string; values: Record<Scenario, number | null> }
}) {
  if (!x) return null
  const a = x.scenarios[active], c = a.cross
  const pc = (v: number | null | undefined) => fmt(v, 'pct')
  const ps = (v: number | null | undefined) => (v == null ? '–' : rs(v))
  const by = (k: 'ddm' | 'ri') => ({ bear: x.scenarios.bear[k].per_share, base: x.scenarios.base[k].per_share, bull: x.scenarios.bull[k].per_share })
  const rows: [string, ReactNode, Record<Scenario, number | null>][] = [
    ['first', first.label, first.values],
    ['ddm', <T k="ddm">Dividend discount (DDM)</T>, by('ddm')],
    ['ri', <><T k="ri">Residual income</T>, fading</>, by('ri')],
  ]
  const notes = [a.ddm.error && `Dividend discount: ${a.ddm.error}`, a.ddm.warning && `Dividend discount: ${a.ddm.warning}`,
    a.ri.error && `Residual income: ${a.ri.error}`].filter(Boolean)
  return (
    <section className="blk" id="other-methods" aria-labelledby="om-h">
      <h2 id="om-h">Other intrinsic methods</h2>
      <p className="small">Two more ways to value the shares from the same forecast. Both discount at the <T k="ke">cost of equity</T> of{' '}
        <b className="num">{pc(x.ke)}</b>: the return shareholders expect (risk-free rate + beta × equity risk premium). They value the shares
        directly, so they use this rate, not WACC.</p>
      <TableWrap title="Value per share by method" units="Rs per share">
        <table className="deal-table">
          <thead><tr><th scope="col">Method</th>{ORDER.map(s => <th scope="col" key={s} className={s === active ? 'ours' : undefined}>{NAMES[s]}</th>)}
            <th scope="col">Upside, {NAMES[active].toLowerCase()}</th></tr></thead>
          <tbody>{rows.map(([k, label, vals]) => {
            const mine = vals[active]
            return <tr key={k}><th scope="row">{label}</th>
              {ORDER.map(s => <td key={s} className={s === active ? 'ours' : undefined}>{ps(vals[s])}</td>)}
              <td>{price != null && mine != null && mine > 0 ? signed(mine / price - 1) : '–'}</td></tr>
          })}</tbody>
        </table>
      </TableWrap>
      {notes.map((t, i) => <p className="small muted" key={i}>{t}</p>)}
      <details className="fold">
        <summary><span><b>How these are worked out</b> · {NAMES[active]} case</span></summary>
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Dividends and residual income by year">
          <table className="val-table">
            <thead><tr><th scope="col">Forecast year</th>{years.map(y => <th scope="col" key={y}>{fy(y)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Dividend per share, Rs</th>{years.map((_, i) => <td key={i}>{ps(a.ddm.dps?.[i])}</td>)}</tr>
              <tr><th scope="row">Residual income, Rs cr</th>{years.map((_, i) => <td key={i}>{money(a.ri.ri?.[i])}</td>)}</tr>
            </tbody>
          </table>
        </div>
        <p className="small"><b>Dividend discount.</b> Each year’s dividend per share (net profit × payout, set on Forecast) is brought back to
          today at {pc(x.ke)}. After the last year the dividend grows at {pc(x.g)} a year forever: final dividend × (1 + g) ÷ (Ke − g). The final
          year pays out {pc(a.ddm.payout)} of profit. The method needs a real payout (at least {pc(x.min_payout)}) and Ke at least 0.5 pp above
          g.{a.ddm.tv_share != null && <> The years after the forecast are {pc(a.ddm.tv_share)} of the value.</>}</p>
        <p className="small"><b>Residual income.</b> Profit above what shareholders require on the money they have in the business: net
          profit − Ke × opening book. Value = book today (Rs {money(x.book)} cr{x.bvps != null && <>, Rs {rs(x.bvps)} a share</>}) + today’s
          value of each year’s residual income. After the forecast the extra return ({pc(a.ri.roe)} on book against Ke of {pc(x.ke)}) shrinks
          in equal steps to zero over {x.fade_years} years, as competition catches up, while book grows at {pc(x.g)} a year.</p>
      </details>
      {c && <>
        <p className="dt-cap"><b>Cross-checks on the multiples</b><span>at CMP · {NAMES[active].toLowerCase()} case</span></p>
        <p className="small"><b><T k="peg" /> {c.peg == null ? '–' : <span className="num">{c.peg.toFixed(2)}</span>}.</b>{' '}
          {c.peg == null ? 'Needs a share price and profit that grows over the forecast.'
            : <>P/E of {fmt(c.pe_next, 'x')} on {fy(years[0])} profit ÷ profit growth of {pc(c.eps_growth)} a year.{' '}
              {c.peg < 1 ? 'Under 1: cheap for its growth.' : c.peg > 2 ? 'Over 2: the price asks for more growth than the forecast has.'
                : 'Between 1 and 2: priced about in line with its growth.'}</>}</p>
        <p className="small"><b>EV/Sales <span className="num">{fmt(c.ev_sales_last, 'x')}</span> on the last reported year,{' '}
          <span className="num">{fmt(c.ev_sales_next, 'x')}</span> on {fy(years[0])}.</b> Enterprise value (market cap + debt − cash) for each
          rupee of sales. Useful where profit is thin or swings.</p>
        <p className="small"><b>Price at its own median P/E: {c.at_median_pe == null ? '–' : <span className="num">Rs {rs(c.at_median_pe)}</span>}
          {c.upside_median_pe != null && <>, {signed(c.upside_median_pe)} vs CMP</>}.</b>{' '}
          {c.at_median_pe == null ? 'Needs past year-end prices and positive earnings.'
            : <>The company’s median P/E at past year ends ({fmt(c.pe_median, 'x')}) × {fy(years[0])} earnings per share (Rs {ps(c.eps_next)}).</>}</p>
      </>}
    </section>
  )
}
