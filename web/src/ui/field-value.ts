/** Reading and showing a typed number (Field, Stepper): pure, so it is tested on its own (test_ui.mjs). */
import { noNegZero } from '../lib'

/** '%' fields hold a fraction (0.2) and show percent (20); the others hold what they show. */
export type Unit = '%' | 'Rs' | 'cr' | 'x' | 'days' | ''
export interface Rules {
  nullable?: boolean // blank is allowed and means "the default" (null)
  signed?: boolean // an Rs / crore amount may be zero or negative (otherwise it must be above 0)
  positive?: boolean // must be above 0, whatever the unit
  min?: number // bounds in value units (a % field: 0.2 = 20%)
  max?: number
}

/** The text a value shows in its box: 0.125 in a % field -> "12.5". */
export const showField = (v: number | null | undefined, unit: Unit) =>
  v == null ? '' : unit === '%' ? noNegZero(String(+(v * 100).toFixed(4))) : String(v)

/** "20%", "Rs 1,600", "4x", "500 cr", "90 days": a value with its unit, for messages and chips. */
export const withUnit = (s: string, unit: Unit) =>
  unit === '%' ? `${s}%` : unit === 'x' ? `${s}x` : unit === 'Rs' ? `Rs ${s}` : unit === 'cr' ? `${s} cr` : unit === 'days' ? `${s} days` : s

/** What a bounded field accepts, as the fix: "Enter 0–20%", "Enter 1x or more". */
export function boundsText(unit: Unit, min?: number, max?: number) {
  const f = (v: number) => showField(v, unit).replace('-', '−') // a typographic minus, as in the text
  if (min != null && max != null) return `Enter ${withUnit(`${f(min)}–${f(max)}`, unit)}`
  if (min != null) return `Enter ${withUnit(f(min), unit)} or more`
  if (max != null) return `Enter ${withUnit(f(max), unit)} or less`
  return 'Enter a number'
}

/** Typed text as a value, or what to type instead. The unit may be typed too ("Rs. 1,600", "5%", "4x"); commas group
 * digits outside % fields. Nothing out of range is ever returned as a value. */
export function readField(text: string, unit: Unit, r: Rules = {}): { value: number | null } | { error: string } {
  const t = text.trim().replace(/^rs\.?\s*/i, '').replace(/\s*(%|x|days?|cr)$/i, '').trim()
  const s = unit === '%' ? t : t.replace(/,/g, '')
  if (!s) return r.nullable ? { value: null } : { error: r.min != null || r.max != null ? boundsText(unit, r.min, r.max) : 'Enter a number' }
  const n = /^-?(\d+\.?\d*|\.\d+)$/.test(s) ? parseFloat(s) : NaN
  if (!Number.isFinite(n)) return { error: 'Enter a number' }
  const v = unit === '%' ? n / 100 : n
  if ((r.positive || (!r.signed && (unit === 'Rs' || unit === 'cr'))) && !(v > 0)) return { error: 'Enter a number above 0' }
  const eps = 1e-12
  if ((r.min != null && v < r.min - eps) || (r.max != null && v > r.max + eps)) return { error: boundsText(unit, r.min, r.max) }
  return { value: v }
}
