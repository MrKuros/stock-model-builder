/** Simple view (plain words, fewer pages: for people new to investing) or Pro view (every page and term, as before).
 * The choice is kept per browser in localStorage; no choice yet means Pro, so nothing changes for anyone who skips
 * the question. Every mounted component that calls useView() redraws when it flips, in this tab and in the others. */
import { useSyncExternalStore } from 'react'
import type { Page } from './route'

export type View = 'simple' | 'pro'
const KEY = 'financial-model:view'
const EVENT = 'app:view'

/** The stored pick, or null when the visitor hasn't chosen yet. */
export function viewChosen(): View | null {
  try { const v = localStorage.getItem(KEY); return v === 'simple' || v === 'pro' ? v : null } catch { return null }
}
let now: View = viewChosen() ?? 'pro'
const mark = () => { try { document.documentElement.dataset.view = now } catch { /* no document (tests) */ } }
mark()

export const isSimple = () => now === 'simple'
export function setView(v: View) {
  now = v
  try { localStorage.setItem(KEY, v) } catch { /* private mode: holds for this tab only */ }
  mark()
  try { window.dispatchEvent(new Event(EVENT)) } catch { /* no window */ }
}
function subscribe(f: () => void) {
  const other = (e: StorageEvent) => { if (e.key === KEY) { now = viewChosen() ?? 'pro'; mark(); f() } } // another tab flipped it
  window.addEventListener(EVENT, f)
  window.addEventListener('storage', other)
  return () => { window.removeEventListener(EVENT, f); window.removeEventListener('storage', other) }
}
export const useView = (): View => useSyncExternalStore(subscribe, () => now, () => 'pro')
/** Redraws on every pick, even one that keeps the same view (the first-visit question closes on any pick). */
export const useViewPick = (): string => useSyncExternalStore(subscribe, () => `${now}:${viewChosen() ?? ''}`, () => 'pro:')

/** Labels with a pro form and a plain form: [pro, plain]. Labels only; data keys (bear/base/bull) never change.
 * Phrases are lower case where they sit mid-sentence; capitalise at the start of a line. */
const WORDS = {
  cmp: ['CMP', 'Price'],
  fv: ['FV', 'Fair value estimate'],
  fair_value: ['Fair value', 'Fair value estimate'],
  bear: ['Bear', 'Cautious'],
  base: ['Base', 'Expected'],
  bull: ['Bull', 'Optimistic'],
  below_bear: ['below bear FV', 'priced below every estimate'],
  above_bull: ['above bull FV', 'priced above every estimate'],
  within_range: ['within FV range', 'priced within the estimates'],
  fv_range: ['bear–bull FV range', 'range of estimates, cautious to optimistic'],
  base_fv: ['base FV', 'expected estimate'],
  scale_note: ['Log scale, FV ÷ CMP: right of centre = upside', 'Right of the price line: the estimate is above the price'],
  red_flags: ['red flags', 'red flags'],
} as const satisfies Record<string, readonly [string, string]>
export type WordKey = keyof typeof WORDS
export const word = (k: WordKey): string => WORDS[k][isSimple() ? 1 : 0]
export const isWord = (k: string): k is WordKey => k in WORDS
/** Pages left out of the rail and the page list in Simple view (still in Go to and at their address). */
export const EXPERT: Page[] = ['lbo', 'merger', 'precedents', 'sotp', 'montecarlo', 'qoe']
