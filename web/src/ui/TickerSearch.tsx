import { useEffect, useId, useState, type KeyboardEvent } from 'react'
import { api, postJson } from '../lib'

export type TickerHit = { symbol: string; name: string; exchange: string; industry: string | null }

/** A ticker box that searches as you type (Yahoo Finance via /api/market/search): a company name or a symbol, then
 * pick from the list with the mouse or ↑ ↓ Enter. `query` picks the part being searched (the last of a comma list). */
export function TickerSearch({ id, value, onChange, onPick, onEnter, placeholder, label, describedBy, className = 'cell-in wide', query = v => v }: {
  id: string; value: string; onChange: (v: string) => void; onPick: (h: TickerHit) => void; onEnter?: () => void
  placeholder?: string; label?: string; describedBy?: string; className?: string; query?: (v: string) => string
}) {
  const [hits, setHits] = useState<TickerHit[]>([])
  const [open, setOpen] = useState(false)
  const [act, setAct] = useState(-1)
  const lid = useId()
  const q = query(value).trim()
  useEffect(() => {
    if (q.length < 2) { setHits([]); return }
    let live = true
    const t = window.setTimeout(() => {
      api<{ results: TickerHit[] }>('/api/market/search', postJson({ q: q.slice(0, 60) }))
        .then(r => { if (live) { setHits(r.results.slice(0, 8)); setAct(-1) } })
        .catch(() => { if (live) setHits([]) }) // no list: typing a symbol still works
    }, 250)
    return () => { live = false; window.clearTimeout(t) }
  }, [q])
  const shown = open && hits.length > 0
  const pick = (h: TickerHit) => { onPick(h); setOpen(false); setHits([]) }
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    if (shown && e.key === 'ArrowDown') { e.preventDefault(); setAct(a => Math.min(hits.length - 1, a + 1)); return }
    if (shown && e.key === 'ArrowUp') { e.preventDefault(); setAct(a => Math.max(0, a - 1)); return }
    if (shown && e.key === 'Enter' && act >= 0) { e.preventDefault(); pick(hits[act]); return }
    if (shown && e.key === 'Escape') { e.preventDefault(); setOpen(false); return }
    if (e.key === 'Enter') onEnter?.()
  }
  return <div className="tk">
    <input id={id} className={className} value={value} placeholder={placeholder} aria-label={label} aria-describedby={describedBy}
      role="combobox" aria-expanded={shown} aria-controls={lid} aria-autocomplete="list" aria-activedescendant={shown && act >= 0 ? `${lid}-${act}` : undefined}
      spellCheck={false} autoComplete="off" maxLength={120}
      onChange={e => { onChange(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)} onBlur={() => window.setTimeout(() => setOpen(false), 150)} onKeyDown={key} />
    {shown && <ul id={lid} role="listbox" className="tk-list" aria-label="Matching companies">
      {hits.map((h, i) => <li key={h.symbol} id={`${lid}-${i}`} role="option" aria-selected={i === act}
        onMouseDown={e => { e.preventDefault(); pick(h) }} onMouseEnter={() => setAct(i)}>
        <b>{h.symbol.replace(/\.(NS|BO)$/, '')}</b><span className="tk-n">{h.name}</span>
        <span className="tk-ex">{h.exchange}{h.industry ? ` · ${h.industry}` : ''}</span></li>)}
    </ul>}
  </div>
}
