import { useState, type ReactNode } from 'react'
import { PAGE_GROUPS, PAGE_META } from '../pages'
import { pathOf, type Page } from '../route'
import { EXPERT, useView } from '../view'

/** Every page of one company, by group, each with its live note (what the tool says now) and its full description: the
 * phone's "All pages" sheet, the fold at the foot of Summary and the company-not-found page.
 * For a lender, pages that don't apply stay listed, dimmed, with "n/a · lender". Simple view leaves out the specialist
 * pages until "Show all pages". */
export function PageIndex({ slug, version = null, notes = {}, lender, current, title, skip = ['ask'] }: {
  slug: string; version?: string | null; notes?: Partial<Record<Page, { text: string; tone?: 'warn' | 'new' }>>
  lender?: boolean; current?: Page; title?: ReactNode; skip?: Page[]
}) {
  const [all, setAll] = useState(false)
  const simple = useView() === 'simple'
  const hide = simple && !all ? EXPERT.filter(p => p !== current) : []
  const shown = (p: Page) => !skip.includes(p) && !hide.includes(p) && !(lender && PAGE_META[p].lender === 'hide')
  return (
    <nav className="page-index" aria-label={typeof title === 'string' ? title : 'All pages'}>
      {title && <h2 className="pi-h">{title}</h2>}
      <div className="pi-groups">{PAGE_GROUPS.map(([group, pages]) => !pages.some(shown) ? null : (
        <section key={group} className="pi-g">
          <h3 className="label">{group}</h3>
          <ul>{pages.filter(shown).map(p => {
            const m = PAGE_META[p], na = lender && m.lender === 'na', n = na ? { text: 'n/a · lender' } : notes[p]
            return <li key={p} className={na ? 'na' : undefined}>
              <a href={pathOf(slug, p, '', version)} aria-current={current === p ? 'page' : undefined}>
                <span className="pi-l">{lender && p === 'reverse-dcf' ? 'Implied RoE' : m.label}</span>
                {n && <span className={`rn${'tone' in n && n.tone ? ` ${n.tone}` : ''}`}>{n.text}</span>}
              </a>
              <span className="pi-p">{m.about}</span>
            </li>
          })}</ul>
        </section>))}
      </div>
      {simple && <button type="button" className="link small" aria-expanded={all} onClick={() => setAll(a => !a)}>
        {all ? 'Show fewer pages' : `Show all pages (${hide.length} more)`}</button>}
    </nav>
  )
}
