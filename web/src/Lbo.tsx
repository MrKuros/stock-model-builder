import type { ReactNode } from 'react'
import { Next, PageHead, More } from './Shell'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { Chip } from './ui/Chip'
import { EmptyState } from './ui/EmptyState'
import { EffectBar } from './ui/EffectBar'
import { T } from './Term'
import { useHref, type Page } from './route'
import { dealsOf } from './Deals'
import { fmt, fy, money, type LboIn, type LboOut, type ModelDoc, type Parsed, type Projection, type Tranche } from './lib'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const x = (v: number | null | undefined) => fmt(v, 'x')
const pc = (v: number | null | undefined) => fmt(v, 'pct')
export const LBO_DEFAULT_TRANCHES: Tranche[] = [
  { name: 'Senior term loan', multiple: 2.0, rate: 0.10, amort: 0.10, sweep: true, pik: false },
  { name: 'Term loan B', multiple: 1.0, rate: 0.115, amort: 0.01, sweep: true, pik: false },
]
// lbo.DEFAULTS: what a blank field means
const DEF = { years: 5, fees: 0.02, financing_fees: 0.02, min_cash: 0, sweep: 1, revolver_rate: 0.10, max_leverage: 4, min_cover: 2 }
const TERMS = ['entry_multiple', 'exit_multiple', ...Object.keys(DEF)] as (keyof LboIn)[]

/** Where the default entry multiple comes from (deals.analyse: the peers' median LTM EV/EBITDA, else the company's own
 * median, else today's), so a jump after adding peers is never silent (B26). */
function entrySource(p: Projection | null): string {
  const peers = p?.deals?.comps.find(c => c.key === 'ev_ebitda')
  if (peers?.median != null) return peers.n === 1 ? 'one peer' : `${peers.n} peers' median`
  if (p?.valuation.multiples?.median.ev_ebitda != null) return 'own median'
  return "today's EV/EBITDA"
}

/** Transactions · LBO: the base case bought with debt, the debt schedule, the sponsor's returns and what drives them. */
export function LboPage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const lbo: LboIn = dealsOf(doc).lbo ?? {}
  const out: LboOut | null | undefined = projection?.deals?.lbo
  const tranches = lbo.tranches ?? LBO_DEFAULT_TRANCHES
  const set = (f: (l: LboIn) => LboIn) => setDoc(d => ({ ...d, deals: { ...dealsOf(d), lbo: f(dealsOf(d).lbo ?? {}) } }))
  const field = (k: keyof LboIn) => (v: number | null) => set(l => ({ ...l, [k]: v }))
  const setTr = (rows: Tranche[]) => set(l => ({ ...l, tranches: rows }))
  const editTr = (i: number, k: keyof Tranche, v: Tranche[keyof Tranche]) => setTr(tranches.map((t, j) => j === i ? { ...t, [k]: v } : t))
  const r = out && !out.error ? out : null
  const years = r ? r.schedule.map((_, i) => projection?.years[i] ?? `Year ${i + 1}`) : []
  const last = fy(parsed.years[parsed.years.length - 1])
  const edits = TERMS.filter(k => lbo[k] != null).length + (lbo.tranches ? 1 : 0)
  // the entry default: today's computed one while blank; once typed, the peers' or own median it would fall back to
  const peers = projection?.deals?.comps.find(c => c.key === 'ev_ebitda')?.median
  const one = (v: number | null | undefined) => (v == null ? null : +v.toFixed(1))
  const entryDefault = one(lbo.entry_multiple == null ? r?.inputs.entry_multiple
    : peers ?? projection?.valuation.multiples?.median.ev_ebitda ?? projection?.valuation.scenarios.base?.multiples?.price_last.ev_ebitda)
  const exitDefault = one(lbo.exit_multiple == null ? r?.inputs.exit_multiple : lbo.entry_multiple ?? entryDefault)
  const moic = r?.returns.moic != null ? `${r.returns.moic.toFixed(2)}x` : '–'
  const f = (k: keyof typeof DEF, label: ReactNode, unit: '%' | 'cr' | 'x' | '', min: number, max: number | undefined, hint?: ReactNode, extra?: object) =>
    <Field id={ID[k]} label={label} hint={hint} unit={unit} value={(lbo[k] as number | null | undefined) ?? null} nullable defaultValue={DEF[k]} min={min} max={max}
      step={unit === '%' ? 0.005 : unit === 'x' ? 0.25 : 1} signed={unit === 'cr'} {...extra} onCommit={field(k)} />

  return <>
    <PageHead page="lbo"
      purpose={<>A <T k="lbo">leveraged buyout</T> of {parsed.company.name} on the base-case forecast: <T k="sources_uses" />, a yearly debt schedule
        with a <T k="sweep" />, <T k="covenant" /> tests, and the sponsor's <T k="irr" /> and <T k="moic" />.</>}
      loading={!out}
      answer={out?.error ? <>{out.error}</> : r && <>At {x(r.inputs.entry_multiple)} entry and {x(r.inputs.exit_multiple)} exit
        after {r.returns.years} years, the sponsor's IRR is <b>{pc(r.returns.irr)}</b> ({r.returns.moic != null ? `${r.returns.moic.toFixed(2)}x` : 'no'} money multiple)
        {r.breaches.length ? `; ${r.breaches.length} covenant test${r.breaches.length === 1 ? '' : 's'} broken` : ''}.</>}
      status={[edits ? { kind: 'edited', text: `${edits} edit${edits === 1 ? '' : 's'}` } : { kind: 'default', text: 'Defaults' }]} />

    <div className="wb in-cells">
      <aside className="card wb-in" aria-labelledby="lbo-in-h">
        <h2 id="lbo-in-h">Deal terms</h2>
        <fieldset className="wb-g"><legend className="label">Price</legend>
          <Field id="l-entry" label={<><T k="ev_ebitda" /> at entry</>} unit="x" value={lbo.entry_multiple ?? null} nullable positive max={200} step={0.25}
            defaultValue={entryDefault} defaultSource={entrySource(projection)} hint={`On ${last} EBITDA`} onCommit={field('entry_multiple')} />
          <Field id="l-exit" label={<><T k="exit_multiple">Exit multiple</T></>} unit="x" value={lbo.exit_multiple ?? null} nullable positive max={200} step={0.25}
            defaultValue={exitDefault} defaultSource="entry multiple" onCommit={field('exit_multiple')} />
          <Field id="l-years" label="Holding period, years" unit="" value={lbo.years ?? null} nullable defaultValue={DEF.years} min={1} max={doc.n} step={1}
            onCommit={v => field('years')(v == null ? null : Math.round(v))} />
        </fieldset>
        <fieldset className="wb-g"><legend className="label">Fees</legend>
          {f('fees', 'Transaction fees', '%', 0, 0.2, '% of enterprise value')}
          {f('financing_fees', 'Financing fees', '%', 0, 0.2, '% of debt raised')}
        </fieldset>
        <fieldset className="wb-g"><legend className="label">Cash</legend>
          {f('min_cash', 'Minimum cash', 'cr', 0, undefined)}
          {f('sweep', <T k="sweep" />, '%', 0, 1, 'Spare cash used to repay debt')}
          {f('revolver_rate', <><T k="revolver">Revolver</T> rate</>, '%', 0, 1)}
        </fieldset>
        <fieldset className="wb-g"><legend className="label"><T k="covenant">Covenants</T></legend>
          {f('max_leverage', 'Max net debt / EBITDA', 'x', 0.01, 50)}
          {f('min_cover', <>Min <T k="interest_cover">EBITDA / interest</T></>, 'x', 0.01, 50)}
        </fieldset>
        {edits > 0 && <p className="wb-foot"><button type="button" className="btn" onClick={() => set(l => ({ tranches: l.tranches }))}>Reset terms to defaults</button></p>}
      </aside>

      <div className="wb-out">
        {r && <div className="card wb-hero" role="group" aria-label="Sponsor returns">
          <p className="kpi"><span className="label"><T k="irr" /></span><b>{pc(r.returns.irr)}</b></p>
          <p className="kpi"><span className="label"><T k="moic" /></span><b>{moic}</b></p>
          <p className="kpi"><span className="label">Equity in</span><b className="sm">Rs {money(r.returns.equity_in)} cr</b></p>
          <p className="kpi"><span className="label">Debt at entry</span><b className="sm">{x(r.leverage_at_entry)}</b></p>
          <p className="kpi"><span className="label">Covenants</span>
            {r.breaches.length ? <Chip sev="high">{r.breaches.length} broken</Chip> : <Chip sev="ok">All met</Chip>}</p>
        </div>}

        <section className="blk" aria-labelledby="lbo-debt-h">
          <h2 id="lbo-debt-h">Debt</h2>
          <p className="why">Each <T k="tranche" /> is a multiple of entry EBITDA. Sweep tranches are repaid from spare cash in this order;{' '}
            <T k="pik" /> interest is added to the balance.</p>
          <TableWrap label="Debt tranches">
            <table className="deal-table deal-edit">
              <thead><tr><th scope="col">Tranche</th><th scope="col">× EBITDA</th><th scope="col">Rate, %</th>
                <th scope="col"><abbr className="gt" title="Mandatory amortisation: % of the original amount repaid each year">Amort. % / yr</abbr></th>
                <th scope="col">Sweep</th><th scope="col">PIK</th><th scope="col">Rs cr</th><th scope="col"><span className="sr">Remove</span></th></tr></thead>
              <tbody>{tranches.map((t, i) => <tr key={i}>
                <td><input className="cell-in wide" aria-label={`Tranche ${i + 1} name`} value={t.name} maxLength={60} onChange={e => editTr(i, 'name', e.target.value)} /></td>
                <td><Field compact label={`${t.name} multiple of EBITDA`} unit="x" value={t.multiple} positive max={20} onCommit={v => v != null && editTr(i, 'multiple', v)} /></td>
                <td><Field compact label={`${t.name} interest rate, %`} unit="%" value={t.rate} min={0} max={1} onCommit={v => v != null && editTr(i, 'rate', v)} /></td>
                <td><Field compact label={`${t.name} amortisation, %`} unit="%" value={t.amort} min={0} max={1} onCommit={v => v != null && editTr(i, 'amort', v)} /></td>
                <td><input type="checkbox" aria-label={`${t.name} repaid by the cash sweep`} checked={t.sweep} onChange={e => editTr(i, 'sweep', e.target.checked)} /></td>
                <td><input type="checkbox" aria-label={`${t.name} pays interest in kind`} checked={t.pik} onChange={e => editTr(i, 'pik', e.target.checked)} /></td>
                <td>{money(r?.tranches[i]?.amount)}</td>
                <td><button type="button" className="btn tr-rm" onClick={() => setTr(tranches.filter((_, j) => j !== i))} aria-label={`Remove ${t.name}`} title="Remove this tranche">×</button></td>
              </tr>)}</tbody>
            </table>
          </TableWrap>
          <p className="wb-foot"><button type="button" className="btn" disabled={tranches.length >= 6}
            onClick={() => setTr([...tranches, { name: 'Mezzanine', multiple: 0.5, rate: 0.14, amort: 0, sweep: false, pik: true }])}>Add a tranche</button>
            {lbo.tranches && <button type="button" className="link" onClick={() => set(l => ({ ...l, tranches: undefined }))}>Reset to the default debt</button>}</p>
        </section>

        {r && <>
          <section className="blk" aria-labelledby="lbo-su-h">
            <h2 id="lbo-su-h"><T k="sources_uses">Sources and uses</T></h2>
            <div className="su">
              <div><TableWrap title="Sources" units="Rs crore">
                <table className="deal-table kv"><thead><tr><th scope="col">Item</th><th scope="col">Rs cr</th><th scope="col">% of total</th></tr></thead><tbody>
                  {r.sources.tranches.map(t => <tr key={t.name}><th scope="row">{t.name}</th><td>{money(t.amount)}</td><td>{pc(t.amount / r.sources.total)}</td></tr>)}
                  <tr><th scope="row">Sponsor equity</th><td>{money(r.sources.equity)}</td><td>{pc(r.sources.equity / r.sources.total)}</td></tr>
                  <tr className="tot total"><th scope="row">Total</th><td>{money(r.sources.total)}</td><td>100.0%</td></tr></tbody></table>
              </TableWrap></div>
              <div><TableWrap title="Uses" units="Rs crore">
                <table className="deal-table kv"><thead><tr><th scope="col">Item</th><th scope="col">Rs cr</th></tr></thead><tbody>
                  <tr><th scope="row">Enterprise value ({x(r.inputs.entry_multiple)} × {last} EBITDA {money(r.ebitda0)})</th><td>{money(r.uses.ev)}</td></tr>
                  <tr><th scope="row">Fees</th><td>{money(r.uses.fees)}</td></tr>
                  <tr><th scope="row">Cash to the balance sheet</th><td>{money(r.uses.cash)}</td></tr>
                  <tr className="tot total"><th scope="row">Total</th><td>{money(r.uses.total)}</td></tr></tbody></table>
              </TableWrap></div>
            </div>
          </section>

          <section className="blk" aria-labelledby="lbo-ret-h">
            <h2 id="lbo-ret-h">Returns and what drives them</h2>
            <div className="su">
              <div><TableWrap title="Equity in and out" units="Rs crore">
                <table className="deal-table kv"><tbody>
                  <tr><th scope="row">Sponsor equity in</th><td>{money(r.returns.equity_in)}</td></tr>
                  <tr><th scope="row">Exit EV ({x(r.inputs.exit_multiple)} × {fy(years[years.length - 1])} EBITDA)</th><td>{money(r.returns.ev_out)}</td></tr>
                  <tr><th scope="row">Sponsor equity out (exit EV − debt + cash)</th><td>{money(r.returns.equity_out)}</td></tr>
                  <tr><th scope="row"><T k="moic" /></th><td>{moic}</td></tr>
                  <tr className="tot total"><th scope="row"><T k="irr" /></th><td>{pc(r.returns.irr)}</td></tr>
                </tbody></table>
              </TableWrap></div>
              <div><TableWrap title="Equity gain bridge" units="Rs crore">
                <table className="deal-table kv"><tbody>
                  <tr><th scope="row">EBITDA growth (at the entry multiple)</th><td>{money(r.bridge.ebitda_growth)}</td></tr>
                  <tr><th scope="row">Multiple (exit − entry)</th><td>{money(r.bridge.multiple)}</td></tr>
                  <tr><th scope="row">Debt paydown and cash build</th><td>{money(r.bridge.deleveraging)}</td></tr>
                  <tr><th scope="row">Fees</th><td>{money(r.bridge.fees)}</td></tr>
                  <tr className="tot total"><th scope="row">Equity gain</th><td>{money(r.bridge.total)}</td></tr>
                </tbody></table>
              </TableWrap></div>
            </div>
          </section>

          <section className="blk" aria-labelledby="lbo-sch-h">
            <h2 id="lbo-sch-h">Debt schedule</h2>
            {r.breaches.length > 0 && <p className="small bad" role="status">Covenant broken: {r.breaches.map(b => `${fy(years[b.year - 1])} ${b.test} ${b.value == null ? 'n/a' : x(b.value)} vs ${x(b.limit)}`).join('; ')}.</p>}
            <TableWrap label="Debt schedule, Rs crore">
              <table className="deal-table">
                <thead><tr><th scope="col">Rs crore</th>{years.map(y => <th scope="col" className="proj" key={y}>{fy(y)}</th>)}</tr></thead>
                <tbody>
                  {([['EBITDA', y => y.ebitda], ['Cash interest', y => y.cash_interest], ['PIK interest', y => y.pik], ['Tax', y => y.tax],
                    ['Capex', y => y.capex], ['Working capital increase', y => y.dnwc], ['Cash for debt service', y => y.cfads],
                    ['Mandatory repayment', y => y.mandatory.reduce((a, b) => a + b, 0)], ['Cash sweep', y => y.sweep.reduce((a, b) => a + b, 0)],
                    ['Revolver drawn', y => y.revolver], ['Total debt', y => y.debt], ['Cash', y => y.cash], ['Net debt', y => y.net_debt]] as [string, (y: LboOut['schedule'][number]) => number][])
                    .map(([label, g]) => <tr key={label} className={label === 'Net debt' ? 'tot total' : undefined}><th scope="row">{label}</th>{r.schedule.map((y, i) => <td key={i}>{money(g(y))}</td>)}</tr>)}
                  <tr><th scope="row">Net debt / EBITDA</th>{r.schedule.map((y, i) => <td key={i} className={y.leverage != null && y.leverage > r.inputs.max_leverage ? 'bad' : undefined}>{x(y.leverage)}</td>)}</tr>
                  <tr><th scope="row">EBITDA / cash interest</th>{r.schedule.map((y, i) => <td key={i} className={y.cover != null && y.cover < r.inputs.min_cover ? 'bad' : undefined}>{x(y.cover)}</td>)}</tr>
                </tbody>
              </table>
            </TableWrap>
          </section>

          <section className="blk" aria-labelledby="lbo-sens-h">
            <h2 id="lbo-sens-h">IRR sensitivity</h2>
            <div className="sens2">
              <div><TableWrap title="Entry ↓ × exit multiple →" units="IRR">
                <table className="deal-table">
                  <thead><tr><td />{r.grid_multiples.exit.map(m => <th scope="col" key={m}>{x(m)}</th>)}</tr></thead>
                  <tbody>{r.grid_multiples.irr.map((row, i) => <tr key={i}><th scope="row">{x(r.grid_multiples.entry[i])}</th>
                    {row.map((v, j) => <td key={j} className={i === 2 && j === 2 ? 'now' : undefined}>{pc(v)}</td>)}</tr>)}</tbody></table>
              </TableWrap></div>
              <div><TableWrap title="Debt at entry ↓ × exit year →" units="IRR">
                <table className="deal-table">
                  <thead><tr><td />{r.grid_leverage.years.map(y => <th scope="col" key={y}>{fy(projection?.years[y - 1] ?? `Y${y}`)}</th>)}</tr></thead>
                  <tbody>{r.grid_leverage.irr.map((row, i) => <tr key={i}><th scope="row">{x(r.grid_leverage.debt[i])}</th>
                    {row.map((v, j) => <td key={j} className={i === 2 && r.grid_leverage.years[j] === r.returns.years ? 'now' : undefined}>{pc(v)}</td>)}</tr>)}</tbody></table>
              </TableWrap></div>
            </div>
          </section>
          <More title="Method and simplifications">
            <p className="small">Interest on opening balances, no tax losses carried forward, no interest earned on cash, financing fees expensed at close.
              The operating case is the base-case forecast.</p>
          </More>
        </>}
      </div>
    </div>
    <EffectBar narrow>{r ? <>IRR <b>{pc(r.returns.irr)}</b> · MOIC <b>{moic}</b>{r.breaches.length ? ` · ${r.breaches.length} covenant tests broken` : ''}</> : 'Calculating…'}</EffectBar>
    <Next lead="The operating case is the base-case forecast: change growth, margins and capex there."><a className="btn" href={href('forecast')}>Forecast</a></Next>
  </>
}
const ID: Record<keyof typeof DEF, string> = { years: 'l-years', fees: 'l-fees', financing_fees: 'l-ffees', min_cash: 'l-cash', sweep: 'l-sweep',
  revolver_rate: 'l-rev', max_leverage: 'l-lev', min_cover: 'l-cov' }

/** For a bank or NBFC: the page exists (its URL keeps working) but the method doesn't apply; says what to use instead. */
export function LenderNA({ page, what }: { page: Page; what: string }) {
  const href = useHref()
  return <>
    <PageHead page={page} answer={<>{what} doesn’t apply to a bank or NBFC: it values the business on EV and EBITDA.</>} />
    <EmptyState title="Not used for lenders"
      action={<a className="primary" href={href('valuation')}>DCF valuation (book value and residual income)</a>}
      secondary={<a className="btn" href={href('reverse-dcf')}>Implied RoE</a>}>
      A lender is valued on book value and residual income, and its risks are read from asset quality and capital on Risks & forensics.
    </EmptyState>
  </>
}
