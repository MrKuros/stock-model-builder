import { More, Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { Chip } from './ui/Chip'
import { T } from './Term'
import { useHref } from './route'
import { fmt, fy, money, type Parsed, type Projection, type QualityOut } from './lib'

const x = (v: number | null | undefined) => fmt(v, 'x')
const pc = (v: number | null | undefined) => fmt(v, 'pct')
const ZONE = { safe: 'Safe zone', grey: 'Grey zone', distress: 'Distress zone' } as const
const ZONE_SEV = { safe: 'ok', grey: 'medium', distress: 'high' } as const
const PART: Record<string, string> = { working_capital_ta: 'Working capital / assets', retained_ta: 'Retained earnings (reserves) / assets',
  ebit_ta: 'EBIT / assets', mcap_liabilities: 'Market cap / liabilities', book_equity_liabilities: 'Book equity / liabilities', sales_ta: 'Sales / assets' }

/** Diligence · Credit & scores: what a lender or an acquirer's diligence checks first. */
export function QualityPage({ parsed, projection }: { parsed: Parsed; projection: Projection | null }) {
  const href = useHref()
  const q: QualityOut | null | undefined = projection?.quality
  const last = q?.credit[q.credit.length - 1]
  const z = q?.altman, f = q?.piotroski
  const span = (rows: { year: string }[]) => rows.length ? `${fy(rows[0].year)}–${fy(rows[rows.length - 1].year)}` : ''
  return <>
    <PageHead page="quality"
      purpose={<>How much debt {parsed.company.name} carries and can service, how its returns are made (<T k="dupont" />, <T k="roic" />), and two screens:{' '}
        the <T k="altman_z" /> and the <T k="piotroski" />. From the reported years.</>}
      loading={!q}
      answer={q && <>{last && last.nd_ebitda != null ? <>Net debt is {x(last.nd_ebitda)} EBITDA</> : <>No EBITDA to measure debt against</>}
        {last?.ebitda_cover != null && <>, interest covered {x(last.ebitda_cover)}</>}
        {z && <>; Altman {z.model.startsWith("Z''") ? "Z''" : 'Z'} {z.z.toFixed(2)} ({ZONE[z.zone].toLowerCase()})</>}
        {f && <>; Piotroski {f.score} of {f.tested}</>}.</>} />
    {q && <>
      <div className="card wb-hero" role="group" aria-label="Credit and scores">
        <p className="kpi"><span className="label">Net debt / EBITDA</span><b className="sm">{x(last?.nd_ebitda)}</b><span className="small">{last ? fy(last.year) : ''}</span></p>
        <p className="kpi"><span className="label"><T k="interest_cover">EBITDA / interest</T></span><b className="sm">{x(last?.ebitda_cover)}</b></p>
        {z && <p className="kpi"><span className="label"><T k="altman_z" /></span><b className="sm">{z.z.toFixed(2)}</b><Chip sev={ZONE_SEV[z.zone]}>{ZONE[z.zone]}</Chip></p>}
        {f && <p className="kpi"><span className="label"><T k="piotroski">Piotroski F</T></span><b className="sm">{f.score} of {f.tested}</b><span className="small">tested</span></p>}
      </div>

      <section className="blk" aria-labelledby="q-credit-h">
        <h2 id="q-credit-h">Credit statistics</h2>
        <TableWrap label="Credit statistics" units={`Reported, ${span(q.credit)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Reported</th>{q.credit.map(c => <th scope="col" key={c.year}>{fy(c.year)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Debt, Rs cr</th>{q.credit.map(c => <td key={c.year}>{money(c.debt)}</td>)}</tr>
              <tr><th scope="row">Net debt, Rs cr</th>{q.credit.map(c => <td key={c.year}>{money(c.net_debt)}</td>)}</tr>
              <tr><th scope="row">Debt / EBITDA</th>{q.credit.map(c => <td key={c.year}>{x(c.debt_ebitda)}</td>)}</tr>
              <tr><th scope="row">Net debt / EBITDA</th>{q.credit.map(c => <td key={c.year}>{x(c.nd_ebitda)}</td>)}</tr>
              <tr><th scope="row">EBITDA / interest</th>{q.credit.map(c => <td key={c.year}>{x(c.ebitda_cover)}</td>)}</tr>
              <tr><th scope="row">EBIT / interest</th>{q.credit.map(c => <td key={c.year}>{x(c.ebit_cover)}</td>)}</tr>
              <tr><th scope="row">Debt / equity</th>{q.credit.map(c => <td key={c.year}>{x(c.debt_equity)}</td>)}</tr>
              <tr><th scope="row">Cash from operations / debt</th>{q.credit.map(c => <td key={c.year}>{pc(c.cfo_debt)}</td>)}</tr>
            </tbody>
          </table>
        </TableWrap>
        <p className="small muted">Debt includes lease liabilities; net debt deducts cash and investments. A buyout’s leverage: see the <a href={href('lbo')}>LBO</a>.</p>
      </section>

      {z && <section className="blk" aria-labelledby="q-z-h">
        <h2 id="q-z-h"><T k="altman_z">Altman Z-score</T></h2>
        <p className="why">{z.model}: <b>{z.z.toFixed(2)}</b>, {ZONE[z.zone].toLowerCase()} (safe above {z.safe}, distress below {z.distress}). A distress screen, not a forecast.</p>
        <div className="su">
          <div><TableWrap title="Components" units={fy(q.year)}>
            <table className="deal-table kv"><tbody>
              {Object.entries(z.parts).map(([k, v]) => <tr key={k}><th scope="row">{PART[k] ?? k}</th><td>{v.toFixed(3)}</td></tr>)}
            </tbody></table>
          </TableWrap></div>
          {q.altman_hist.some(Boolean) && <div><TableWrap title="Z'' by year">
            <table className="deal-table kv"><tbody>
              {q.altman_hist.map((a, i) => <tr key={i}><th scope="row">{fy(q.credit[i].year)}</th><td>{a ? a.z.toFixed(2) : '–'}</td></tr>)}
            </tbody></table>
          </TableWrap></div>}
        </div>
      </section>}

      {f && <section className="blk" aria-labelledby="q-f-h">
        <h2 id="q-f-h"><T k="piotroski">Piotroski F-score</T>: {f.score} of {f.tested} tested</h2>
        <p className="why">Nine yes/no tests, {fy(q.year)} against the year before. 8–9 is strong, 0–2 weak. A test these statements can’t answer is left out.</p>
        <TableWrap className="narrow" label="Piotroski F-score tests">
          <table className="deal-table kv fscore">
            <thead><tr><th scope="col">Test</th><th scope="col">Result</th></tr></thead>
            <tbody>{f.signals.map(s => <tr key={s.label}><th scope="row">{s.label} <span className="small muted">· {s.group}</span></th>
              <td>{s.pass == null ? <Chip sev="not_checked">Not testable</Chip> : s.pass ? <Chip sev="ok">Pass</Chip> : <Chip sev="high">Fail</Chip>}</td></tr>)}</tbody>
          </table>
        </TableWrap>
      </section>}

      <section className="blk" aria-labelledby="q-dupont-h">
        <h2 id="q-dupont-h">Return on equity, broken down (<T k="dupont">DuPont</T>)</h2>
        <TableWrap label="DuPont breakdown" units={`Reported, ${span(q.dupont)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Reported</th>{q.dupont.map(d => <th scope="col" key={d.year}>{fy(d.year)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Net margin</th>{q.dupont.map(d => <td key={d.year}>{pc(d.net_margin)}</td>)}</tr>
              <tr><th scope="row">× Asset turnover</th>{q.dupont.map(d => <td key={d.year}>{x(d.asset_turnover)}</td>)}</tr>
              <tr><th scope="row">× Equity multiplier (assets / equity)</th>{q.dupont.map(d => <td key={d.year}>{x(d.equity_multiplier)}</td>)}</tr>
              <tr className="tot total"><th scope="row">= Return on equity</th>{q.dupont.map(d => <td key={d.year}>{pc(d.roe)}</td>)}</tr>
            </tbody>
          </table>
        </TableWrap>
      </section>

      <section className="blk" aria-labelledby="q-roic-h">
        <h2 id="q-roic-h"><T k="roic">ROIC</T> against <T k="wacc" /></h2>
        <p className="why">Value is created only when ROIC beats the cost of capital ({pc(q.wacc)}, from DCF valuation). Economic profit = (ROIC − WACC) × invested capital.</p>
        <TableWrap label="ROIC against WACC" units={`Reported, ${span(q.roic)}`}>
          <table className="deal-table">
            <thead><tr><th scope="col">Reported</th>{q.roic.map(r => <th scope="col" key={r.year}>{fy(r.year)}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Invested capital (average), Rs cr</th>{q.roic.map(r => <td key={r.year}>{money(r.invested_capital)}</td>)}</tr>
              <tr><th scope="row">NOPAT, Rs cr</th>{q.roic.map(r => <td key={r.year}>{money(r.nopat)}</td>)}</tr>
              <tr><th scope="row">ROIC</th>{q.roic.map(r => <td key={r.year}>{pc(r.roic)}</td>)}</tr>
              <tr><th scope="row">Spread over WACC</th>{q.roic.map(r => <td key={r.year} className={r.spread != null && r.spread < 0 ? 'bad' : undefined}>{pc(r.spread)}</td>)}</tr>
              <tr className="tot total"><th scope="row">Economic profit, Rs cr</th>{q.roic.map(r => <td key={r.year}>{money(r.economic_profit)}</td>)}</tr>
            </tbody>
          </table>
        </TableWrap>
      </section>
      <More title="Method and simplifications">
        <p className="small">Altman’s working capital is approximated as receivables + inventory + other current assets + cash − other liabilities: the statements
          here don’t split current from non-current items. The model (Z, Z' or Z'') follows the data available. Invested capital = equity + debt − cash − investments;
          NOPAT is operating EBIT after tax and excludes other income, whose assets are outside invested capital.</p>
      </More>
    </>}
    <Next lead="The forensic checks look for accounting red flags."><a className="btn" href={href('risks')}>Risks & forensics</a></Next>
  </>
}
