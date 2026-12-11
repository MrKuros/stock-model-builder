import { useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { Field } from './ui/Field'
import { TableWrap } from './ui/Table'
import { EmptyState } from './ui/EmptyState'
import { T } from './Term'
import { useHref } from './route'
import { dealsOf } from './Deals'
import { keptSegments, loadSegments, sotpParts } from './Segments'
import { fmt, fy, money, rs, type ModelDoc, type Parsed, type Projection, type QoeIn, type QoeItem, type SotpIn, type SotpPart } from './lib'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const KIND = { segment: 'Operating segment', listed: 'Listed holding', other: 'Other asset' } as const
const pc = (v: number | null | undefined) => fmt(v, 'pct')

/** Valuation · Sum of the parts: each business valued on its own, added up. */
export function SotpPage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const s: SotpIn = dealsOf(doc).sotp ?? { parts: [], holdco_discount: 0.2 }
  const out = projection?.deals?.sotp
  const set = (f: (x: SotpIn) => SotpIn) => setDoc(d => ({ ...d, deals: { ...dealsOf(d), sotp: f(dealsOf(d).sotp ?? { parts: [], holdco_discount: 0.2 }) } }))
  const edit = (i: number, k: keyof SotpPart, v: SotpPart[keyof SotpPart]) => set(x => ({ ...x, parts: x.parts.map((p, j) => j === i ? { ...p, [k]: v } : p) }))
  const name = parsed.company.name
  const price = projection?.valuation.price
  const sym = parsed.company.source?.symbol ?? ''
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  /** The latest year's reported segments in place of the segment parts typed so far; listed holdings and other assets stay. */
  async function fillReported() {
    setBusy(true); setMsg(null)
    try {
      const d = keptSegments(sym) ?? (sym ? await loadSegments(sym) : null)
      const got = d && sotpParts(d)
      if (!got) { setMsg(d?.single ? `${name} reports a single segment.` : 'No year of segment results read yet. Read the filings or add them here:'); return }
      const before = s.parts.filter(p => p.kind === 'segment').length
      set(x => ({ ...x, parts: [...got.parts, ...x.parts.filter(p => p.kind !== 'segment')].slice(0, 20) }))
      setMsg(`${got.parts.length} segments from ${fy(got.period.label)}${before ? `, in place of the ${before} typed before` : ''}. Their result is EBIT, after depreciation: use an EV/EBIT multiple, or add each segment’s depreciation to make it EBITDA.`)
    } catch (e) { setMsg((e as Error).message) } finally { setBusy(false) }
  }
  return <>
    <PageHead page="sotp"
      purpose={<>{name} valued business by business, less a <T k="holdco">holding-company discount</T>, net debt and minorities.</>}
      answer={!s.parts.length ? <>No parts yet.</>
        : out?.per_share != null ? <>The parts add up to Rs {rs(out.per_share)} a share (enterprise value Rs {money(out.ev)} cr).</> : <>Add EBITDA and a multiple, or a value, to each part.</>} />
    <div className="wb in-cells wide-in stack">
      <section className="card wb-in" aria-labelledby="sotp-h">
        <h2 id="sotp-h">Parts</h2>
        <p className="why small">Segment EBITDA from the segment note; the multiple from that segment’s own peers or <a href={href('precedents')}>precedents</a>. Rs crore.</p>
        {s.parts.length > 0 && <div><TableWrap label="Parts">
          <table className="deal-table deal-edit sotp-parts">
            <thead><tr><th scope="col">Part</th><th scope="col" className="txt">Kind</th><th scope="col">EBITDA, Rs cr</th><th scope="col">EV/EBITDA, x</th><th scope="col">Value, Rs cr</th>
              <th scope="col" className="txt">Source</th><th scope="col">EV, Rs cr</th><th scope="col"><span className="sr">Remove</span></th></tr></thead>
            <tbody>{s.parts.map((p, i) => <tr key={i}>
              <td><input className="cell-in wide" aria-label={`Part ${i + 1} name`} value={p.name} maxLength={120} onChange={e => edit(i, 'name', e.target.value)} /></td>
              <td><select aria-label={`Part ${i + 1} kind`} value={p.kind} onChange={e => edit(i, 'kind', e.target.value as SotpPart['kind'])}>
                {Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
              <td>{p.kind === 'segment' ? <Field compact label={`${p.name || `Part ${i + 1}`} EBITDA`} unit="cr" value={p.ebitda} nullable signed onCommit={v => edit(i, 'ebitda', v)} /> : '–'}</td>
              <td>{p.kind === 'segment' ? <Field compact label={`${p.name || `Part ${i + 1}`} multiple`} unit="x" value={p.multiple} nullable min={0} max={200} onCommit={v => edit(i, 'multiple', v)} /> : '–'}</td>
              <td>{p.kind !== 'segment' ? <Field compact label={`${p.name || `Part ${i + 1}`} value`} unit="cr" value={p.value} nullable positive onCommit={v => edit(i, 'value', v)} /> : '–'}</td>
              <td><input className="cell-in wide" aria-label={`Part ${i + 1} source`} value={p.source ?? ''} maxLength={300} placeholder="Segment note, p." onChange={e => edit(i, 'source', e.target.value || null)} /></td>
              <td>{money(out?.parts[i]?.ev)}</td>
              <td><button type="button" className="btn tr-rm" onClick={() => set(x => ({ ...x, parts: x.parts.filter((_, j) => j !== i) }))} aria-label={`Remove part ${i + 1}`} title="Remove this part">×</button></td>
            </tr>)}</tbody>
          </table>
        </TableWrap></div>}
        <p className="wb-foot"><button type="button" className="btn" disabled={s.parts.length >= 20}
          onClick={() => set(x => ({ ...x, parts: [...x.parts, { name: '', kind: 'segment', ebitda: null, multiple: null, value: null, source: null }] }))}>Add a part</button>{' '}
          <button type="button" className="btn" disabled={busy} onClick={fillReported}
            title="Fills the operating segments from the latest year's segment results in the company's results filings">{busy ? 'Reading segments…' : 'Use reported segments'}</button></p>
        {msg && <p className="small" role="status">{msg} <a href={href('segments')}>Segments</a></p>}
        <div className="wb-g">
          <Field id="sotp-hd" label={<T k="holdco">Holding-company discount</T>} hint="Off listed holdings and other assets" unit="%" value={s.holdco_discount}
            defaultValue={0.2} min={0} max={0.99} step={0.05} onCommit={v => v != null && set(x => ({ ...x, holdco_discount: v }))} />
        </div>
      </section>
      {/* parts without a value yet: the answer line says what they need, so no results column */}
      {(!s.parts.length || (out && out.ev != null)) && <div className="wb-out">
        {!s.parts.length ? <EmptyState title="Add segments from the annual report’s segment note.">
          Each part gets its own value: an operating segment at an EV/EBITDA multiple, a listed holding at its market value, any other asset at a value you enter.
        </EmptyState> : out && out.ev != null ? <>
          <div className="card wb-hero" role="group" aria-label="Sum of the parts">
            <p className="kpi"><span className="label">Per share</span><b>{out.per_share != null ? `Rs ${rs(out.per_share)}` : '–'}</b>
              {price != null && out.per_share != null && <span className="small">vs CMP Rs {rs(price)}</span>}</p>
            <p className="kpi"><span className="label">Enterprise value</span><b className="sm">Rs {money(out.ev)} cr</b></p>
          </div>
          <section className="blk" aria-labelledby="sotp-v-h">
            <h2 id="sotp-v-h">Value build-up</h2>
            <TableWrap label="Value build-up, Rs crore">
              <table className="deal-table kv"><thead><tr><th scope="col">Rs crore</th><th scope="col">Value</th></tr></thead><tbody>
                {out.parts.map((p, i) => <tr key={i}><th scope="row">{p.name || `Part ${i + 1}`}{p.note && <span className="small muted"> · {p.note}</span>}</th><td>{money(p.ev)}</td></tr>)}
                <tr className="tot total"><th scope="row">Enterprise value of the parts</th><td>{money(out.ev)}</td></tr>
                <tr><th scope="row">{out.equity != null && out.equity >= out.ev ? 'Add net cash, less minorities' : 'Less net debt and minorities'}</th>
                  <td>{out.equity != null ? money(out.equity - out.ev) : '–'}</td></tr>
                <tr className="tot total"><th scope="row">Equity value</th><td>{money(out.equity)}</td></tr>
                <tr><th scope="row">Per share, Rs</th><td>{out.per_share != null ? rs(out.per_share) : '–'}</td></tr>
              </tbody></table>
            </TableWrap>
            {out.unallocated != null && Math.abs(out.unallocated) > 0.5 && <p className="small">Segment EBITDA adds up to Rs {money(out.segment_ebitda)} cr against the group’s Rs {money(out.group_ebitda)} cr:
              Rs {money(out.unallocated)} cr is unallocated (head office costs, eliminations). Value it as a part, often at a negative multiple of costs, or leave it as a check.</p>}
          </section>
        </> : null}
      </div>}
    </div>
    <Next lead="Compare it with the other methods."><a className="btn" href={href('football')}>Football field</a></Next>
  </>
}

/** Diligence · Quality of earnings: the adjustments a buyer's diligence makes before agreeing a price. */
export function QoePage({ parsed, doc, setDoc, projection }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const q: QoeIn = dealsOf(doc).qoe ?? { adjustments: [], debt_like: [] }
  const out = projection?.deals?.qoe
  const set = (f: (x: QoeIn) => QoeIn) => setDoc(d => ({ ...d, deals: { ...dealsOf(d), qoe: f(dealsOf(d).qoe ?? { adjustments: [], debt_like: [] }) } }))
  // one heading per list (B12): the h2 is the list's own; the table is labelled by it
  const list = (key: 'adjustments' | 'debt_like', id: string, title: string, one: string, hint: string, add: string) => <div className="wb-g wide">
    <h2 id={id}>{title}</h2>
    <p className="why small">{hint}</p>
    {q[key].length > 0 && <div><TableWrap label={title}>
      <table className="deal-table deal-edit">
        <thead><tr><th scope="col">Item</th><th scope="col">Rs crore</th><th scope="col">Source (page, note)</th><th scope="col"><span className="sr">Remove</span></th></tr></thead>
        <tbody>{q[key].map((a: QoeItem, i: number) => <tr key={i}>
          <td><input className="cell-in wide" aria-label={`${one} ${i + 1}`} value={a.label} maxLength={200}
            onChange={e => set(x => ({ ...x, [key]: x[key].map((y, j) => j === i ? { ...y, label: e.target.value } : y) }))} /></td>
          <td><Field compact label={`${one} ${i + 1}, Rs crore`} unit="cr" value={a.amount} nullable signed onCommit={v => set(x => ({ ...x, [key]: x[key].map((y, j) => j === i ? { ...y, amount: v } : y) }))} /></td>
          <td><input className="cell-in wide" aria-label={`${one} ${i + 1} source`} value={a.source ?? ''} maxLength={300}
            onChange={e => set(x => ({ ...x, [key]: x[key].map((y, j) => j === i ? { ...y, source: e.target.value || null } : y) }))} /></td>
          <td><button type="button" className="qoe-x" onClick={() => set(x => ({ ...x, [key]: x[key].filter((_, j) => j !== i) }))} aria-label={`Remove ${one.toLowerCase()} ${i + 1}`} title="Remove">×</button></td>
        </tr>)}</tbody>
      </table>
    </TableWrap></div>}
    <p className="wb-foot"><button type="button" className="btn" disabled={q[key].length >= 30} onClick={() => set(x => ({ ...x, [key]: [...x[key], { label: '', amount: null, source: null }] }))}>{add}</button></p>
  </div>
  const lastConv = out?.conversion[out.conversion.length - 1]
  return <>
    <PageHead page="qoe"
      purpose={<>What a buyer’s diligence does to {parsed.company.name}’s reported numbers: <T k="norm_ebitda" />, cash conversion, the <T k="nwc_peg" />{' '}
        and <T k="debt_like" /> items that come off the equity value.</>}
      loading={!out}
      answer={out && <>Normalised EBITDA Rs {money(out.normalised_ebitda)} cr against Rs {money(out.reported_ebitda)} cr reported
        {lastConv?.cfo_ebitda != null ? <>; {pc(lastConv.cfo_ebitda)} of EBITDA became operating cash</> : ''}.</>}
      status={[q.adjustments.length + q.debt_like.length ? { kind: 'edited', text: `${q.adjustments.length + q.debt_like.length} item${q.adjustments.length + q.debt_like.length === 1 ? '' : 's'}` } : { kind: 'default', text: 'No adjustments' }]} />
    <div className="wb in-cells wide-in">
      <section className="card wb-in" aria-label="Adjustments and debt-like items">
        {list('adjustments', 'qoe-adj-h', 'Adjustments to EBITDA', 'Adjustment', 'Add back one-off costs (+); take off one-off gains, or costs a buyer will bear (−). Cite the note; Risks & forensics flags one-off years.', 'Add an adjustment')}
        {list('debt_like', 'qoe-dl-h', 'Debt-like items', 'Debt-like item', 'Unfunded gratuity, disputed taxes likely to be paid, deferred consideration, customer advances to refund: they come off equity value like debt.', 'Add a debt-like item')}
      </section>
      <div className="wb-out">
        {out && <>
          <div className="card wb-hero" role="group" aria-label="Quality of earnings">
            <p className="kpi"><span className="label">Normalised EBITDA</span><b className="sm">Rs {money(out.normalised_ebitda)} cr</b><span className="small">{pc(out.adjusted_margin)} margin</span></p>
            <p className="kpi"><span className="label">Adjusted net debt</span><b className="sm">Rs {money(out.adjusted_net_debt)} cr</b></p>
          </div>
          <section className="blk" aria-labelledby="qoe-n-h">
            <h2 id="qoe-n-h">Normalised EBITDA</h2>
            <TableWrap label="Normalised EBITDA, Rs crore">
              <table className="deal-table kv"><thead><tr><th scope="col">Rs crore</th><th scope="col">{fy(out.year)}</th></tr></thead><tbody>
                <tr><th scope="row">Reported EBITDA</th><td>{money(out.reported_ebitda)}</td></tr>
                {out.adjustments.map((a, i) => <tr key={i}><th scope="row">{a.label || `Adjustment ${i + 1}`}</th><td>{money(a.amount)}</td></tr>)}
                <tr className="tot total"><th scope="row">Normalised EBITDA</th><td>{money(out.normalised_ebitda)}</td></tr>
              </tbody></table>
            </TableWrap>
          </section>
          <section className="blk" aria-labelledby="qoe-nd-h">
            <h2 id="qoe-nd-h">Adjusted net debt</h2>
            <TableWrap label="Adjusted net debt, Rs crore">
              <table className="deal-table kv"><tbody>
                <tr><th scope="row">Net debt</th><td>{money(out.net_debt)}</td></tr>
                <tr><th scope="row">Debt-like items</th><td>{money(out.debt_like_total)}</td></tr>
                <tr className="tot total"><th scope="row">Adjusted net debt</th><td>{money(out.adjusted_net_debt)}</td></tr>
              </tbody></table>
            </TableWrap>
          </section>
          {out.peg != null && <p className="small"><T k="nwc_peg">Working-capital peg</T>: <b>Rs {money(out.peg)} cr</b> ({pc(out.peg_pct)} of revenue, the last three years’ average).
            Working capital now is Rs {money(out.nwc_now)} cr, {Math.abs(out.nwc_vs_peg!) < 0.5 ? 'at the peg: no price change for it at close.'
              : <>{out.nwc_vs_peg! > 0 ? 'above' : 'below'} the peg by Rs {money(Math.abs(out.nwc_vs_peg!))} cr:
            a buyer pays {out.nwc_vs_peg! > 0 ? 'more' : 'less'} by that much if it’s still so at close.</>}</p>}
        </>}
      </div>
    </div>
    {out && <section className="blk" aria-labelledby="qoe-cash-h">
      <h2 id="qoe-cash-h">Cash conversion</h2>
      <TableWrap label="Cash conversion by year">
        <table className="deal-table">
          <thead><tr><th scope="col">Reported</th>{out.conversion.map(c => <th scope="col" key={c.year}>{fy(c.year)}</th>)}</tr></thead>
          <tbody>
            <tr><th scope="row">Cash from operations / EBITDA</th>{out.conversion.map(c => <td key={c.year}>{pc(c.cfo_ebitda)}</td>)}</tr>
            <tr><th scope="row">Free cash flow / EBITDA</th>{out.conversion.map(c => <td key={c.year}>{pc(c.fcf_ebitda)}</td>)}</tr>
            <tr><th scope="row">Net working capital / revenue</th>{out.nwc.map(n => <td key={n.year}>{pc(n.pct)}</td>)}</tr>
          </tbody>
        </table>
      </TableWrap>
    </section>}
    <More title="Method">
      <p className="small">Adjustments are added to the last reported year’s EBITDA as entered. The peg is the last three years’ average net working capital
        as a share of revenue, applied to the last year’s revenue. Debt-like items are added to net debt as entered; nothing here changes the DCF.</p>
    </More>
    <Next lead="Accounting red flags and one-off years."><a className="btn" href={href('risks')}>Risks & forensics</a></Next>
  </>
}
