import type { ReactNode } from 'react'
import { PAGE_GROUPS, PAGE_META } from '../pages'
import { pathOf, type Page } from '../route'

/** Every page of one company, by group, each with its live note (what the tool says now) and its purpose: the
 * phone's "All pages" sheet, the foot of Summary ("Everything for {company}") and the company-not-found page.
 * For a lender, pages that don't apply stay listed, dimmed, with "n/a · lender". */
export function PageIndex({ slug, version = null, notes = {}, lender, current, title, skip = ['ask'] }: {
  slug: string; version?: string | null; notes?: Partial<Record<Page, { text: string; tone?: 'warn' | 'new' }>>
  lender?: boolean; current?: Page; title?: ReactNode; skip?: Page[]
}) {
  return (
    <nav className="page-index" aria-label={typeof title === 'string' ? title : 'All pages'}>
      {title && <h2 className="pi-h">{title}</h2>}
      <div className="pi-groups">{PAGE_GROUPS.map(([group, pages]) => (
        <section key={group} className="pi-g">
          <h3 className="label">{group}</h3>
          <ul>{pages.filter(p => !skip.includes(p) && !(lender && PAGE_META[p].lender === 'hide')).map(p => {
            const m = PAGE_META[p], na = lender && m.lender === 'na', n = na ? { text: 'n/a · lender' } : notes[p]
            return <li key={p} className={na ? 'na' : undefined}>
              <a href={pathOf(slug, p, '', version)} aria-current={current === p ? 'page' : undefined}>
                <span className="pi-l">{lender && p === 'reverse-dcf' ? 'Implied RoE' : m.label}</span>
                {n && <span className={`rn${'tone' in n && n.tone ? ` ${n.tone}` : ''}`}>{n.text}</span>}
              </a>
              <span className="pi-p">{m.purpose}</span>
            </li>
          })}</ul>
        </section>))}
      </div>
    </nav>
  )
}
