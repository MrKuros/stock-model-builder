import { Fragment, type ReactNode } from 'react'
import { Field, Grid, OtherMethods, signed } from './Valuation'
import { Plot, cagrOf } from './Fundamentals'
import { Bars } from './Summary'
import { Next, PageHead } from './Shell'
import { word } from './view'
import { PriceAxis } from './ui/PriceAxis'
import { Notice } from './ui/Notice'
import { useHref } from './route'
import { T } from './Term'
import { isSimple, word } from './view'
import { lenderOf } from './Lender'
import {
  NAMES, copyBase, dec2, drifted, fmt, fy, gap, money, properName, rs, verdict, type LifeScenario, type ModelDoc, type Parsed,
  type Projection, type Row, type Scenario, type ValInputs,
} from './lib'

/** Insurers, life and general: the pages that differ from a lender's. Every number comes from insurer.py by rules;
 * this file only lays them out. A general insurer is valued like a lender (residual income on book); a life insurer
 * by appraisal value: embedded value (EV) + the value of future new business (VNB), EV and VNB typed by you or read
 * from the investor presentation. */

const ORDER: Scenario[] = ['bear', 'base', 'bull']
const pc = (x: number | null | undefined) => fmt(x, 'pct')
const xx = (x: number | null | undefined) => fmt(x, 'x')
const fin = (x: number | null | undefined): x is number => x != null && Number.isFinite(x)

/** 'life' | 'general' for an insurer, null for everyone else. */
export const insurerOf = (parsed: Parsed) => parsed.insurer ?? null
/** The typed EV and VNB for a year (notes "adj:insurer:FY2026"), as insurer.kpis reads them. */
const typedKey = (y: string) => `adj:insurer:${y}`

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
interface Props { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }

/** Financials: growth, underwriting (general) or new business and persistency (life), returns and capital. */
export function InsurerFinancials({ parsed }: { parsed: Parsed }) {
  const href = useHref()
  const life = insurerOf(parsed) === 'life'
  const hist = parsed.hist ?? parsed.company.hist, years = parsed.years, n = hist.length, r = parsed.ratios
  const col = (k: string) => hist.map(h => h[k] ?? null), rc = (k: string) => r.map(x => x[k] ?? null)
  const short = properName(parsed.company.name).replace(/\s+(ltd\.?|limited)$/i, '').trim()
  const last = fy(years[n - 1]), first = fy(years[0])
  const st = (sub: string, key: string) => href('statements', key, sub)
  const lit = (key: string) => (parsed.forensic ?? []).find(f => f.key === key && ['high', 'medium', 'low'].includes(f.severity)) ?? null
  const pat = col('pat'), eq = col('equity'), roe = rc('roe'), sol = col('solvency')
  const g1 = (k: string) => cagrOf(col(k), Math.min(3, n - 1))
  const span = Math.min(3, n - 1)
  const growth = (g: number | null, what: ReactNode) => g == null ? null
    : <>{what} {span === 1 ? 'grew' : <><T k="cagr" /></>} {pc(g)} {span === 1 ? 'in 1 year' : `over ${span} years`}. </>
  const capital: Card = { id: 'capital', title: 'Solvency and net worth', big: sol[n - 1] != null ? xx(sol[n - 1]) : `Rs ${money(eq[n - 1])} cr`,
    to: st('ratios', 'solvency'), table: 'Ratios', lit: lit('capital'),
    says: <><T k="solvency" /> as filed; IRDAI steps in below 1.5x. Net worth Rs {money(eq[n - 1])} cr.</>,
    chart: <Plot years={years} kind="lines" lines={[{ v: sol }]} show={xx} label="Solvency ratio by year" /> }
  type Card = { id: string; title: string; big: string; to: string; table: string; says: ReactNode; chart: ReactNode; lit?: ReturnType<typeof lit> }
  const returns: Card = { id: 'pat', title: 'PAT and RoE', big: pc(roe[n - 1]), to: st('profit-and-loss', 'pat'), table: 'P&L',
    says: <><T k="pat" /> {last}: Rs {money(pat[n - 1])} cr; <T k="roe_l" /> on average net worth {pc(roe[n - 1])}.</>,
    chart: <Plot years={years} kind="bars" neg lines={[{ v: pat, name: 'PAT' }]} show={money} label="PAT by year, Rs cr" /> }
  const cards: Card[] = life ? [
    { id: 'premium', title: 'Premiums', big: `Rs ${money(col('gross_premium')[n - 1])} cr`, to: st('profit-and-loss', 'gross_premium'), table: 'P&L', lit: null,
      says: <>{growth(g1('gross_premium'), 'Gross premium')}Renewal premium is {pc((col('renewal')[n - 1] ?? 0) / (col('gross_premium')[n - 1] || 1))} of it.</>,
      chart: <Plot years={years} kind="bars" lines={[{ v: col('fyp'), name: 'First-year' }, { v: col('single'), cls: 'alt', name: 'Single' }, { v: col('renewal'), cls: 'out', name: 'Renewal' }]} show={money} label="First-year, single and renewal premium by year, Rs cr" /> },
    { id: 'ape', title: 'New business (APE and VNB)', big: `Rs ${money(col('ape')[n - 1])} cr`, to: st('profit-and-loss', 'ape'), table: 'P&L', lit: lit('vnb_margin'),
      says: <>{growth(g1('ape'), <T k="ape" />)}{fin(col('vnb')[n - 1]) ? <><T k="vnb" /> Rs {money(col('vnb')[n - 1])} cr, <T k="vnb_margin" /> {pc(rc('vnb_margin')[n - 1])}.</>
        : <>No <T k="vnb" /> yet: type it on <a href={href('valuation', 'kpi')}>Valuation</a>.</>}</>,
      chart: <Plot years={years} kind="bars" lines={[{ v: col('ape'), name: 'APE' }, { v: col('vnb'), cls: 'out', name: 'VNB' }]} show={money} label="APE and VNB by year, Rs cr" /> },
    { id: 'persistency', title: 'Persistency', big: pc(col('persist_13')[n - 1]), to: st('ratios', 'persist_13'), table: 'Ratios', lit: lit('persistency'),
      says: <><T k="persistency" /> at 13 months {pc(col('persist_13')[n - 1])} and at 61 months {pc(col('persist_61')[n - 1])}, as filed.</>,
      chart: <Plot years={years} kind="lines" lines={[{ v: col('persist_13'), name: '13th month' }, { v: col('persist_61'), cls: 'alt', name: '61st month' }]} show={pc} label="13th and 61st month persistency by year" /> },
    { id: 'ev', title: 'Embedded value', big: fin(col('ev')[n - 1]) ? `Rs ${money(col('ev')[n - 1])} cr` : 'not typed', to: href('valuation', 'kpi'), table: 'Valuation', lit: null,
      says: fin(col('ev')[n - 1]) ? <><T k="ev_life" />{fin(rc('roev')[n - 1]) ? <>; <T k="roev" /> {pc(rc('roev')[n - 1])}</> : null}.</>
        : <>No filing carries <T k="ev_life" />. Type it from the investor presentation, or read it on Documents.</>,
      chart: <Plot years={years} kind="bars" lines={[{ v: col('ev') }]} show={money} label="Embedded value by year, Rs cr" /> },
    returns, capital,
  ] : [
    { id: 'premium', title: 'Premiums (GWP and NEP)', big: `Rs ${money(col('gwp')[n - 1])} cr`, to: st('profit-and-loss', 'gwp'), table: 'P&L', lit: null,
      says: <>{growth(g1('gwp'), <T k="gwp" />)}Retention (<T k="nwp" /> ÷ GWP) {pc(rc('retention')[n - 1])}.</>,
      chart: <Plot years={years} kind="bars" lines={[{ v: col('gwp'), name: 'GWP' }, { v: col('nep'), cls: 'out', name: 'NEP' }]} show={money} label="GWP and NEP by year, Rs cr" /> },
    { id: 'combined', title: 'Combined ratio', big: pc(rc('combined')[n - 1]), to: st('ratios', 'combined'), table: 'Ratios', lit: lit('combined') ?? lit('loss_ratio'),
      says: <><T k="loss_ratio" /> {pc(rc('loss_ratio')[n - 1])} + <T k="expense_ratio" /> {pc(rc('expense_ratio')[n - 1])} = <T k="combined" /> {pc(rc('combined')[n - 1])}.</>,
      chart: <Plot years={years} kind="lines" lines={[{ v: rc('combined'), name: 'Combined' }, { v: rc('loss_ratio'), cls: 'alt', name: 'Loss' }, { v: rc('expense_ratio'), cls: 'out', name: 'Expense' }]} show={pc} label="Combined, loss and expense ratios by year" /> },
    { id: 'investments', title: 'Investment income', big: `Rs ${money(col('inv_income')[n - 1])} cr`, to: st('profit-and-loss', 'inv_income'), table: 'P&L', lit: null,
      says: <>Underwriting profit Rs {money(col('uw')[n - 1])} cr; <T k="inv_yield" /> {pc(rc('inv_yield')[n - 1])} on <T k="float" /> and net worth.</>,
      chart: <Plot years={years} kind="bars" neg lines={[{ v: col('inv_income'), name: 'Investment income' }, { v: col('uw'), cls: 'out', name: 'Underwriting' }]} show={money} label="Investment income and underwriting profit by year, Rs cr" /> },
    returns, capital,
  ]
  const growthRows: [ReactNode, (number | null)[]][] = life
    ? [['Gross premium', col('gross_premium')], [<T k="ape" key="a" />, col('ape')], [<T k="pat" key="p" />, pat], ['Net worth', eq]]
    : [[<T k="gwp" key="g" />, col('gwp')], [<T k="nep" key="n" />, col('nep')], [<T k="pat" key="p" />, pat], ['Net worth', eq]]
  const spans = [1, 3, 5].filter(k => k <= n - 1)
  const story = life
    ? <>{growth(g1('ape'), <T k="ape" />)}{last} <T k="roe_l" /> {pc(roe[n - 1])}, <T k="solvency" /> {xx(sol[n - 1])}, 13th-month <T k="persistency" /> {pc(col('persist_13')[n - 1])}.</>
    : <>{growth(g1('gwp'), <T k="gwp" />)}{last} <T k="combined" /> {pc(rc('combined')[n - 1])}, <T k="roe_l" /> {pc(roe[n - 1])}, <T k="solvency" /> {xx(sol[n - 1])}.</>
  return (
    <>
      <PageHead page="financials"
        purpose={<>{n} reported years for {short} ({first}–{last.slice(-2)}), as a {life ? 'life' : 'general'} insurer; short, as insurers file XBRL
          from FY2025.</>} answer={story} />
      {spans.length > 0 && <section className="blk first" id="growth" aria-labelledby="growth-h">
        <h2 id="growth-h">Growth</h2>
        <div className="tw-m" tabIndex={0} role="region" aria-labelledby="growth-h">
          <table className="growth">
            <thead><tr><th scope="col">Rs cr</th>{spans.map(k => <th scope="col" key={k}>{k}Y</th>)}</tr></thead>
            <tbody>{growthRows.map(([name, v], i) => <tr key={i}><th scope="row">{name}</th>{spans.map(k => <td key={k} className="num">{pc(cagrOf(v, k))}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </section>}
      <section className="blk" id="charts" aria-labelledby="charts-h">
        <h2 id="charts-h">{n}-year trends</h2>
        <div className="fgrid">{cards.map(c => (
          <article key={c.id} id={`f-${c.id}`} tabIndex={-1} className={`fcard${c.lit ? ` lit s-${c.lit.severity}` : ''}`} aria-labelledby={`fh-${c.id}`}>
            <header><h3 id={`fh-${c.id}`}>{c.title}</h3><span className="big">{c.big}</span></header>
            <p className="says">{c.says}</p>
            {c.chart}
            <footer><span>{c.lit ? c.lit.fact : `${first}–${last.slice(-2)}`}</span><a className="go" href={c.to}>{c.table}{c.table === 'Valuation' ? '' : ' table'}</a></footer>
          </article>))}</div>
      </section>
      <Next lead="Full reported P&L, balance sheet and ratios."><a className="primary" href={href('statements')}>Statements</a></Next>
    </>
  )
}

/** EV and VNB for each reported year, typed from the investor presentation; an approved reading (Documents) fills a
 * blank. Saved in the model's notes, so the forecast's VNB margin default and the valuation follow. */
function KpiCard({ parsed, doc, setDoc }: Omit<Props, 'projection'>) {
  const href = useHref()
  const hist = parsed.hist ?? parsed.company.hist
  const set = (y: string, k: 'ev' | 'vnb') => (x: number | null) => setDoc(d => {
    const was = (d.notes[typedKey(y)] ?? {}) as Record<string, number | null>
    const next = { ...was, [k]: x }
    const notes = { ...d.notes }
    if (next.ev == null && next.vnb == null) delete notes[typedKey(y)]
    else notes[typedKey(y)] = next
    return { ...d, notes }
  })
  const typed = (y: string, k: 'ev' | 'vnb') => ((doc.notes[typedKey(y)] ?? {}) as Record<string, number | null>)[k] ?? null
  return (
    <div id="kpi" tabIndex={-1} role="group" aria-labelledby="kpi-h">
      <h3 id="kpi-h">Embedded value and VNB</h3>
      <p className="small muted">No filing has these. Type each year’s <T k="ev_life" /> and <T k="vnb" /> from the company’s investor presentation
        (Rs crore), or read them from it on <a href={href('documents')}>Documents</a> and approve them there with the page quoted.</p>
      <div className="wb-g">{parsed.years.map((y, i) => <Fragment key={y}>
        <Field id={`kpi-ev-${y}`} label={<>EV, {fy(y)}</>} unit="cr" positive nullable value={typed(y, 'ev')}
          defaultValue={typed(y, 'ev') == null ? hist[i]?.ev ?? null : undefined} defaultSource={hist[i]?.ev != null ? 'investor presentation (approved)' : undefined}
          fallback="Not typed" onCommit={set(y, 'ev')} />
        <Field id={`kpi-vnb-${y}`} label={<>VNB, {fy(y)}</>} unit="cr" positive nullable value={typed(y, 'vnb')}
          defaultValue={typed(y, 'vnb') == null ? hist[i]?.vnb ?? null : undefined} defaultSource={hist[i]?.vnb != null ? 'investor presentation (approved)' : undefined}
          fallback="Not typed" onCommit={set(y, 'vnb')} />
      </Fragment>)}</div>
    </div>
  )
}

/** Valuation for an insurer. General: residual income on book (as a lender), Ke × RoE grid. Life: appraisal value
 * (EV + PV of new business), Ke × VNB margin grid, P/EV and the VNB multiple. Both: P/B and P/E, the inputs. */
export function InsurerValuationPage({ parsed, doc, setDoc, projection }: Props) {
  const href = useHref()
  const life = insurerOf(parsed) === 'life'
  const { company, years: histYears } = parsed
  const { active, n, valuation: inputs } = doc
  const proj = projection?.scenarios[active].length === n ? projection : null
  const v = lenderOf(proj)
  const sa = v?.scenarios[active], shown = sa?.per_share ?? null, price = v?.price ?? null
  const la = sa as unknown as LifeScenario | undefined
  const onChange = (f: (p: ValInputs) => ValInputs) => setDoc(d => ({ ...d, valuation: f(d.valuation) }))
  const set = (k: keyof ValInputs) => (x: number | null) => onChange(p => ({ ...p, [k]: x }))
  const edited = JSON.stringify(inputs) !== JSON.stringify(parsed.valuation)
  const our = `${NAMES[active].toLowerCase()}-case fair value`
  const V = shown != null ? <span className="num ours">Rs {rs(shown)}</span> : null
  const P = price != null ? <span className="num mkt">Rs {rs(price)}</span> : null
  const k = v ? verdict(price, { bear: v.scenarios.bear.per_share, base: shown, bull: v.scenarios.bull.per_share }).kind : 'none'
  const at = life ? <>{xx(v?.pev)} <T k="pev" /></> : <>{xx(v?.pb)} <T k="pb" /></>
  const answer: ReactNode = !v ? 'Running the valuation…'
    : v.error ? <>No fair value: {v.error.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}</>
    : shown == null || shown <= 0 ? <>No fair value: {v.shares == null ? 'share count missing.' : 'the value comes out at or below zero.'}</>
    : price == null ? <>{our.replace(/^./, c => c.toUpperCase())} {V}/share. No CMP: enter one under valuation inputs.</>
    : <><T k="cmp" /> {P} at {at} is {k === 'dear' ? 'above all three fair values' : k === 'cheap' ? 'below all three fair values' : k === 'fix' ? 'not comparable to a full range' : 'within the bear–bull range'}:{' '}
      {gap(price, shown)} to {our} of {V}.</>
  const last = fy(histYears[histYears.length - 1])
  const steps = v?.steps as { ke: number[]; roe?: number[]; margin?: number[] } | undefined
  const margin = proj?.scenarios[active].at(-1)?.vnb_margin ?? null
  return (
    <>
      <PageHead page="valuation" title="Valuation"
        purpose={life
          ? <><T k="appraisal" />: <T k="ev_life" /> plus today’s value of future new business (<T k="vnb" /> at <T k="ke" />).
            What CMP implies: <a href={href('reverse-dcf')}>Implied VNB growth</a>.</>
          : <>Residual income (<T k="ri" />): book value plus today’s value of profit above the cost of equity (<T k="ke" />).
            What CMP implies: <a href={href('reverse-dcf')}>Implied RoE</a>.</>}
        loading={!v} answer={v && answer} />
      {v?.error && <Notice kind={life && v.ev0 == null ? 'info' : 'error'} title="No valuation">{v.error}</Notice>}
      <div className="wb">
      <section className="card wb-in" id="how" aria-labelledby="how-h" tabIndex={-1}>
        {life && <KpiCard parsed={parsed} doc={doc} setDoc={setDoc} />}
        <div className="wb-h"><h2 id="how-h">Assumptions</h2>
          {edited && <button type="button" className="link small" onClick={() => onChange(() => parsed.valuation)}>Reset all to defaults</button>}</div>
        <p className="small muted">Common to all three scenarios. {life ? 'APE growth and VNB margin' : 'Premium growth, loss ratio and expense ratio'} are on <a href={href('forecast')}>Forecast</a>.</p>
        <div className="wb-g">
          <Field id="v-price" label={<T k="cmp" />} hint={company.source?.symbol ? 'From NSE' : 'Blank if unlisted'} unit="Rs" value={inputs.price} nullable positive
            defaultValue={inputs.price == null ? company.market?.price ?? null : undefined} fallback="Not set" onCommit={set('price')} />
          <Field id="v-shares" label="Shares" hint="Crore" unit="cr" value={inputs.shares} nullable positive
            defaultValue={inputs.shares == null && company.market?.shares != null ? Math.round(company.market.shares * 100) / 100 : undefined} fallback="Not set" onCommit={set('shares')} />
          <Field id="v-rf" label={<T k="rf">Risk-free (Rf)</T>} unit="%" step={0.0025} min={0} max={0.25} value={inputs.rf} defaultValue={parsed.valuation.rf} onCommit={x => x != null && set('rf')(x)} />
          <Field id="v-erp" label={<T k="erp">ERP</T>} unit="%" step={0.0025} min={0} max={0.2} value={inputs.erp} defaultValue={parsed.valuation.erp} onCommit={x => x != null && set('erp')(x)} />
          <Field id="v-beta" label={<T k="beta" />} unit="" step={0.05} min={0} max={5} value={inputs.beta} defaultValue={parsed.valuation.beta} onCommit={x => x != null && set('beta')(x)} />
          <Field id="v-wacc" label="Ke override" unit="%" step={0.0025} min={0.01} max={0.5} value={inputs.wacc_override} nullable
            defaultValue={inputs.wacc_override == null && v ? Math.round(v.ke_build * 10000) / 10000 : undefined} defaultSource="CAPM build-up" onCommit={set('wacc_override')} />
          <Field id="v-g" label={<T k="tg">{life ? 'VNB terminal growth' : 'Terminal growth'}</T>} unit="%" step={0.0025} min={-0.05} max={0.15} value={inputs.g} defaultValue={parsed.valuation.g}
            onCommit={x => x != null && set('g')(x)} />
        </div>
        {v && <p className="wacc-sum small"><T k="ke" /> <b className="num ours">{pc(v.ke)}</b>{inputs.wacc_override != null
          ? <> (override; build-up {pc(v.ke_build)})</> : <> = {pc(inputs.rf)} + {inputs.beta} × {pc(inputs.erp)}</>}. No <T k="fcff" /> DCF or WACC: an insurer’s <T k="float" /> is its raw material, so it is valued on equity.</p>}
      </section>
      <div className="wb-out">
      {v && !v.error && shown != null && v.shares != null && sa && <>
        <section className="card v-hero" aria-labelledby="line-h">
          <h2 id="line-h">CMP vs fair value <span className="cnt">Rs per share</span></h2>
          <PriceAxis size="full" price={price} bear={v.scenarios.bear.per_share} base={shown} bull={v.scenarios.bull.per_share} cmpHref={href('valuation', 'v-price')} />
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Fair value by scenario">
            <table className="val-table">
              <thead><tr><th scope="col">Scenario</th><th scope="col">FV/share (Rs)</th><th scope="col">Upside/(downside)</th>
                {life ? <><th scope="col"><T k="pev" /> at FV</th><th scope="col"><T k="vnb_multiple" /> at FV</th></>
                  : <><th scope="col"><T k="roe_ss" /></th><th scope="col"><T k="jpb" /></th><th scope="col">P/B at FV</th></>}</tr></thead>
              <tbody>{ORDER.map(s => {
                const x = v.scenarios[s], l = x as unknown as LifeScenario
                return <tr key={s} className={s === active ? 'is-active' : undefined}><th scope="row">{NAMES[s]}</th>
                  <td>{x.per_share == null ? '–' : rs(x.per_share)}</td>
                  <td>{price != null && x.per_share != null && x.per_share > 0 ? signed(x.per_share / price - 1) : '–'}</td>
                  {life ? <><td>{xx(l.pev_value)}</td><td>{xx(l.vnb_multiple)}</td></>
                    : <><td>{pc(x.roe_t)}</td><td>{xx(x.justified_pb)}</td><td>{xx(x.pb_value)}</td></>}</tr>
              })}</tbody>
            </table>
          </div>
          {drifted(doc.scenarios) && <p className="small muted">Bear and bull no longer sit at base ∓/± their usual shifts.{' '}
            <button type="button" className="link" onClick={() => copyBase(setDoc, doc.scenarios)}>Re-seed from base</button></p>}
        </section>

        <section className="blk" id="sure" aria-labelledby="sure-h">
          <h2 id="sure-h">Sensitivity</h2>
          {/* the grid's caption counts its own cells at or above CMP */}
          {price == null && <p className="small">No CMP to compare the grid with.</p>}
          <div className="sens-grids">
            {life ? <Grid id="sens-ke" title="Ke × VNB margin" rowsName="Ke" colsName="VNB margin" grid={sa.grid}
              rows={steps!.ke.map(d => pc(v.ke + d))} cols={(steps!.margin ?? []).map(d => pc((margin ?? 0) + d))} price={price} />
              : <Grid id="sens-ke" title="Ke × steady-state RoE" rowsName="Ke" colsName="RoE" grid={sa.grid}
                rows={steps!.ke.map(d => pc(v.ke + d))} cols={(steps!.roe ?? []).map(d => pc((sa.roe_t ?? 0) + d))} price={price} />}
          </div>
          {price != null && <p className="small muted grid-key"><span className="gk hit">▲ Rs</span> ≥ CMP ·{' '}
            <span className="gk">Rs</span> &lt; CMP · shade deepens with distance from CMP · boxed: current inputs</p>}
          {life && <p className="small muted">Columns move the VNB margin in every forecast year; the label shows the last year’s.</p>}
        </section>

        <section className="blk" id="yardsticks" aria-labelledby="yard-h">
          <h2 id="yard-h">Multiples</h2>
          <div className="table-wrap yard-wrap" tabIndex={0} role="region" aria-labelledby="yard-h">
            <table className="yard">
              <thead><tr><th scope="col"><span className="sr">Multiple</span></th><th scope="col">At CMP, {last}</th><th scope="col">At {NAMES[active].toLowerCase()} FV</th></tr></thead>
              <tbody>
                {life && <tr><th scope="row"><T k="pev" /></th><td className="num mkt">{xx(v.pev)}</td><td className="num ours">{xx(la?.pev_value)}</td></tr>}
                {life && <tr><th scope="row"><T k="vnb_multiple" /></th><td className="num mkt">{xx(v.vnb_multiple_cmp)}</td><td className="num ours">{xx(la?.vnb_multiple)}</td></tr>}
                <tr><th scope="row"><T k="pb" /></th><td className="num mkt">{xx(v.pb)}</td><td className="num ours">{xx(sa.pb_value)}</td></tr>
                <tr><th scope="row"><T k="pe" /> ({fy(proj!.years[0])})</th><td className="num mkt">{xx(sa.pe_price)}</td><td className="num ours">{xx(sa.pe_value)}</td></tr>
              </tbody>
            </table>
          </div>
          <p className="small"><T k="bvps" /> Rs {v.bvps != null ? dec2(v.bvps) : '–'}{life && v.evps != null ? <>; EV per share Rs {dec2(v.evps)}</> : null}.{' '}
            <a className="go" href={href('peers')}>Peers</a></p>
        </section>

        {!life && <OtherMethods x={v.intrinsic ?? undefined} active={active} price={price} years={proj!.years}
          first={{ label: 'Residual income, excess return held (headline)', values: { bear: v.scenarios.bear.per_share, base: shown, bull: v.scenarios.bull.per_share } }} />}

        <details className="fold" id="bridge">
          <summary><span><b>{life ? 'Appraisal value build-up' : 'Residual income build-up'}</b> · {NAMES[active]} case</span></summary>
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Value by year">
            <table className="val-table">
              <thead><tr><th scope="col">Rs cr</th>{proj!.years.map(y => <th scope="col" key={y}>{fy(y)}</th>)}</tr></thead>
              <tbody>{life ? <>
                <tr><th scope="row"><T k="ape" /></th>{proj!.scenarios[active].map((r, i) => <td key={i}>{money(r.ape)}</td>)}</tr>
                <tr><th scope="row"><T k="vnb" /></th>{(la?.vnb ?? []).map((x, i) => <td key={i}>{money(x)}</td>)}</tr>
                <tr><th scope="row">PV at Ke</th>{(la?.pv ?? []).map((x, i) => <td key={i}>{money(x)}</td>)}</tr>
              </> : <>
                <tr><th scope="row"><T k="pat" /></th>{proj!.scenarios[active].map((r, i) => <td key={i}>{money(r.pat)}</td>)}</tr>
                <tr><th scope="row">Residual income</th>{(sa.ri ?? []).map((x, i) => <td key={i}>{money(x)}</td>)}</tr>
                <tr><th scope="row">PV at Ke</th>{(sa.pv ?? []).map((x, i) => <td key={i}>{money(x)}</td>)}</tr>
              </>}</tbody>
            </table>
          </div>
          <p className="small">{life ? <>EV Rs {money(v.ev0)} cr + PV of VNB Rs {money(sa.pv_sum)} cr + PV of terminal value Rs {money(sa.pv_tv)} cr
            = Rs {money(sa.equity)} cr ÷ {dec2(v.shares)} cr shares = <b className="num ours">Rs {rs(shown)}</b>. The terminal value is the last
            year’s VNB growing at {pc(v.g)} for ever ({pc(sa.tv_share)} of value).</>
            : <>Book Rs {money(v.book)} cr + PV of residual income Rs {money(sa.pv_sum)} cr + PV of terminal RI Rs {money(sa.pv_tv)} cr = Rs {money(sa.equity)} cr
            ÷ {dec2(v.shares)} cr shares = <b className="num ours">Rs {rs(shown)}</b>. Equity raised to hold the solvency floor counts as a negative dividend.</>}</p>
        </details>
      </>}
      </div>
      </div>
      <Next lead={life ? 'Fair value moves most with VNB margin and APE growth; edit them in Forecast.' : 'Fair value moves most with the loss ratio and premium growth; edit them in Forecast.'}>
        <a className="btn" href={href('forecast')}>Forecast</a></Next>
    </>
  )
}

/** Implied expectations for a life insurer: the long-run VNB growth today's price pays for, P/EV and the VNB multiple
 * at CMP, and what moves value. (A general insurer uses the lender's Implied RoE page.) */
export function LifeImpliedPage({ doc, projection }: Omit<Props, 'setDoc' | 'parsed'> & { parsed?: Parsed }) {
  const href = useHref()
  const v = lenderOf(projection)
  const sv = v?.scenarios.base, price = v?.price ?? null
  const P = price != null ? <span className="num mkt">Rs {rs(price)}</span> : null
  const answer: ReactNode = !v ? 'Running the valuation…'
    : v.error ? <>No fair value, so nothing to solve for: {v.error.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}</>
    : price == null ? <>No CMP, so nothing to solve for.</>
    : v.implied_vnb_g == null ? <>CMP {P} is below EV plus the forecast years’ new business: the price gives no value to new business after them.</>
    : <><T k="cmp" /> {P} at {xx(v.pev)} <T k="pev" /> pays {xx(v.vnb_multiple_cmp)} last year’s <T k="vnb" />, and implies VNB growing at{' '}
      <b className="num mkt">{pc(v.implied_vnb_g)}</b> a year for ever after the forecast, against {pc(v.g)} in our base case (Ke {pc(v.ke)}).</>
  const imp = v?.note?.impact ?? []
  return (
    <>
      <PageHead page="reverse-dcf" title="Implied VNB growth"
        purpose={<>The long-run <T k="vnb" /> growth at which the <T k="appraisal" /> equals the market cap, after {doc.n} forecast years. Fair value
          is on <a href={href('valuation')}>Valuation</a>.</>}
        answer={answer} />
      {v && !v.error && price != null && v.implied_vnb_g != null && sv && <section className="blk" aria-labelledby="ir-h">
        <h2 id="ir-h">VNB growth: implied vs ours</h2>
        <Bars rows={[['Implied by CMP', v.implied_vnb_g, 'mkt'], ['Base case (after the forecast)', v.g, 'ink']]} />
        <p className="small muted">Single-stage after the forecast: the last forecast year’s VNB grows at this rate for ever. Above Ke, no price is enough.</p>
      </section>}
      {imp.length > 0 && <section className="blk" aria-labelledby="mv-h">
        <h2 id="mv-h">What moves fair value</h2>
        <div className="table-wrap" tabIndex={0} role="region" aria-labelledby="mv-h">
          <table className="yard">
            <thead><tr><th scope="col">Driver (base case)</th><th scope="col">One step</th><th scope="col">Down (Rs)</th><th scope="col">Up (Rs)</th></tr></thead>
            <tbody>{imp.map(r => <tr key={r.key}><th scope="row"><a href={href('forecast', r.key)}>{r.label}</a></th>
              <td>{`${+(r.step * 100).toFixed(1)} pp`}</td>
              <td className="num">{r.down == null ? '–' : rs(r.down)}</td><td className="num">{r.up == null ? '–' : rs(r.up)}</td></tr>)}</tbody>
          </table>
        </div>
      </section>}
      <Next lead="Test the growth the price needs against the drivers behind it."><a className="btn" href={href('forecast', 'vnb_margin')}>Forecast</a></Next>
    </>
  )
}

/** Forecast output for an insurer: premiums (or APE), PAT and RoE, solvency, EV (life), and any equity raised. */
export function InsurerReadout({ parsed, projection, active, n }: { parsed: Parsed; projection: Projection | null; active: Scenario; n: number }) {
  const proj = projection?.scenarios[active].length === n ? projection.scenarios[active] : null
  if (!proj) return null
  const life = insurerOf(parsed) === 'life'
  const hist = parsed.hist ?? parsed.company.hist, last = hist[hist.length - 1], end = proj[proj.length - 1]
  const cagr = (a: number | null | undefined, b: number | null | undefined) => (a && b && a > 0 && b > 0 ? (b / a) ** (1 / n) - 1 : null)
  const raised = proj.reduce((s, x) => s + (x.raised ?? 0), 0)
  const Y = fy(projection!.years[n - 1]), L = fy(parsed.years[parsed.years.length - 1])
  const O = ({ children }: { children: ReactNode }) => <span className="num ours">{children}</span>
  const size = life ? 'ape' : 'gwp'
  return <>
    <p className="readout">{life ? <T k="ape" /> : <T k="gwp" />} Rs {money(last[size])} cr ({L}) to <O>Rs {money(end[size])} cr</O> ({Y}), <O>{pc(cagr(last[size], end[size]))}</O> CAGR.{' '}
      {life ? <><T k="vnb" /> <O>Rs {money(end.vnb)} cr</O>{end.ev != null ? <>; <T k="ev_life" /> <O>Rs {money(end.ev)} cr</O></> : null}. </>
        : <><T k="combined" /> <O>{pc(end.combined)}</O>. </>}
      PAT <O>Rs {money(end.pat)} cr</O>, <T k="roe_l" /> <O>{pc(end.roe)}</O>; <T k="solvency" /> <O>{xx(end.solvency)}</O> in {Y}.</p>
    {raised >= 0.5 && <p className="guard">Capital: <b>Rs {money(raised)} cr</b> of equity is raised over {n} years to hold the solvency floor of{' '}
      {xx(proj[0].solvency_min)}. It counts as a negative dividend in the valuation. Lower growth or payout, or the floor, to avoid it.</p>}
    <p className="compare">{Y} PAT (Rs cr): {ORDER.map((s, i) => <span key={s}>{i > 0 && ' · '}{word(s)} {s === active
      ? <b className="num ours">{money(projection!.scenarios[s][n - 1].pat)}</b> : <span className="num">{money(projection!.scenarios[s][n - 1].pat)}</span>}</span>)}.</p>
  </>
}

/** Summary's key financials for an insurer: the last reported year and the first two base-case years. */
export function InsurerKeyFinancials({ parsed, projection }: { parsed: Parsed; projection: Projection | null }) {
  const v = lenderOf(projection), p = projection?.scenarios.base
  if (!v || !p?.length) return null
  const life = insurerOf(parsed) === 'life'
  const hist = parsed.hist ?? parsed.company.hist, n = hist.length, r = parsed.ratios[n - 1]
  const sh = v.shares
  const cols = [{ y: `${fy(parsed.years[n - 1])}A`, row: { ...hist[n - 1], ...r } as Row, e: false },
    ...p.slice(0, 2).map((row, i) => ({ y: fy(projection!.years[i]).replace(/E?$/, 'E'), row, e: true }))]
  const per = (x: number | null | undefined) => (x != null && sh ? x / sh : null)
  const lines: [ReactNode, (c: typeof cols[number]) => string][] = [
    ...(life ? [[<T k="ape" key="a" />, (c: typeof cols[number]) => money(c.row.ape)], [<T k="vnb" key="v" />, (c: typeof cols[number]) => money(c.row.vnb)],
      [<T k="ev_life" key="e" />, (c: typeof cols[number]) => money(c.row.ev)]] as [ReactNode, (c: typeof cols[number]) => string][]
      : [[<T k="gwp" key="g" />, (c: typeof cols[number]) => money(c.row.gwp)], [<T k="nep" key="n" />, (c: typeof cols[number]) => money(c.row.nep)],
        [<T k="combined" key="c" />, (c: typeof cols[number]) => pc(c.row.combined)]] as [ReactNode, (c: typeof cols[number]) => string][]),
    [<T k="pat" />, c => money(c.row.pat)],
    [<><T k="eps" /> (Rs)</>, c => { const e = per(c.row.pat); return e == null ? '–' : e.toFixed(2) }],
    [<><T k="bvps" /> (Rs)</>, c => { const b = per(c.row.equity); return b == null ? '–' : b.toFixed(2) }],
    [<T k="pb" />, c => { const b = per(c.row.equity); return fmt(v.price != null && b != null && b > 0 ? v.price / b : null, 'x') }],
    [<T k="roe_l" />, c => pc(c.row.roe)],
    [<T k="solvency" />, c => xx(c.row.solvency)],
  ]
  return (
    <section className="keyfin" aria-labelledby="kf-h">
      <h2 id="kf-h">Key financials <span className="cnt">Rs cr · {word('base').toLowerCase()} case · multiples at {isSimple() ? 'the price' : 'CMP'}</span></h2>
      <div className="table-wrap" tabIndex={0} role="region" aria-labelledby="kf-h">
        <table className="kf-table">
          <thead><tr><th scope="col"><span className="sr">Metric</span></th>{cols.map(c => <th scope="col" key={c.y} className={c.e ? 'proj' : undefined}>{c.y}</th>)}</tr></thead>
          <tbody>{lines.map(([label, f], k) => <tr key={k}><th scope="row">{label}</th>
            {cols.map(c => <td key={c.y} className={c.e ? 'proj' : undefined}>{f(c)}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {life && v.pev != null && <p className="small muted"><T k="pev" /> {xx(v.pev)} at CMP</p>}
    </section>
  )
}

/** Summary's second card for a life insurer: the VNB growth the price implies, against ours. */
export function LifeImpliedCard({ projection }: { projection: Projection | null }) {
  const href = useHref()
  const v = lenderOf(projection)
  return (
    <article className="acard" aria-labelledby="q2">
      <h2 id="q2">Implied VNB growth</h2>
      {!v || v.error || v.price == null || v.implied_vnb_g == null ? <p className="serif">No fair value or no CMP, so nothing to solve for.</p> : <>
        <p className="serif">CMP at {xx(v.pev)} P/EV implies <T k="vnb" /> growing {pc(v.implied_vnb_g)} a year after the forecast (Ke {pc(v.ke)}).</p>
        <Bars rows={[['Implied', v.implied_vnb_g, 'mkt'], ['Base case', v.g, 'ink']]} />
      </>}
      <a className="go" href={href('reverse-dcf')}>Implied expectations</a>
    </article>
  )
}
