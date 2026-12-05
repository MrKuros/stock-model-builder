import { useEffect, useId, useMemo, useState } from 'react'
import { AttachReport, useAi } from './Sources'
import { Next, PageHead } from './Shell'
import { PageText, type Cite } from './Ask'
import { useHref } from './route'
import { DOC_KINDS, api, docLabel, postJson, type DocKind, type ModelDoc, type Parsed, type Report } from './lib'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

type Kind = 'new' | 'dropped' | 'numbers' | 'reworded'
interface Side { page: number; text: string }
interface Item { kind: Kind; section: string; old: Side | null; new: Side | null; changes: [string | null, string | null][]; diff?: [string, string, string][]; risk: string[] }
interface Section { label: string; old: number; new: number; old_pages: [number, number] | null; new_pages: [number, number] | null; items: number }
interface Point { text: string; side: 'old' | 'new'; page: number; quote: string; section: string; kind: Kind }
interface Result {
  sections: Section[]; items: Item[]; counts: Record<Kind | 'risk', number>; cut: boolean; matched: number
  summary: { points: Point[]; dropped: number; rounds: number } | null; message: string
}
type Filter = Kind | 'risk' | 'all'

const FILTERS: [Filter, string][] = [['all', 'All'], ['risk', 'Risk words'], ['new', 'New'], ['dropped', 'Dropped'], ['numbers', 'Numbers changed'], ['reworded', 'Reworded']]
const WORD: Record<Kind, string> = { new: 'New', dropped: 'Dropped', numbers: 'Numbers changed', reworded: 'Reworded' }
const FIRST = 40 // differences shown before "Show all"
/** Newest first: a call's date, else the year it was attached for. */
const when = (r: Report) => r.date ?? r.year
const byNewest = (a: Report, b: Report) => when(b).localeCompare(when(a))
const plural = (n: number, w: string) => `${n.toLocaleString('en-IN')} ${w}${n === 1 ? '' : 's'}`

/** Sources · What changed: two attached documents of one kind compared sentence by sentence by rules
 * (POST /api/changes, backend/changes.py): what is new, what was dropped, which figures moved, what was reworded,
 * risk words marked. With AI on, a short summary written only from those differences, every quote checked on its page. */
export function WhatChangedPage({ parsed, doc, setDoc }: { parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void }) {
  const href = useHref()
  const ai = useAi()
  const id = useId()
  const docs = doc.reports
  const kinds = (Object.keys(DOC_KINDS) as DocKind[]).filter(k => docs.filter(r => (r.kind ?? 'annual') === k).length >= 2)
  // the default: the kind whose latest document is the newest, its two latest
  const first = [...docs].sort(byNewest).find(r => kinds.includes(r.kind ?? 'annual'))?.kind ?? kinds[0]
  const [kind, setKind] = useState<DocKind | undefined>(first)
  const list = docs.filter(r => (r.kind ?? 'annual') === kind).sort(byNewest)
  const [pick, setPick] = useState<[string, string]>(['', ''])
  const newer = list.find(r => r.id === pick[1]) ?? list[0]
  const older = list.find(r => r.id === pick[0] && r.id !== newer?.id) ?? list.find(r => r !== newer)
  const [data, setData] = useState<Result | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [section, setSection] = useState('')
  const [all, setAll] = useState(false)
  const [open, setOpen] = useState<Cite | null>(null)
  const aiOn = !!(ai?.available || ai?.ask)

  const run = (summary: boolean, signal?: AbortSignal) => {
    if (!older || !newer) return
    setBusy(summary ? 'Writing the summary from the differences (about 30 seconds)…' : 'Comparing the two documents…'); setError(null)
    api<Result>('/api/changes', postJson({ old: older, new: newer, company: parsed.company.name, summary }, signal))
      .then(r => { setData(r); setAll(false) })
      .catch(e => { if (!signal?.aborted) setError((e as Error).message) })
      .finally(() => { if (!signal?.aborted) setBusy(null) })
  }
  useEffect(() => {
    const ctl = new AbortController()
    setData(null)
    run(false, ctl.signal)
    return () => ctl.abort()
  }, [older?.id, newer?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const items = useMemo(() => (data?.items ?? []).filter(x => (filter === 'all' || (filter === 'risk' ? x.risk.length > 0 : x.kind === filter))
    && (!section || x.section === section)), [data, filter, section])
  const cite = (r: Report, s: Side): Cite => ({ report: r.id, file: r.file, year: r.year, kind: r.kind ?? 'annual', date: r.date, page: s.page, quote: s.text })
  const c = data?.counts
  const answer = !kinds.length ? <>Attach two documents of the same kind, such as this year’s and last year’s annual report, to compare them.</>
    : error ? <>{error}</>
    : data && c && older && newer ? <>{docLabel(newer)} against {docLabel(older)}: {plural(c.new, 'new sentence')}, {c.dropped.toLocaleString('en-IN')} dropped,
        {' '}{plural(c.numbers, 'sentence')} with changed numbers and {c.reworded.toLocaleString('en-IN')} reworded.
        {' '}{c.risk ? `${plural(c.risk, 'difference')} carr${c.risk === 1 ? 'ies' : 'y'} risk words.` : 'No difference carries a risk word.'}</>
    : null

  return <>
    <PageHead page="what-changed" loading={!!busy && !data}
      purpose={<>Two of {parsed.company.name}’s documents side by side: what management says now that it didn’t before, what it stopped saying, and which figures moved.</>}
      answer={answer} />

    {!kinds.length ? <section className="blk first" aria-labelledby={`${id}-add`}>
      <h2 id={`${id}-add`} className="sr">Attach documents</h2>
      <EmptyState title={docs.length ? `${docs.length === 1 ? 'One document is' : 'The documents are'} attached, but no two are of the same kind.` : 'No documents attached yet.'}>
        Attach this year’s and last year’s annual report, or the last two call transcripts. Rules then list every new, dropped and changed sentence with its pages.
      </EmptyState>
      <AttachReport years={parsed.years} ai={ai} onReports={f => setDoc(d => ({ ...d, reports: f(d.reports) }))} />
    </section> : <>
      <section className="blk first wc-pick" aria-labelledby={`${id}-pick`}>
        <h2 id={`${id}-pick`}>Documents to compare</h2>
        {kinds.length > 1 && <div className="seg" role="group" aria-label="Kind of document">
          {kinds.map(k => <button key={k} type="button" aria-pressed={k === kind} onClick={() => { setKind(k); setPick(['', '']) }}>{DOC_KINDS[k]}s</button>)}
        </div>}
        <div className="wc-sel">
          <div className="field"><label className="field-l" htmlFor={`${id}-old`}>Earlier</label>
            <select id={`${id}-old`} className="sel" value={older?.id ?? ''} onChange={e => setPick([e.target.value, newer?.id ?? ''])}>
              {list.filter(r => r !== newer).map(r => <option key={r.id} value={r.id}>{docLabel(r)} · {r.file}</option>)}</select></div>
          <div className="field"><label className="field-l" htmlFor={`${id}-new`}>Later</label>
            <select id={`${id}-new`} className="sel" value={newer?.id ?? ''} onChange={e => setPick([older?.id === e.target.value ? '' : older?.id ?? '', e.target.value])}>
              {list.map(r => <option key={r.id} value={r.id}>{docLabel(r)} · {r.file}</option>)}</select></div>
        </div>
        <p className="small muted">{kind === 'annual' ? 'Annual reports are compared in their Management Discussion and Analysis: its risks, outlook, segment review, capex, order book and guidance.'
          : kind === 'transcript' ? 'Calls are compared in management’s opening remarks and in the answers; in the questions and answers only sentences with a figure, a risk word or a plan are listed.'
          : 'Presentations are compared slide text against slide text.'}</p>
        {busy && <p className="chk-run" role="status">{busy}</p>}
        {error && <Notice kind="error" title="The comparison didn’t run.">{error}</Notice>}
      </section>

      {data && <>
        <section className="blk" aria-labelledby={`${id}-sum`}>
          <h2 id={`${id}-sum`}>Summary</h2>
          {data.summary ? data.summary.points.length ? <ol className="ask-cites wc-points">{data.summary.points.map((p, i) => {
            const r = p.side === 'old' ? older! : newer!
            return <li key={i}><span className="serif">{p.text}</span>
              <button type="button" className="link" onClick={() => setOpen({ ...cite(r, { page: p.page, text: p.quote }) })}>{docLabel(r)}, p.{p.page}</button>
              <q className="quote">{p.quote}</q></li>
          })}</ol> : <p className="small">The AI wrote no point that passed the rules{data.summary.dropped ? ` (${plural(data.summary.dropped, 'point')} failed them)` : ''}. The list below is the full comparison.</p>
            : <p className="small muted">{data.message || (aiOn ? 'An AI summary reads only the differences below; rules check that every quote is on its page.' : 'AI is off, so the list below is the whole answer: every difference the rules found.')}</p>}
          {data.summary && data.summary.dropped > 0 && data.summary.points.length > 0 && <p className="small muted">{plural(data.summary.dropped, 'point')} failed the rules and {data.summary.dropped === 1 ? 'is' : 'are'} left out.</p>}
          {aiOn && !data.summary && <p><button type="button" className="btn" disabled={!!busy} onClick={() => run(true)}>Write a summary with AI</button>
            {' '}<span className="small muted">From the differences only; each point quotes its page, checked by rules.</span></p>}
          {data.summary && <p className="small muted"><span className="ai-tag">AI writes · rules check</span> Each point quotes one difference; the quote was found on its page.</p>}
        </section>

        <section className="blk" aria-labelledby={`${id}-list`}>
          <h2 id={`${id}-list`}>Differences</h2>
          <div className="wc-filters">
            <div className="seg" role="group" aria-label="Show">
              {FILTERS.map(([f, label]) => <button key={f} type="button" aria-pressed={filter === f} onClick={() => { setFilter(f); setAll(false) }}>
                {label} <span className="dim">{f === 'all' ? data.items.length : data.counts[f]}</span></button>)}
            </div>
            {data.sections.length > 1 && <div className="field"><label className="field-l" htmlFor={`${id}-sec`}>Section</label>
              <select id={`${id}-sec`} className="sel" value={section} onChange={e => { setSection(e.target.value); setAll(false) }}>
                <option value="">All sections</option>
                {data.sections.map(s => <option key={s.label} value={s.label}>{s.label} ({s.items})</option>)}</select></div>}
          </div>
          {data.cut && <p className="small muted">The two documents differ in many places; the first {data.items.length} differences are listed.</p>}
          {!items.length ? <p className="small" role="status">{data.items.length ? 'No difference of this kind.' : 'The rules found no difference in the sections compared.'}</p>
            : <ol className="wc-list">{items.slice(0, all ? undefined : FIRST).map((x, i) => <li key={i} className={`wc-item is-${x.kind}`}>
              <p className="wc-head"><span className={`tag ${x.risk.length ? 'flag' : 'rule'}`}>{WORD[x.kind]}</span>
                <span className="small muted">{x.section}</span>
                {x.risk.map(w => <span key={w} className="tag flag">{w}</span>)}</p>
              {x.kind === 'numbers' && <p className="wc-nums">{x.changes.map(([a, b], k) => <span key={k}>{a ?? '–'} → <b>{b ?? '–'}</b></span>)}</p>}
              {x.diff ? <><p className="serif wc-old"><span className="sr">Before: </span>{x.diff.map(([op, a], k) => op === 'equal' ? <span key={k}>{a} </span> : a ? <del key={k}>{a} </del> : null)}</p>
                <p className="serif"><span className="sr">Now: </span>{x.diff.map(([op, a, b], k) => op === 'equal' ? <span key={k}>{a} </span> : b ? <ins key={k}>{b} </ins> : null)}</p></>
                : <p className={`serif${x.kind === 'dropped' ? ' wc-old' : ''}`}>{(x.new ?? x.old)!.text}</p>}
              <p className="wc-pages small">{x.old && <button type="button" className="link" onClick={() => setOpen(cite(older!, x.old!))}>{docLabel(older!)}, p.{x.old.page}</button>}
                {x.new && <button type="button" className="link" onClick={() => setOpen(cite(newer!, x.new!))}>{docLabel(newer!)}, p.{x.new.page}</button>}</p>
            </li>)}</ol>}
          {items.length > FIRST && <p><button type="button" className="link" onClick={() => setAll(a => !a)}>{all ? `Show the first ${FIRST}` : `Show all ${items.length}`}</button></p>}
        </section>

        <details className="fold blk"><summary>Sections compared and how the rules work</summary>
          <TableWrap label="Sections compared"><table className="wc-secs"><thead><tr><th scope="col">Section</th><th scope="col" className="num">Sentences then</th><th scope="col" className="num">Sentences now</th><th scope="col" className="num">Differences</th></tr></thead>
            <tbody>{data.sections.map(s => <tr key={s.label}><th scope="row">{s.label}</th>
              <td className="num">{s.old}{s.old_pages ? <span className="small dim"> (pp.{s.old_pages[0]}–{s.old_pages[1]})</span> : ''}</td>
              <td className="num">{s.new}{s.new_pages ? <span className="small dim"> (pp.{s.new_pages[0]}–{s.new_pages[1]})</span> : ''}</td>
              <td className="num">{s.items}</td></tr>)}</tbody></table></TableWrap>
          <p className="small">Each document is split into sections by its headings, then into sentences. Each sentence is matched with the most similar sentence in the other
            document, word by word with the figures set aside. A sentence with no match is <b>new</b> (only in the later document) or <b>dropped</b> (only in the earlier
            one). A matched pair whose figures differ is <b>numbers changed</b>; one whose wording differs is <b>reworded</b>. Years and dates don’t count as changed
            figures, since they move every year. <b>Risk words</b> marks litigation, pledges, defaults, impairments, delays and similar words, and anything new under
            Risks and concerns. Page headers and footers that repeat on many pages are left out. {data.matched.toLocaleString('en-IN')} sentences were matched.</p>
        </details>
      </>}
    </>}
    <PageText cite={open} onClose={() => setOpen(null)} />
    <Next lead="Attach more documents to compare other years, or ask the filings a question.">
      <a className="btn" href={href('documents', 'add')}>Attach documents</a> <a className="btn" href={href('ask')}>Ask the filings</a></Next>
  </>
}
