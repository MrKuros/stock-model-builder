import { useEffect, useId, useState } from 'react'
import { useHref } from './route'
import { api, postJson, type Check, type GuidanceCheck, type GuidanceEntry, type GuidanceEvaluation, type GuidanceResult, type ModelDoc, type Projection } from './lib'
import { reviewItems } from './review'
import { useAi } from './Sources'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
const display = (x: number | null) => x == null ? '–' : x.toLocaleString('en-IN', { maximumFractionDigits: 2 })
const criterion = (g: GuidanceEntry) => g.criterion === 'range' ? `${display(g.lower)}–${display(g.upper)}` : `${g.criterion === 'at_least' ? '≥' : '≤'} ${display(g.criterion === 'at_least' ? g.lower : g.upper)}`
const STATUS = { achieved: 'Achieved', missed: 'Missed', pending: 'Pending', unavailable: 'Not comparable' }

export function ResultsReview({ doc, setDoc, projection }: { doc: ModelDoc; setDoc: SetDoc; projection: Projection | null }) {
  const href = useHref()
  const [result, setResult] = useState<GuidanceEvaluation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setResult(null)
    api<GuidanceEvaluation>('/api/guidance/evaluate', postJson({ company: doc.company, notes: doc.notes }, controller.signal))
      .then(r => { setResult(r); setError(null) })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message) })
    return () => controller.abort()
  }, [doc.company, doc.notes, retry])
  const ai = useAi()
  const queue = reviewItems(doc, projection, result?.items ?? [], ai?.available ?? import.meta.env.VITE_DEMO !== '1')
  return <>
    <section className="blk" id="review-queue" aria-labelledby="review-h">
      <h2 id="review-h">Results review <span className="cnt">{queue.length} item{queue.length === 1 ? '' : 's'}</span></h2>
      <p className="why">What to check before marking this model reviewed; each item opens where you decide.</p>
      {queue.length ? <ul>{queue.map(item => <li key={item.id}><a href={href(item.page, item.anchor)}><b>{item.title}</b></a> <span className="small">{item.detail}</span></li>)}</ul>
        : <p className="small">No outstanding items detected in the available results and evidence.</p>}
      {error && <p className="error" role="alert">Guidance checks unavailable: {error} <button type="button" className="link" onClick={() => setRetry(r => r + 1)}>Retry</button></p>}
    </section>
    <GuidancePanel doc={doc} setDoc={setDoc} result={result} failed={!!error} />
  </>
}

function GuidancePanel({ doc, setDoc, result, failed }: { doc: ModelDoc; setDoc: SetDoc; result: GuidanceEvaluation | null; failed: boolean }) {
  const href = useHref()
  const [adding, setAdding] = useState(false)
  const remove = (item: GuidanceResult) => setDoc(d => {
    const notes = { ...d.notes }
    delete notes[`guidance:${item.id}`]
    return { ...d, notes, reviewed_at: null }
  })
  return <section className="blk" id="guidance" aria-labelledby="guidance-h">
    <h2 id="guidance-h">Management guidance vs actuals</h2>
    <p className="why">A cited annual target from management, scored against reported figures; it never changes forecast inputs.</p>
    {result?.items.length ? <div className="tw" tabIndex={0} role="region" aria-labelledby="guidance-h">
      <table className="mini-t ar-table"><thead><tr><th scope="col">Metric / target</th><th scope="col">Guidance</th><th scope="col">Actual</th><th scope="col">Status</th><th scope="col">Source / reason</th><th scope="col">Action</th></tr></thead>
        <tbody>{result.items.map(item => <tr key={item.id} className={item.status === 'missed' ? 'miss' : undefined}>
          <th scope="row">{item.label}<span className="small"> · {item.year}<br />{item.basis}</span></th>
          <td className="num">{criterion(item)} {item.unit}</td><td className="num">{display(item.actual)} {item.actual != null ? item.unit : ''}</td>
          <td>{STATUS[item.status]}</td><td className="ar-quote"><details><summary>{item.file ?? 'Document'} · p. {item.page}</summary>
            <p>Issued {item.issued_on}; target end {item.target_end}.</p><p>{item.reason}</p><blockquote>“{item.quote}”</blockquote>
          </details></td><td><button type="button" className="link" aria-label={`Remove ${item.label} ${item.year} guidance`} onClick={() => remove(item)}>Remove</button></td>
        </tr>)}</tbody></table>
    </div> : <p className="small">{result ? 'No guidance recorded yet.' : failed ? 'Guidance could not be checked; use Retry above.' : 'Checking saved guidance…'}</p>}
    {doc.reports.length ? result && <button type="button" className="btn" aria-expanded={adding} onClick={() => setAdding(x => !x)}>{adding ? 'Close guidance form' : 'Record cited guidance'}</button>
      : <p className="small">Attach a dated transcript or presentation on <a href={href('documents', 'add')}>Documents</a> to record prior guidance.</p>}
    {adding && result && <GuidanceForm key={doc.company.name} doc={doc} setDoc={setDoc} metrics={result.metrics} onSaved={() => setAdding(false)} />}
    <details className="fold"><summary>How guidance is scored</summary>
      <p className="small">A minimum, maximum or range is checked against the reported figure. Period, reporting basis and printed units must match;
        anything unknown stays unscored.</p></details>
  </section>
}

function GuidanceForm({ doc, setDoc, metrics, onSaved }: { doc: ModelDoc; setDoc: SetDoc; metrics: GuidanceEvaluation['metrics']; onSaved: () => void }) {
  const id = useId()
  const [metric, setMetric] = useState(metrics[0]?.key ?? 'kpi')
  const current = metrics.find(m => m.key === metric)
  const [label, setLabel] = useState('')
  const [unit, setUnit] = useState('')
  const [reportId, setReport] = useState(doc.reports[0]?.id ?? '')
  const report = doc.reports.find(r => r.id === reportId)
  const last = doc.company.dates.at(-1)?.slice(0, 10) ?? ''
  const next = last ? `${Number(last.slice(0, 4)) + 1}${last.slice(4)}` : ''
  const [target, setTarget] = useState(next)
  const [issued, setIssued] = useState(report?.date?.slice(0, 10) ?? '')
  const [basis, setBasis] = useState<'consolidated' | 'standalone'>(doc.company.source?.basis ?? 'consolidated')
  const [mode, setMode] = useState<GuidanceEntry['criterion']>('at_least')
  const [lower, setLower] = useState('')
  const [upper, setUpper] = useState('')
  const [page, setPage] = useState('1')
  const [quote, setQuote] = useState('')
  const [checked, setChecked] = useState<GuidanceCheck | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // The identity binds a successful check to the exact form values; edits cannot save an old checked quote.
  const item = { metric, label: metric === 'kpi' ? label.trim() : current?.label ?? '', unit: metric === 'kpi' ? unit.trim() : current?.unit ?? '',
    year: `FY${target.slice(0, 4)}`, target_end: target, issued_on: report?.date?.slice(0, 10) || issued,
    basis, criterion: mode, lower: mode === 'at_most' || lower.trim() === '' ? null : Number(lower),
    upper: mode === 'at_least' || upper.trim() === '' ? null : Number(upper), report: reportId, page: Number(page), quote: quote.trim() }
  const signature = JSON.stringify(item)
  const [checkedSignature, setCheckedSignature] = useState('')
  const validCheck = checked?.status === 'checked' && checked.entry && checkedSignature === signature
  const run = async () => {
    setBusy(true); setError(null); setChecked(null)
    try {
      const answer = await api<GuidanceCheck>('/api/guidance/check', postJson({ company: doc.company, reports: doc.reports, item }))
      setChecked(answer); setCheckedSignature(signature)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const save = () => {
    if (!validCheck || !checked?.entry) return
    const entry = checked.entry
    setDoc(d => ({ ...d, notes: { ...d.notes, [`guidance:${entry.id}`]: entry }, reviewed_at: null }))
    onSaved()
  }
  return <form className="pane" aria-label="Record cited management guidance" onSubmit={e => { e.preventDefault(); run() }}>
    <p className="small">Quote one statement containing the metric, target FY, reporting basis, printed unit, exact bound(s), and inclusive “at least”, “at most/up to” or “between/range” wording. A point estimate is not automatically a minimum.</p>
    <div className="add-grid">
      <label htmlFor={`${id}-metric`}>Metric<select id={`${id}-metric`} value={metric} onChange={e => setMetric(e.target.value)}>{metrics.map(m => <option key={m.key} value={m.key}>{m.label}{m.unit ? ` (${m.unit})` : ''}</option>)}</select></label>
      {metric === 'kpi' && <><label>Exact KPI label<input value={label} onChange={e => setLabel(e.target.value)} maxLength={120} required /></label>
        <label>Printed KPI unit<input value={unit} onChange={e => setUnit(e.target.value)} maxLength={40} required /></label></>}
      <label>Annual target end<input type="date" required value={target} onChange={e => setTarget(e.target.value)} /></label>
      <label>Reporting basis<select value={basis} onChange={e => setBasis(e.target.value as typeof basis)}><option value="consolidated">Consolidated</option><option value="standalone">Standalone</option></select></label>
      <label>Comparison<select value={mode} onChange={e => setMode(e.target.value as typeof mode)}><option value="at_least">At least (≥)</option><option value="at_most">At most (≤)</option><option value="range">Within range</option></select></label>
      {mode !== 'at_most' && <label>Minimum, {item.unit || 'printed unit'}<input type="number" step="any" required value={lower} onChange={e => setLower(e.target.value)} /></label>}
      {mode !== 'at_least' && <label>Maximum, {item.unit || 'printed unit'}<input type="number" step="any" required value={upper} onChange={e => setUpper(e.target.value)} /></label>}
      <label>Source document<select value={reportId} onChange={e => { setReport(e.target.value); setPage('1') }}>{doc.reports.map(r => <option key={r.id} value={r.id}>{r.file}</option>)}</select></label>
      <label>Source page<input type="number" min="1" max={report?.pages} required value={page} onChange={e => setPage(e.target.value)} /></label>
      <label>Document issue date<input type="date" required max={target} disabled={!!report?.date} value={report?.date?.slice(0, 10) || issued} onChange={e => setIssued(e.target.value)} /></label>
    </div>
    {!report?.date && <p className="small-note">This source has no recorded date. You can preserve the quotation, but it will remain unscored so retrospective statements cannot be mistaken for prior guidance.</p>}
    {!doc.company.source?.basis && <p className="small-note">This model’s reporting basis is unknown. Guidance remains unscored until actuals have a known matching basis.</p>}
    <label>Exact source quotation<textarea required minLength={12} maxLength={2000} rows={4} value={quote} onChange={e => setQuote(e.target.value)} /></label>
    <p className="small-note">Percent bounds use printed percentages: enter 12 for 12%. NIM is comparable only on average total assets.</p>
    <div className="prop-actions"><button type="submit" className="btn" disabled={busy}>{busy ? 'Checking citation…' : 'Check source and guidance'}</button>
      <button type="button" className="primary" disabled={!validCheck || busy} onClick={save}>Save checked guidance</button></div>
    {checked && <CheckList checks={checked.checks} />}
    {checked && checkedSignature !== signature && <p role="status" className="small">The form changed; check the source again before saving.</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </form>
}

function CheckList({ checks }: { checks: Check[] }) {
  return <ul className="small" aria-label="Guidance source checks">{checks.map(c => <li key={c.name}><b>{c.pass ? 'Pass' : 'Failed'}: {c.name}</b> — {c.detail}</li>)}</ul>
}
