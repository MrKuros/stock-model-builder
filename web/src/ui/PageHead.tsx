import type { ReactNode } from 'react'
import { PAGE_META } from '../pages'
import type { Page } from '../route'
import { Chip, type ChipStatus } from './Chip'

/** Every page opens the same way: eyebrow (the page's group), the h1 (= its rail label), what the page is for, and
 * the answer line, with status chips beside it and the page's actions at the right.
 * - page: takes label, group and the default purpose from PAGE_META, so the h1 always equals the rail label.
 * - purpose: overrides the default; one sentence, at most two lines, terms in <T>.
 * - answer: the computed sentence. `loading` draws a skeleton line in its place (not "Calculating…").
 * - status: chips beside the answer, e.g. [{ kind: 'default', text: 'Defaults' }, { kind: 'edited', text: '2 edits' }].
 * - actions (or the older `next`): buttons at the right of the h1.
 * The older form (label + title + purpose) renders exactly as before. Keeps .p-head and h1#page-h (tests). */
export function PageHead({ page, label, title, purpose, answer, loading, status, actions, next }: {
  page?: Page; label?: ReactNode; title?: ReactNode; purpose?: ReactNode; answer?: ReactNode; loading?: boolean
  status?: { kind: ChipStatus; text: ReactNode }[]; actions?: ReactNode; next?: ReactNode
}) {
  const meta = page ? PAGE_META[page] : null
  const eyebrow = meta ? meta.group : label
  const act = actions ?? next
  return (
    <div className="p-head">
      <div>
        {eyebrow && <p className="label">{eyebrow}</p>}
        <h1 id="page-h" tabIndex={-1}>{title ?? meta?.label}</h1>
        <p className="purpose">{purpose ?? meta?.purpose}</p>
        {loading ? <p className="answer skel-line" aria-busy="true"><span className="sr">Calculating</span></p>
          : answer && <p className="answer">{answer}{status && status.length > 0 && <span className="p-status">
            {status.map((s, i) => <Chip key={i} status={s.kind}>{s.text}</Chip>)}</span>}</p>}
      </div>
      {act && <div className="next">{act}</div>}
    </div>
  )
}

/** The single action box that ends a page: one lead sentence and one or two buttons. */
export const Next = ({ lead, children }: { lead: ReactNode; children: ReactNode }) => (
  <aside className="next-box" aria-label="What to do next"><p>{lead}</p><div className="next-act">{children}</div></aside>
)
/** One labelled click for the rest: the summary says what is inside and how many; `state` adds e.g. "2 edited". */
export const More = ({ title, n, state, id, open, children }: { title: ReactNode; n?: number; state?: ReactNode; id?: string; open?: boolean; children: ReactNode }) => (
  <details className="fold" id={id} open={open}><summary>{state == null ? <span>{title}{n != null ? ` (${n})` : ''}</span>
    : <span>{title}{n != null ? ` (${n})` : ''}<span className="fold-state"> · {state}</span></span>}</summary>{children}</details>
)
