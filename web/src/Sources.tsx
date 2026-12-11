import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Notice } from './ui/Notice'
import { lower, type Upgrade } from './Model'
import { useHref } from './route'
import { readReport } from './demo-documents'
import { downloadListed, type Listed } from './attach'
import { T } from './Term'
import {
  api, dec2, DOC_KINDS, fmt, isAnnual, money, postJson, type ArNote, type DocKind, type ArValue, type Check, type Company, type Decided, type Filing,
  type FlagNote, type Forensic, type NotesPlan, type OneOffNote, type Proposal, type Report, type Sources as Used,
} from './lib'

const HOSTED = import.meta.env.VITE_DEMO === '1'

const KIND: Record<Filing['kind'], string> = { quarter: 'Quarter', half: 'Half year', annual: 'Year', other: 'Period' }
const PER_SHARE = new Set(['eps_basic', 'eps_diluted', 'face_value'])
// ponytail: the common std keys get a proper label; the rest are humanised ("other_fin_assets_current")
const LABELS: Record<string, string> = {
  revenue: 'Revenue from operations', pat: 'Net profit (owners)', pbt: 'Profit before tax', dep: 'Depreciation',
  interest: 'Finance cost', ppe: 'Property, plant and equipment', cwip: 'Capital WIP', cfo: 'Cash from operations',
  cfi: 'Cash from investing', cff: 'Cash from financing', purchase_ppe: 'Purchase of PP&E', proceeds_ppe: 'Sale of PP&E',
  eps_basic: 'EPS, basic', eps_diluted: 'EPS, diluted', nci: 'Non-controlling interest', share_cap: 'Equity share capital',
  receivables: 'Trade receivables', payables: 'Trade payables', inventory: 'Inventories', cash: 'Cash and equivalents',
  minority: 'Minority share of profit', materials: 'Cost of materials', employee: 'Employee cost',
  other_exp: 'Other expenses', total_exp: 'Total expenses', total_income: 'Total income', tax: 'Tax expense',
}
const label = (k: string) => LABELS[k] ?? (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, ' ')
/** "2021-12-31" as "31 Dec 2021", read as a local date (no timezone shift). */
const day = (iso: string | null) => (iso
  ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '–')
const title = (f: Filing) =>
  `${KIND[f.kind]} to ${day(f.period_end)}${f.consolidated == null ? '' : f.consolidated ? ' · Consolidated' : ' · Standalone'}`
/** A proposal's value: Rs crore as "Rs 4.20 cr", anything else with its unit. */
const show = (p: Proposal) => (typeof p.value !== 'number' ? (p.value == null ? '–' : String(p.value))
  : p.unit === 'Rs crore' ? `Rs ${Math.abs(p.value) >= 100 ? money(p.value) : dec2(p.value)} cr` : `${dec2(p.value)}${p.unit ? ` ${p.unit}` : ''}`)
const amount = (k: string, v: number) => (PER_SHARE.has(k) ? `Rs ${dec2(v)}` : money(v))

/** Shown once at the top of a page with AI buttons when AI isn't available (B3): the AI buttons themselves are then
 * hidden, not repeated disabled. `children` adds what waits for it on this page. */
export function AiOffNote({ ai, children }: { ai: AiStatus | null; children?: ReactNode }) {
  const href = useHref()
  if (!ai || ai.available) return null
  return <Notice kind="info" action={HOSTED ? undefined : <a href={href('documents', 'ai')}>Set up AI (LLM_CMD)</a>}>
    {HOSTED ? 'AI reading isn’t available on this shared site' : 'AI reading is off'}; everything on this page is computed by rules.{children && <> {children}</>}
  </Notice>
}

/** ask: the shared site answers Ask the filings with AI although the drafting features (available) are off. */
export interface AiStatus { available: boolean; message: string | null; pdf?: boolean; pdf_message?: string | null; ask?: boolean }
/** LLM_CMD set on the server (and pdftotext there)? Only the AI buttons need it; everything else works without. */
let aiStatus: Promise<AiStatus | null> | null = null // asked once per page load: it only changes when the server restarts
export function useAi() {
  const [ai, setAi] = useState<AiStatus | null>(null)
  useEffect(() => {
    aiStatus ??= api<AiStatus>('/api/ai').then(x => (x.available ? x : { ...x,
      message: HOSTED ? (x.message ?? 'AI is not connected on this shared site') : 'AI off' }))
      .catch(() => { aiStatus = null; return null })
    let live = true
    aiStatus.then(x => { if (live) setAi(x) })
    return () => { live = false }
  }, [])
  return ai
}

/** Annual-report note topics (ai.TOPICS), in reading order. */
export const TOPICS: Record<string, string> = {
  segments: 'Segment revenue', maturity: 'Debt maturity', capex: 'Capex', contingent: 'Contingent liabilities',
  related: 'Related-party transactions', pledge: 'Promoter pledge', exceptional: 'Exceptional items', auditor: 'Auditor’s report',
  moved_out: 'Business moved out', kpis: 'Operating numbers', insurer: 'Embedded value and new business',
}
/** Every annual-report note's title: the AI topics and a lender's asset quality and capital, read by rules (no AI). */
export const NOTE_TITLES: Record<string, string> = { ...TOPICS, asset_quality: 'Asset quality & capital' }

/** doc.flag_notes from the approved flag_note proposals: one per flag (decideNote keeps one approved). */
export const withFlagNotes = (ps: Proposal[]): FlagNote[] => ps.filter(p => p.kind === 'flag_note' && p.status === 'approved')
  .map(p => ({ key: p.field, year: p.period ?? '', proposal: p.id, summary: String(p.value), file: p.source.file,
    page: p.source.page ?? null, quote: p.source.quote ?? null, from_numbers: !!p.from_numbers, ai: true }))

/** An annual-report note's headline value: money in Rs crore, a pledge in %, the auditor's opinion in words, exceptional items by their first line. */
export const arHeadline = (topic: string, v: ArValue) => (topic === 'asset_quality' ? aqWords(v)
  : topic === 'pledge' ? `${fmt(v.total / 100, 'pct')} pledged`
  : topic === 'auditor' ? `${v.opinion ?? '–'} opinion, ${v.auditor ?? '–'}${v.changed ? ', changed' : ''}`
  : topic === 'exceptional' ? `${v.rows[0]?.label ?? '–'} Rs ${v.rows[0]?.amount != null ? money(v.rows[0].amount) : '–'} cr` // a profit and its charges: no sum
  : topic === 'moved_out' ? `revenue Rs ${money(v.total)} cr leaves the group`
  : topic === 'kpis' ? `${v.rows.length} operating number${v.rows.length === 1 ? '' : 's'}` // mixed units: no sum
  : topic === 'insurer' ? v.rows.map(r => `${r.label} Rs ${r.amount != null ? money(r.amount) : '–'} cr`).join(', ') // EV and VNB: no sum
  : `Rs ${money(v.total)} cr`)

/** "GNPA 4.58%, NNPA 2.33%, PCR 50.3%, CRAR 20.40%": a lender's asset quality and capital as read. */
const aqWords = (v: ArValue) => (['gnpa_pct', 'nnpa_pct', 'pcr', 'crar'] as const)
  .filter(k => v.figures?.[k] != null).map(k => `${AQ_WORD[k]} ${fmt(v.figures![k], 'pct')}`).join(', ') || 'nothing read'
const AQ_WORD = { gnpa_pct: 'GNPA', nnpa_pct: 'NNPA', pcr: 'PCR', crar: 'CRAR' }

/** notes with the one-off and annual-report entries rebuilt from the approved proposals (one per year, or per topic
 * and year). The server reads "ar:capex:<year>" for the capex history, so the two must never disagree. */
export function withNotes(notes: Record<string, unknown>, ps: Proposal[]): Record<string, unknown> {
  const out = Object.fromEntries(Object.entries(notes).filter(([k]) => !k.startsWith('oneoff:') && !k.startsWith('ar:')))
  for (const p of ps) {
    if (p.status !== 'approved') continue
    if (p.kind === 'oneoff_note') {
      out[`oneoff:${p.period}`] = {
        proposal: p.id, summary: String(p.value), file: p.source.file, page: p.source.page ?? null,
        quote: p.source.quote ?? null, from_numbers: !!p.from_numbers, ai: true,
      } satisfies OneOffNote
    } else if (p.kind === 'ar_note') {
      out[`ar:${p.field}:${p.period}`] = {
        ...(p.value as ArValue), proposal: p.id, topic: p.field, year: p.period ?? '', file: p.source.file, ai: p.ai,
      } satisfies ArNote
    }
  }
  return out
}

/** A note decided (approving a one-off note just pins it). One approved note per year (and topic): the one it
 * replaces is set to rejected, kept for the record and never asked about again. */
export const decideNote = (ps: Proposal[], p: Proposal, status: Proposal['status']) => ps.map(x => (x.id === p.id
  ? { ...x, status } : status === 'approved' && x.kind === p.kind && x.field === p.field && x.period === p.period
    && x.status === 'approved' ? { ...x, status: 'rejected' as const } : x))

/** A new proposal joins the list; one with the same id already there (decided or not) is kept as it is. */
const addProposal = (ps: Proposal[], p: Proposal) => (ps.some(x => x.id === p.id) ? ps : [...ps, p])

export function Checks({ checks }: { checks: Check[] }) {
  if (!checks.length) return null
  return (
    <ul className="src-checks">
      {checks.map((c, i) => {
        const cls = c.pass == null ? 'is-note' : c.pass ? 'is-pass' : 'is-fail'
        return (
          <li key={i} className={cls}>
            <span aria-hidden="true" className="src-mark">{c.pass == null ? '–' : c.pass ? '✓' : '✗'}</span>
            <span className="visually-hidden">{c.pass == null ? 'Note: ' : c.pass ? 'Passed: ' : 'Failed: '}</span>
            <b>{c.name}.</b> {c.detail}
          </li>
        )
      })}
    </ul>
  )
}

interface Props {
  company: Company
  filings: Filing[]
  proposals: Proposal[]
  onFilings: (f: (fs: Filing[]) => Filing[]) => void
  onProposals: (f: (ps: Proposal[]) => Proposal[]) => void
  sources?: Used // what the filings add to the model (missing on an old server)
  upgrades: Upgrade[] // defaults the last filing change moved
  onApply: () => void // use them in all three scenarios
  reports: Report[] // annual reports (attached here, or from the unusual-years panel)
  years: string[] // reported years, for the report's year
  notes: Record<string, unknown> // approved notes ("ar:segments:FY2021"...)
  part: 'filings' | 'reports' // Documents: the filings fold, or the annual-reports fold
}

/** Exchange filings attached to the model, read by fixed rules, and AI proposals waiting for a decision. */
export default function Sources({
  company, filings, proposals, onFilings, onProposals, sources, upgrades, onApply, reports, years, notes, part,
}: Props) {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [over, setOver] = useState(false)
  const [asking, setAsking] = useState<string | null>(null) // the filing whose tags are with the model
  const head = useRef<HTMLHeadingElement>(null)
  const ai = useAi()

  const attach = async (file: File | undefined) => {
    if (!file || busy) return
    setBusy(`Reading ${file.name}…`)
    setError(null)
    setNote('')
    const body = new FormData()
    body.append('file', file)
    body.append('company', JSON.stringify(company))
    try {
      const f = await api<Filing>('/api/xbrl', { method: 'POST', body })
      const again = filings.some(x => x.id === f.id)
      onFilings(fs => [...fs.filter(x => x.id !== f.id), f])
      const failed = f.checks.filter(c => c.pass === false).length
      const ties = f.checks.filter(c => c.pass === false && c.name.endsWith('matches the export')).length
      setNote(`${again ? 'Read again' : 'Attached'}: ${title(f)}. ${Object.keys(f.facts).length} lines mapped, ` +
        `${f.unmapped.length} unmapped${failed ? `, ${failed} check${failed > 1 ? 's' : ''} failed` : ''}.` +
        (ties > 1 ? ` Revenue and profit don’t match the export’s${f.company ? ` (the filing is ${f.company})` : ''}; ` +
          'check it is the same company and basis.' : ''))
    } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }
  const remove = (f: Filing) => {
    if (!window.confirm(`Remove the filing ${f.file} (${title(f)}) from this model?`)) return
    onFilings(fs => fs.filter(x => x.id !== f.id))
    setNote(`Removed ${f.file}.`)
    head.current?.focus() // its Remove button is gone
  }
  /** The LLM proposes a std key per unmapped tag; the server's rules check each one. New ones join the list; a
   * proposal already decided keeps its decision. */
  const propose = async (f: Filing) => {
    if (busy) return
    setBusy(`Asking the model about ${f.unmapped.length} tags in ${f.file}…`)
    setAsking(f.id)
    setError(null)
    setNote('')
    try {
      const r = await api<{ proposals: Proposal[]; left: string[] }>('/api/mappings/propose', postJson({ filing: f }))
      onProposals(ps => [...ps, ...r.proposals.filter(p => !ps.some(x => x.id === p.id))])
      const ok = r.proposals.filter(p => !p.checks.some(c => c.pass === false)).length
      setNote(`${r.proposals.length} mapping${r.proposals.length === 1 ? '' : 's'} proposed for ${f.file}` +
        `${r.proposals.length ? ` (${ok} pass${ok === 1 ? 'es' : ''} the checks)` : ''}; ` +
        `${r.left.length} tag${r.left.length === 1 ? '' : 's'} left unmapped. Nothing is used until you approve it.`)
    } catch (e) { setError((e as Error).message) } finally { setBusy(null); setAsking(null) }
  }
  const decide = async (p: Proposal, status: Proposal['status']) => {
    if (p.kind === 'ar_note' && status === 'approved') {
      if (busy) return
      setBusy('Checking the note against the report again…')
      setError(null)
      setNote('')
      try {
        const report = reports.find(r => r.id === p.report)
        const r = await api<Proposal>('/api/notes/approve', postJson({ company, filings, report, proposal: p }))
        onProposals(ps => decideNote(ps.map(x => (x.id === p.id ? r : x)), r, 'approved'))
        setNote(`Approved: ${NOTE_TITLES[p.field] ?? p.field} ${p.period}, from ${p.source.file}.` +
          (p.field === 'asset_quality' ? ` They now fill ${p.period}’s asset quality and capital where the results filing gives none.`
            : p.field === 'moved_out' ? (p.period === years[years.length - 1]
            ? ` The forecast now grows from ${p.period} revenue without it; the Forecast page offers the new margin default.`
            : ` Kept for the record: only a ${years[years.length - 1]} note changes the forecast.`)
            : p.field === 'kpis' ? ' They show on the Summary and never change a number.'
            : p.field !== 'capex' ? '' : sources?.used.capex.includes(p.period ?? '')
            ? ' The XBRL cash flow already gives that year’s capex, and the two agree.'
            : ' It is now that year’s capex in the model’s history.'))
      } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
      return
    }
    if (p.kind !== 'mapping') {
      onProposals(ps => decideNote(ps, p, status))
      return setNote(status === 'approved' ? `Pinned the explanation of ${p.period}.` : 'Rejected; kept here for the record.'
        + (p.kind === 'ar_note' && p.field === 'capex' && p.status === 'approved' ? ' The capex history is back to before.' : ''))
    }
    if (busy) return
    setBusy(status === 'approved' ? 'Saving the mapping and reading the filings again…' : 'Saving…')
    setError(null)
    setNote('')
    try {
      const r = await api<Decided>(`/api/mappings/${status === 'approved' ? 'approve' : 'reject'}`,
        postJson({ proposal: p, filings, company }))
      onProposals(ps => ps.map(x => (x.id === p.id ? r.proposal : x)))
      onFilings(fs => fs.map(x => r.filings.find(y => y.id === x.id) ?? x))
      const tag = p.source.tag
      setNote(status === 'approved'
        ? `Saved: ${tag} is now read as ${label(p.field).toLowerCase()} in every filing, with no AI call.` +
          (r.missing.length ? ` Attach ${r.missing.join(', ')} again to apply it there.` : '')
        : p.status === 'approved' ? `Taken back: ${tag} is unmapped again.` : `Rejected; kept here for the record.`)
    } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }
  const sorted = [...filings].sort((a, b) => (b.period_end ?? '').localeCompare(a.period_end ?? ''))
  const apply = () => {
    onApply()
    setNote('The new figures are used in all three cases.')
    head.current?.focus() // the button is gone
  }
  const d = sources?.drivers ?? {}
  const used = sources ? [sources.used.payables.length > 0 && d.dpo, d.ol_pct, d.lease,
    (sources.used.capex.length > 0 || (sources.used.capex_ar?.length ?? 0) > 0) && d.capex_pct].filter((x): x is string => !!x) : []
  const arNotes = Object.entries(notes).filter(([k]) => k.startsWith('ar:')).map(([, v]) => v as ArNote)
    .sort((a, b) => b.year.localeCompare(a.year) || Object.keys(TOPICS).indexOf(a.topic) - Object.keys(TOPICS).indexOf(b.topic))

  const status = <>{error && <p className="error" role="alert">{error}</p>}<p className="src-note" role="status">{note}</p></>
  const mine = proposals.filter(p => (p.kind === 'mapping') === (part === 'filings') && p.kind !== 'assumption') // assumptions: Forecast
  // waiting ones in view; decided ones (approved notes show above as notes) one click away, still undoable
  const waiting = mine.filter(p => p.status === 'proposed'), decided = mine.filter(p => p.status !== 'proposed')
  const item = (p: Proposal) => <ProposalItem key={p.id} p={p} busy={!!busy} onDecide={(x, st) => { decide(x, st); head.current?.focus() }} />
  const props = mine.length > 0 && <>
    {waiting.length > 0 && <><h3 className="src-sub">{part === 'filings' ? 'Suggested mappings' : WAITING}</h3>
      <ul className="src-list" aria-label="Proposals">{waiting.map(item)}</ul></>}
    {decided.length > 0 && <details className="fold"><summary>{part === 'filings' ? 'Mappings decided' : 'Decided from the annual reports'} ({decided.length})</summary>
      <ul className="src-list" aria-label="Decided proposals">{decided.map(item)}</ul></details>}
  </>
  if (part === 'reports') return (
    <div className="sources">
      <h3 ref={head} tabIndex={-1} className="sr">Reading the annual reports</h3>
      <p className="muted small">Rules pick the pages, AI reads them and quotes each figure, rules check the quotes; you approve.</p>
      <details className="fold"><summary>How this works</summary>
        <p className="small">Rules pick a few pages per topic (segments, debt maturity, capex, possible bills, dealings with
          insiders, pledges, the auditor, a business that left, operating numbers); AI reads them and quotes each figure; rules check
          the quotes and tie the sums to the statements. An approved capex figure becomes that year’s capex.
          Transcripts and presentations are read only when the forecast asks AI to suggest inputs.
          {company.kind === 'lender' && <> For a bank or NBFC, rules alone (no AI) also read GNPA, NNPA, provision coverage and
            capital adequacy (CRAR) from the RBI disclosures in the notes.</>}</p></details>
      {status}
      {reports.filter(r => years.includes(r.year) && isAnnual(r)).sort((a, b) => b.year.localeCompare(a.year)).map(r => (
        <div key={r.id} className="src-item"><h4>{r.year} annual report <span className="muted small">{r.file} · {r.pages} pages</span></h4>
          {company.kind === 'lender' && <ReadAssetQuality report={r} company={company} filings={filings} onProposals={onProposals} />}
          <ReadNotes report={r} company={company} filings={filings} ai={ai} onProposals={onProposals} /></div>))}
      {!reports.some(isAnnual) && <p className="small-note">No annual report attached yet: attach one under Documents above.</p>}
      {arNotes.length > 0 && <section className="src-notes" aria-labelledby="src-notes-head">
        <h3 id="src-notes-head" className="src-sub">Approved from the annual reports</h3>
        <p className="muted small"><span className="prop-ai">AI-read</span> (asset quality and capital: rules only), checked by rules and approved by you. Rs crore.</p>
        {arNotes.map(n => <ArNoteView key={`${n.topic}:${n.year}`} n={n} sources={sources} />)}
      </section>}
      {props}
    </div>
  )
  return (
    <div className="sources">
      <h3 ref={head} tabIndex={-1} className="sr">Filings, line by line</h3>
      <p className="muted small">Results filings (XBRL) from NSE or BSE, read by fixed rules and checked against the reported figures.</p>
      <details className="fold"><summary>How this works</summary>
        <p className="small">XBRL is the machine-readable results file on NSE or BSE. An annual filing whose revenue matches adds that year’s
          trade payables, lease liabilities and cash-flow capex to the model; the totals don’t move. Other filings are kept for reference.</p></details>
      <label className={`drop drop-small ${over ? 'is-over' : ''}`} aria-busy={!!busy}
        onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={e => { e.preventDefault(); setOver(false); attach(e.dataTransfer.files[0]) }}>
        <input type="file" accept=".xml,text/xml,application/xml" className="visually-hidden" disabled={!!busy}
          onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
        <span className="drop-title">{busy ?? 'Attach a results filing (XBRL)'}</span>
        {!busy && <span className="drop-sub">Drop it here or <u>choose a file</u> (.xml from NSE or BSE)</span>}
      </label>
      {status}
      {upgrades.length > 0 && (
        <div className="banner" role="status">
          <p>Rule defaults moved: {upgrades.map((u, i) => <span key={u.key}>{i > 0 && ' · '}{lower(u.label)} {fmt(u.from, u.kind)} → {fmt(u.to, u.kind)}</span>)}.
            Your inputs haven’t changed.</p>
          <div className="banner-act"><button type="button" className="btn" onClick={apply}>Use new defaults</button></div>
        </div>
      )}
      {(used.length > 0 || (sources?.notes.length ?? 0) > 0) && (
        <section className="src-used" aria-labelledby="src-used-head">
          <h3 id="src-used-head" className="src-sub">In the model from filings</h3>
          <ul className="src-checks">
            {used.map(t => <li key={t} className="is-pass"><span aria-hidden="true" className="src-mark">✓</span>{t}.</li>)}
            {sources?.notes.map(t => (
              <li key={t} className="is-note"><span aria-hidden="true" className="src-mark">–</span>
                <span className="visually-hidden">Not used: </span>{t}</li>
            ))}
          </ul>
        </section>
      )}
      {sorted.length > 0 && (
        <ul className="src-list" aria-label="Filings">
          {sorted.map(f => {
            const facts = Object.entries(f.facts)
            return (
              <li key={f.id} className="src-item">
                <details className="sub-fold">
                  <summary><b>{title(f)}</b>: {facts.length} lines mapped, {f.unmapped.length} unmapped
                    {f.checks.some(c => c.pass === false) ? ` · ${f.checks.filter(c => c.pass === false).length} check failed` : ''}</summary>
                  <p className="muted small src-meta">{f.file}{f.company && <> · {f.company}</>}{' · '}
                    <button type="button" className="link" onClick={() => remove(f)} aria-label={`Remove filing ${f.file}, ${title(f)}`}>Remove</button></p>
                  <Checks checks={f.checks} />
                  {f.unmapped.length > 0 && (
                    <div className="prop-ask">
                      <button type="button" className="btn" onClick={() => propose(f)} disabled={!ai?.available} aria-disabled={!!busy}
                        aria-describedby={`ai-off-${f.id}`}>Let AI suggest where they go</button>
                      <span className="muted small" id={`ai-off-${f.id}`} aria-busy={asking === f.id}>
                        {asking === f.id ? busy : ai && !ai.available ? ai.message
                          : 'AI suggests a line for each; rules check it and you approve it.'}
                      </span>
                    </div>
                  )}
                  {facts.length > 0 && <details><summary>Lines read ({facts.length})</summary>
                    <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={`Lines read, ${f.file}`}>
                      <table className="src-table">
                        <thead><tr><th scope="col">Line</th><th scope="col">Rs crore</th></tr></thead>
                        <tbody>{facts.map(([k, v]) => <tr key={k}><th scope="row">{k === 'eps_basic' || k === 'eps_diluted'
                          ? <><T k="eps" />, {k === 'eps_basic' ? 'basic' : 'diluted'} (Rs)</> : label(k)}</th><td>{amount(k, v)}</td></tr>)}</tbody>
                      </table>
                    </div></details>}
                  {f.unmapped.length > 0 && <details><summary>Unmapped tags ({f.unmapped.length})</summary>
                    <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={`Unmapped tags, ${f.file}`}>
                      <table className="src-table">
                        <thead><tr><th scope="col">XBRL tag</th><th scope="col">Value</th><th scope="col">Context</th></tr></thead>
                        <tbody>{f.unmapped.map((u, i) => (
                          <tr key={i}><th scope="row" className="src-tag">{u.tag}</th><td>{dec2(u.value)}</td><td>{u.context}</td></tr>
                        ))}</tbody>
                      </table>
                    </div></details>}
                </details>
              </li>
            )
          })}
        </ul>
      )}
      {props}
    </div>
  )
}

const WAITING = 'What was read, for you to approve'
const PROP_STATUS: Record<Proposal['status'], string> = { proposed: 'Waiting for you', approved: 'Approved', rejected: 'Rejected' }

/** One proposal: what was read, where from, the rule checks, and the decision. */
export function ProposalItem({ p, busy, onDecide, as: H = 'h4', title }: {
  p: Proposal; busy: boolean; onDecide: (p: Proposal, s: Proposal['status']) => void; as?: 'h4' | 'h5'
  title?: string // a flag note: the flag's name
}) {
  const flag = p.kind === 'flag_note'
  const note = p.kind === 'oneoff_note' || flag
  const ar = p.kind === 'ar_note' ? p.value as ArValue : null
  // the source, value and status make each button's name unique among same-year proposals kept for the record
  const what = (note ? `the explanation of ${flag ? `the ${title ?? p.field} flag` : p.period}, ${p.from_numbers ? 'from the numbers'
    : `from ${p.source.file} page ${p.source.page}`}` : ar ? `${NOTE_TITLES[p.field] ?? p.field} ${p.period}, ${arHeadline(p.field, ar)}, ${p.source.file}`
    : `${p.source.tag ?? label(p.field)} as ${label(p.field)}, ${p.source.file}`)
    + (p.status === 'proposed' ? '' : `, ${PROP_STATUS[p.status].toLowerCase()}`)
  return (
    <li className={`src-item prop is-${p.status}`}>
      <div className="src-head">
        <H>{flag ? <>Why the {(title ?? p.field).toLowerCase()} flag lit</> : note ? <>Why {p.period} was unusual</> : ar ? <>{NOTE_TITLES[p.field] ?? p.field} · {p.period}:{' '}
          <span className="prop-value">{arHeadline(p.field, ar)}</span></> : <>{label(p.field)}{p.period && <> · {/^\d{4}-\d\d-\d\d$/.test(p.period)
          ? day(p.period) : p.period}</>}: <span className="prop-value">{show(p)}</span></>}</H>
        <span className="prop-status">{PROP_STATUS[p.status]}</span>
      </div>
      <p className="muted small src-meta">
        {p.ai && <span className="prop-ai">{p.kind === 'mapping' ? 'AI-proposed' : note ? 'AI-written' : 'AI-read'} · </span>}
        {p.from_numbers ? 'From the numbers only, no filing read' : p.source.file}
        {ar ? p.pages && <>, PDF pages sent {p.pages.join(', ')}</> : p.source.page != null && <>, PDF page {p.source.page}</>}
        {p.source.tag && <>, tag {p.source.tag}</>}
      </p>
      {note && <p className="prop-summary">{String(p.value)}</p>}
      {ar ? <ArRows v={ar} pct={p.field === 'pledge'} caption={`${NOTE_TITLES[p.field] ?? p.field}, ${p.period}, as read`} />
        : p.source.quote && <blockquote className="prop-quote">“{p.source.quote}”</blockquote>}
      {p.reasoning && <p className="small">{note ? <span className="muted">Flagged: </span>
        : p.ai && !ar && <span className="muted">AI’s reasoning: </span>}{p.reasoning}</p>}
      <Checks checks={p.checks} />
      <div className="prop-actions">
        <button type="button" aria-pressed={p.status === 'approved'} onClick={() => onDecide(p, 'approved')}
          disabled={p.checks.some(c => c.pass === false)} aria-disabled={busy}
          aria-label={`${note ? 'Pin' : 'Approve'} ${what}`}>{note ? 'Approve and pin' : 'Approve'}</button>
        <button type="button" aria-pressed={p.status === 'rejected'} onClick={() => onDecide(p, 'rejected')}
          aria-disabled={busy} aria-label={`Reject ${what}`}>Reject</button>
      </div>
    </li>
  )
}

/** The values of an annual-report note as read: label, Rs crore, PDF page and the quote it was checked against. */
function ArRows({ v, caption, pct }: { v: ArValue; caption: string; pct?: boolean }) {
  const words = v.rows.every(r => r.amount == null) // the auditor's report: quotes only
  if (v.rows.some(r => r.unit)) return <KpiRows v={v} caption={caption} /> // operating numbers: each in its own unit
  return (
    <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="src-table ar-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead><tr><th scope="col">Item</th>{!words && <th scope="col">{pct ? '%' : 'Rs crore'}</th>}<th scope="col">Page</th><th scope="col">Quote</th></tr></thead>
        <tbody>{v.rows.map((r, i) => (
          <tr key={i}><th scope="row">{r.label}</th>{!words && <td>{pct ? dec2(r.amount ?? NaN) : money(r.amount)}</td>}<td>{r.page}</td>
            <td className="ar-quote">“{r.quote}”</td></tr>
        ))}</tbody>
      </table>
    </div>
  )
}

/** Operating numbers (the kpis topic): each with the unit printed beside it, never added up. */
export function KpiRows({ v, caption }: { v: ArValue; caption: string }) {
  return (
    <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="src-table ar-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead><tr><th scope="col">Measure</th><th scope="col">As printed</th><th scope="col">Page</th><th scope="col">Quote</th></tr></thead>
        <tbody>{v.rows.map((r, i) => (
          <tr key={i}><th scope="row">{r.label}</th>
            <td className="num">{r.amount == null ? '–' : r.amount.toLocaleString('en-IN', { maximumFractionDigits: 2 })}{r.unit === '%' ? '%' : ` ${r.unit ?? ''}`}</td>
            <td>{r.page}</td><td className="ar-quote">“{r.quote}”</td></tr>
        ))}</tbody>
      </table>
    </div>
  )
}

const pct = (a: number, b: number | undefined) => (b ? `${(100 * a / b).toFixed(1)}%` : '–')

/** An approved annual-report note, drawn for its topic: segment mix, maturity ladder, claims vs net worth... */
function ArNoteView({ n, sources }: { n: ArNote; sources?: Used }) {
  const title = NOTE_TITLES[n.topic] ?? n.topic
  const rows = n.rows.filter(r => r.amount != null) as (ArNote['rows'][number] & { amount: number })[]
  const max = Math.max(...rows.map(r => Math.abs(r.amount)), 1)
  const cite = (r: { page: number; quote: string }) => <span className="muted">p. {r.page}<span className="visually-hidden">: {r.quote}</span></span>
  const id = `arn-${n.topic}-${n.year}`
  return (
    <article className="ar-note" aria-labelledby={id}>
      <h4 id={id}>{title} · {n.year} <span className="muted small">{n.file}</span></h4>
      {n.topic === 'segments' && <>
        <div className="seg-bar" role="img" aria-label={`Segment mix ${n.year}: ${rows.map(r => `${r.label} ${pct(r.amount, n.total)}`).join(', ')}`}>
          {rows.map((r, i) => <span key={i} style={{ flexGrow: Math.max(r.amount, 0), opacity: 1 - (i % 4) * 0.2 }} title={`${r.label} ${pct(r.amount, n.total)}`} />)}
        </div>
        <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={`Segment revenue, ${n.year}`}><table className="src-table ar-table">
          <thead><tr><th scope="col">Segment</th><th scope="col">Rs crore</th><th scope="col">Share</th><th scope="col">Source</th></tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}><th scope="row">{r.label}</th><td>{money(r.amount)}</td><td>{pct(r.amount, n.total)}</td><td>{cite(r)}</td></tr>)}</tbody>
        </table></div>
      </>}
      {n.topic === 'maturity' && (
        <ul className="ladder" aria-label={`Debt due by period, ${n.year}`}>
          {rows.map((r, i) => (
            <li key={i}><span className="ladder-label">{r.label}</span>
              <span className="ladder-bar" aria-hidden="true"><span style={{ width: `${(100 * r.amount) / max}%` }} /></span>
              <span className="ladder-num">{money(r.amount)}</span> {cite(r)}</li>
          ))}
        </ul>
      )}
      {(n.topic === 'contingent' || n.topic === 'related') && (
        <div className="table-wrap src-wrap" tabIndex={0} role="region" aria-label={`${title}, ${n.year}`}><table className="src-table ar-table">
          <thead><tr><th scope="col">{n.topic === 'related' ? 'Party and nature' : 'Claim'}</th><th scope="col">Rs crore</th>
            <th scope="col">Share of {n.against?.label.toLowerCase() ?? '–'}</th><th scope="col">Source</th></tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}><th scope="row">{r.label}</th><td>{money(r.amount)}</td>
            <td>{pct(r.amount, n.against?.value)}</td><td>{cite(r)}</td></tr>)}</tbody>
        </table></div>
      )}
      {n.topic === 'asset_quality' ? <>
        <p className="small ar-sum"><b>{aqWords(n)}</b>, on RBI’s NPA rules (standalone). Read by rules, no AI; they fill {n.year} where
          the results filing gives none (an NBFC’s), for the GNPA, coverage and capital checks.</p>
        <KpiRows v={n} caption={`${title}, ${n.year}, as printed`} />
      </> : n.topic === 'kpis' ? <>
        <p className="small ar-sum">Shown on the Summary with these quotes. They never change a number in the model.</p>
        <KpiRows v={n} caption={`${title}, ${n.year}`} />
      </> : n.topic === 'moved_out' ? <>
        <p className="small ar-sum">Revenue Rs {money(n.total)} cr{n.against && <> ({pct(n.total, n.against.value)} of {n.year} revenue)</>}.{' '}
          {sources?.moved_out?.from === 'annual report' && sources.moved_out.year === n.year
            ? 'The forecast’s base leaves it out (see Forecast → Revenue growth).'
            : sources?.moved_out?.from === 'you' ? 'Your own figure on the Forecast page is used instead.'
            : 'Kept for the record: only a note for the last reported year changes the forecast.'}</p>
        <ArRows v={n} caption={`${title}, ${n.year}, as read`} />
      </> : (n.topic === 'pledge' || n.topic === 'auditor') ? <>
        <p className="small ar-sum">{n.topic === 'pledge'
          ? <><b>{fmt(n.total / 100, 'pct')}</b> of promoter shares pledged or encumbered.</>
          : <>{n.auditor}: <b>{n.opinion}</b> opinion{n.changed ? '; the auditor changed this year' : ''}.</>}</p>
        <ArRows v={n} pct={n.topic === 'pledge'} caption={`${title}, ${n.year}, quotes`} />
      </> : <p className="small ar-sum">
        Total Rs {money(n.total)} cr
        {n.against && <>{n.topic === 'contingent' ? ', ' : ' vs '}{n.topic === 'contingent'
          ? <><b>{pct(n.total, n.against.value)}</b> of net worth (Rs {money(n.against.value)} cr)</>
          : n.topic === 'related' ? <>{pct(n.total, n.against.value)} of revenue</>
          : <>{n.against.label} Rs {money(n.against.value)} cr</>}</>}.
        {n.topic === 'capex' && (sources?.used.capex.includes(n.year)
          ? ' The XBRL cash flow for this year is used in the model (they agree).'
          : sources?.used.capex_ar?.includes(n.year) ? ` Used as ${n.year} capex in the model’s history.` : '')}
      </p>}
    </article>
  )
}

/** Attach a PDF: a file you picked, or a document the exchange lists (attach.ts). On this computer the server reads it
 * (pdftotext); on the shared site this browser does (a listed one is first downloaded in parts). The Report, and
 * notes on pages that were scanned or couldn’t be read. signal stops only the shared site’s download and reading: on this
 * computer the server’s read runs to its end, as an upload does. */
export async function attachDoc(src: File | Listed, year: string, kind: DocKind, progress: (m: string) => void, signal?: AbortSignal): Promise<{ r: Report; notes: string }> {
  if (!(src instanceof File) && !HOSTED) return { r: await api<Report>('/api/report/link', postJson({ url: src.url, year, kind, date: src.date ?? null })), notes: '' }
  if (!HOSTED) {
    const body = new FormData()
    body.append('file', src as File)
    body.append('year', year)
    body.append('kind', kind)
    return { r: await api<Report>('/api/report', { method: 'POST', body }), notes: '' }
  }
  const file = src instanceof File ? src : await downloadListed(src.url, progress, signal)
  const { ocrPages, lowConfidencePages, unreadablePages, skippedScanPages, ...report } = await readReport(file, year, kind, progress, signal)
  const pages = (list: number[]) => list.length > 12 ? `${list.slice(0, 12).join(', ')} and ${list.length - 12} more` : list.join(', ')
  const notes = [
    ocrPages.length ? ` ${ocrPages.length} scanned page${ocrPages.length === 1 ? ' was' : 's were'} recognised${lowConfidencePages.length ? `; check pages ${pages(lowConfidencePages)} against the original, the scan quality was low` : ''}.` : '',
    unreadablePages.length ? ` Pages ${pages(unreadablePages)} could not be read.` : '',
    skippedScanPages.length ? ` The scan reader could not start, so ${skippedScanPages.length} scanned page${skippedScanPages.length === 1 ? ' was' : 's were'} skipped; reload and attach it again to retry.` : '',
  ].join('')
  return { r: src instanceof File || !src.date ? report : { ...report, date: src.date }, notes }
}

/** The reports with r added: it replaces the same file, and a document of the same kind for the same year (and date). */
export const withReport = (rs: Report[], r: Report) =>
  [...rs.filter(x => x.id !== r.id && !(x.year === r.year && (x.kind ?? 'annual') === (r.kind ?? 'annual') && (x.date ?? null) === (r.date ?? null))), r]

/** Attach a PDF (annual report, call transcript or investor presentation) for one of the reported years; its page text
 * stays on the server. One of each kind per year (withReport): a second replaces the first. */
export function AttachReport({ years, ai, onReports }: {
  years: string[]; ai: AiStatus | null; onReports: (f: (rs: Report[]) => Report[]) => void
}) {
  const [year, setYear] = useState(years[years.length - 1])
  const [kind, setKind] = useState<DocKind>('annual')
  const what = DOC_KINDS[kind].toLowerCase()
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  const reading = useRef<AbortController | null>(null)
  useEffect(() => () => reading.current?.abort(), []) // leaving the page stops a long scan
  const attach = async (file: File | undefined) => {
    if (!file || busy) return
    setBusy(`Reading ${file.name}…`)
    setMsg(null)
    try {
      const controller = new AbortController(); reading.current = controller
      const { r, notes } = await attachDoc(file, year, kind, p => setBusy(p), controller.signal)
      onReports(rs => withReport(rs, r))
      setMsg({ text: `Attached ${r.file} (${r.pages} pages) as the ${year} ${what}.${notes}`, bad: notes.includes('could not') })
    } catch (e) {
      setMsg(reading.current?.signal.aborted ? { text: 'Reading stopped. Nothing was attached.' } : { text: (e as Error).message, bad: true })
    } finally { reading.current = null; setBusy(null) }
  }
  const off = !!busy || ai?.pdf === false
  return (
    <>
      <div className="prop-ask attach-row">
        <label className="ar-year">Document{' '}
          <select className="sel" value={kind} onChange={e => setKind(e.target.value as DocKind)} disabled={!!busy}>
            {Object.entries(DOC_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="ar-year">{kind === 'annual' ? 'Year' : 'Latest year it follows'}{' '}
          <select className="sel" value={year} onChange={e => setYear(e.target.value)} disabled={!!busy}>
            {[...years].reverse().map(y => <option key={y}>{y}</option>)}
          </select>
        </label>
        <label className={`file-btn ${off ? 'is-off' : ''}`}>
          <input type="file" accept=".pdf,application/pdf" className="visually-hidden" disabled={off}
            onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
          Attach the {year} {what} (PDF)
        </label>
        <span className="muted small" role="status" aria-live="polite" aria-busy={!!busy}>{busy ?? (ai?.pdf === false ? ai.pdf_message : '')}</span>
        {busy && HOSTED && <button type="button" className="link small" onClick={() => reading.current?.abort()}>Cancel reading</button>}
      </div>
      {HOSTED && <p className="small muted">PDFs are read in this browser for page search and source checks; scanned pages are recognised locally, which can take a while for long scans. Document text stays with this browser’s library.</p>}
      <p className={`src-note ${msg?.bad ? 'is-bad' : ''}`} role="status">{msg?.text}</p>
    </>
  )
}

/** A lender's GNPA, NNPA, PCR and CRAR from one annual report, by rules (no AI): one proposal, with each figure's page. */
function ReadAssetQuality({ report, company, filings, onProposals }: {
  report: Report; company: Company; filings: Filing[]; onProposals: (f: (ps: Proposal[]) => Proposal[]) => void
}) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  const read = async () => {
    if (busy) return
    setBusy(true)
    setMsg(null)
    try {
      const p = await api<Proposal>('/api/notes/asset_quality', postJson({ company, filings, report }))
      onProposals(ps => addProposal(ps, p))
      setMsg(p.status === 'rejected'
        ? { text: `The rules rejected it: ${p.checks.filter(c => c.pass === false).map(c => c.detail).join(' ')}`, bad: true }
        : { text: `Read ${aqWords(p.value as ArValue)} from PDF page${(p.pages ?? []).length > 1 ? 's' : ''} ${(p.pages ?? []).join(', ')}. Check it under “${WAITING}”; nothing is used until you approve it.` })
    } catch (e) { setMsg({ text: (e as Error).message, bad: true }) } finally { setBusy(false) }
  }
  const id = `aq-${report.id}`
  return (
    <div className="prop-ask">
      <button type="button" onClick={read} aria-disabled={busy} aria-describedby={id}>Read asset quality and capital</button>
      <span className="muted small" id={id} aria-busy={busy}>{busy ? 'Reading the RBI disclosures…' : 'Rules only, no AI: net NPAs to net advances, the NPA movement and CRAR.'}</span>
      <p className={`src-note ${msg?.bad ? 'is-bad' : ''}`} role="status">{msg?.text}</p>
    </div>
  )
}

const tokens = (chars: number) => Math.round(chars / 4 / 100) * 100 // ponytail: ~4 characters a token for English text

/** Per report: the pages rules would send per topic and the prompt size, shown before anything is sent; then one
 * call per chosen topic. Each answer comes back as a proposal already checked by rules. */
function ReadNotes({ report, company, filings, ai, onProposals }: {
  report: Report; company: Company; filings: Filing[]; ai: AiStatus | null
  onProposals: (f: (ps: Proposal[]) => Proposal[]) => void
}) {
  const [plan, setPlan] = useState<NotesPlan | null>(null)
  const [pick, setPick] = useState<string[]>(Object.keys(TOPICS))
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  useEffect(() => {
    api<NotesPlan>('/api/notes/plan', postJson({ company, report }))
      .then(setPlan).catch(e => setMsg({ text: (e as Error).message, bad: true }))
  }, [report.id, report.year]) // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = plan ? pick.filter(t => plan.topics[t]?.pages.length) : []
  const pages = chosen.reduce((s, t) => s + plan!.topics[t].pages.length, 0)
  const chars = chosen.reduce((s, t) => s + plan!.topics[t].chars, 0)
  const read = async () => {
    if (busy || !chosen.length) return
    setMsg(null)
    const done: string[] = [], bad: string[] = []
    for (const [i, t] of chosen.entries()) {
      setBusy(`Reading ${TOPICS[t].toLowerCase()} (${i + 1} of ${chosen.length})…`)
      try {
        const p = await api<Proposal>('/api/notes/extract', postJson({ company, filings, report, topic: t }))
        onProposals(ps => addProposal(ps, p))
        done.push(`${TOPICS[t]}${p.status === 'rejected' ? ' (rejected by the rules)' : ''}`)
      } catch (e) { bad.push(`${TOPICS[t]}: ${(e as Error).message}`) }
    }
    setBusy(null)
    setMsg({ text: [done.length ? `Read ${done.join(', ')}. Check them under “${WAITING}”; nothing is used until you approve it.` : '',
      ...bad].filter(Boolean).join(' '), bad: !done.length })
  }
  const id = `notes-${report.id}`
  return (
    <div className="read-notes">
      {plan && (
        <fieldset className="ar-topics" disabled={!!busy}>
          <legend className="small">Topics to read</legend>
          {Object.entries(TOPICS).map(([t, title]) => {
            const x = plan.topics[t]
            return (
              <label key={t} className="small">
                <input type="checkbox" checked={pick.includes(t)} disabled={!x?.pages.length}
                  onChange={e => setPick(p => (e.target.checked ? [...p, t] : p.filter(y => y !== t)))} />{' '}
                {title} <span className="muted">{x?.pages.length ? `PDF p. ${x.pages.join(', ')} · ${x.chars.toLocaleString('en-IN')} characters`
                  : 'no page found'}</span>
              </label>
            )
          })}
        </fieldset>
      )}
      <div className="prop-ask">
        <button type="button" onClick={read} disabled={!ai?.available || !chosen.length} aria-disabled={!!busy}
          aria-describedby={id}>Read the notes with AI</button>
        <span className="muted small" id={id} aria-busy={!!busy}>
          {busy ?? (!ai?.available ? ai?.message ?? (HOSTED ? 'Checking AI availability…' : 'The AI status is unknown; is the server running?')
            : plan ? `Sends ${pages} page${pages === 1 ? '' : 's'}, ${chars.toLocaleString('en-IN')} characters (roughly ` +
              `${tokens(chars).toLocaleString('en-IN')} tokens) in ${chosen.length} call${chosen.length === 1 ? '' : 's'}.` : 'Finding the pages…')}
        </span>
      </div>
      <p className={`src-note ${msg?.bad ? 'is-bad' : ''}`} role="status">{msg?.text}</p>
    </div>
  )
}

/** Next to a flagged year: explain it in words, from that year's annual report (rules pick the pages and check the
 * quote) or from the numbers only. The result is a proposal; approving it pins the words, no number uses them. */
export function Explain({ year, company, filings, notes, report, proposals, note, ai, onProposals, onReports }: {
  year: string; company: Company; filings: Filing[]; notes: Record<string, unknown>; report?: Report; proposals: Proposal[]; note?: OneOffNote
  ai: AiStatus | null; onProposals: (f: (ps: Proposal[]) => Proposal[]) => void; onReports: (f: (rs: Report[]) => Report[]) => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  const id = `explain-${year.replace(/\W+/g, '-')}`
  const noteRef = useRef<HTMLParagraphElement>(null)
  const askRef = useRef<HTMLDivElement>(null)
  // the waiting proposal disappears once decided: keep keyboard focus nearby (the pinned note, or the Explain button)
  const decided = (p: Proposal, s: Proposal['status']) => {
    onProposals(ps => decideNote(ps, p, s))
    setMsg({ text: s === 'approved' ? `Pinned the explanation of ${year}.` : 'Rejected; kept in the filings and AI proposals list for the record.' })
    setTimeout(() => (s === 'approved' ? noteRef.current : askRef.current?.querySelector('button'))?.focus())
  }
  const live = proposals.filter(p => p.kind === 'oneoff_note' && p.period === year && p.status === 'proposed').slice(-1)[0]

  const attach = async (file: File | undefined) => {
    if (!file || busy) return
    setBusy(`Reading ${file.name}…`)
    setMsg(null)
    const body = new FormData()
    body.append('file', file)
    body.append('year', year)
    try {
      const r = await api<Report>('/api/report', { method: 'POST', body })
      onReports(rs => [...rs.filter(x => !(x.year === year && isAnnual(x))), r])
      setMsg({ text: `Attached ${r.file} (${r.pages} pages) as the ${year} annual report.` })
    } catch (e) { setMsg({ text: (e as Error).message, bad: true }) } finally { setBusy(null) }
  }
  const explain = async (from: Report | null) => {
    if (busy) return
    setBusy(from ? `Finding the pages about ${year} in ${from.file} and asking the model…` : 'Asking the model…')
    setMsg(null)
    try {
      const p = await api<Proposal>('/api/oneoffs/explain', postJson({ company, filings, notes, year, report: from }))
      const seen = proposals.find(x => x.id === p.id)
      onProposals(ps => addProposal(ps, p))
      const failed = p.checks.filter(c => c.pass === false)
      setMsg(seen ? { text: `The same explanation as before (${PROP_STATUS[seen.status].toLowerCase()}); it’s already in the filings and AI proposals list.` }
        : p.status === 'rejected'
        ? { text: `The rules rejected the explanation: ${failed.map(c => c.detail).join(' ')} It’s kept in the filings and AI proposals list.`, bad: true }
        : { text: from ? `Explained from ${from.file}, PDF page ${p.source.page}; the quote is on that page. Approve it to pin it.`
          : 'Explained from the numbers only. Approve it to pin it.' })
    } catch (e) { setMsg({ text: (e as Error).message, bad: true }) } finally { setBusy(null) }
  }
  const remove = () => {
    if (report && window.confirm(`Remove ${report.file} from this model?`)) onReports(rs => rs.filter(x => x.id !== report.id))
  }
  const off = !ai?.available
  return (
    <div className="explain">
      {note && (
        <p className="explain-note" ref={noteRef} tabIndex={-1}>
          <span className="prop-ai">AI-written</span>{' '}{note.summary}{' '}
          <span className="muted">{note.from_numbers ? '(From the numbers only, no filing read.)'
            : <>({note.file}, PDF page {note.page}{note.quote && <>: “{note.quote}”</>})</>}</span>
        </p>
      )}
      {live && <ul className="src-list explain-live" aria-label={`Explanation of ${year} waiting for you`}>
        <ProposalItem p={live} busy={!!busy} as="h5" onDecide={decided} />
      </ul>}
      <div className="prop-ask" ref={askRef}>
        {report ? <>
          {!off && <button type="button" onClick={() => explain(report)} aria-disabled={!!busy}
            aria-describedby={`${id}-why`}>{note ? 'Explain again' : 'Explain'} from the report</button>}
          <span className="muted small">{report.file}, {report.pages} pages ·{' '}
            <button type="button" className="link" onClick={remove} aria-label={`Remove ${report.file}`}>Remove</button></span>
        </> : <>
          <label className={`file-btn ${busy || ai?.pdf === false ? 'is-off' : ''}`}>
            <input type="file" accept=".pdf,application/pdf" className="visually-hidden" disabled={!!busy || ai?.pdf === false}
              onChange={e => { attach(e.target.files?.[0]); e.target.value = '' }} />
            Attach the {year} annual report
          </label>
          {!off && <button type="button" onClick={() => explain(null)} aria-disabled={!!busy}
            aria-describedby={`${id}-why`}>Explain from the numbers only</button>}
        </>}
        <span className="muted small" id={`${id}-why`} aria-busy={!!busy}>
          {busy ?? (ai?.pdf === false && !report ? ai.pdf_message : '')}
        </span>
      </div>
      <p className={`src-note ${msg?.bad ? 'is-bad' : ''}`} role="status">{msg?.text}</p>
    </div>
  )
}

/** An approved explanation of a forensic flag: serif words, marked AI-written, with its citation (or "from the numbers"). */
export function FlagNoteView({ note }: { note: FlagNote }) {
  return (
    <div className="ai-note">
      <span className="who">AI-written · {note.from_numbers ? 'from the numbers only' : 'cited'}</span>
      <p className="serif">{note.summary}</p>
      {note.quote && <p className="src-line"><span className="kind file">File</span>{note.file}, p.{note.page}: <q>{note.quote}</q></p>}
    </div>
  )
}

/** Beside a lit forensic flag: explain it in words from the latest attached annual report (rules pick the pages and
 * check the quote and every number in the words) or from the numbers only. Approving pins the words; nothing
 * numeric reads them. */
export function FlagExplain({ flag, company, filings, notes, reports, proposals, note, ai, onProposals }: {
  flag: Forensic; company: Company; filings: Filing[]; notes: Record<string, unknown>; reports: Report[]
  proposals: Proposal[]; note?: FlagNote; ai: AiStatus | null; onProposals: (f: (ps: Proposal[]) => Proposal[]) => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  const askRef = useRef<HTMLDivElement>(null)
  const report = [...reports].sort((a, b) => b.year.localeCompare(a.year))[0]
  const live = proposals.filter(p => p.kind === 'flag_note' && p.field === flag.key && p.status === 'proposed').slice(-1)[0]
  const id = `fx-${flag.key}`
  const decided = (p: Proposal, s: Proposal['status']) => {
    onProposals(ps => decideNote(ps, p, s))
    setMsg({ text: s === 'approved' ? `Pinned the explanation of ${flag.title.toLowerCase()}.` : 'Rejected; kept in the filings and AI proposals list for the record.' })
    setTimeout(() => askRef.current?.querySelector('button')?.focus())
  }
  const explain = async (from: Report | null) => {
    if (busy) return
    setBusy(from ? `Finding the pages in ${from.file} and asking the model…` : 'Asking the model…')
    setMsg(null)
    try {
      const p = await api<Proposal>('/api/flags/explain', postJson({ company, filings, notes, key: flag.key, report: from }))
      const seen = proposals.find(x => x.id === p.id)
      onProposals(ps => addProposal(ps, p))
      const failed = p.checks.filter(c => c.pass === false)
      setMsg(seen ? { text: `The same explanation as before (${PROP_STATUS[seen.status].toLowerCase()}).` }
        : p.status === 'rejected' ? { text: `The rules rejected it: ${failed.map(c => c.detail).join(' ')} It’s kept for the record.`, bad: true }
        : { text: from ? `Explained from ${from.file}, PDF page ${p.source.page}; the quote is on that page. Approve it to pin it.`
          : 'Explained from the numbers only. Approve it to pin it.' })
    } catch (e) { setMsg({ text: (e as Error).message, bad: true }) } finally { setBusy(null) }
  }
  const off = !ai?.available
  return (
    <div className="explain">
      {note && <FlagNoteView note={note} />}
      {live && <ul className="src-list explain-live" aria-label={`Explanation of ${flag.title} waiting for you`}>
        <ProposalItem p={live} busy={!!busy} as="h5" title={flag.title} onDecide={decided} />
      </ul>}
      {!off && <div className="prop-ask" ref={askRef}>
        {report && <button type="button" onClick={() => explain(report)} aria-disabled={!!busy}
          aria-describedby={`${id}-why`} aria-label={`Explain ${flag.title.toLowerCase()} from the ${report.year} report`}>
          {note ? 'Explain again' : 'Explain'} from the {report.year} report</button>}
        <button type="button" onClick={() => explain(null)} aria-disabled={!!busy}
          aria-describedby={`${id}-why`} aria-label={`Explain ${flag.title.toLowerCase()} from the numbers only`}>
          {report ? 'From the numbers only' : 'Explain from the numbers only'}</button>
        <span className="muted small" id={`${id}-why`} aria-busy={!!busy}>
          {busy ?? (report ? '' : 'No annual report attached, so no citation.')}
        </span>
      </div>}
      <p className={`src-note ${msg?.bad ? 'is-bad' : ''}`} role="status">{msg?.text}</p>
    </div>
  )
}
