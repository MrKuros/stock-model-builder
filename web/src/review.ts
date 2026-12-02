import type { GuidanceResult, ModelDoc, Projection } from './lib'

export interface ReviewItem { id: string; title: string; detail: string; page: 'tracking' | 'forecast' | 'note' | 'documents' | 'risks'; anchor: string }

/** A derived review queue. Dismissing or accepting work happens in its own source workflow. `drafting`: AI drafting of
 * the research note is available (false on the shared site, or with no LLM_CMD): the note item then points to what the
 * page offers without it, never to a button that can't run. */
export function reviewItems(doc: ModelDoc, projection: Projection | null, guidance: GuidanceResult[], drafting = true): ReviewItem[] {
  const items: ReviewItem[] = []
  const tracking = projection?.tracking
  const recorded = tracking?.was.recorded_at
  const reviewed = doc.reviewed_at ? Date.parse(doc.reviewed_at) : NaN
  const resultsNeedReview = !!recorded && (!Number.isFinite(reviewed) || !Number.isFinite(Date.parse(recorded)) || reviewed < Date.parse(recorded))
  if (resultsNeedReview) {
    items.push({ id: 'new-results', title: 'New results to review', detail: tracking!.was.new_years.join(', ') || 'Reported results changed.', page: 'tracking', anchor: 'changed' })
  }
  const recent = tracking?.records.slice().reverse().find(r => r.years.length)?.years.at(-1)
  const misses = resultsNeedReview ? recent?.drivers.filter(d => !d.hit) ?? [] : []
  if (misses.length) items.push({ id: 'misses', title: `${misses.length} forecast driver${misses.length === 1 ? '' : 's'} outside tolerance`, detail: misses.map(d => d.label).join(', '), page: 'tracking', anchor: 'by-input' })
  const guidanceMisses = guidance.filter(g => g.status === 'missed' && (resultsNeedReview || !Number.isFinite(reviewed) || !Number.isFinite(Date.parse(g.recorded_at)) || reviewed < Date.parse(g.recorded_at)))
  if (guidanceMisses.length) items.push({ id: 'guidance', title: `${guidanceMisses.length} guidance item${guidanceMisses.length === 1 ? '' : 's'} missed`, detail: guidanceMisses.map(g => `${g.label} ${g.year}`).join(', '), page: 'tracking', anchor: 'guidance' })
  const unknown = guidance.filter(g => g.status === 'unavailable')
  if (unknown.length) items.push({ id: 'guidance-unknown', title: `${unknown.length} guidance comparison${unknown.length === 1 ? '' : 's'} unavailable`, detail: 'Check reporting basis, exact period, source date and comparable units.', page: 'tracking', anchor: 'guidance' })
  const waiting = doc.proposals.filter(p => p.status === 'proposed')
  if (waiting.length) items.push({ id: 'proposals', title: `${waiting.length} proposal${waiting.length === 1 ? '' : 's'} awaiting a decision`, detail: 'Review sources and rule checks before accepting any model change.', page: waiting.some(p => p.kind === 'assumption') ? 'forecast' : 'documents', anchor: waiting.some(p => p.kind === 'assumption') ? 'draft' : 'reading' })
  if (!doc.note) items.push(drafting
    ? { id: 'note', title: 'Research note not written', detail: 'Draft from computed facts and approved citations after reviewing the inputs.', page: 'note', anchor: '' }
    : { id: 'note', title: 'Read the computed research facts', detail: 'AI drafting isn’t available here: the Research note page lists the rule-computed metrics and risks, and Ask the filings answers from attached documents.', page: 'note', anchor: '' })
  else if (projection?.inputs_hash && doc.note.inputs_hash !== projection.inputs_hash) items.push({ id: 'note', title: 'Research note is stale', detail: 'The model or approved evidence changed after the note was written.', page: 'note', anchor: '' })
  return items
}
