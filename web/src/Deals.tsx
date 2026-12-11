import { useState, type ReactNode } from 'react'
import { Next, PageHead } from './ui/PageHead'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { PriceAxis, type AxisRow } from './ui/PriceAxis'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { T } from './Term'
import { useHref } from './route'
import { MarketFeed } from './MarketFeed'
import { BLANK, COLS, parsePasted } from './deal-paste'
import { NAMES, fmt, fy, money, rs, type CompsRow, type DealsIn, type DealsOut, type ModelDoc, type Parsed, type Precedent, type Projection, type Scenario } from './lib'

/** Deal analyses (deals.py): comps valuation on Peers, the exit-multiple check on DCF valuation, football field and precedents. */
const EMPTY: DealsIn = { precedents: [], exit_multiple: null, market: { low52: null, high52: null } }
export const dealsOf = (doc: ModelDoc): DealsIn => ({ ...EMPTY, ...doc.deals, market: { ...EMPTY.market, ...doc.deals?.market } })
type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const x = (v: number | null | undefined) => fmt(v, 'x')
const ps = (v: number | null | undefined) => (v == null ? '–' : `Rs ${rs(v)}`)
/** A multiple where one was expected: the server sends null when the value or its denominator is ≤ 0, which reads NM. */
export const xm = (v: number | null | undefined, expected = true): ReactNode => (v != null ? fmt(v, 'x') : expected ? <T k="nm" /> : '–')
/** "Rs 1,199–1,871": a quartile range per share. */
const span = (lo: number | null | undefined, hi: number | null | undefined) => (lo == null || hi == null ? '–' : `Rs ${rs(lo)}–${rs(hi)}`)

/** A number typed into a table cell (ui/Field, compact): blank = none; `pct` shows and takes %; `positive` = above 0. */
export const NumCell = ({ label, value, pct, positive, onCommit }: { label: string; value: number | null; pct?: boolean; positive?: boolean; onCommit: (v: number | null) => void }) =>
  <Field compact label={label} unit={pct ? '%' : ''} value={value} nullable signed positive={positive} onCommit={onCommit} />

/** One stats table for comps and precedents: the multiple across the set, and the value per share it implies. */
function MultiplesTable({ title, units, rows, count, own, metric, range = true }: {
  title: string; units: string; count: string
  rows: (CompsRow | (Omit<CompsRow, 'basis' | 'period' | 'own'> & { own?: number | null }))[]
  own?: string; metric?: string; range?: boolean // range: the implied 25th–75th column (left out where an axis above shows it)
}) {
  return <TableWrap title={title} units={units}>
    <table className="deal-table">
      <thead><tr><th scope="col">Multiple</th><th scope="col">{count}</th><th scope="col">Low</th><th scope="col">25th pct</th><th scope="col">Median</th>
        <th scope="col">Mean</th><th scope="col">75th pct</th><th scope="col">High</th>
        {own && <th scope="col">{own}</th>}{metric && <th scope="col">{metric}</th>}
        <th scope="col" className="ours">Implied value / share</th>{range && <th scope="col" className="ours">25th–75th pct</th>}</tr></thead>
      <tbody>{rows.map(r => <tr key={r.key}>
        <th scope="row">{r.label}</th><td>{r.n}</td><td>{x(r.min)}</td><td>{x(r.q1)}</td><td><b>{x(r.median)}</b></td><td>{x(r.mean)}</td>
        <td>{x(r.q3)}</td><td>{x(r.max)}</td>
        {own && <td className="mkt">{xm(r.own)}</td>}{metric && <td>{money(r.target_metric)}</td>}
        {r.target_metric == null || r.target_metric <= 0
          ? <td colSpan={range ? 2 : 1} className="small">{r.metric === 'pat' ? 'No profit to apply it to' : `No ${r.metric} to apply it to`}</td>
          : <><td className="ours"><b>{ps(r.implied.median)}</b></td>{range && <td className="ours">{span(r.implied.q1, r.implied.q3)}</td>}</>}
      </tr>)}</tbody>
    </table>
  </TableWrap>
}

/** Peers page: what the comps imply for this company, multiple by multiple. */
export function CompsValuation({ deals, short }: { deals: DealsOut | null | undefined; short: string }) {
  const href = useHref()
  const rows = (deals?.comps ?? []).filter(r => r.n > 0)
  if (!deals || !rows.length) return null
  const b = deals.bridge
  return <section className="blk" id="comps-value" aria-labelledby="comps-value-h">
    <h2 id="comps-value-h"><T k="comps">Trading comps</T> valuation</h2>
    <p className="why">The peers’ multiples ({short} left out) applied to {short}: <T k="ltm" /> on the last reported year, <T k="ntm" /> on the
      base case’s next year. EV multiples bridge to equity as in the DCF (net cash Rs {money(b.net)} cr{b.nci > 0 && <>, minorities {fmt(b.nci, 'pct')}</>}).</p>
    {!b.shares && <Notice kind="warn" action={<a className="btn" href={href('valuation', 'v-shares')}>Enter shares</a>}>No share count, so no value per share.</Notice>}
    <MultiplesTable title="Peer multiples and implied value" units="multiples in x · value in Rs per share" rows={rows} count="Peers" own={`${short} at CMP`} />
  </section>
}

/** DCF valuation's assumptions panel: the exit EV/EBITDA that the terminal value is checked against. */
export function ExitField({ doc, setDoc, deals }: { doc: ModelDoc; setDoc: SetDoc; deals: DealsOut | null | undefined }) {
  const d = dealsOf(doc), e = deals?.exit
  return <Field id="d-exit" label={<T k="exit_multiple">Exit EV/EBITDA</T>} unit="x" value={d.exit_multiple} nullable positive max={200}
    defaultValue={d.exit_multiple == null && e?.multiple != null ? Math.round(e.multiple * 10) / 10 : undefined} defaultSource={e?.source ?? undefined} fallback="Not set"
    hint={!e?.multiple && d.exit_multiple == null ? 'No peers or historical prices to take one from: type one' : 'Cross-checks the terminal value'}
    onCommit={v => setDoc(doc => ({ ...doc, deals: { ...dealsOf(doc), exit_multiple: v } }))} />
}

/** DCF valuation: the Gordon terminal value checked against an exit multiple (its input is in the assumptions panel). */
export function ExitCheck({ deals, active }: { deals: DealsOut | null | undefined; active: Scenario }) {
  if (!deals) return null
  const e = deals.exit
  const scen = (['bear', 'base', 'bull'] as Scenario[]).filter(s => e.scenarios[s])
  return <section className="blk" id="exit-check" aria-labelledby="exit-h">
    <h2 id="exit-h">Terminal value cross-check</h2>
    <p className="small">The <T k="tv" /> as a multiple of final-year EBITDA, and the value if the company were sold at an <T k="exit_multiple" /> instead
      (discounted from the final year end).</p>
    {scen.length ? <TableWrap title="Perpetuity against exit" units={e.multiple != null ? `exit at ${x(e.multiple)} EV/EBITDA · value in Rs per share` : 'no exit multiple yet'}>
      <table className="deal-table">
        <thead><tr><th scope="col">Scenario</th><th scope="col">Perpetuity TV implies</th>{e.multiple != null && <><th scope="col">Value at {x(e.multiple)} exit</th>
          <th scope="col">Growth that exit implies</th><th scope="col">Exit value share of EV</th></>}</tr></thead>
        <tbody>{scen.map(s => { const c = e.scenarios[s]!; return <tr key={s} className={s === active ? 'is-active' : undefined}>
          <th scope="row">{NAMES[s]}</th><td>{x(c.implied_multiple)} EBITDA</td>
          {e.multiple != null && <><td className="ours">{ps(c.value)}</td><td>{fmt(c.implied_g, 'pct')}</td><td>{fmt(c.tv_share, 'pct')}</td></>}
        </tr> })}</tbody>
      </table>
    </TableWrap> : <p className="small muted">No DCF value to check: fix the DCF inputs first.</p>}
  </section>
}

// the method groups of deals.football, coloured as everywhere: the model blue (DCF, dividend discount, residual income), comps green,
// deals ochre, own history ink, the market purple
const TONE: Record<string, AxisRow['tone']> = { DCF: 'ours', 'Dividend discount': 'ours', 'Residual income': 'ours', 'Trading comps': 'clear', 'Precedent transactions': 'watch', 'Historical multiples': 'ink', Market: 'ai' }

/** Football field: every method's range per share on one axis, with CMP; the 52-week range and ticker beside it. */
export function FootballPage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const out = projection?.deals, d = dealsOf(doc)
  const bars = out?.football.bars ?? [], price = out?.football.price ?? null
  const setMarket = (k: 'low52' | 'high52') => (v: number | null) => setDoc(doc => ({ ...doc, deals: { ...dealsOf(doc), market: { ...dealsOf(doc).market, [k]: v } } }))
  const has = (g: string) => bars.some(b => b.group === g)
  const rows: AxisRow[] = [
    ...bars.map(b => ({ label: b.label, lo: b.low, hi: b.high, mid: b.mid, tone: TONE[b.group] ?? 'ours' })),
    ...(has('Trading comps') ? [] : [{ label: 'Trading comps', empty: <a href={href('peers')}>Add peers →</a> }]),
    ...(has('Precedent transactions') ? [] : [{ label: 'Precedents', empty: <a href={href('precedents')}>Add deals →</a> }]),
    ...(has('Market') ? [] : [{ label: '52-week range', empty: <a href={href('football', 'ff-low')}>Enter the range →</a> }]),
  ]
  const lo = Math.min(...bars.map(b => b.low)), hi = Math.max(...bars.map(b => b.high))
  return <>
    <PageHead page="football" purpose={<>Each valuation method’s range per share for {parsed.company.name} on one axis, against <T k="cmp" />.</>}
      loading={!out}
      answer={bars.length < 2 ? <>{bars.length ? <>Only {bars[0].label} so far.</> : 'No method has a range yet.'} Add peers and precedent deals to fill it in.</>
        : <>{bars.length} methods span Rs {rs(lo)} to Rs {rs(hi)} per share{price != null ? <>; CMP <span className="num mkt">Rs {rs(price)}</span></> : ''}.</>} />
    <div className="wb">
      <section className="card wb-in" aria-labelledby="ff-in-h">
        <h2 id="ff-in-h">Market inputs</h2>
        <MarketFeed parsed={parsed} doc={doc} setDoc={setDoc} />
        <div className="wb-g" role="group" aria-label="52-week range">
          <Field id="ff-low" label="52-week low" unit="Rs" value={d.market.low52} nullable fallback="Not set" onCommit={setMarket('low52')} />
          <Field id="ff-high" label="52-week high" unit="Rs" value={d.market.high52} nullable fallback="Not set" onCommit={setMarket('high52')} />
        </div>
        {d.market.low52 != null && d.market.high52 != null && d.market.low52 > d.market.high52
          && <Notice kind="warn">The 52-week low is above the high. Check the two numbers: the chart shows the range between them.</Notice>}
        <p className="small muted">Fetched with the ticker, or typed. Rs per share.</p>
      </section>
      <div className="wb-out">
        <section className="blk first" aria-labelledby="ff-h">
          <h2 id="ff-h">Ranges per share</h2>
          <PriceAxis size="full" price={price} rows={rows} cmpHref={href('valuation', 'v-price')} />
          {bars.length > 0 && <TableWrap title="Method ranges" units="Rs per share">
            <table className="deal-table">
              <thead><tr><th scope="col">Method</th><th scope="col">Low</th><th scope="col">Middle</th><th scope="col">High</th><th scope="col" className="txt">Range from</th></tr></thead>
              <tbody>{bars.map(bar => <tr key={bar.label}><th scope="row">{bar.label}</th><td>{ps(bar.low)}</td><td>{ps(bar.mid)}</td><td>{ps(bar.high)}</td><td className="small">{bar.note}</td></tr>)}</tbody>
            </table>
          </TableWrap>}
        </section>
      </div>
    </div>
    <Next lead="Fill the field: peers give trading comps, deals give precedents.">
      <a className="btn" href={href('peers')}>Peers & trading comps</a> <a className="btn" href={href('precedents')}>Precedent transactions</a>
    </Next>
  </>
}

/** The text box of the deal form, in the same box as Field. */
function TextField({ id, label, value, onChange, placeholder, max }: { id: string; label: string; value: string; onChange: (s: string) => void; placeholder?: string; max: number }) {
  return <div className="field"><label className="field-l" htmlFor={id}>{label}</label>
    <span className="field-box"><input id={id} className="field-in text" value={value} maxLength={max} placeholder={placeholder} onChange={e => onChange(e.target.value)} /></span></div>
}

/** Precedent transactions: deals you type or paste (left), their multiples and what they imply for this company (right). */
export function PrecedentsPage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const d = dealsOf(doc), out = projection?.deals?.precedents
  const [paste, setPaste] = useState('')
  const [form, setForm] = useState<Precedent>(BLANK)
  const [editing, setEditing] = useState<number | null>(null)
  const set = (rows: Precedent[]) => setDoc(doc => ({ ...doc, deals: { ...dealsOf(doc), precedents: rows.slice(0, 40) } }))
  const f = <K extends keyof Precedent>(k: K) => (v: Precedent[K]) => setForm(p => ({ ...p, [k]: v }))
  const ready = form.name.trim() !== '' && form.ev != null
  const save = () => {
    const row = { ...form, name: form.name.trim() }
    set(editing == null ? [...d.precedents, row] : d.precedents.map((r, j) => (j === editing ? row : r)))
    setForm(BLANK); setEditing(null)
  }
  // a pasted line becomes a deal only with a name and EV paid, the same rule as the form; lines that weren't added (no name or
  // EV, or past the 40-deal limit) stay in the box to fix, so pressing the button again never adds a deal twice
  const [pasted, setPasted] = useState<string | null>(null)
  const addPasted = () => {
    const lines = paste.split(/\r?\n/).filter(l => l.trim()), rows = lines.map(l => parsePasted(l)[0]) // undefined: a header line
    let room = Math.max(0, 40 - d.precedents.length), skipped = 0, cut = 0
    const added: Precedent[] = [], left: string[] = []
    rows.forEach((r, i) => {
      if (!r) return
      if (!r.name.trim() || r.ev == null) { skipped++; left.push(lines[i]) }
      else if (room > 0) { added.push(r); room-- }
      else { cut++; left.push(lines[i]) }
    })
    if (added.length) set([...d.precedents, ...added])
    setPaste(left.join('\n'))
    setPasted(`Added ${added.length} deal${added.length === 1 ? '' : 's'}.${skipped ? ` ${skipped} line${skipped === 1 ? '' : 's'} without a name or a positive EV paid stay${skipped === 1 ? 's' : ''} in the box.` : ''}${cut ? ` ${cut} left out: 40 deals at most.` : ''}`)
  }
  const used = out?.multiples.filter(m => m.n > 0) ?? []
  const ebitda = out?.multiples.find(m => m.key === 'ev_ebitda')
  const price = projection?.valuation?.price ?? null
  return <>
    <PageHead page="precedents" purpose={<>What buyers paid for similar businesses, as <T k="ev_ebitda" /> and <T k="ev_revenue" />, applied to
      {' '}{parsed.company.name}’s last reported year.</>}
      answer={!d.precedents.length ? <>No deals yet. Add one with the form, or paste rows from a spreadsheet.</>
        : ebitda?.median != null ? <>{ebitda.n} deal{ebitda.n === 1 ? '' : 's'} with EBITDA: median {x(ebitda.median)} EV/EBITDA, implying <span className="num ours">{ps(ebitda.implied.median)}</span> per share.</>
        : <>{d.precedents.length} deal{d.precedents.length === 1 ? '' : 's'} entered; add EV and EBITDA or revenue to get multiples.</>} />
    <div className="wb res-first">
      <section className="card wb-in" aria-labelledby="prec-add-h">
        <h2 id="prec-add-h">{editing == null ? 'Add a deal' : `Edit deal ${editing + 1}`}</h2>
        <TextField id="pf-name" label="Acquirer / target" value={form.name} max={200} placeholder="e.g. Alpha / Beta" onChange={f('name')} />
        <div className="wb-g">
          <TextField id="pf-date" label="Date" value={form.date ?? ''} max={20} placeholder="2025-03" onChange={v => f('date')(v || null)} />
          <Field id="pf-ev" label="EV paid" unit="cr" value={form.ev} nullable positive fallback="Required" onCommit={f('ev')} />
          <Field id="pf-stake" label="Stake bought" unit="%" value={form.stake} nullable positive max={1} fallback="100" onCommit={f('stake')} />
          <Field id="pf-prem" label={<T k="control_premium">Premium</T>} unit="%" value={form.premium} nullable min={-0.99} max={10} fallback="Unlisted" onCommit={f('premium')} />
          <Field id="pf-rev" label="Target revenue" unit="cr" value={form.revenue} nullable positive fallback="Not known" onCommit={f('revenue')} />
          <Field id="pf-ebitda" label="Target EBITDA" unit="cr" value={form.ebitda} nullable signed fallback="Not known" onCommit={f('ebitda')} />
        </div>
        <TextField id="pf-src" label="Source" value={form.source ?? ''} max={300} placeholder="Press release, filing…" onChange={v => f('source')(v || null)} />
        <p className="small muted">From announcements, exchange filings or a deals database. Rs crore. EV paid is for the stake bought: the equity price plus that stake’s share of the target’s net debt. A stake below 100% is grossed up to the whole company.
          Premium is over the undisturbed share price.</p>
        <div className="next-act">
          <button type="button" className="primary" disabled={!ready || (editing == null && d.precedents.length >= 40)} onClick={save}>{editing == null ? 'Add the deal' : 'Save the deal'}</button>
          {editing != null && <button type="button" className="link" onClick={() => { setForm(BLANK); setEditing(null) }}>Cancel</button>}
          {!ready && <span className="small muted">Enter a name and EV.</span>}
        </div>
        <details className="fold">
          <summary>Paste deals from a spreadsheet</summary>
          <p className="small">One deal per line, in this order: {COLS.join(', ')}. Tab- or comma-separated; percentages as 51 or 51%.</p>
          <textarea className="paste" rows={4} value={paste} onChange={e => setPaste(e.target.value)} aria-label="Deals to paste" />
          <p className="next-act"><button type="button" className="btn" disabled={!paste.trim()} onClick={addPasted}>Add these deals</button>
            {pasted && <span className="small" role="status">{pasted}</span>}</p>
        </details>
      </section>
      <div className="wb-out">
        <section className="blk first" aria-labelledby="prec-h">
          <h2 id="prec-h">Deals <span className="cnt">{d.precedents.length}</span></h2>
          {d.precedents.length ? <TableWrap title="Deals and their multiples" units="Rs crore · multiples in x">
            <table className="deal-table deal-edit">
              <thead><tr><th scope="col">Acquirer / target</th><th scope="col">EV paid</th><th scope="col">Stake</th>
                <th scope="col">Revenue</th><th scope="col">EBITDA</th><th scope="col">Premium</th>
                <th scope="col"><T k="ev_ebitda" /></th><th scope="col"><T k="ev_revenue" /></th><th scope="col"><span className="sr">Edit or remove</span></th></tr></thead>
              <tbody>{d.precedents.map((r, i) => { const o = out?.rows[i]; return <tr key={i} className={editing === i ? 'is-active' : undefined}>
                <th scope="row" title={r.source ?? undefined}>{r.name || `Deal ${i + 1}`}{(r.date || r.source) && <span className="small muted cell-sub">{[r.date, r.source].filter(Boolean).join(' · ')}</span>}</th><td>{money(r.ev)}</td>
                <td>{fmt(r.stake ?? 1, 'pct')}</td><td>{money(r.revenue)}</td><td>{money(r.ebitda)}</td><td>{fmt(r.premium, 'pct')}</td>
                <td>{xm(o?.ev_ebitda, r.ev != null && r.ebitda != null)}</td><td>{xm(o?.ev_revenue, r.ev != null && r.revenue != null)}</td>
                <td className="acts"><button type="button" className="link" onClick={() => { setForm(r); setEditing(i) }} aria-label={`Edit deal ${i + 1}`}>Edit</button>
                  <button type="button" className="btn tr-rm" onClick={() => { set(d.precedents.filter((_, j) => j !== i)); if (editing === i) { setEditing(null); setForm(BLANK) } }} aria-label={`Remove deal ${i + 1}`} title="Remove this deal">×</button></td>
              </tr> })}</tbody>
            </table>
          </TableWrap> : <EmptyState title="No deals yet" action={<button type="button" className="btn" onClick={() => document.getElementById('pf-name')?.focus()}>Add a deal</button>}>
            Precedents show what a buyer paid for control of a similar business: a ceiling for what this one might fetch.</EmptyState>}
        </section>
        {used.length > 0 && <section className="blk" aria-labelledby="prec-v-h">
          <h2 id="prec-v-h">What the deals imply</h2>
          <PriceAxis size="full" price={price} rows={used.map(m => ({ label: m.label, lo: m.implied.q1, hi: m.implied.q3, mid: m.implied.median, tone: 'watch' as const }))} />
          <MultiplesTable title="Deal multiples and implied value" units="multiples in x · metric in Rs crore · value in Rs per share" rows={used} count="Deals" range={false}
            metric={`${fy(parsed.years[parsed.years.length - 1])} metric`} />
          {out!.premium.n > 0 && <p className="small"><T k="control_premium" /> paid: median {fmt(out!.premium.median, 'pct')} across {out!.premium.n} listed target{out!.premium.n === 1 ? '' : 's'}.</p>}
        </section>}
      </div>
    </div>
    <Next lead="See every method side by side."><a className="btn" href={href('football')}>Football field</a></Next>
  </>
}
