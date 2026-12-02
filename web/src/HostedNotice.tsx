import { useEffect, useState } from 'react'
import { Notice } from './ui/Notice'

const HOSTED = import.meta.env.VITE_DEMO === '1'
const SEEN = 'financial-model:library-notice'

/** The shared site's failed actions (demo:error), as a toast on any page. */
export default function HostedNotice() {
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const on = (event: Event) => setError(String((event as CustomEvent).detail?.message ?? (event as CustomEvent).detail ?? 'The action could not be completed.'))
    window.addEventListener('demo:error', on)
    return () => window.removeEventListener('demo:error', on)
  }, [])
  return error ? <div className="toast" role="alert">{error} <button className="link" onClick={() => setError(null)}>Dismiss</button></div> : null
}

/** Coverage on the shared site: where models live, said once, until dismissed. */
export function LibraryNotice() {
  const [hidden, setHidden] = useState(() => { try { return localStorage.getItem(SEEN) === '1' } catch { return false } })
  if (!HOSTED || hidden) return null
  const dismiss = () => { setHidden(true); try { localStorage.setItem(SEEN, '1') } catch { /* private mode: shows again next load */ } }
  return (
    <aside className="lib-notice" aria-label="Library storage">
      <Notice kind="info" title="Your browser library" onDismiss={dismiss}>
        Models are saved only in this browser. Download Excel to keep a copy.
      </Notice>
    </aside>
  )
}
