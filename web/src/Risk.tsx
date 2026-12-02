import { useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { T } from './Term'
import { useHref } from './route'
import { dealsOf } from './Deals'
import { MarketFeed } from './MarketFeed'
import { PriceChart } from './ui/PriceChart'
import { api, fmt, postJson, type ModelDoc, type Parsed, type PriceSeries, type Projection } from './lib'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const pc = (v: number | null | undefined) => fmt(v, 'pct')
const n2 = (v: number | null | undefined) => (v == null ? '–' : v.toFixed(2))

/** Diligence · Market risk: from daily prices fetched or uploaded; beta can feed the WACC. */
export function RiskPage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const d = dealsOf(doc)
  const out = projection?.risk
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function load(csv: string) {
    setBusy(true); setError(null)
    try {
      const { error: why, ...s } = await api<PriceSeries & { error?: string | null }>('/api/risk/parse', postJson({ csv }))
      if (why) throw new Error(why)
      if (s.close.length < 21) throw new Error(`Only ${s.close.length} usable rows: at least 21 daily closes are needed (date, close[, index]).`)
      setDoc(x => ({ ...x, deals: { ...dealsOf(x), prices: s } }))
      setText('')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const v = projection?.valuation
  const ok = out && !out.error ? out : null
  return <>
    <PageHead page="market"
      purpose={<>How {parsed.company.name}’s share price has behaved: <T k="volatility">volatility</T>, <T k="beta">beta</T> against the Nifty, <T k="drawdown">drawdowns</T>,{' '}
        risk-adjusted return and one-day <T k="var" />. The beta can replace the one in the WACC.</>}
      loading={!!d.prices && !out}
      answer={!d.prices ? <>No prices yet. Fetch them from Yahoo Finance, or upload a CSV.</> : out?.error ? <>{out.error}</>
        : ok && <>{ok.days} days to {ok.to}: volatility {pc(ok.vol)} a year{ok.beta != null && <>, beta {n2(ok.beta)}</>}, worst fall {pc(ok.max_drawdown)}.</>} />
    <div className="wb in-cells">
      <aside className="card wb-in" aria-labelledby="rk-in-h">
        <h2 id="rk-in-h">Prices</h2>
        <MarketFeed parsed={parsed} doc={doc} setDoc={setDoc} />
        {d.prices && <p className="small wide">{d.prices.close.length} days stored, {d.prices.dates[0]} to {d.prices.dates[d.prices.dates.length - 1]}
          {d.prices.index.some(x => x != null) ? ', with the index' : ', no index (no beta)'}.{' '}
          <button type="button" className="link" onClick={() => setDoc(x => ({ ...x, deals: { ...dealsOf(x), prices: null } }))}>Remove</button></p>}
        <div className="wb-g wide">
          <span className="label">Or your own prices</span>
          <p className="field-hint">A CSV, one row a trading day: date, the stock’s close, optionally the Nifty 50’s close. Headers Date, Close (or Adj Close), Nifty; dates 2025-03-31 or 31-03-2025.</p>
          <p className="wb-foot"><label className="btn">Upload CSV<input type="file" accept=".csv,text/csv,text/plain" className="sr" disabled={busy}
            onChange={async e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) { if (f.size > 2_000_000) setError('That file is over 2 MB; trim it to the last few years.'); else await load(await f.text()) } }} /></label></p>
          <details className="fold"><summary>Or paste rows</summary>
            <textarea className="paste" rows={5} value={text} onChange={e => setText(e.target.value)} aria-label="Daily prices to paste" placeholder="2025-03-28, 1520.5, 23519.4" />
            <p><button type="button" className="btn" disabled={!text.trim() || busy} onClick={() => load(text)}>Use these prices</button></p>
          </details>
        </div>
        {error && <Notice kind="error" alert>{error}</Notice>}
        {ok?.beta != null && <fieldset className="wb-g"><legend className="label">Beta for the WACC</legend>
          <Field id="rk-de" label="Target debt / equity" hint="Blank = today’s" unit="x" value={d.market.target_de ?? null} nullable fallback="today’s" min={0} max={10} step={0.1}
            onCommit={x => setDoc(y => ({ ...y, deals: { ...dealsOf(y), market: { ...dealsOf(y).market, target_de: x } } }))} />
        </fieldset>}
      </aside>

      <div className="wb-out">
        {!d.prices ? <EmptyState title="Fetch daily prices to measure market risk.">
          A year or more of daily closes, with the Nifty for beta. The ticker is filled in when the company was added from an exchange.
        </EmptyState> : ok && <>
          <div className="card wb-hero" role="group" aria-label="Market risk">
            <p className="kpi"><span className="label"><T k="volatility" /></span><b className="sm">{pc(ok.vol)}</b><span className="small">a year</span></p>
            <p className="kpi"><span className="label"><T k="beta" /></span><b className="sm">{n2(ok.beta)}</b><span className="small">vs the Nifty</span></p>
            <p className="kpi"><span className="label">Worst fall</span><b className="sm">{pc(ok.max_drawdown)}</b><span className="small">{ok.drawdown_from} to {ok.drawdown_to}</span></p>
            <p className="kpi"><span className="label">1-day <T k="var" />, 95%</span><b className="sm">{pc(ok.var95)}</b><span className="small">historical</span></p>
          </div>
          <section className="blk" aria-labelledby="rk-p-h">
            <h2 id="rk-p-h">Share price against fair value</h2>
            <PriceChart prices={d.prices} marks={v ? [{ name: 'Bear', at: v.scenarios.bear.per_share }, { name: 'Base', at: v.scenarios.base.per_share, base: true },
              { name: 'Bull', at: v.scenarios.bull.per_share }] : []} />
          </section>
          <section className="blk" aria-labelledby="rk-s-h">
            <h2 id="rk-s-h">Return and risk</h2>
            <TableWrap className="narrow" label="Return and risk" units={`${ok.from} to ${ok.to}, ${ok.days} days`}>
              <table className="deal-table kv"><tbody>
                <tr><th scope="row">Annual return (compounded)</th><td>{pc(ok.cagr)}</td></tr>
                <tr><th scope="row">Volatility (annualised)</th><td>{pc(ok.vol)}</td></tr>
                <tr><th scope="row"><T k="sharpe">Sharpe ratio</T> (over the risk-free rate {pc(v?.ke != null ? doc.valuation.rf : null)})</th><td>{n2(ok.sharpe)}</td></tr>
                <tr><th scope="row">Sortino ratio</th><td>{n2(ok.sortino)}</td></tr>
                <tr><th scope="row">Worst fall, peak to trough</th><td>{pc(ok.max_drawdown)}</td></tr>
              </tbody></table>
            </TableWrap>
          </section>
          <section className="blk" aria-labelledby="rk-var-h">
            <h2 id="rk-var-h">One-day <T k="var">value at risk</T></h2>
            <TableWrap className="narrow" label="One-day value at risk" units="loss in a day">
              <table className="deal-table kv">
                <thead><tr><th scope="col">Confidence</th><th scope="col">Historical</th><th scope="col">Normal</th><th scope="col">Expected shortfall</th></tr></thead>
                <tbody>
                  <tr><th scope="row">95%</th><td>{pc(ok.var95)}</td><td>{pc(ok.var95_parametric)}</td><td>{pc(ok.es95)}</td></tr>
                  <tr><th scope="row">99%</th><td>{pc(ok.var99)}</td><td>{pc(ok.var99_parametric)}</td><td>{pc(ok.es99)}</td></tr>
                </tbody>
              </table>
            </TableWrap>
            <p className="small muted">VaR: the one-day loss exceeded on 5% (or 1%) of days in this history. Expected shortfall: the average loss on those days.</p>
          </section>
          {ok.beta != null && <section className="blk" aria-labelledby="rk-b-h">
            <h2 id="rk-b-h">Beta for the WACC</h2>
            <TableWrap className="narrow" label="Beta">
              <table className="deal-table kv"><tbody>
                <tr><th scope="row">Observed beta (correlation {n2(ok.correlation)})</th><td>{n2(ok.beta)}</td></tr>
                <tr><th scope="row">Unlevered at today’s debt / equity</th><td>{n2(ok.beta_unlevered)}</td></tr>
                <tr className="tot total"><th scope="row">Relevered at the target debt / equity (Hamada)</th><td>{n2(ok.beta_relevered)}</td></tr>
              </tbody></table>
            </TableWrap>
            {(() => {
              // A beta relevered at a target capital structure belongs with that structure's weights: the WACC is then set
              // at the target too (as an override), so beta and weights never disagree. Without a target: today's.
              const de = d.market.target_de, beta = +(ok.beta_relevered ?? ok.beta!).toFixed(3)
              const wacc = de != null && v ? (1 / (1 + de)) * (doc.valuation.rf + beta * doc.valuation.erp) + (de / (1 + de)) * v.kd_after_tax : null
              return <p className="wb-foot"><button type="button" className="btn" onClick={() => setDoc(y => ({ ...y, valuation: { ...y.valuation, beta, wacc_override: wacc != null ? +wacc.toFixed(5) : y.valuation.wacc_override } }))}>
                Use beta {n2(beta)} in the WACC{wacc != null ? ` (and WACC ${pc(wacc)} at the target)` : ''}</button>
                <span className="small muted">Now beta {n2(doc.valuation.beta)}{doc.valuation.wacc_override != null ? `, WACC override ${pc(doc.valuation.wacc_override)}` : ''}; edit on <a href={href('valuation', 'how')}>DCF valuation</a>.</span></p>
            })()}
          </section>}
          <More title="Method">
            <p className="small">Simple daily returns on consecutive closes; a year is 252 trading days. Historical VaR is the 5th (or 1st) percentile day;
              normal VaR assumes normally distributed returns. Beta is the slope against the Nifty’s daily returns, unlevered and relevered with Hamada at the tax rate.</p>
          </More>
        </>}
      </div>
    </div>
    <Next lead="Portfolio value at risk combines the holdings’ prices."><a className="btn" href="/portfolio">Portfolio</a> <a className="btn" href={href('valuation')}>DCF valuation</a></Next>
  </>
}
