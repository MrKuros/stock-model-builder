import type { ReactNode } from 'react'

/** One message about the page, once per cause. info: neutral (hosted library, AI not available); warn: worth a look
 * before relying on the numbers; error: something failed; success: a done action. `alert` makes an error announce
 * itself (role="alert"): only for an error that follows something the user just did, never on page load. */
export function Notice({ kind = 'info', title, alert, action, onDismiss, children }: {
  kind?: 'info' | 'warn' | 'error' | 'success'; title?: ReactNode; alert?: boolean; action?: ReactNode; onDismiss?: () => void; children?: ReactNode
}) {
  return (
    <div className={`notice ${kind}`} role={alert && kind === 'error' ? 'alert' : undefined}>
      <div className="notice-body">
        {title && <p className="notice-t">{title}</p>}
        {children && <div className="notice-x">{children}</div>}
      </div>
      {(action || onDismiss) && <div className="notice-act">{action}
        {onDismiss && <button type="button" className="link" onClick={onDismiss}>Dismiss</button>}</div>}
    </div>
  )
}
