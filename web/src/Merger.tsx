import { useEffect, useState, type ReactNode } from 'react'
import { TickerSearch } from './ui/TickerSearch'
import { More, Next, PageHead } from './Shell'
import { Field, type Unit } from './ui/Field'
import { TableWrap } from './ui/Table'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { EffectBar } from './ui/EffectBar'
import { T } from './Term'
import { useHref } from './route'
import { dealsOf } from './Deals'
import { api, fmt, fy, money, postJson, rs, type MergerIn, type MergerOut, type MergerTarget, type ModelDoc, type ModelSummary, type Opened, type Parsed, type Projection } from './lib'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const pc = (v: number | null | undefined) => fmt(v, 'pct')
const slugOf = (id: string) => id.split('/')[0]
// merger.DEFAULTS: what a blank term means (cash_used blank = all the acquirer's cash)
const DEF = { premium: 0.25, stake: 1, stock: 0.5, debt_rate: 0.09, cash_yield: 0.06, synergies: 0, integration: 0, fees: 0.015, intangibles: 0.2, amort_years: 10, tax: 0.25 }
type Key = keyof MergerIn & ('cash_used' | keyof typeof DEF)
const accr = (a: number | null) => (a == null ? 'not measurable' : `${Math.abs(a * 100).toFixed(1)}% ${a >= 0 ? 'accretive' : 'dilutive'}`)

/** Transactions · Merger model: the open company buys another company, from the library or by ticker. */
export function MergerPage({ slug, parsed, doc, setDoc, projection }: { slug: string; parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const m: MergerIn = dealsOf(doc).merger ?? {}
  const out: MergerOut | null | undefined = projection?.deals?.merger
  const [models, setModels] = useState<ModelSummary[]>([])
  const [pick, setPick] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ticker, setTicker] = useState('')
  useEffect(() => {
    let live = true
    api<ModelSummary[]>('/api/models').then(all => {
      const latest = new Map<string, ModelSummary>()
      for (const x of all) if (slugOf(x.id) !== slug && (!latest.has(slugOf(x.id)) || x.id > latest.get(slugOf(x.id))!.id)) latest.set(slugOf(x.id), x)
      if (live) setModels([...latest.values()])
    }).catch(() => { if (live) setModels([]) })
    return () => { live = false }
  }, [slug])
  const set = (f: (x: MergerIn) => MergerIn) => setDoc(d => ({ ...d, deals: { ...dealsOf(d), merger: f(dealsOf(d).merger ?? {}) } }))
  const term = (k: Key) => (v: number | null) => set(x => ({ ...x, [k]: v }))
  async function choose() {
    setBusy(true); setError(null)
    try {
      const opened = await api<Opened>(`/api/models/${pick}`)
      if (!opened.doc) throw new Error('That company could not be opened. Reopen it from Coverage.')
      if (opened.doc.company.kind === 'lender') throw new Error('The merger model takes an operating company as the target, not a bank or NBFC.')
      const target = await api<MergerTarget>('/api/merger/target', postJson({ company: opened.doc.company, scenarios: opened.doc.scenarios, valuation: opened.doc.valuation }))
      set(x => ({ ...x, target }))
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  async function byTicker(sym = ticker) {
    setBusy(true); setError(null)
    try {
      const target = await api<MergerTarget>('/api/merger/target/yahoo', postJson({ symbol: sym.trim() }))
      set(x => ({ ...x, target })); setTicker('')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const r = out && !out.error ? out : null
  const name = parsed.company.name
  const t = m.target
  const edits = (Object.keys(DEF) as Key[]).concat('cash_used').filter(k => m[k] != null).length
  const yr = (i: number) => fy(projection?.years[i] ?? `Year ${i + 1}`)
  const f = (k: Key, label: ReactNode, unit: Unit, b: { min?: number; max?: number; positive?: boolean; signed?: boolean; round?: boolean }, hint?: ReactNode) =>
    <Field id={ID[k]} label={label} hint={hint} unit={unit} value={m[k] as number | null ?? null} nullable defaultValue={k === 'cash_used' ? null : DEF[k as keyof typeof DEF]}
      fallback={k === 'cash_used' ? 'all' : undefined} min={b.min} max={b.max} positive={b.positive} signed={b.signed}
      step={unit === '%' ? 0.01 : unit === '' ? 1 : undefined} onCommit={v => term(k)(v != null && b.round ? Math.round(v) : v)} />

  return <>
    <PageHead page="merger"
      purpose={<>{name} acquires another company: the offer, how it is paid for, <T k="ppa">purchase price allocation</T>, and whether it is{' '}
        <T k="accretion">accretive or dilutive</T> to {name}’s EPS over three years.</>}
      loading={!!t && !out}
      answer={!t ? <>Choose a target: from your library or by ticker.</> : out?.error ? <>{out.error}</>
        : r && <>Buying {r.terms.stake < 1 ? `${pc(r.terms.stake)} of ` : ''}{t.name} at Rs {rs(r.deal.offer_price)} a share ({pc(r.terms.premium)} premium) is{' '}
          <b>{accr(r.years[0].accretion)}</b> to year-one EPS
          {r.years[0].breakeven_synergies != null && <>; breakeven synergies Rs {money(r.years[0].breakeven_synergies)} cr</>}.</>}
      status={t ? [edits ? { kind: 'edited', text: `${edits} edit${edits === 1 ? '' : 's'}` } : { kind: 'default', text: 'Default terms' }] : undefined} />

    <div className="wb in-cells">
      <aside className="card wb-in" aria-labelledby="mg-in-h">
        <h2 id="mg-in-h">Deal terms</h2>
        <fieldset className="wb-g"><legend className="label">Target</legend>
          {models.length > 0 && <div className="pick-line">
            <select id="mg-pick" aria-label="Target from your library" value={pick} onChange={e => setPick(e.target.value)}>
              <option value="">From your library…</option>
              {models.map(x => <option key={x.id} value={x.id}>{x.company}</option>)}
            </select>
            <button type="button" className="btn" disabled={busy} onClick={() => pick ? choose() : document.getElementById('mg-pick')?.focus()}>
              {busy ? 'Reading…' : t ? 'Use this target' : 'Choose target'}</button>
          </div>}
          <div className="pick-line">
            <TickerSearch id="mg-ticker" value={ticker} placeholder="Search company or ticker" label="Target: company name or NSE/BSE ticker"
              describedBy="mg-ticker-hint" onChange={setTicker} onPick={h => { setTicker(h.symbol); byTicker(h.symbol) }}
              onEnter={() => { if (ticker.trim()) byTicker() }} />
            <button type="button" className="btn" disabled={busy} onClick={() => ticker.trim() ? byTicker() : document.getElementById('mg-ticker')?.focus()}>
              {busy ? 'Reading…' : 'Use this ticker'}</button>
          </div>
          <p className="field-hint" id="mg-ticker-hint">{models.length ? 'A library company brings its forecast; a ticker holds its last reported year flat.'
            : <>A ticker holds the last reported year flat. For a forecast, <a href="/add#upload">add the target’s statements</a>.</>}</p>
        </fieldset>
        {error && <Notice kind="error" alert>{error}</Notice>}
        {t && <>
          <fieldset className="wb-g"><legend className="label">Offer</legend>
            {f('premium', <T k="control_premium">Premium</T>, '%', { min: -0.99, max: 5, signed: true }, "Over the target's price")}
            {f('stake', 'Stake bought', '%', { positive: true, max: 1 })}
          </fieldset>
          <fieldset className="wb-g"><legend className="label">Payment</legend>
            {f('stock', 'Paid in shares', '%', { min: 0, max: 1 }, 'The rest in cash')}
            {f('cash_used', 'Balance-sheet cash used', 'cr', { min: 0, signed: true }, 'Blank = all available cash')}
            {f('debt_rate', 'Rate on new debt', '%', { min: 0, max: 1 }, 'Pre-tax')}
            {f('cash_yield', 'Interest lost on cash', '%', { min: 0, max: 1 }, 'Pre-tax')}
          </fieldset>
          <fieldset className="wb-g"><legend className="label"><T k="synergies">Synergies</T> and costs</legend>
            {f('synergies', 'Run-rate synergies', 'cr', { signed: true }, 'Pre-tax, a year; phased in')}
            {f('integration', 'Integration costs', 'cr', { min: 0, signed: true }, 'Year one, pre-tax')}
            {f('fees', 'Fees', '%', { min: 0, max: 0.2 }, 'Of the price, expensed at close')}
          </fieldset>
          <fieldset className="wb-g"><legend className="label"><T k="ppa" /> and tax</legend>
            {f('intangibles', 'Intangibles', '%', { min: 0, max: 1 }, 'Of the premium over book')}
            {f('amort_years', 'Amortised over, years', '', { min: 1, max: 50, round: true })}
            {f('tax', 'Tax rate', '%', { min: 0, max: 0.99 }, 'On every adjustment')}
          </fieldset>
          {edits > 0 && <p className="wb-foot"><button type="button" className="btn" onClick={() => set(x => ({ target: x.target }))}>Reset terms to defaults</button></p>}
        </>}
      </aside>

      <div className="wb-out">
        {!t && <EmptyState title="Pick a target from your library or type a ticker."
          example="BERGEPAINT: Yahoo's last reported year, held flat for three years.">
          The merger model needs the company being bought: its profit, shares, price and net debt. A library company brings its own forecast.
        </EmptyState>}
        {t && <div className="wb-top">
          {r && <div className="card wb-hero" role="group" aria-label="Accretion and dilution">
            <p className="kpi"><span className="label">Year-one EPS</span><b className={r.years[0].accretion != null && r.years[0].accretion < 0 ? 'bad' : undefined}>
              {r.years[0].accretion == null ? '–' : `${r.years[0].accretion >= 0 ? '+' : '−'}${Math.abs(r.years[0].accretion * 100).toFixed(1)}%`}</b>
              <span className="small">{r.years[0].accretion == null ? 'not measurable' : r.years[0].accretion >= 0 ? 'accretive' : 'dilutive'}</span></p>
            <p className="kpi"><span className="label">Offer price</span><b className="sm">Rs {rs(r.deal.offer_price)}</b><span className="small">{pc(r.terms.premium)} premium</span></p>
            <p className="kpi"><span className="label">Equity value</span><b className="sm">Rs {money(r.deal.value)} cr</b></p>
            <p className="kpi"><span className="label">Breakeven synergies</span><b className="sm">{r.years[0].breakeven_synergies != null ? `Rs ${money(r.years[0].breakeven_synergies)} cr` : '–'}</b></p>
          </div>}
          <div className="mg-ctx">
            <section className="card mg-target" aria-labelledby="mg-tgt-h">
              <h2 id="mg-tgt-h">Target</h2>
              <dl className="kv-grid">
                <div><dt>Company</dt><dd>{t.name}</dd></div>
                <div><dt>Share price</dt><dd>{t.price != null ? `Rs ${rs(t.price)}` : '–'}</dd></div>
                <div><dt>Shares</dt><dd>{t.shares != null ? `${fmt(t.shares, 'num')} cr` : '–'}</dd></div>
                <div><dt>Net debt</dt><dd>Rs {money(t.net_debt)} cr</dd></div>
              </dl>
              <p className="small muted">{t.basis ? <>{t.basis}. For a forecast, add its statements and choose it from your library.</>
                : <>Its base-case forecast, captured when chosen; choose it again to refresh.</>}</p>
            </section>
            {r && r.flags.length > 0 && <Notice kind="warn" title="Regulatory flags (SEBI)"><ul>{r.flags.map(fl => <li key={fl}>{fl}</li>)}</ul></Notice>}
          </div>
          {/* the model can't run (an unlisted target has no share price, say): say why and what to do here, not only in the head */}
          {out?.error && <Notice kind="warn" title="This deal can't be modelled yet">
            <p>{out.error}</p>
            <p>{t.price == null ? `${t.name} has no share price (an unlisted company, or none was entered). Open it from your library, enter its CMP on DCF valuation, and choose it again here; or pick a listed target by ticker.`
              : 'Check the deal terms on the left.'}</p>
          </Notice>}
        </div>}
        {r && <>
          <section className="blk" aria-labelledby="mg-eps-h">
            <h2 id="mg-eps-h"><T k="accretion">Accretion / dilution</T></h2>
            <TableWrap label="Accretion and dilution by year" units="Rs crore unless stated">
              <table className="deal-table">
                <thead><tr><th scope="col">Rs crore</th>{r.years.map((_, i) => <th scope="col" className="proj" key={i}>{yr(i)}</th>)}</tr></thead>
                <tbody>
                  <tr><th scope="row">Synergies (pre-tax)</th>{r.years.map((y, i) => <td key={i}>{money(y.synergies)}</td>)}</tr>
                  <tr><th scope="row">Deal adjustments after tax</th>{r.years.map((y, i) => <td key={i}>{money(y.adjustments)}</td>)}</tr>
                  <tr><th scope="row">Pro-forma profit</th>{r.years.map((y, i) => <td key={i}>{money(y.pat_pf)}</td>)}</tr>
                  <tr><th scope="row">EPS, {name} alone, Rs</th>{r.years.map((y, i) => <td key={i}>{rs(y.eps_standalone)}</td>)}</tr>
                  <tr><th scope="row">EPS, pro forma, Rs</th>{r.years.map((y, i) => <td key={i}>{rs(y.eps_pf)}</td>)}</tr>
                  <tr className="tot total"><th scope="row">Accretion / (dilution)</th>{r.years.map((y, i) => <td key={i} className={y.accretion != null && y.accretion < 0 ? 'bad' : undefined}>{pc(y.accretion)}</td>)}</tr>
                  <tr><th scope="row">Synergies to break even</th>{r.years.map((y, i) => <td key={i}>{money(y.breakeven_synergies)}</td>)}</tr>
                </tbody>
              </table>
            </TableWrap>
          </section>

          <section className="blk" aria-labelledby="mg-deal-h">
            <h2 id="mg-deal-h">The deal</h2>
            <div className="su">
              <div><TableWrap title="Price and payment" units="Rs crore">
                <table className="deal-table kv"><tbody>
                  <tr><th scope="row">Equity value ({pc(r.terms.stake)} at Rs {rs(r.deal.offer_price)})</th><td>{money(r.deal.value)}</td></tr>
                  <tr><th scope="row">New shares issued ({fmt(r.deal.new_shares, 'num')} cr)</th><td>{money(r.deal.stock_value)}</td></tr>
                  <tr><th scope="row">Cash from the balance sheet</th><td>{money(r.deal.from_cash)}</td></tr>
                  <tr><th scope="row">New debt</th><td>{money(r.deal.new_debt)}</td></tr>
                  <tr><th scope="row">Fees (expensed)</th><td>{money(r.deal.fees)}</td></tr>
                  {r.deal.implied_ev_ebitda != null && <tr><th scope="row">Implied EV / EBITDA paid</th><td>{fmt(r.deal.implied_ev_ebitda, 'x')}</td></tr>}
                </tbody></table>
              </TableWrap></div>
              <div className="stack"><div><TableWrap title={<T k="ppa">Purchase price allocation</T>} units="Rs crore">
                <table className="deal-table kv"><tbody>
                  <tr><th scope="row">Premium over the target’s book equity</th><td>{money(r.deal.premium_over_book)}</td></tr>
                  <tr><th scope="row">Intangibles written up</th><td>{money(r.deal.intangibles)}</td></tr>
                  <tr><th scope="row"><T k="goodwill" /></th><td>{money(r.deal.goodwill)}</td></tr>
                  <tr><th scope="row">Amortisation a year</th><td>{money(r.deal.amortisation)}</td></tr>
                </tbody></table>
              </TableWrap></div>
              <div><TableWrap title="Ownership and leverage" units="after the deal">
                <table className="deal-table kv"><tbody>
                  <tr><th scope="row">Target holders own</th><td>{pc(r.ownership.target_holders)}</td></tr>
                  <tr><th scope="row">Pro-forma net debt, Rs cr</th><td>{money(r.leverage.net_debt)}</td></tr>
                  <tr><th scope="row">Net debt / combined EBITDA</th><td>{fmt(r.leverage.nd_ebitda, 'x')}</td></tr>
                </tbody></table>
              </TableWrap></div></div>
            </div>
          </section>

          <section className="blk" aria-labelledby="mg-grid-h">
            <h2 id="mg-grid-h">Year-one accretion sensitivity</h2>
            <TableWrap title="Premium ↓ × share paid in stock →" units="accretion / (dilution)">
              <table className="deal-table">
                <thead><tr><td />{r.grid.stock.map(s => <th scope="col" key={s}>{pc(s)}</th>)}</tr></thead>
                <tbody>{r.grid.accretion.map((row, i) => <tr key={i}><th scope="row">{pc(r.grid.premium[i])}</th>
                  {row.map((v, j) => <td key={j} className={[i === 2 && r.grid.stock[j] === r.terms.stock ? 'now' : '', v != null && v < 0 ? 'bad' : ''].join(' ').trim() || undefined}>{pc(v)}</td>)}</tr>)}</tbody>
              </table>
            </TableWrap>
          </section>
          <More title="Method and simplifications">
            <p className="small">One closing at the start of the first forecast year; the stake’s share of target profit; one tax rate on every adjustment;
              goodwill not tested for impairment. Synergies phase in at 25%, 75% and 100% over the three years.</p>
          </More>
        </>}
      </div>
    </div>
    {r && <EffectBar narrow>Year-one EPS <b>{accr(r.years[0].accretion)}</b> · offer Rs {rs(r.deal.offer_price)} a share</EffectBar>}
    <Next lead="Check what the target is worth on its own before paying a premium."><a className="btn" href={href('football')}>Football field</a></Next>
  </>
}
const ID: Record<Key, string> = { premium: 'mg-prem', stake: 'mg-stake', stock: 'mg-stock', cash_used: 'mg-cash', debt_rate: 'mg-kd', cash_yield: 'mg-yield',
  synergies: 'mg-syn', integration: 'mg-int', fees: 'mg-fees', intangibles: 'mg-intang', amort_years: 'mg-am', tax: 'mg-tax' }
