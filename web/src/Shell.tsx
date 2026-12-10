import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { FLOATING, PAGES, RAIL, STATEMENTS, lookHref, navigate, pathOf, type Page } from './route'
import { FINDER_EXTRAS, PAGE_META } from './pages'
import { PageIndex } from './ui/PageIndex'
import { api, gap, postJson, verdict, type ModelSummary, type Scenario, type VerdictKind } from './lib'
import type { TickerHit } from './ui/TickerSearch'
import { PriceAxis } from './ui/PriceAxis'
import { AlertBell } from './Alerts'
import { EXPERT, isSimple, setView, useView, useViewPick, viewChosen, word, type View } from './view'

const HOSTED = import.meta.env.VITE_DEMO === '1'
const THEME = 'financial-model:theme'
const KEYS = 'financial-model:keys'
/** The single-key shortcuts can be turned off (they get in the way of speech input); on unless turned off here. */
export function keysOn() {
  try { return localStorage.getItem(KEYS) !== 'off' } catch { return true }
}
const GROUND = { light: '#f3f4f2', dark: '#161918' } // --ground in tokens.css (and index.html's theme-color metas)
/** Light / dark: the system's unless picked here; the pick is kept per browser (index.html applies it before paint). */
export function toggleTheme() {
  const r = document.documentElement
  const dark = r.dataset.theme ? r.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  const t = dark ? 'light' : 'dark'
  r.dataset.theme = t
  document.querySelectorAll('meta[name="theme-color"]').forEach(m => m.setAttribute('content', GROUND[t]))
  try { localStorage.setItem(THEME, t) } catch { /* private mode */ }
}
/** Open the go-to box ('goto', the / key) or the company switcher ('switch'), or the keys list, from anywhere. */
export const openFinder = (mode: 'goto' | 'switch') => window.dispatchEvent(new CustomEvent('app:find', { detail: mode }))
export const openKeys = () => window.dispatchEvent(new Event('app:keys'))

export const MARK = <svg viewBox="0 0 32 32" aria-hidden="true"><rect x="4" y="14" width="6" height="14" fill="currentColor" />
  <rect x="13" y="8" width="6" height="20" fill="currentColor" />
  <rect x="22" y="3" width="6" height="25" fill="none" stroke="var(--ours)" strokeWidth="2.4" /></svg>
export const Brand = ({ short }: { short?: boolean }) =>
  <a className="brand" href="/" aria-label={short ? 'Stock Model Lab: coverage' : undefined}>{MARK}<span className="brand-copy">
    <span className="brand-title">Stock Model Lab</span><span className="brand-sub">Equity research</span>
  </span></a>

const THEME_ICON = <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" strokeWidth="1.5" />
  <path d="M8 1.8a6.2 6.2 0 0 1 0 12.4z" fill="currentColor" /></svg>
export const ThemeButton = () => (
  <button className="tbtn" type="button" onClick={toggleTheme} aria-label="Switch light or dark theme">{THEME_ICON}<span>Theme</span></button>
)
export const DL = <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v8m0 0L5 7m3 3 3-3M3 13h10" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
export const CHECK = <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 8A5.5 5.5 0 1 1 11.8 4M12 1.5V4.5H9" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
const ICON: Record<string, ReactNode> = {
  football: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.5h7M3 7h9M6 10.5h7M2 13.5h13" stroke="currentColor" strokeWidth="1.6" /></svg>,
  lbo: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 13.5h12M3.5 13.5V9h2.5v4.5M7 13.5V6.5h2.5v7M10.5 13.5V3h2.5v10.5" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  merger: <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="6" cy="8" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.3" /><circle cx="10" cy="8" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  sotp: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 2.5h5v5h-5zM8.5 2.5h5v5h-5zM2.5 8.5h5v5h-5zM8.5 8.5h5v5h-5z" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>,
  quality: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.8l5 2v4c0 3-2.2 5.2-5 6.4C5.2 13 3 10.8 3 7.8v-4z M5.8 8l1.6 1.6L10.4 6.4" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  qoe: <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.3" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M10.2 10.2L14 14" stroke="currentColor" strokeWidth="1.5" /></svg>,
  market: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 11l3.5-4 3 2.5 5-6M10 3.5h3v3" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  montecarlo: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 13.5h12M3 13.5v-2h2v2M6 13.5V8h2v5.5M9 13.5V5h2v8.5M12 13.5V9.5h2" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>,
  tearsheet: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3M5.5 8h5M5.5 10.5h5" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>,
  precedents: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 4.5h11v8h-11zM2.5 7.5h11M6.5 4.5v8" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  summary: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3h12M2 8h8M2 13h10" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>,
  valuation: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 11h13" stroke="currentColor" strokeWidth="1.3" /><rect x="4" y="7.5" width="6" height="3.5" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="M12.5 4v9" stroke="currentColor" strokeWidth="1.8" /></svg>,
  risks: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2 14.5 13.5h-13z" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M8 6.5v3.5M8 11.5v1" stroke="currentColor" strokeWidth="1.6" /></svg>,
  forecast: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 12l4-4 3 2 5-6" fill="none" stroke="currentColor" strokeWidth="1.6" /><circle cx="14" cy="4" r="1.6" fill="currentColor" /></svg>,
  all: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3.5h2M2 8h2M2 12.5h2M6 3.5h8M6 8h8M6 12.5h8" stroke="currentColor" strokeWidth="1.6" /></svg>,
  companies: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="9" width="3" height="5" fill="currentColor" /><rect x="6.5" y="6" width="3" height="8" fill="currentColor" /><rect x="11" y="2.5" width="3" height="11.5" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  watching: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z" fill="none" stroke="currentColor" strokeWidth="1.4" /><circle cx="8" cy="8" r="2" fill="currentColor" /></svg>,
  add: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.5v11M2.5 8h11" stroke="currentColor" strokeWidth="1.8" /></svg>,
  portfolio: <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.8" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M8 2.2V8h5.8" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>,
  funds: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="M5 10V8m3 2V6m3 4V7" stroke="currentColor" strokeWidth="1.6" /></svg>,
  indices: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 13.5h13M2.5 11l3.5-4 3 2.5L13.5 4" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>,
  ipos: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 1.5h7l3 3v10H3zM10 1.5v3h3M8 12.5V7M5.8 9.2 8 7l2.2 2.2" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  economy: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 14.5V9.5h2.6v5M6.7 14.5V6.5h2.6v8M11.4 14.5V3h2.6v11.5M1.5 14.5h13" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  search: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 1.5h6l2.5 2.5v3M2.5 1.5v13h5" fill="none" stroke="currentColor" strokeWidth="1.2" /><circle cx="11" cy="10.5" r="2.6" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="m12.9 12.4 1.8 1.8" stroke="currentColor" strokeWidth="1.3" /></svg>,
  insiders: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 13.5V3M2 5.5 4.5 3 7 5.5M11.5 2.5V13M9 10.5l2.5 2.5 2.5-2.5" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>,
  compare: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 2.5h4.5v11H2zM9.5 2.5H14v11H9.5zM8 1v14" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  screens: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 2.5h13l-5 6v5l-3 1.5v-6.5z" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" /></svg>,
  scorecard: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 13.5h12M3 13.5V9h2.5v4.5M6.75 13.5V4h2.5v9.5M10.5 13.5V7H13v6.5" fill="none" stroke="currentColor" strokeWidth="1.3" /><circle cx="8" cy="2" r="1" fill="currentColor" /></svg>,
  'reverse-dcf': <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13 4H6a3 3 0 0 0 0 6h7M10 1l3 3-3 3M3 12h10" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>,
  events: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="3" width="12" height="11" rx="1" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M2 6.5h12M5 1.5v3M11 1.5v3M5 9h2M9 9h2M5 11.5h2" stroke="currentColor" strokeWidth="1.3" /></svg>,
  tracking: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 2.5v11h11M5.5 10l3-3 2 1 3-4" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>,
  peers: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 13V7h3v6m2 0V3h3v10m2 0V5h2v8" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>,
  note: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 1.5h7l3 3v10H3zM10 1.5v3h3M5.5 7h5M5.5 10h5M5.5 12h3" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  financials: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 13.5h12M4 11V7m4 4V3m4 8V5" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>,
  statements: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="1" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M2 6h12M2 10h12M7 2.5v11" stroke="currentColor" strokeWidth="1.1" /></svg>,
  documents: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4h5l1.5 2H14v7.5H2zM2 4V2.5h5l1.5 2H14V6" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  ask: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 2.5h12v9H7l-3.5 2v-2H2zM6.5 5.5a1.5 1.5 0 1 1 2.3 1.3c-.6.3-.8.6-.8 1.2M8 9.3v.2" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  'what-changed': <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 1.5h5v13H2zM9 1.5h5v13H9zM3.5 5h2M3.5 8h2M10.5 5h2M10.5 8h2M10.5 11h2" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
  versions: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3v4h4M2.5 6a5.5 5.5 0 1 1 .7 5M8 4.5V8l2.5 1.5" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>,
}

const SEARCH_ICON = <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="6.8" cy="6.8" r="4.3" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="m10 10 3.5 3.5" stroke="currentColor" strokeWidth="1.4" /></svg>
/** The go-to box: any page, tool or company (the / key). */
export const GoTo = ({ className = 'rail-search' }: { className?: string }) => <button type="button" className={className} onClick={() => openFinder('goto')}
  aria-keyshortcuts="/" title="Go to a page, tool or company (/)">
  {SEARCH_ICON}<span>Go to…</span><kbd aria-hidden="true">/</kbd>
</button>

/** The newest saved version of each company (the library lists every version, newest first). */
export const latestOf = (models: ModelSummary[] | null) => {
  const seen = new Set<string>()
  return (models ?? []).filter(m => !seen.has(m.company) && !!seen.add(m.company))
}
export const slugOf = (id: string) => id.split('/')[0]

// ---------- small pieces every page uses ----------

/** The bear-bull fair-value range against CMP on one log scale shared by every row (ui/PriceAxis, size "row" or "mini"). */
export const Scale = (p: Omit<Parameters<typeof PriceAxis>[0], 'size'> & { size?: 'row' | 'mini' }) => <PriceAxis {...p} size={p.size ?? 'row'} />
/** The axis above a column of scales. */
export const ScaleHead = () => (
  <span className="scale-head" aria-hidden="true">
    <span className="sh-words"><span>◀ Downside</span><span>Upside ▶</span></span>
    <span className="sh-ticks"><span style={{ left: '0%' }}>¼×</span><span style={{ left: '25%' }}>½×</span>
      <span className="p" style={{ left: '50%' }}>{word('cmp')}</span><span style={{ left: '75%' }}>2×</span><span style={{ left: '100%' }}>4×</span></span>
  </span>
)
/** What the marks on a scale mean, in one line above the list (the head itself hides on narrow screens). */
export const ScaleKey = () => (
  <p className="sh-key"><span><i className="k-bd" /> {word('fv_range')}</span><span><i className="k-bs" /> {word('base_fv')}</span>
    <span><i className="k-px" /> {word('cmp')}</span><span>{word('scale_note')}</span></p>
)

/** The verdict word, pro or plain ("Below bear FV" / "Priced below every estimate"); the kind is the same in both. */
export function verdictWord(v: { kind: VerdictKind; word: string }) {
  const w = v.kind === 'cheap' ? word('below_bear') : v.kind === 'dear' ? word('above_bull') : v.kind === 'range' ? word('within_range')
    : isSimple() ? v.word.replace('CMP', 'Price') : v.word
  return w[0].toUpperCase() + w.slice(1)
}
/** "Above bull FV · 22% downside to base FV": the verdict word and the gap to base FV, the same everywhere. */
export function Verdict({ price, values, words = true, to = 'base' }: { price: number | null | undefined; values: Partial<Record<Scenario, number | null>> | null | undefined; words?: boolean; to?: string }) {
  const v = verdict(price, values), g = words ? gap(price, values?.base) : null
  const end = isSimple() && (to === 'bear' || to === 'base' || to === 'bull') ? ` to the ${word(to).toLowerCase()} estimate` : ` to ${to} FV`
  return <span className={`vd ${v.kind}`}>{verdictWord(v)}{g && v.kind !== 'fix' ? ` · ${g}${end}` : ''}</span>
}
// Shared pieces now live in ui/; these names stay importable from here.
export { Sev, Src } from './ui/Chip'
export { Stepper } from './ui/Field'
export { PageHead, Next, More } from './ui/PageHead'

/** A native modal <dialog> that follows `open`; Esc and the backdrop close it. */
function useModal(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  const props = {
    ref, onClose, onCancel: () => onClose(),
    onClick: (e: React.MouseEvent<HTMLDialogElement>) => { if (e.target === e.currentTarget) onClose() }, // the backdrop
  }
  return props
}
/** Ask before something that can't be undone. The safe answer has the focus. */
export function Confirm({ open, title, body, yes, no = 'Keep it', onYes, onClose }: {
  open: boolean; title: string; body: ReactNode; yes: string; no?: string; onYes: () => void; onClose: () => void
}) {
  const p = useModal(open, onClose)
  const id = useId()
  return (
    <dialog {...p} className="dlg" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>{title}</h2>
      <div className="dlg-body">{body}</div>
      <div className="dlg-act">
        {/* the safe answer comes first, so the dialog opens on it; CSS shows it second */}
        <button type="button" className="btn safe" onClick={onClose}>{no}</button>
        <button type="button" className="danger" onClick={() => { onClose(); onYes() }}>{yes}</button>
      </div>
    </dialog>
  )
}
/** A sheet (phones: from the bottom, full height for All pages) or a small dialog on desktop. */
export function Sheet({ open, title, onClose, full, children }: { open: boolean; title: string; onClose: () => void; full?: boolean; children: ReactNode }) {
  const p = useModal(open, onClose)
  const id = useId()
  return (
    <dialog {...p} className={`dlg sheet${full ? ' full' : ''}`} aria-labelledby={`${id}-h`}>
      <div className="sheet-h"><h2 id={`${id}-h`}>{title}</h2><button type="button" className="tbtn" onClick={onClose}>Close</button></div>
      {open && children}
    </dialog>
  )
}

export interface MenuItem { label: string; href?: string; onClick?: () => void; danger?: boolean }
/** The ⋯ menu: arrow keys move, Esc closes and returns focus to the button. */
export function Menu({ label, items }: { label: string; items: MenuItem[] }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLSpanElement>(null)
  const btn = useRef<HTMLButtonElement>(null)
  const id = useId()
  useEffect(() => {
    if (!open) return
    box.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const down = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', down)
    return () => document.removeEventListener('pointerdown', down)
  }, [open])
  const close = (refocus: boolean) => { setOpen(false); if (refocus) btn.current?.focus() }
  const keys = (e: React.KeyboardEvent) => {
    const all = [...(box.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    const i = all.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true) }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); all[(i + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length]?.focus() }
    else if (e.key === 'Tab') setOpen(false)
  }
  return (
    <span className="menu" ref={box} onKeyDown={open ? keys : undefined}>
      <button ref={btn} type="button" className="kebab" aria-label={label} aria-haspopup="menu" aria-expanded={open}
        aria-controls={open ? id : undefined} onClick={() => setOpen(o => !o)}><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="3" cy="8" r="1.5" /><circle cx="8" cy="8" r="1.5" /><circle cx="13" cy="8" r="1.5" /></svg></button>
      {open && <span className="menu-list" role="menu" id={id} aria-label={label}>
        {items.map(it => it.href
          ? <a key={it.label} role="menuitem" href={it.href} onClick={() => setOpen(false)}>{it.label}</a>
          : <button key={it.label} type="button" role="menuitem" className={it.danger ? 'is-danger' : undefined}
              onClick={() => { close(true); it.onClick?.() }}>{it.label}</button>)}
      </span>}
    </span>
  )
}

// ---------- the company shell ----------

export interface RailNote { text: string; tone?: 'warn' | 'new' }
export interface Here {
  slug: string; version: string | null; page: Page; sub: string; name: string; short: string; models: ModelSummary[] | null
  hasQuarters: boolean; notes: Partial<Record<Page, RailNote>>
  lender?: boolean // a bank or NBFC: Reverse DCF reads Implied RoE, and there is no cash-flow statement
  implied?: string // what Reverse DCF reads instead (a life insurer: Implied VNB growth)
}

/** The pages by job, each with a quiet live note (what the tool says now). A lender's pages that don't apply stay
 * listed, dimmed with "n/a · lender": their URL explains why. */
function RailList({ here }: { here: Here }) {
  const href = (p: Page, sub = '') => pathOf(here.slug, p, sub, here.version)
  const [all, setAll] = useState(false)
  const hide = useView() === 'simple' && !all ? EXPERT.filter(p => p !== here.page) : [] // Simple view: the specialist pages wait behind "Show all pages"
  return (
    <nav className="rail-nav" aria-label={`Pages for ${here.short}`}>
      {RAIL.map(([group, pages]) => pages.every(([p]) => hide.includes(p)) ? null : (
        <div key={group} className="rail-g">
          <p className="rail-gh">{group}</p>
          <ul>{pages.filter(([p]) => !FLOATING.includes(p) && !hide.includes(p)).map(([p, label]) => {
            const na = here.lender && PAGE_META[p].lender === 'na'
            const n: RailNote | undefined = na ? { text: 'n/a · lender' } : here.notes[p]
            return <li key={p} className={na ? 'na' : undefined}>
              <a href={href(p, p === 'statements' && here.page === 'statements' ? here.sub : '')} title={PAGE_META[p].purpose}
                aria-current={here.page === p ? (p === 'statements' ? 'true' : 'page') : undefined}>
                <span className="rl">{here.lender && p === 'reverse-dcf' ? here.implied ?? 'Implied RoE' : label}</span>{n && <span className={`rn${n.tone ? ` ${n.tone}` : ''}`}>{n.text}</span>}</a>
              {p === 'statements' && here.page === 'statements' && <ul className="rail-sub">
                {STATEMENTS.filter(s => (s[0] !== 'quarters' || here.hasQuarters || here.sub === 'quarters') && !(here.lender && s[0] === 'cash-flow')).map(s => (
                  <li key={s[0]}><a href={href('statements', s[0])} aria-current={here.sub === s[0] ? 'page' : undefined}>{s[1]}</a></li>))}
              </ul>}
            </li>
          })}</ul>
        </div>
      ))}
      {isSimple() && <button type="button" className="link small rail-all" aria-expanded={all} onClick={() => setAll(a => !a)}>
        {all ? 'Show fewer pages' : `Show all pages (${hide.length} more)`}</button>}
    </nav>
  )
}

/** Desktop rail under the tape: back to the list, the pages, and the status foot. */
export function Rail({ here, foot }: { here: Here; foot: ReactNode }) {
  return (
    <div className="side">
      <a className="back" href="/">← All companies</a>
      <RailList here={here} />
      <div className="side-foot">{foot}<KeysFoot /></div>
    </div>
  )
}
const KeysFoot = () => (<>
  <div className="row"><ThemeButton /><button type="button" className="tbtn" onClick={openKeys} aria-label="Keyboard keys">Keys <kbd>?</kbd></button></div>
  <NotAdvice />
</>)

// ---------- Simple / Pro view, and the not-advice line ----------

/** Simple or Pro, always in sight at the top of every page (the rail's top on desktop list pages, the company strip,
 * the phone's top bar): both choices shown, the current one pressed, so it reads as a setting rather than a link.
 * `label` adds the word "View" where there is room. */
export function ViewSwitch({ label = false, className = '' }: { label?: boolean; className?: string }) {
  const v = useView()
  return (
    <div className={`vswitch ${className}`} role="group" aria-label="View: Simple uses plain words and fewer pages; Pro shows every page and term">
      {label && <span className="vs-l" aria-hidden="true">View</span>}
      <span className="seg">
        <button type="button" aria-pressed={v === 'simple'} onClick={() => setView('simple')}>Simple</button>
        <button type="button" aria-pressed={v === 'pro'} onClick={() => setView('pro')}>Pro</button>
      </span>
    </div>
  )
}
export const openAbout = () => window.dispatchEvent(new Event('app:about'))
/** One quiet line: the rail foot, Coverage's footer and Summary. */
export const NotAdvice = () => <p className="not-advice small muted">For education and research. Not investment advice.{' '}
  <button type="button" className="link" onClick={openAbout} aria-haspopup="dialog">About this site</button></p>

/** What the site is and isn't (mounted once; NotAdvice and the ⋯ menu open it). */
export function AboutSheet() {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const on = () => setOpen(true)
    window.addEventListener('app:about', on)
    return () => window.removeEventListener('app:about', on)
  }, [])
  return (
    <Sheet open={open} title="About this site" onClose={() => setOpen(false)}>
      <div className="about">
        <p><b>For education and research. Not investment advice.</b></p>
        <p>Each fair value is an estimate from a model: its assumptions (growth, margins, cost of capital) applied to public
          filings, such as annual reports and results filed with NSE and BSE. Other assumptions give other values; every
          assumption is shown and can be changed.</p>
        <p>Nothing here is a recommendation to buy, sell or hold a share. This site is not a SEBI-registered investment
          adviser or research analyst, and its pages are not research reports under SEBI’s rules.</p>
        <p>Prices and filings can be late or wrong. Check the source linked beside a number before relying on it. For advice
          that fits your own situation, speak to a SEBI-registered adviser.</p>
        <p className="small muted">Simple view uses plain words and leaves specialist pages (LBO, merger model and others)
          to Go to. Switch with Simple / Pro at the top of any page.</p>
      </div>
    </Sheet>
  )
}

/** Asked once, on the first visit: who is reading. A slim banner at the top of the page column, so it never covers a
 * button; closing it keeps the full (Pro) view. */
export function ViewChooser() {
  const [picked, setPicked] = useState(false)
  useViewPick() // any pick on the Simple / Pro switch closes this too, Pro included
  if (picked || viewChosen() != null) return null
  const pick = (v: View) => { setView(v); setPicked(true) }
  return (
    <section className="view-pick" aria-labelledby="vp-h">
      <h2 id="vp-h">How should this site talk to you?</h2>
      <div className="vp-act">
        <button type="button" className="btn" onClick={() => pick('simple')}><b>New to investing</b><span>Plain words, fewer pages</span></button>
        <button type="button" className="btn" onClick={() => pick('pro')}><b>I work in finance</b><span>Every page and term</span></button>
      </div>
      <p className="small muted">Change it any time with Simple / Pro at the top of the page.</p>
      <button type="button" className="tbtn vp-x" onClick={() => pick('pro')} aria-label="Close: keep every page and term">×</button>
    </section>
  )
}

type Top = 'home' | 'add' | 'portfolio' | 'screens' | 'funds' | 'indices' | 'ipos' | 'market' | 'economy' | 'compare' | 'search' | 'insiders'
/** Coverage, Watchlist (local only: the shared site can't watch a ticker), Portfolio, Screens, Compare companies, Search filings, Mutual funds, Indices, IPOs, Market today, Insiders & deals, Economy, Add company. */
const LIBRARY: [Top | 'watching', string, string][] = [['home', 'Coverage', '/'], ['watching', 'Watchlist', '/#watching'],
  ['portfolio', 'Portfolio', '/portfolio'], ['screens', 'Screens', '/screens'], ['compare', 'Compare companies', '/compare'], ['search', 'Search filings', '/search'], ['funds', 'Mutual funds', '/funds'], ['indices', 'Indices', '/indices'], ['ipos', 'IPOs', '/ipos'], ['market', 'Market today', '/market'], ['insiders', 'Insiders & deals', '/insiders'], ['economy', 'Economy', '/economy'], ['add', 'Add company', '/add']]
const library = (count: number | null, watching: number | null) => LIBRARY.filter(([k]) => !(HOSTED && k === 'watching'))
  .map(([k, label, href]) => ({ k, label, href, n: k === 'home' ? count : k === 'watching' ? watching : null }))

/** The rail in three groups: your own work, tools across your companies, and the whole market. */
const RAIL_GROUPS: [string, string[]][] = [['Your work', ['home', 'watching', 'portfolio', 'add']],
  ['Research', ['screens', 'compare', 'search']], ['Market', ['market', 'indices', 'insiders', 'ipos', 'funds', 'economy']]]

/** The library pages in the phone's bottom bar; the rest are in the ⋯ menu on top (PhoneTop). */
const IN_BAR: string[] = ['home', 'watching', 'portfolio', 'screens', 'add']

/** Rail on Coverage, Portfolio, Screens and Add company. */
export function HomeRail({ here, count, watching = null, foot }: { here: Top; count: number | null; watching?: number | null; foot?: ReactNode }) {
  return (
    <div className="side">
      <Brand />
      <ViewSwitch label className="rail-vs" />
      <GoTo />
      <AlertBell className="bell rail-bell" />
      <nav className="rail-nav" aria-label="Library">
        {RAIL_GROUPS.map(([name, ks]) => <div key={name} className="rail-g">
          <p className="rail-gh">{name}</p>
          <ul>{library(count, watching).filter(it => ks.includes(it.k)).sort((x, y) => ks.indexOf(x.k) - ks.indexOf(y.k)).map(it => (
            <li key={it.k}><a href={it.href} aria-current={here === it.k ? 'page' : undefined}>
              <span className="rail-link-label">{ICON[it.k === 'home' ? 'companies' : it.k]}<span>{it.label}</span></span>{it.n != null && <span className="rn">{it.n}</span>}</a></li>))}
          </ul>
        </div>)}
      </nav>
      <div className="side-foot">{foot}<KeysFoot /></div>
    </div>
  )
}

/** Phones: back to the list, the switcher and the ⋯ menu on top. */
export function PhoneTop({ short, menu }: { short?: string; menu: MenuItem[] }) {
  return (
    <div className="mtop">
      {short != null
        ? <><a className="m-back" href="/" aria-label="Coverage: all companies">‹</a>
          <button type="button" className="m-switch" onClick={() => openFinder('switch')} aria-label={`Company: ${short}. Switch company`}>
            <b>{short}</b> <span aria-hidden="true">▾</span></button></>
        : <><Brand short /><b className="mtop-name">Stock Model Lab</b></>}
      <ViewSwitch className="m-vs" />
      <AlertBell className="bell m-bell" />
      <button type="button" className="kebab" onClick={() => openFinder('goto')} aria-label="Go to a page, tool or company">{SEARCH_ICON}</button>
      <Menu label={short != null ? 'More: theme and keys' : 'More: library pages, theme and keys'} items={[...menu, ...(short != null ? [] : library(null, null).filter(it => !IN_BAR.includes(it.k)).map(it => ({ label: it.label, href: it.href }))), { label: 'Switch light or dark theme', onClick: toggleTheme }, { label: 'Keyboard keys', onClick: openKeys }, { label: 'About this site', onClick: openAbout }]} />
    </div>
  )
}
/** Phones: the four pages most used and All pages (every page with its note, as a sheet); on the list pages, the library. */
export function BottomBar({ here }: { here: Here | Top }) {
  const [all, setAll] = useState(false)
  if (typeof here === 'string') return (
    <nav className="bnav" aria-label="Library">
      {library(null, null).filter(it => IN_BAR.includes(it.k)).map(it => <a key={it.k} href={it.href} aria-current={here === it.k ? 'page' : undefined}>
        {ICON[it.k === 'home' ? 'companies' : it.k]}{it.k === 'add' ? 'Add' : it.label}</a>)}
    </nav>
  )
  const link = (p: Page, label: string) => (
    <a href={pathOf(here.slug, p, '', here.version)} aria-current={here.page === p ? 'page' : undefined}>{ICON[p]}{label}</a>)
  return (
    <>
      <nav className="bnav" aria-label={`Pages for ${here.short}`}>
        {link('summary', 'Summary')}{link('valuation', 'Valuation')}{link('forecast', 'Forecast')}{link('risks', 'Risks')}
        <button type="button" onClick={() => setAll(true)} aria-haspopup="dialog">{ICON.all}All pages</button>
      </nav>
      <Sheet open={all} title={`${here.short}: all pages`} onClose={() => setAll(false)} full>
        <div onClick={e => { if ((e.target as Element).closest('a')) setAll(false) }}>
          <PageIndex slug={here.slug} version={here.version} notes={here.notes} lender={here.lender} current={here.page} />
          <a className="back" href="/">← All companies</a>
        </div>
      </Sheet>
    </>
  )
}

// ---------- go-to box and company switcher (one listbox), and the keys list ----------

/** Words of a plain request ("run an LBO", "check the balance sheet") that name no page. */
const STOP = new Set(['a', 'an', 'the', 'this', 'my', 'of', 'for', 'to', 'run', 'check', 'show', 'open', 'see', 'view', 'go', 'company'])
interface Item { key: string; label: string; find: string; href: string; path?: string; extra?: ReactNode; side?: ReactNode }
type Co = { slug: string; short: string; name: string; page: Page; sub: string; lender?: boolean; implied?: string }

/** `/`: go to any page, tool or company; pages match their label and synonyms (irr, buyout, comps, balance sheet…).
 * With no company open (the list pages), pages go to the most recent company. The switcher: any company, keeping
 * the page you're on. */
export function Finder({ mode, onClose, models, here }: {
  mode: 'goto' | 'switch' | null; onClose: () => void; models: ModelSummary[] | null; here: Co | null
}) {
  const p = useModal(mode != null, onClose)
  const id = useId()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  useEffect(() => { if (mode) { setQ(''); setActive(0) } }, [mode])
  const recent = latestOf(models)[0]
  const co = here ?? (recent ? { slug: slugOf(recent.id), short: recent.symbol || recent.company.replace(/\s+(ltd\.?|limited)$/i, ''), name: recent.company } : null)
  const na = (pg: Page) => !!here?.lender && PAGE_META[pg].lender === 'na'
  const pages: Item[] = co && mode === 'goto' ? [
    ...PAGES.map(([pg, label]) => ({ key: `p-${pg}`, label: here?.lender && pg === 'reverse-dcf' ? here.implied ?? 'Implied RoE' : label, path: PAGE_META[pg].group,
      find: `${label} ${PAGE_META[pg].group} ${PAGE_META[pg].keywords}`, href: pathOf(co.slug, pg),
      extra: <span className="fi-sub">{co.short}{na(pg) ? ' · n/a for a lender' : ''}</span> })),
    ...FINDER_EXTRAS.filter(x => !na(x.page) && !(here?.lender && x.sub === 'cash-flow')).map(x => ({
      key: `x-${x.page}-${x.sub ?? x.anchor}`, label: x.label, path: `${PAGE_META[x.page].group} › ${PAGE_META[x.page].label}`,
      find: `${x.label} ${x.keywords}`, href: pathOf(co.slug, x.page, x.sub ?? '', null, x.anchor ?? ''), extra: <span className="fi-sub">{co.short}</span> })),
  ] : []
  const cos: Item[] = latestOf(models).map(m => ({
    key: m.id, label: m.company, find: `${m.company} ${m.symbol ?? ''}`,
    href: pathOf(slugOf(m.id), here?.page ?? 'summary', here?.page === 'statements' ? here.sub : ''),
    extra: <span className="fi-sub">{m.symbol || 'from uploaded statements'}{here?.slug === slugOf(m.id) ? ' · open now' : ''}</span>,
    side: <><Verdict price={m.price} values={m.values} words={false} /><Scale price={m.price} bear={m.values?.bear} base={m.values?.base} bull={m.values?.bull} size="mini" /></>,
  }))
  const lib: Item[] = library(null, null).filter(l => l.k !== 'add').map(l => ({ key: `l-${l.k}`, label: l.label, path: 'Library',
    find: `${l.label} library ${l.k === 'home' ? 'companies list all' : l.k === 'portfolio' ? 'holdings fund returns' : l.k === 'funds' ? 'mutual fund schemes mf holdings amc portfolio disclosure nav returns cagr amfi compare' : l.k === 'ipos' ? 'ipo public issue new listing drhp rhp red herring prospectus offer document sebi price band' : l.k === 'economy' ? 'economy macro inflation cpi wpi iip gdp growth repo rate rbi mospi interest rates bond yield g-sec 10-year risk-free' : l.k === 'screens' ? 'screen screener filter query compounders turnaround net cash cagr' : l.k === 'compare' ? 'compare comparison side by side versus vs peers companies stocks' : l.k === 'search' ? 'search filings documents annual reports transcripts presentations concall keyword find mention across companies' : l.k === 'indices' ? 'index nifty sensex sectoral market valuation pe pb dividend yield' : l.k === 'market' ? 'market today gainers losers top movers most active turnover delivery 52 week high low advance decline breadth bhavcopy' : l.k === 'insiders' ? 'insider trading promoter buying selling sast pit pledge bulk block deals substantial acquisition' : 'watch tickers'}`, href: l.href }))
    .concat({ key: 'l-alerts', label: 'Alerts', path: 'Library', find: 'alerts alert alarm notify notification bell triggered fired price level', href: '/#alerts' })
    .concat({ key: 'l-calendar', label: 'Coming up: ex-dates and board meetings', path: 'Library', find: 'calendar ex-date ex date dividend dates record date board meetings upcoming corporate actions', href: '/#calendar' })
  const toks = q.toLowerCase().split(/\s+/).filter(Boolean)
  // words naming the company ("tcs dcf") pick it, the rest pick the page; a company's name alone lists companies only
  const coWords = (co ? `${co.short} ${co.name}` : '').toLowerCase().split(/[^a-z0-9&]+/).filter(Boolean)
  const pageToks = toks.filter(t => !STOP.has(t) && !coWords.some(w => w.startsWith(t)))
  const words = pageToks.join(' ')
  const hit = (ts: string[]) => (it: Item) => ts.every(t => it.find.toLowerCase().includes(t))
  // a label that contains what you typed comes first ("balance sheet": the Balance sheet tab before Statements)
  const ranked = pageToks.length ? [...pages, ...lib].filter(hit(pageToks)).sort((a, b) => +!a.label.toLowerCase().includes(words) - +!b.label.toLowerCase().includes(words)) : []
  // any listed company not in the library: its Quick look (Yahoo's search, once typing pauses)
  const [found, setFound] = useState<TickerHit[]>([])
  const text = q.trim()
  useEffect(() => {
    setFound([])
    if (text.length < 2) return
    const ctl = new AbortController()
    const t = window.setTimeout(() => api<{ results: TickerHit[] }>('/api/market/search', postJson({ q: text.slice(0, 60) }, ctl.signal))
      .then(r => setFound(r.results.slice(0, 5))).catch(() => { /* no list: the library still matches */ }), 300)
    return () => { window.clearTimeout(t); ctl.abort() }
  }, [text])
  const have = new Set(latestOf(models).map(m => m.symbol && lookHref(m.symbol)))
  const listed: Item[] = found.filter(h => !have.has(lookHref(h.symbol))).map(h => ({ key: `q-${h.symbol}`, label: h.name, path: 'Quick look', find: '',
    href: lookHref(h.symbol), extra: <span className="fi-sub">{h.symbol.replace(/\.(NS|BO)$/, '')} · {h.exchange}{h.industry ? ` · ${h.industry}` : ''}</span> }))
  const items = [...ranked, ...cos.filter(hit(toks)), ...listed, { key: 'add', label: '+ Add company', find: '', href: '/add' }]
  const go = (it: Item | undefined) => { if (!it) return; onClose(); navigate(it.href) }
  const opt = (i: number) => `${id}-o${i}`
  return (
    <dialog {...p} className="dlg finder" aria-label={mode === 'switch' ? 'Switch company' : 'Go to a page, tool or company'}>
      <label className="sr" htmlFor={`${id}-q`}>{mode === 'switch' ? 'Find a company' : 'Go to a page, tool or company'}</label>
      <div className="fi-top"><svg className="fi-ic" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M10.4 10.4 14 14" stroke="currentColor" strokeWidth="1.8" /></svg>
      <input id={`${id}-q`} className="fi-q" type="text" role="combobox" autoComplete="off" spellCheck={false} value={q} autoFocus
        placeholder={mode === 'switch' ? 'Find a company' : co ? 'A page, tool or company: try “irr”, “comps”, “balance sheet”' : 'A company'}
        aria-expanded="true" aria-controls={`${id}-l`} aria-autocomplete="list" aria-activedescendant={opt(Math.min(active, items.length - 1))}
        onChange={e => { setQ(e.target.value); setActive(0) }}
        onKeyDown={e => {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setActive(a => (a + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length) }
          else if (e.key === 'Enter') { e.preventDefault(); go(items[Math.min(active, items.length - 1)]) }
        }} /></div>
      <ul className="fi-list" role="listbox" id={`${id}-l`} aria-label="Matches">
        {items.map((it, i) => (
          <li key={it.key} id={opt(i)} role="option" aria-selected={i === active} className={`${i === active ? 'on' : ''}${it.key === 'add' ? ' fi-add' : ''}`}
            onMouseDown={e => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={() => go(it)}>
            <span className="fi-main"><span>{it.path && <span className="fi-path">{it.path} › </span>}<b>{it.label}</b></span>{it.extra}</span>{it.side && <span className="fi-side">{it.side}</span>}
          </li>))}
      </ul>
      <p className="fi-hint small muted">↑ ↓ to pick · Enter to open · Esc to close</p>
    </dialog>
  )
}

export function KeysDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [on, setOn] = useState(keysOn)
  const flip = () => {
    try { localStorage.setItem(KEYS, on ? 'off' : 'on') } catch { /* private mode: stays as it is */ }
    setOn(keysOn())
  }
  return (
    <Sheet open={open} title="Keyboard keys" onClose={onClose}>
      <dl className="keylist">
        <dt><kbd>/</kbd></dt><dd>Go to a page, tool or company (synonyms work: irr, comps, balance sheet)</dd>
        <dt><kbd>1</kbd>–<kbd>7</kbd></dt><dd>The first page of each group: {RAIL.map(([, ps], i) => `${i + 1} ${PAGE_META[ps[0][0]].label}`).join(' · ')}</dd>
        <dt><kbd>A</kbd></dt><dd>Ask the filings: a question answered from the attached documents</dd>
        <dt><kbd>?</kbd></dt><dd>This list</dd>
        <dt><kbd>Esc</kbd></dt><dd>Close a menu, sheet or box</dd>
      </dl>
      <p className="small muted">Keys never act while you type in a box.</p>
      <p><button type="button" className="btn" aria-pressed={!on} onClick={flip}>{on ? 'Turn keys off' : 'Keys are off: turn them on'}</button></p>
    </Sheet>
  )
}
