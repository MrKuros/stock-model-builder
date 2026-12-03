import { useEffect, useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { useHref } from './route'
import { checkAlerts } from './Alerts'
import { dealsOf } from './Deals'
import { nseSymbol } from './Events'
import { api, dec2, fy, money, NAMES, pc, postJson, SCENARIOS, type ModelDoc, type Parsed, type Projection } from './lib'

/** One reported year (backend/dividends.py analyse). Money in Rs crore, per-share figures in Rs in today's shares. */
interface DivYear {
  year: string; end: string; dividend: number | null; pat: number | null; payout: number | null; shares: number | null
  dps: number | null; declared: number | null; price: number | null; yield: number | null; fcf: number | null; cover: number | null
}
interface Declared { ex_date: string; record_date: string | null; label: string; amount: number | null; pct: number | null; adjusted: number | null; upcoming: boolean; text: string }
interface DivSummary {
  payout: number | null; payout_last: number | null; dps_last: number | null; yield_now: number | null; yield_low: number | null; yield_high: number | null
  yield_years: number; cagr5: number | null; cagr10: number | null; streak: number; cover5: number | null; shares_now: number | null
}
interface DivOut {
  years: DivYear[]; declared: Declared[]; adjustments: { ex_date: string; factor: number; kind: 'bonus' | 'split' }[]; summary: DivSummary
  symbol: string | null; actions: { error: string | null; note: string | null; links: { label: string; url: string }[]; at: string | null }
}

const FIRST = 12 // declared dividends shown before "Show all"
const day = (iso: string | null | undefined) => iso ? new Date(`${iso}T00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '–'
const ps = (v: number | null | undefined) => (v == null ? '–' : dec2(v)) // Rs a share
const x2 = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(2)}x`)
const times = (f: number) => Number.isInteger(f) ? String(f) : f.toFixed(2)

/** Monitor · Dividends: DPS by year in today's shares, payout, yield, growth and cover from the statements; each dividend
 * NSE lists, with its ex-date and record date; and the forecast DPS from the payout driver, by scenario
 * (POST /api/company/dividends, backend/dividends.py). */
export function DividendsPage({ parsed, doc, projection }: { parsed: Parsed; doc: ModelDoc; projection: Projection | null }) {
  const href = useHref()
  const sym = nseSymbol(doc)
  const price = projection?.valuation.price ?? doc.valuation.price ?? parsed.company.market?.price ?? null
  const prices = dealsOf(doc).prices ?? null
  const [data, setData] = useState<DivOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [all, setAll] = useState(false)
  useEffect(() => {
    const ctl = new AbortController()
    setBusy(true); setError(null)
    api<DivOut>('/api/company/dividends', postJson({ company: doc.company, symbol: sym || null, price, prices }, ctl.signal))
      .then(d => {
        setData(d)
        // "an ex-date is coming" alerts, on the dividends NSE lists ahead
        const key = doc.company.source?.symbol
        const t = new Date(new Date().toDateString()).getTime()
        if (key) checkAlerts({ facts: { [key]: { exdates: d.declared.filter(x => x.upcoming).map(x => ({ ex_date: x.ex_date,
          days: Math.round((new Date(`${x.ex_date}T00:00`).getTime() - t) / 864e5), what: `${x.label}${x.amount != null ? ` Rs ${ps(x.amount)} a share` : ''}` })) } } })
      })
      .catch(e => { if (!ctl.signal.aborted) setError((e as Error).message) })
      .finally(() => { if (!ctl.signal.aborted) setBusy(false) })
    return () => ctl.abort()
  }, [doc.company, sym, price, prices])

  const s = data?.summary
  const ys = data?.years ?? []
  const last = ys.at(-1)
  const soon = data?.declared.find(x => x.upcoming) // upcoming are listed soonest first
  const answer = error ? <>{error}</> : !data || !s || !last ? null
    : last.dividend == null ? <>The statements don’t give the dividend paid, so there is nothing to work out. Your Excel export may leave out “Dividend Amount”.</>
    : !last.dividend ? <>No dividend paid in {fy(last.year)}{s.streak ? '' : `; ${ys.filter(y => (y.dividend ?? 0) > 0).length} of ${ys.length} years had one`}.</>
    : <>Pays out about {pc(s.payout)} of profit{s.yield_now != null ? <>; yield {pc(s.yield_now)} today</> : null}
      {s.yield_low != null && s.yield_high != null && s.yield_years > 1 ? <> vs {pc(s.yield_low)}–{pc(s.yield_high)} over {s.yield_years === 10 ? 'ten' : s.yield_years} year ends</> : null}
      {s.cagr5 != null ? <>; DPS grew {pc(s.cagr5)} a year over five years</> : null}
      {soon ? <>. Next ex-date {day(soon.ex_date)}: {soon.label.toLowerCase()}{soon.amount != null ? ` Rs ${ps(soon.amount)} a share` : ''}</> : null}.</>

  const fc = projection && s?.shares_now ? SCENARIOS.map(sc => ({ sc, rows: projection.scenarios[sc] })) : null
  const shown = data ? (all ? data.declared : data.declared.slice(0, FIRST)) : []
  return <>
    <PageHead page="dividends" loading={busy && !data}
      purpose={<>What {parsed.company.name} pays its shareholders: dividend per share (DPS) by year, the share of profit paid out, the yield, growth, whether free cash flow covers it, and each dividend declared.</>}
      answer={answer} />
    {error && data && <Notice kind="error" alert>{error}</Notice>}
    {data && s && <>
      <div className="card wb-hero" role="group" aria-label="Dividends in brief">
        <p className="kpi"><span className="label">Payout</span><b className="sm">{pc(s.payout)}</b><span className="small">median of the last five years</span></p>
        <p className="kpi"><span className="label">Yield today</span><b className="sm">{pc(s.yield_now)}</b><span className="small">{s.dps_last != null && price ? `Rs ${ps(s.dps_last)} on Rs ${ps(price)}` : 'needs DPS and a price'}</span></p>
        <p className="kpi"><span className="label">DPS CAGR</span><b className="sm">{pc(s.cagr5)}</b><span className="small">5 years · 10 years {pc(s.cagr10)}</span></p>
        <p className="kpi"><span className="label">Paid in a row</span><b className="sm">{s.streak} yr{s.streak === 1 ? '' : 's'}</b><span className="small">of {ys.length} in the model</span></p>
        <p className="kpi"><span className="label">FCF cover</span><b className="sm">{x2(s.cover5)}</b><span className="small">{s.cover5 == null ? 'five years needed' : s.cover5 >= 1 ? 'five years: covered' : 'five years: not covered'}</span></p>
      </div>

      <section className="blk" aria-labelledby="dv-years-h">
        <h2 id="dv-years-h">Dividend per share by year</h2>
        <TableWrap title="By year" units={`Rs crore; per share in Rs, in today’s shares · ${fy(ys[0].year)}–${fy(last!.year)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col" className="t">Line</th>{ys.map(y => <th key={y.year} scope="col">{fy(y.year)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Dividends paid</th>{ys.map(y => <td key={y.year} className="num">{money(y.dividend)}</td>)}</tr>
              <tr><th scope="row">Net profit (PAT)</th>{ys.map(y => <td key={y.year} className="num">{money(y.pat)}</td>)}</tr>
              <tr><th scope="row">Payout (dividends ÷ PAT)</th>{ys.map(y => <td key={y.year} className="num">{pc(y.payout)}</td>)}</tr>
              <tr><th scope="row">Shares, crore (today’s)</th>{ys.map(y => <td key={y.year} className="num">{y.shares == null ? '–' : y.shares.toFixed(1)}</td>)}</tr>
              <tr className="total"><th scope="row">DPS, Rs</th>{ys.map(y => <td key={y.year} className="num">{ps(y.dps)}</td>)}</tr>
              {data.declared.length > 0 && <tr><th scope="row">Declared on NSE, Rs (by ex-date)</th>{ys.map(y => <td key={y.year} className="num">{ps(y.declared)}</td>)}</tr>}
              <tr><th scope="row">Price at year end, Rs</th>{ys.map(y => <td key={y.year} className="num">{ps(y.price)}</td>)}</tr>
              <tr><th scope="row">Dividend yield</th>{ys.map(y => <td key={y.year} className="num">{pc(y.yield)}</td>)}</tr>
              <tr><th scope="row">Free cash flow</th>{ys.map(y => <td key={y.year} className="num">{money(y.fcf)}</td>)}</tr>
              <tr><th scope="row">FCF ÷ dividends (above 1x: covered)</th>{ys.map(y => <td key={y.year} className={`num${y.cover != null && y.cover < 1 ? ' neg' : ''}`}>{x2(y.cover)}</td>)}</tr>
            </tbody>
          </table>
        </TableWrap>
        <p className="small muted">
          DPS is the dividends paid in the year (cash flow) ÷ the shares at the year end, counted in today’s shares
          {data.adjustments.length ? <>: {data.adjustments.map((a, i) => <span key={i}>{i ? '; ' : ''}{a.kind === 'bonus' ? 'a bonus issue' : 'a split'} going ex {day(a.ex_date)} gave {times(a.factor)} shares for each one held</span>)}, so the years before it are divided by that</> : null}.
          {' '}{!prices && !ys.some(y => y.price != null) ? <>Year-end yields need prices: fetch daily prices on <a href={href('market')}>Price & market risk</a>.</> : <>Year-end prices are the export’s, else the daily prices saved with the model.</>}
        </p>
      </section>

      {fc && <section className="blk" aria-labelledby="dv-fc-h">
        <h2 id="dv-fc-h">Forecast DPS by scenario</h2>
        <TableWrap title="Forecast" units={`Rs a share, on today’s ${s.shares_now!.toFixed(1)} crore shares · ${fy(projection!.years[0])}–${fy(projection!.years.at(-1)!)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col" className="t">Scenario</th>{projection!.years.map(y => <th key={y} scope="col" className="proj">{fy(y)}</th>)}</tr></thead>
            <tbody>{fc.flatMap(({ sc, rows }) => [
              <tr key={sc} className="total"><th scope="row">{NAMES[sc]}: DPS, Rs</th>
                {rows.map((r, j) => <td key={j} className="num proj">{ps(r.dividend != null ? r.dividend / s.shares_now! : null)}</td>)}</tr>,
              <tr key={`${sc}-p`}><th scope="row">{NAMES[sc]}: payout</th>
                {rows.map((r, j) => <td key={j} className="num proj">{pc(r.dividend != null && r.pat != null && r.pat > 0 ? r.dividend / r.pat : null)}</td>)}</tr>])}</tbody>
          </table>
        </TableWrap>
        <p className="small muted">Each scenario’s net profit × its dividend payout driver, ÷ today’s share count. Change the payout on <a href={href('forecast')}>Forecast</a>.</p>
      </section>}

      <section className="blk" aria-labelledby="dv-dec-h" id="declared">
        <h2 id="dv-dec-h">Dividends declared</h2>
        {data.actions.note && <Notice kind="info" title="Read the full list on the exchange">{data.actions.note}{data.actions.links.length ? <p className="ev-links">
          {data.actions.links.map(l => <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a>)}</p> : null}</Notice>}
        {data.actions.error && <Notice kind="warn" title="NSE didn’t answer; try again later.">{data.actions.error}</Notice>}
        {!data.symbol && <p className="small">Added from an upload without an NSE symbol: the dividends declared aren’t listed. Type the symbol on <a href={href('events')}>Events & disclosures</a> to read them there.</p>}
        {data.symbol && !data.actions.note && !data.actions.error && !data.declared.length && <p className="small muted">NSE lists no dividend for {data.symbol} since 2005.</p>}
        {data.declared.length > 0 && <>
          <TableWrap label="Dividends declared" units={`upcoming first, then newest first · Rs a share`}>
            <table className="deal-table ev-table">
              <thead><tr><th scope="col" className="t">Ex-date</th><th scope="col" className="t">Record date</th><th scope="col" className="t">Dividend</th>
                <th scope="col">As declared</th><th scope="col">In today’s shares</th></tr></thead>
              <tbody>{shown.map((x, i) => <tr key={i} className={x.upcoming ? 'up' : undefined}>
                <th scope="row" className="t">{day(x.ex_date)}{x.upcoming && <> <span className="ev-tag">Upcoming</span></>}</th>
                <td className="t">{day(x.record_date)}</td>
                <td className="t">{x.label}{x.pct != null && <span className="small muted"> · {x.pct}% of face value</span>}</td>
                <td className="num">{ps(x.amount)}</td><td className="num">{ps(x.adjusted)}</td>
              </tr>)}</tbody>
            </table>
          </TableWrap>
          {data.declared.length > FIRST && <p className="ev-more"><button type="button" className="link" onClick={() => setAll(a => !a)}>
            {all ? `Show the first ${FIRST}` : `Show all ${data.declared.length}`}</button></p>}
          <p className="small muted">From NSE’s corporate actions for {data.symbol}, read by rules (the text as filed is on <a href={href('events', 'actions')}>Events & disclosures</a>).
            A dividend stated as a % of face value is turned into rupees at the face value of its day.</p>
        </>}
      </section>

      <More title="What these words mean">
        <dl className="small">
          <div><dt><b>Dividend per share (DPS)</b></dt><dd>The cash paid out for each share in the year.</dd></div>
          <div><dt><b>Payout</b></dt><dd>Dividends ÷ net profit: the share of profit paid out, not kept in the business.</dd></div>
          <div><dt><b>Dividend yield</b></dt><dd>DPS ÷ the share price: the cash return on a share at that price.</dd></div>
          <div><dt><b>CAGR</b></dt><dd>Compound annual growth rate: the steady yearly growth that takes the first DPS to the last.</dd></div>
          <div><dt><b>Free cash flow (FCF)</b></dt><dd>Cash from operations less capex. When it is more than the dividend (above 1x), the dividend is paid from cash the business made, not from savings or borrowing.</dd></div>
          <div><dt><b>Ex-date</b></dt><dd>The first day the share trades without the dividend. Buy before it to get the dividend.</dd></div>
          <div><dt><b>Record date</b></dt><dd>The day the company checks who its shareholders are.</dd></div>
          <div><dt><b>Bonus issue and split</b></dt><dd>Free new shares (1:1 is one new share for each held), or one share cut into several. Neither changes what the company is worth, so an older DPS is divided by them to compare with today’s.</dd></div>
        </dl>
      </More>
    </>}
    <Next lead="Upcoming ex-dates and board meetings, with every other filing."><a className="btn" href={href('events')}>Events & disclosures</a></Next>
  </>
}
