import type { ReactNode } from 'react'

/** The headline output while you edit, pinned to the bottom of the window (above the phone's bottom bar) so the input
 * you're typing in stays visible: role="status", so a screen reader hears the new value. `children` is the one line
 * ("Base FV Rs 1,097 → Rs 1,140 +3.9% · 31% downside to CMP"); `more` an optional fold under it. `narrow` shows it only
 * below 1200px, where a workbench's results sit below its inputs (wider, the results are beside them). */
export function EffectBar({ children, more, narrow }: { children: ReactNode; more?: ReactNode; narrow?: boolean }) {
  return (
    <div className={`eff-wrap${narrow ? ' narrow-only' : ''}`}><div className="effect" role="status" aria-live="polite">
      <p className="eff-1">{children}</p>
      {more}
    </div></div>
  )
}
