import { useEffect, useState, type ReactNode } from 'react'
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
import { niceTicks } from './Chart'
import { useWidth } from './Ruler'
import { api, fmt, money, postJson, px, rs, type Band, type Bands, type Delivery, type Eod, type ModelDoc, type Multiple, type Parsed, type PriceSeries, type Projection, type Technicals } from './lib'
import { FoCompany } from './Derivatives'
import { IndexCompare, IndexMembers } from './Indices'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const pc = (v: number | null | undefined) => fmt(v, 'pct')
const n2 = (v: number | null | undefined) => (v == null ? '–' : v.toFixed(2))
const xx = (v: number | null | undefined) => fmt(v, 'x')
const pp = (v: number | null | undefined) => (v == null ? '–' : `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(1)} pp`)
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
export const when = (d: string) => `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`
export const nth = (p: number) => {
  const n = Math.round(p * 100)
  return `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'}`
}

// one answer per key for the session: leaving the page and coming back doesn't ask Yahoo or NSE again (errors are retried)
const memo = new Map<string, Promise<{ error: string | null }>>()
export function useCached<T extends { error: string | null }>(key: string | null, load: () => Promise<T>): T | null {
  const [got, setGot] = useState<{ key: string; v: T } | null>(null)
  useEffect(() => {
    if (!key) return
    let live = true
    if (!memo.has(key)) memo.set(key, load().catch(e => ({ error: (e as Error).message })))
    memo.get(key)!.then(v => { if (v.error) memo.delete(key); if (live) setGot({ key, v: v as T }) })
    return () => { live = false }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  return got && got.key === key ? got.v : null
}

/** Diligence · Price & market risk: from daily prices fetched or uploaded; bands, returns and delivery from /api/market/bands and /delivery; beta can feed the WACC. */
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
  const co = doc.company, sym = d.market.symbol ?? null
  const bandsKey = d.prices ? [sym ?? `csv ${d.prices.dates.at(-1)} ${d.prices.close.length}`, co.dates.at(-1), co.hist.length, co.hist.at(-1)?.pat, doc.valuation.shares].join('|') : null
  const b = useCached<Bands>(bandsKey, () => api<Bands>('/api/market/bands', postJson({ company: co, symbol: sym, prices: sym ? null : d.prices, shares: doc.valuation.shares })))
  // NSE's symbol: the Yahoo ticker's (TCS.NS), else the exchange the company was added from
  const src = co.source, nseSym = sym?.endsWith('.NS') ? sym.slice(0, -3) : !sym && src?.exchange === 'NSE' ? src.symbol : null
  const dl = useCached<Delivery>(nseSym ? `delivery ${nseSym}` : null, () => api<Delivery>('/api/market/delivery', postJson({ symbol: nseSym })))
  // NSE's official close from its published end-of-day file, beside the price source's last close
  const eod = useCached<{ error: string | null; source: string | null; rows: Record<string, Eod> }>(nseSym ? `eod ${nseSym}` : null,
    () => api('/api/market/eod', postJson({ symbols: [nseSym] })))
  const nc = nseSym ? eod?.rows?.[nseSym] ?? null : null
  const ncLine = nc?.close != null && eod?.source ? <>Rs {px(nc.close)} on {when(nc.date)}{nc.change_pct != null && <span className="small muted"> ({signedPc(nc.change_pct)} on the day)</span>},
    from <a href={eod.source} target="_blank" rel="noreferrer">NSE’s bhavcopy</a></> : null
  const pe = b?.multiples?.pe
  return <>
    <PageHead page="market"
      purpose={<>How {parsed.company.name}’s share price has behaved and how it is valued against its own history: returns against the Nifty, the 52-week range,{' '}
        delivery, <T k="pe" />, <T k="pb" /> and <T k="ev_ebitda" /> bands, <T k="volatility">volatility</T>, <T k="beta">beta</T>, <T k="drawdown">drawdowns</T> and one-day <T k="var" />. The beta can replace the one in the WACC. For F&amp;O shares, the futures and options readings too.</>}
      loading={!!d.prices && !out}
      answer={!d.prices ? <>No prices yet. Fetch them from Yahoo Finance, or upload a CSV.</> : out?.error ? <>{out.error}</>
        : ok && <>{ok.days} days to {ok.to}: volatility {pc(ok.vol)} a year{ok.beta != null && <>, beta {n2(ok.beta)}</>}, worst fall {pc(ok.max_drawdown)}.
          {pe?.current != null && pe.percentile != null && b?.from && <> P/E {xx(pe.current)} on {pe.years.at(-1)} EPS, the {nth(pe.percentile)} percentile of its history since {b.from.slice(0, 4)} (median {xx(pe.median)}).</>}</>} />
    <div className="wb in-cells">
      <aside className="card wb-in" aria-labelledby="rk-in-h">
        <h2 id="rk-in-h">Prices</h2>
        <MarketFeed parsed={parsed} doc={doc} setDoc={setDoc} />
        {ncLine && <p className="small wide">NSE official close: {ncLine}. The exchange’s own closing price, beside Yahoo’s.</p>}
        {nseSym && <div className="small wide"><IndexMembers symbol={nseSym} /></div>}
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
              { name: 'Bull', at: v.scenarios.bull.per_share }] : []} averages />
          </section>
          <PriceSections b={b} dl={dl} nseSym={nseSym} />
          {projection?.technicals && <TechSection t={projection.technicals} />}
          <BandsSection b={b} lender={parsed.kind === 'lender'} />
          {b && !b.error && <IndexCompare b={b} doc={doc} />}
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
            <p className="small">Valuation bands: each trading day’s close against the trailing reported year: P/E = price ÷ EPS (net profit ÷ shares),
              P/B = price ÷ book value per share (share capital + reserves), EV/EBITDA = (market cap + borrowings incl. leases − cash − investments) ÷ EBITDA.
              A year’s figures apply from {b?.lag ?? 60} days after its year end (SEBI’s deadline for annual results), so no day uses results not yet published.
              Shares are the export’s adjusted count for that year, else today’s, to match prices adjusted for splits and bonuses (not dividends).
              Statistics are over every day with a positive multiple (a loss year has no P/E); band levels are round multiples inside the 5th–95th percentile.
              Returns are price returns from the last close on or before the same day 1 to 60 months back; the Nifty 50 is a price index too.</p>
            <p className="small">Simple daily returns on consecutive closes; a year is 252 trading days. Historical VaR is the 5th (or 1st) percentile day;
              normal VaR assumes normally distributed returns. Beta is the slope against the Nifty’s daily returns, unlevered and relevered with Hamada at the tax rate.</p>
          </More>
        </>}
        {nseSym && <FoCompany symbol={nseSym} />}
      </div>
    </div>
    <Next lead="Portfolio value at risk combines the holdings’ prices."><a className="btn" href="/portfolio">Portfolio</a> <a className="btn" href={href('valuation')}>DCF valuation</a></Next>
  </>
}

/** Returns against the Nifty 50 over 1M to 5Y, the 52-week range on closing prices, and NSE's delivery position today. */
function PriceSections({ b, dl, nseSym }: { b: Bands | null; dl: Delivery | null; nseSym: string | null }) {
  const hl = b?.high_low
  return <section className="blk" aria-labelledby="rk-r-h">
    <h2 id="rk-r-h">Returns against the Nifty 50</h2>
    {!b ? <p className="small muted">Reading ten years of prices…</p> : b.error ? <Notice kind="warn">{b.error}</Notice> : <div className="rk-two">
      <div><TableWrap className="narrow" label="Price returns against the Nifty 50" units={`price returns to ${b.to}`}>
        <table className="deal-table">
          <thead><tr><th scope="col">Period</th><th scope="col">Stock</th><th scope="col">Nifty 50</th><th scope="col">Relative</th></tr></thead>
          <tbody>{b.returns!.map(r => <tr key={r.period}>
            <th scope="row" title={r.from ? `From the close of ${when(r.from)}` : 'Longer than the price history'}>{r.period}</th>
            <td>{pc(r.stock)}{r.stock_cagr != null && <span className="small muted"> ({pc(r.stock_cagr)} a yr)</span>}</td>
            <td>{pc(r.nifty)}{r.nifty_cagr != null && <span className="small muted"> ({pc(r.nifty_cagr)} a yr)</span>}</td>
            <td>{pp(r.relative)}</td></tr>)}</tbody>
        </table>
      </TableWrap></div>
      <div><TableWrap className="narrow" label="52-week range and delivery" units="closing prices">
        <table className="deal-table kv"><tbody>
          {hl && <>
            <tr><th scope="row">52-week high ({when(hl.high_on)})</th><td>Rs {rs(hl.high)} <span className="small muted">{pc(hl.from_high)} from it</span></td></tr>
            <tr><th scope="row">52-week low ({when(hl.low_on)})</th><td>Rs {rs(hl.low)} <span className="small muted">+{pc(hl.from_low)} above it</span></td></tr>
            <tr><th scope="row">Last close ({when(hl.on)}) <span className="small muted">{b.source?.startsWith('Yahoo') ? 'Yahoo Finance' : 'saved prices'}</span></th><td>Rs {rs(hl.price)}</td></tr>
          </>}
          {nseSym && (dl && !dl.error && dl.quantity != null ? <>
            <tr><th scope="row">Delivery quantity <span className="small muted">{dl.source ?? 'NSE'}, {dl.as_of ?? 'today'}</span></th><td>{money(dl.quantity)}{dl.traded != null && <span className="small muted"> of {money(dl.traded)} traded</span>}</td></tr>
            <tr><th scope="row">Delivery % of traded quantity</th><td>{pc(dl.pct)}</td></tr>
          </> : <tr><th scope="row">Delivery (NSE)</th><td className="small muted">{!dl ? 'Asking NSE…' : dl.note
            ? <>{dl.note} {dl.link && <a href={dl.link} target="_blank" rel="noreferrer">{nseSym} on NSE</a>}</> : dl.error}</td></tr>)}
        </tbody></table>
      </TableWrap></div>
    </div>}
    {nseSym && <p className="small muted">Delivery: shares marked for delivery against all shares traded, from NSE for {nseSym}: its quote during the day (refreshed at most every 15 minutes),
      else its published end-of-day bhavcopy. A high share delivered means buyers taking the shares rather than trading within the day.
      NSE’s official close is the exchange’s own closing price (the average of the last half hour of trading); it can differ a little from the last traded price.</p>}
  </section>
}

const signedPc = (v: number) => `${v >= 0 ? '+' : '−'}${pc(Math.abs(v))}`
const vsAvg = (t: Technicals, n: 20 | 50 | 200) => {
  const a = t[`sma${n}`], d = t[`px_sma${n}`]
  return a == null || d == null ? null : { reading: <>Rs {rs(a)} <span className="small muted">{signedPc(d)}</span></>,
    means: `The average close of the last ${n} trading days. The last close is ${pc(Math.abs(d))} ${d >= 0 ? 'above' : 'below'} it.` }
}

/** Technical indicators from the prices stored with the model (technicals.py): a reading and one plain sentence each. */
function TechSection({ t }: { t: Technicals }) {
  const r = t.rsi, h = t.macd_hist, x = t.cross
  const rows: { name: ReactNode; reading: ReactNode; means: string }[] = []
  for (const n of [20, 50, 200] as const) {
    const a = vsAvg(t, n)
    rows.push(a ? { name: `${n}-day moving average`, ...a } : { name: `${n}-day moving average`, reading: '–', means: `Needs ${n} days of prices.` })
  }
  rows.push({ name: 'RSI, 14 days', reading: r == null ? '–' : r.toFixed(1),
    means: r == null ? 'Needs 15 days of prices.' : r > 70 ? 'Above 70: the price rose fast lately; some read it as overbought.'
      : r < 30 ? 'Below 30: the price fell fast lately; some read it as oversold.' : 'Between 30 and 70: no unusually fast rise or fall lately.' })
  rows.push({ name: 'MACD (12, 26, 9)', reading: h == null ? '–' : <>{n2(t.macd)} <span className="small muted">signal {n2(t.macd_signal)}</span></>,
    means: h == null ? 'Needs 34 days of prices.' : h >= 0 ? 'Above its signal line: the price has been gaining speed lately.' : 'Below its signal line: the price has been losing speed lately.' })
  rows.push({ name: '50-day against 200-day', reading: x ? <>{x.kind === 'golden' ? 'Golden cross' : 'Death cross'} <span className="small muted">{when(x.on)}</span></> : '–',
    means: x ? `On ${when(x.on)} the 50-day average moved ${x.kind === 'golden' ? 'above' : 'below'} the 200-day, and it is still ${x.kind === 'golden' ? 'above' : 'below'}.`
      : t.sma200 == null ? 'Needs 200 days of prices.' : `No cross in the saved prices: the 50-day average has stayed ${t.sma50 != null && t.sma50 > t.sma200 ? 'above' : 'below'} the 200-day.` })
  rows.push({ name: 'Relative strength against the Nifty 50', reading: t.rs_1y != null || t.rs_6m != null ? <>{t.rs_6m != null ? `${signedPc(t.rs_6m)} 6M` : ''}{t.rs_6m != null && t.rs_1y != null ? ' · ' : ''}{t.rs_1y != null ? `${signedPc(t.rs_1y)} 1Y` : ''}</> : '–',
    means: t.rs_1y == null && t.rs_6m == null ? 'Needs six months of prices with the Nifty beside them.'
      : `How much better or worse the stock did than the Nifty 50 over the period. Above 0: better; below 0: worse.` })
  rows.push({ name: 'Average daily traded value', reading: t.adtv == null ? '–' : <>Rs {money(t.adtv)} cr</>,
    means: t.adtv == null ? 'Needs daily volumes: fetch the prices again from Yahoo Finance (an uploaded CSV has none).'
      : 'Close × shares traded, averaged over the last 20 days. Higher means a buyer or seller moves the price less.' })
  return <section className="blk" aria-labelledby="rk-t-h">
    <h2 id="rk-t-h">Technical indicators</h2>
    <TableWrap label="Technical indicators" units={`from the ${t.days} daily closes saved with this model, to ${when(t.as_of)}`}>
      <table className="deal-table">
        <thead><tr><th scope="col">Indicator</th><th scope="col">Reading</th><th scope="col">What it means</th></tr></thead>
        <tbody>{rows.map((w, i) => <tr key={i}><th scope="row">{w.name}</th><td>{w.reading}</td><td className="small">{w.means}</td></tr>)}</tbody>
      </table>
    </TableWrap>
    <p className="small muted">These describe how the price has moved. They are not a forecast and not advice to buy or sell. Screens can filter your library on them.</p>
  </section>
}

/** P/E, P/B and EV/EBITDA against their own history (bands.py): all three summarised, then the chosen one's multiple with
 * its median and average ± 1 SD, and the share price against constant-multiple lines. */
function BandsSection({ b, lender }: { b: Bands | null; lender: boolean }) {
  const [pick, setPick] = useState<Multiple>('pe')
  const keys = (['pe', 'pb', 'ev_ebitda'] as Multiple[]).filter(k => b?.multiples?.[k])
  if (!b || b.error || !keys.length) return null
  const k = keys.includes(pick) ? pick : keys[0], m = b.multiples![k]!
  const i0 = Math.max(0, m.values.findIndex(x => x != null))
  const dates = b.dates!.slice(i0)
  // the per-share figure in force on each chart date: the last year whose results were out by then
  const steps = dates.map(d => m.steps.reduce<Band['steps'][number] | null>((s, x) => (x.from <= d ? x : s), null))
  const line = (lv: number) => steps.map(s => { const p = s ? lv * s.a - s.b : null; return p != null && p > 0 ? p : null })
  const sd = m.mean != null && m.sd != null ? [m.mean - m.sd, m.mean + m.sd] as [number, number] : null
  return <section className="blk" aria-labelledby="rk-band-h">
    <h2 id="rk-band-h">Valuation bands</h2>
    <TableWrap label="Multiples against their own history" units={`on the trailing reported year, daily ${b.from} to ${b.to}`}>
      <table className="deal-table">
        <thead><tr><th scope="col">Multiple</th><th scope="col">Today</th><th scope="col">Percentile</th><th scope="col">Median</th>
          <th scope="col">Average ± 1 SD</th><th scope="col">5th–95th percentile</th><th scope="col">Reported years used</th></tr></thead>
        <tbody>{keys.map(x => { const r = b.multiples![x]!; return <tr key={x}>
          <th scope="row"><T k={x} /></th><td><b>{xx(r.current)}</b></td><td>{r.percentile != null ? nth(r.percentile) : '–'}</td><td>{xx(r.median)}</td>
          <td>{r.mean != null && r.sd != null ? `${xx(r.mean - r.sd)} – ${xx(r.mean + r.sd)}` : '–'}</td><td>{r.p5 != null ? `${xx(r.p5)} – ${xx(r.p95)}` : '–'}</td>
          <td>{r.years.length ? `${r.years[0]}–${r.years.at(-1)}` : 'None: a loss, or no figure'}</td></tr> })}</tbody>
      </table>
    </TableWrap>
    {lender && <p className="small muted">A bank or NBFC: P/E and P/B only (EBITDA and EV don’t describe a lender).</p>}
    <div className="pchart-top">
      <div className="chips" role="group" aria-label="Multiple">
        {keys.map(x => <button key={x} type="button" className="chip-b" aria-pressed={x === k} onClick={() => setPick(x)}>{b.multiples![x]!.name}</button>)}
      </div>
    </div>
    {m.median == null || !sd ? <p className="small muted">{m.name}: too few days with a positive multiple to set today’s against its history.</p> : <>
      <h3 className="rk-h3">{m.name} over time: median {xx(m.median)}, average ± 1 SD {xx(sd[0])} to {xx(sd[1])}, today {xx(m.current)}</h3>
      <LineChart dates={dates} label={`${m.name} with its median and average ± 1 standard deviation`} fmtY={xx} band={sd}
        lines={[{ key: 'm', cls: 'mx', values: m.values.slice(i0), main: true }, { key: 'med', cls: 'med', values: dates.map(() => m.median), tag: 'Median' }]} />
      <h3 className="rk-h3">Share price against constant {m.name}{m.levels.length ? `: ${m.levels.map(xx).join(', ')}` : ''}</h3>
      <LineChart dates={dates} label={`Share price against constant ${m.name} lines`} fmtY={v => `Rs ${rs(v)}`}
        lines={[{ key: 'px', cls: 'px', values: b.close!.slice(i0), main: true }, ...m.levels.map(lv => ({ key: `l${lv}`, cls: 'lvl', values: line(lv), tag: xx(lv) }))]} />
    </>}
    <p className="small muted">{m.per} per share in force{k === 'ev_ebitda' ? ' (and net debt per share)' : ''}, each from {b.lag} days after its year end:{' '}
      {m.steps.map(s => `${s.year} Rs ${rs(s.a)}${k === 'ev_ebitda' ? ` (net debt Rs ${rs(s.b)})` : ''} from ${when(s.from)}`).join(' · ')}. Prices: {b.source}.</p>
  </section>
}

export interface Line { key: string; cls: string; values: (number | null)[]; main?: boolean; tag?: string }
const CH = 240, CR = 52, CT = 14, CB = 22

/** Weekly (month-end, or year-end) lines on shared dates, an optional shaded band, a tag at each tagged line's right end, and a hover readout.
 * The y-axis labels sit in a left gutter sized to the longest one, so no line ever runs over them. */
/** Nice ticks whose labels all differ: a nearly flat line (margins 20.01%-20.04%) would otherwise print one label on
 * every gridline, so the range widens around its middle until the formatter tells the ticks apart. */
function labelled(lo: number, hi: number, fmtY: (v: number) => string) {
  let ticks = niceTicks(lo, hi)
  for (let i = 0; i < 12 && new Set(ticks.map(fmtY)).size < ticks.length; i++) {
    const mid = (lo + hi) / 2, half = Math.max(hi - lo, Math.abs(mid) * 1e-3, 1e-9)
    lo = mid - half; hi = mid + half; ticks = niceTicks(lo, hi)
  }
  return ticks
}

export function LineChart({ dates, lines, band, fmtY, label, step = 'week' }: { dates: string[]; lines: Line[]; band?: [number, number]; fmtY: (v: number) => string; label: string; step?: 'week' | 'month' | 'quarter' | 'year' }) {
  const per = step === 'week' ? { every: 'weekly', one: 'Week to', hover: 'a week’s' } : step === 'year' ? { every: 'yearly', one: 'Year to', hover: 'a year’s' }
    : step === 'quarter' ? { every: 'quarter ends', one: 'Quarter end', hover: 'a quarter’s' } : { every: 'month ends', one: 'Month end', hover: 'a month’s' }
  const [box, w] = useWidth<HTMLDivElement>(640)
  const [hover, setHover] = useState<number | null>(null)
  const n = dates.length
  const seen = [...lines.flatMap(l => l.values), ...(band ?? [])].filter((v): v is number => v != null && Number.isFinite(v))
  const ticks = labelled(Math.min(...seen), Math.max(...seen), fmtY), lo = ticks[0], hi = ticks[ticks.length - 1]
  // ponytail: label width guessed at 6.5px a character (11px tabular figures); measure with getBBox if a font ever runs wider
  const CL = 10 + Math.ceil(Math.max(...ticks.map(t => fmtY(t).length)) * 6.5), R = lines.some(l => l.tag) ? CR : 12
  const x = (i: number) => CL + (i / Math.max(1, n - 1)) * (w - CL - R)
  const y = (v: number) => CT + (1 - (v - lo) / (hi - lo || 1)) * (CH - CT - CB)
  const path = (vs: (number | null)[]) => vs.map((v, i) => (v == null ? '' : `${i && vs[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join('')
  const years = dates.map((d, i) => (i && d.slice(0, 4) !== dates[i - 1].slice(0, 4) ? [i, d.slice(0, 4)] as const : null)).filter(v => v != null)
  const every = Math.ceil(years.length / Math.max(1, Math.floor((w - CL - R) / 44)))
  const main = lines.find(l => l.main)!
  const last = (vs: (number | null)[]) => { for (let i = vs.length - 1; i >= 0; i--) if (vs[i] != null) return [i, vs[i]!] as const; return null }
  const now = last(main.values)
  return <div className="pchart bchart">
    <div ref={box} className="pchart-box">
      <svg width={w} height={CH} role="img" aria-label={`${label}, ${per.every} ${when(dates[0])} to ${when(dates[n - 1])}: now ${now ? fmtY(now[1]) : '–'}`}
        onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); const i = Math.round(((e.clientX - r.left - CL) / (w - CL - R)) * (n - 1)); setHover(i >= 0 && i < n ? i : null) }}
        onPointerLeave={() => setHover(null)}>
        {band && <rect className="sd-band" x={CL} width={w - CL - R} y={y(band[1])} height={Math.max(0, y(band[0]) - y(band[1]))} />}
        {ticks.map(t => <g key={t}><line className="grid" x1={CL} x2={w - R} y1={y(t)} y2={y(t)} /><text className="tx" x={CL - 6} y={y(t) + 4} textAnchor="end">{fmtY(t)}</text></g>)}
        {years.map(([i, s], j) => (j % every ? null : <text key={i} className="tx" x={x(i)} y={CH - 6} textAnchor="middle">{s}</text>))}
        {lines.map(l => <path key={l.key} className={l.cls} d={path(l.values)} />)}
        {lines.filter(l => l.tag).map(l => { const e = last(l.values); return e && <text key={l.key} className="lvl-t" x={x(e[0]) + 4} y={y(e[1]) + 4}>{l.tag}</text> })}
        {hover != null && main.values[hover] != null && <g className="hov">
          <line x1={x(hover)} x2={x(hover)} y1={CT} y2={CH - CB} /><circle cx={x(hover)} cy={y(main.values[hover]!)} r="3.5" /></g>}
      </svg>
    </div>
    <p className="small muted pchart-read" aria-hidden="true">{hover != null
      ? <>{per.one} {when(dates[hover])}: {lines.filter(l => l.values[hover] != null).map((l, j) =>
          <span key={l.key}>{j ? ' · ' : ''}{l.tag ? `${l.tag} ` : ''}<b className="num">{fmtY(l.values[hover]!)}</b></span>)}</>
      : <>{when(dates[0])} to {when(dates[n - 1])}, {per.every}. Hover for {per.hover} values.</>}</p>
  </div>
}
