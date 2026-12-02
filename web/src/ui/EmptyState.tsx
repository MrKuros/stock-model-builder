import type { ReactNode } from 'react'

/** In place of an empty table or section: what it is, why it matters (one sentence), the first action, optionally
 * a second way in ("Paste from a spreadsheet") and an example. */
export function EmptyState({ title, children, action, secondary, example, id }: {
  title: ReactNode; children?: ReactNode; action?: ReactNode; secondary?: ReactNode; example?: ReactNode; id?: string
}) {
  return (
    <div className="empty-state" id={id}>
      <p className="es-t">{title}</p>
      {children && <p className="es-why">{children}</p>}
      {(action || secondary) && <div className="es-act">{action}{secondary}</div>}
      {example && <div className="es-ex"><span className="label">Example</span>{example}</div>}
    </div>
  )
}
