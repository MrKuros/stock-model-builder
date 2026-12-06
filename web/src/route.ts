/** Real path URLs: / (coverage), /add, /portfolio, /screens, /indices[/<index>], /ipos, /market, /economy, /insiders, /compare[?c=<slug>,<slug>], /search, /c/<slug>/<page>[/<statement>][?v=<version>][#<anchor>]. Every link is an
 * <a href>; clicks on same-origin links are taken here (pushState), so a page switch keeps the open model. */
import { createContext, useContext } from 'react'
import { PAGE_GROUPS, PAGE_META, type Group } from './pages'

export type Page = 'summary' | 'valuation' | 'reverse-dcf' | 'risks' | 'tracking' | 'peers' | 'forecast' | 'note' | 'financials'
  | 'statements' | 'documents' | 'ask' | 'versions' | 'football' | 'precedents' | 'lbo' | 'merger' | 'sotp' | 'quality' | 'qoe' | 'market' | 'ownership' | 'montecarlo' | 'tearsheet' | 'scorecard' | 'events' | 'board' | 'segments' | 'dividends' | 'what-changed'
/** Page names from before: links and addresses using them land on their current page (moved()). The question-first
 * names (value, priced-in, business, changes) and the first ones (overview, fundamentals, checks). */
type OldPage = 'overview' | 'fundamentals' | 'checks' | 'value' | 'priced-in' | 'business' | 'changes'

/** The rail: the analyst's jobs in order (pages.ts), each page with its label (the h1 of its page). */
export const RAIL: [Group, [Page, string][]][] = PAGE_GROUPS.map(([g, ps]) => [g, ps.map(p => [p, PAGE_META[p].label])])
export const PAGES: [Page, string][] = RAIL.flatMap(g => g[1])
/** Pages reached from the floating panel, not listed in the rail (Ask the filings: its history). */
export const FLOATING: Page[] = ['ask']
/** The number keys 1-7: the first page of each group (Summary, DCF valuation, Forecast, Risks, LBO, Results tracking, Documents). */
export const ANSWERS = RAIL.map(g => g[1][0][0])
/** Pages that show reported years only: the case and years controls do nothing there (dimmed, still focusable). */
export const REPORTED: Page[] = ['financials', 'risks', 'documents', 'ask', 'versions', 'peers', 'scorecard', 'events', 'segments', 'what-changed']

/** Statement sub-pages: url, tab label, the LAYOUT section it shows */
export const STATEMENTS = [
  ['profit-and-loss', 'P&L', 'PROFIT & LOSS'], ['balance-sheet', 'Balance sheet', 'BALANCE SHEET'],
  ['cash-flow', 'Cash flow', 'CASH FLOW'], ['ratios', 'Ratios', 'RATIOS'], ['quarters', 'Quarterly results', 'QUARTERS'],
] as const

/** Set once the first page of this load is placed: every later page (another company, Back, the list) moves focus
 * to its heading; the first one leaves focus where the browser put it. */
export const placed = { once: false }

/** A version id: a day, or a copy kept on a replace or restore at that day's time (server.MODEL_ID). */
export const VERSION = /^\d{4}-\d{2}-\d{2}(-\d{4})?$/

/** An old page (and its anchor) as the new page and anchor; a new page is itself. */
export function moved(page: string, anchor = ''): [Page, string] {
  switch (page as Page | OldPage) {
    case 'overview': return anchor === 'changed' ? ['tracking', ''] : ['summary', anchor]
    case 'fundamentals': case 'business': return ['financials', anchor]
    case 'value': return ['valuation', anchor]
    case 'priced-in': return ['reverse-dcf', anchor]
    case 'changes': return ['tracking', anchor]
    // the first valuation page held the reverse view (#hinges, #gap) and the peers (#peers) too
    case 'valuation': return anchor === 'hinges' || anchor === 'gap' ? ['reverse-dcf', ''] : anchor === 'peers' ? ['peers', ''] : ['valuation', anchor]
    case 'checks': return anchor === 'documents' ? ['documents', 'add'] : anchor === 'audit' || anchor.startsWith('src-') ? ['documents', anchor.startsWith('src-') ? 'reading' : anchor] : ['risks', anchor === 'flags' ? 'signs' : anchor]
    case 'forecast': return anchor === 'tracking' ? ['tracking', 'by-input'] : ['forecast', anchor]
  }
  return PAGES.some(p => p[0] === page) ? [page as Page, anchor] : ['summary', '']
}

export interface Route {
  slug: string | null; page: Page; sub: string; version: string | null; anchor: string; y: number | null
  top: 'home' | 'add' | 'portfolio' | 'funds' | 'screens' | 'indices' | 'ipos' | 'market' | 'economy' | 'compare' | 'search' | 'insiders' | 'look' | 'none' | null // a top-level page (no company), 'none' = no page at this address
}

/** The address as a route; an old address comes back with `redirect` set to its new one. */
export function readRoute(): Route & { redirect?: string } {
  const parts = location.pathname.split('/').filter(Boolean).map(decodeURIComponent)
  const q = new URLSearchParams(location.search)
  const v = q.get('v')
  const anchor = decodeURIComponent(location.hash.slice(1))
  const y = typeof history.state?.y === 'number' ? history.state.y : null
  const base = { slug: null, page: 'summary' as Page, sub: '', version: null, anchor, y }
  if (!parts.length) {
    if (q.has('upload')) return { ...base, top: 'add', anchor: 'upload', redirect: '/add#upload' }
    return { ...base, top: 'home' }
  }
  if (parts[0] === 'add' && parts.length === 1) return { ...base, top: 'add' }
  if (parts[0] === 'portfolio' && parts.length === 1) return { ...base, top: 'portfolio' }
  if (parts[0] === 'funds' && parts.length === 1) return { ...base, top: 'funds' }
  if (parts[0] === 'screens' && parts.length === 1) return { ...base, top: 'screens' }
  if (parts[0] === 'indices' && parts.length <= 2) return { ...base, top: 'indices', sub: parts[1] ?? '' } // sub: one index's name
  if (parts[0] === 'ipos' && parts.length === 1) return { ...base, top: 'ipos' }
  if (parts[0] === 'market' && parts.length === 1) return { ...base, top: 'market' }
  if (parts[0] === 'economy' && parts.length === 1) return { ...base, top: 'economy' }
  if (parts[0] === 'insiders' && parts.length === 1) return { ...base, top: 'insiders' }
  if (parts[0] === 'compare' && parts.length === 1) return { ...base, top: 'compare' } // the picks stay in ?c= (Compare.tsx)
  if (parts[0] === 'search' && parts.length === 1) return { ...base, top: 'search' }
  if (parts[0] === 'look' && parts.length === 2) return { ...base, top: 'look', sub: parts[1].toUpperCase() } // sub: the listing
  if (parts[0] !== 'c' || !parts[1]) return { ...base, top: 'none' }
  const [page, a] = moved(parts[2] ?? 'summary', anchor)
  const sub = page === 'statements' ? (STATEMENTS.some(s => s[0] === parts[3]) ? parts[3] : STATEMENTS[0][0]) : ''
  const version = v && VERSION.test(v) ? v : null
  const r: Route = { slug: parts[1], page, sub, version, anchor: a, y, top: null }
  const url = pathOf(r.slug!, page, sub, version, a)
  return url === location.pathname + location.search + location.hash ? r : { ...r, redirect: url }
}

/** A listing's Quick look (Look.tsx): an NSE symbol or a BSE scrip code; Yahoo's .NS, and .BO after a code, dropped. */
export const lookHref = (symbol: string) => `/look/${encodeURIComponent(symbol.toUpperCase().replace(/\.NS$|(?<=^\d{6})\.BO$/, ''))}`

export function pathOf(slug: string, page: Page | OldPage = 'summary', sub = '', version: string | null = null, anchor = '') {
  const [p, a] = moved(page, anchor)
  const s = p === 'statements' ? `/${sub || STATEMENTS[0][0]}` : ''
  return `/c/${encodeURIComponent(slug)}/${p}${s}${version ? `?v=${version}` : ''}${a ? `#${a}` : ''}`
}

/** Go to a URL inside the app: remembers where you were on this entry (Back returns there), then tells App. Each
 * entry with its own path or query gets its own visit key (state.k; a jump within the page keeps it): App opens a
 * library page afresh when it changes, so a page that keeps its filters in the query (?tag=) reads them again. */
let visits = 0
export function navigate(url: string, replace = false) {
  try { history.replaceState({ ...history.state, y: window.scrollY }, '') } catch { /* ignore */ }
  const u = new URL(url, location.href)
  const k = u.pathname + u.search === location.pathname + location.search ? history.state?.k : `${Date.now()}.${++visits}`
  if (replace) history.replaceState({ y: null, k }, '', url)
  else history.pushState({ y: null, k }, '', url)
  window.dispatchEvent(new Event('app:navigate'))
}

/** Same-origin <a> clicks become in-app navigation; ctrl/cmd/shift/middle click, target and download stay with the browser. */
export function onLinkClick(e: MouseEvent) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
  const a = (e.target as Element | null)?.closest?.('a')
  if (!a || !a.href || a.target || a.hasAttribute('download')) return
  const u = new URL(a.href)
  if (u.origin !== location.origin || u.pathname.startsWith('/api/')) return
  e.preventDefault()
  navigate(u.pathname + u.search + u.hash)
}

/** The open company's links: href('valuation', 'bridge') -> /c/tcs/valuation#bridge. Old page names still work (moved()). */
export type Href = (page: Page | OldPage, anchor?: string, sub?: string) => string
export const HrefCtx = createContext<Href>(() => '/')
export const useHref = () => useContext(HrefCtx)
