import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { noNegZero, type Kind } from '../lib'
import { readField, showField, withUnit, type Unit } from './field-value'

export type { Unit }

export interface FieldProps {
  /** The input's id (keep existing ids such as v-price, l-fees); generated when left out. */
  id?: string
  /** Shown above the box. With `compact` it is the input's aria-label, so pass a string. */
  label: ReactNode
  /** One line under the box: what the number is. `term` is the older name for the same thing. */
  hint?: ReactNode
  term?: ReactNode
  /** '%' fields hold a fraction (0.2) and show 20 %. 'Rs' prints before the number, the rest after it. */
  unit: Unit
  /** The committed value; null = blank, i.e. the default. */
  value: number | null
  /** Called only with a value the model will use: never out of range, never a half-typed number. */
  onCommit: (v: number | null) => void
  /** Bounds in value units (a % field: max 0.2 = 20%). Anything outside is refused with "Enter 0–20%" and stays in the
   * box, marked invalid, until it is fixed or Esc restores the value. */
  min?: number
  max?: number
  /** ArrowUp / ArrowDown change the value by this much (value units), within the bounds. */
  step?: number
  /** Blank is allowed and commits null (the default). */
  nullable?: boolean
  /** An Rs / crore amount that may be zero or negative (Rs and cr fields must otherwise be above 0). */
  signed?: boolean
  /** Must be above 0, whatever the unit. */
  positive?: boolean
  /** What blank means: shown as the placeholder and in the "Default" chip. */
  defaultValue?: number | null
  /** Where the default comes from: chip "Default · peers' median 34.4x". Name it whenever the default can move
   * (the LBO entry multiple follows the peers). */
  defaultSource?: ReactNode
  /** Placeholder text when there is no defaultValue (older callers: "5", "all", "today's"). */
  fallback?: string
  /** An AI proposal waiting for a decision: dashed purple box, "Proposed 12.0% · p.45 · Accept · Dismiss". */
  proposal?: { value: number; source?: ReactNode; onAccept: () => void; onDismiss: () => void }
  /** Dimmed and not editable; a string or node says why (shown under the box). */
  disabled?: boolean | ReactNode
  /** A table cell: the box only (label becomes its aria-label), the message under it. */
  compact?: boolean
}

/** The one number input. States: default (blank, the default as placeholder and chip), edited (your highlighter,
 * "Yours" and Reset), invalid (red box, aria-invalid, the fix as the message, nothing committed), AI-proposed and
 * disabled. Commits on blur or Enter; Esc restores. */
export function Field(p: FieldProps) {
  const { label, unit, value, onCommit, min, max, step, nullable, defaultValue, defaultSource, proposal, disabled, compact } = p
  const auto = useId()
  const id = p.id ?? auto
  const shown = showField(value, unit)
  const [draft, setDraft] = useState(shown)
  const [error, setError] = useState<string | null>(null)
  const editing = useRef(false)
  // the box follows the model unless you're typing in it or it holds a value the model refused
  useEffect(() => { if (!editing.current && error == null) setDraft(shown) }, [shown, error])
  const rules = { nullable, signed: p.signed, positive: p.positive, min, max }
  const commit = () => {
    if (!editing.current) return // Esc already restored it
    editing.current = false
    const r = readField(draft, unit, rules)
    if ('error' in r) { setError(r.error); return }
    setError(null)
    if (r.value !== value) onCommit(r.value)
    else setDraft(shown)
  }
  const restore = () => { editing.current = false; setError(null); setDraft(shown) }
  const nudge = (dir: 1 | -1) => {
    const base = value ?? defaultValue
    if (!step || base == null) return
    const v = Math.round((base + dir * step) * 1e9) / 1e9
    if ((min != null && v < min) || (max != null && v > max)) return
    editing.current = false; setError(null); onCommit(v)
  }
  const off = disabled != null && disabled !== false
  // edited: differs from a known default, or (a full field) typed where blank meant the default; a table cell with no
  // default is just data, not an edit
  const edited = value != null && (defaultValue != null ? value !== defaultValue : !!nullable && !compact)
  const hint = p.hint ?? p.term
  const msgId = `${id}-msg`, hintId = `${id}-hint`
  const note = off && disabled !== true ? disabled : hint // the reason it's disabled replaces the hint
  const described = [error ? msgId : '', note && !compact ? hintId : '', proposal && !compact ? `${id}-ai` : ''].filter(Boolean).join(' ') || undefined
  const placeholder = defaultValue != null ? showField(defaultValue, unit) : p.fallback
  const input = (
    <input id={id} className={compact ? `cell-in${edited ? ' you' : ''}` : 'field-in'} inputMode="decimal" value={draft}
      placeholder={placeholder} disabled={off} aria-invalid={error ? true : undefined} aria-describedby={described}
      aria-label={compact && typeof label === 'string' ? label : undefined}
      onFocus={e => { editing.current = true; e.currentTarget.select() }}
      onChange={e => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={e => {
        if (e.key === 'Enter') e.currentTarget.blur()
        else if (e.key === 'Escape') { restore(); e.currentTarget.blur() }
        else if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && step) { e.preventDefault(); nudge(e.key === 'ArrowUp' ? 1 : -1) }
      }} />
  )
  const msg = error && <span id={msgId} className="field-msg" role="status">{error}</span>
  if (compact) return <>{input}{msg}</>
  const state = off ? ' is-off' : error ? ' is-invalid' : proposal ? ' is-ai' : edited ? ' is-edited' : ''
  return (
    <div className={`field${state}`}>
      <label className="field-l" htmlFor={id}>{label}</label>
      <span className="field-box">
        {unit === 'Rs' && <span className="field-u pre" aria-hidden="true">Rs</span>}
        {input}
        {unit && unit !== 'Rs' && <span className="field-u" aria-hidden="true">{unit}</span>}
      </span>
      {msg}
      {proposal && <span id={`${id}-ai`} className="field-ai">Proposed <b>{withUnit(showField(proposal.value, unit), unit)}</b>
        {proposal.source && <> · {proposal.source}</>} · <button type="button" className="link" onClick={proposal.onAccept}>Accept</button>
        {' · '}<button type="button" className="link" onClick={proposal.onDismiss}>Dismiss</button></span>}
      {!error && !proposal && !off && (edited
        ? <span className="field-chips"><span className="chip-s edited">Yours</span>
          {(nullable || defaultValue != null) && <button type="button" className="link" onClick={() => { restore(); onCommit(nullable ? null : defaultValue!) }}
            aria-label={`Reset ${typeof label === 'string' ? label : 'this value'} to the default`}>Reset</button>}</span>
        : value == null && defaultSource != null && <span className="field-chips"><span className="chip-s default">Default · {defaultSource}
          {defaultValue != null && <> {withUnit(showField(defaultValue, unit), unit)}</>}</span></span>)}
      {note && <span id={hintId} className="field-hint">{note}</span>}
    </div>
  )
}

const STEP: Record<Kind, number> = { pct: 0.005, days: 1, num: 10 }
const UNIT: Record<Kind, Unit> = { pct: '%', days: 'days', num: 'cr' }
/** A − [value] unit + box for a driver: type (Enter or leaving the box commits, Esc restores) or step with the buttons.
 * Same box metrics and states as Field: `you` = edited; out-of-range text stays, marked invalid, with the fix. */
export function Stepper({ id, label, kind, value, onChange, you, min, max }: {
  id: string; label: string; kind: Kind; value: number; onChange: (v: number) => void; you?: boolean; min?: number; max?: number
}) {
  const unit = UNIT[kind]
  const toText = (v: number) => (kind === 'pct' ? noNegZero((v * 100).toFixed(1)) : String(Math.round(v)))
  const [draft, setDraft] = useState(toText(value))
  const [error, setError] = useState<string | null>(null)
  const editing = useRef(false)
  useEffect(() => { if (!editing.current && error == null) setDraft(toText(value)) }, [value, kind, error])
  const commit = () => {
    if (!editing.current) return
    editing.current = false
    // leaving the box untouched is not an edit (it would pin the rule default, rounded to what the box shows)
    if (draft.trim() === toText(value)) { setError(null); return }
    const r = readField(draft, unit, { signed: true, min, max })
    if ('error' in r) { setError(r.error); return }
    setError(null)
    onChange(r.value!)
  }
  const step = (s: number) => {
    const v = Math.round((value + s * STEP[kind]) * 1e6) / 1e6
    if ((min != null && v < min) || (max != null && v > max)) return
    setError(null); onChange(v)
  }
  return (
    <>
      <span className={`stepper${you ? ' you' : ''}${error ? ' is-invalid' : ''}`}>
        <button type="button" onClick={() => step(-1)} aria-label={`${label}: lower`}>−</button>
        <input id={id} inputMode="decimal" value={draft} aria-label={label} aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-msg` : undefined}
          onFocus={e => { editing.current = true; e.currentTarget.select() }} onChange={e => setDraft(e.target.value)} onBlur={commit}
          onKeyDown={e => {
            if (e.key === 'Enter') e.currentTarget.blur()
            if (e.key === 'Escape') { editing.current = false; setError(null); setDraft(toText(value)); e.currentTarget.blur() }
          }} />
        <span className="unit" aria-hidden="true">{kind === 'pct' ? '%' : kind === 'days' ? 'days' : 'cr'}</span>
        <button type="button" onClick={() => step(1)} aria-label={`${label}: higher`}>+</button>
      </span>
      {error && <span id={`${id}-msg`} className="field-msg" role="status">{error}</span>}
    </>
  )
}
