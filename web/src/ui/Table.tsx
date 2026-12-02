import { useId, type ReactNode } from 'react'

/** The one table frame, around an ordinary <table>: an optional caption line (title, then units and periods: "Rs crore
 * · FY26E–FY30E") and a keyboard-scrollable region (tabindex 0, labelled) with a sticky first column. No negative
 * margins, so it never bleeds past the content column. Renders the caption and `div.table-wrap` as siblings, so
 * selectors like `#lbo-debt-h ~ .table-wrap` keep working. Inside the table keep the usual markup: th scope="col" /
 * "row", tr.total for totals, th.proj / td.proj for forecast columns. */
export function TableWrap({ title, units, label, dense, className, children }: {
  title?: ReactNode; units?: ReactNode; label?: string; dense?: boolean; className?: string; children: ReactNode
}) {
  const capId = useId()
  const named = !label && title != null
  return (
    <>
      {(title != null || units != null) && <p className="dt-cap" id={capId}>{title != null && <b>{title}</b>}{units != null && <span>{units}</span>}</p>}
      <div className={`table-wrap dt${dense ? ' dense' : ''}${className ? ` ${className}` : ''}`} role="region" tabIndex={0}
        aria-label={label} aria-labelledby={named ? capId : undefined}>{children}</div>
    </>
  )
}
