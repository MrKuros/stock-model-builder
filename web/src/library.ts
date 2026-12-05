/** Organise the library: your tags and named lists of companies, Coverage's filters by tag, list, NSE index, NSE sector
 * and industry, its groups with subtotals, the address that keeps them, and Coverage as CSV. The tags and lists are kept
 * in models/tags.json on your computer (server.TagBook) and in this browser on the online app (demo-api.ts). Pure
 * functions only (tests/test_library.mjs). */
import type { ModelSummary } from './lib'
import { csv } from './csv'

/** tags: a company's folder name (its slug) -> your tags for it. lists: a list's name -> the companies in it. */
export interface TagBook { tags: Record<string, string[]>; lists: Record<string, string[]> }
export const NAME_MAX = 40
const TAGS_MAX = 20, LIST_MAX = 500, LISTS_MAX = 100
const SLUG = /^[a-z0-9-]{1,80}$/
export const slugOf = (id: string) => id.slice(0, id.indexOf('/'))
const trim = (s: unknown) => typeof s === 'string' ? s.trim() : ''
const byName = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: 'base' })

/** The book as the server keeps it (names trimmed and kept once, a company without tags left out), or null when it
 * breaks a rule: a bad company name, an empty or too-long name, or too many. */
export function cleanBook(x: unknown): TagBook | null {
  const o = x as Partial<Record<keyof TagBook, unknown>> | null
  if (!o || typeof o !== 'object' || Array.isArray(o)) return null
  const obj = (v: unknown) => v == null ? {} : typeof v === 'object' && !Array.isArray(v) ? v as Record<string, unknown> : null
  const t = obj(o.tags), l = obj(o.lists)
  if (!t || !l || Object.keys(t).length > 3000 || Object.keys(l).length > LISTS_MAX) return null
  const out: TagBook = { tags: {}, lists: {} }
  for (const [k, v] of Object.entries(t)) {
    if (!SLUG.test(k) || !Array.isArray(v) || v.length > TAGS_MAX) return null
    const ns = [...new Set(v.map(trim))]
    if (ns.some(n => !n || n.length > NAME_MAX)) return null
    if (ns.length) out.tags[k] = ns
  }
  for (const [k, v] of Object.entries(l)) {
    const n = trim(k)
    if (!n || n.length > NAME_MAX || !Array.isArray(v) || v.length > LIST_MAX || !v.every(s => typeof s === 'string' && SLUG.test(s))) return null
    out.lists[n] = [...new Set(v as string[])]
  }
  return out
}

/** Every tag in use, A to Z. */
export const allTags = (b: TagBook) => [...new Set(Object.values(b.tags).flat())].sort(byName)
export const listNames = (b: TagBook) => Object.keys(b.lists).sort(byName)

/** Add and remove tags on each company. A tag that differs from one in use only in capitals takes that one's spelling. */
export function retag(b: TagBook, slugs: string[], add: string[], remove: string[] = []): TagBook {
  const known = allTags(b)
  const spell = (t: string) => known.find(k => byName(k, t) === 0) ?? t
  const adds = add.map(trim).filter(Boolean).map(spell)
  const tags = { ...b.tags }
  for (const s of slugs) {
    const next = [...new Set([...(tags[s] ?? []).filter(t => !remove.includes(t)), ...adds])].slice(0, TAGS_MAX)
    if (next.length) tags[s] = next
    else delete tags[s]
  }
  return { ...b, tags }
}

/** Put companies in a list (made when it isn't there yet) or take them out. */
export function relist(b: TagBook, name: string, slugs: string[], on: boolean): TagBook {
  const n = trim(name), was = b.lists[n] ?? []
  const next = on ? [...new Set([...was, ...slugs])].slice(0, LIST_MAX) : was.filter(s => !slugs.includes(s))
  return { ...b, lists: { ...b.lists, [n]: next } }
}
export function dropList(b: TagBook, name: string): TagBook {
  const lists = { ...b.lists }
  delete lists[name]
  return { ...b, lists }
}

// ---------- what Coverage shows: filters, groups, the address ----------

export type GroupBy = 'none' | 'tag' | 'sector'
/** Coverage's choices kept in the address: ?tag=Core&index=Nifty+50&sector=…&group=sector. Empty means not filtered. */
export interface View { tag: string; list: string; index: string; sector: string; industry: string; group: GroupBy }
export const NO_TAG = 'No tag', NO_SECTOR = 'Sector not known'

export function readView(search: string): View {
  const q = new URLSearchParams(search), g = q.get('group')
  return { tag: q.get('tag') ?? '', list: q.get('list') ?? '', index: q.get('index') ?? '', sector: q.get('sector') ?? '', industry: q.get('industry') ?? '',
    group: g === 'tag' || g === 'sector' ? g : 'none' }
}
/** The view as the address's query ('' when nothing is chosen). Other parameters already there are kept. */
export function viewSearch(v: View, search = ''): string {
  const q = new URLSearchParams(search)
  for (const k of ['tag', 'list', 'index', 'sector', 'industry', 'group'] as const) {
    const x = v[k]
    if (x && x !== 'none') q.set(k, x)
    else q.delete(k)
  }
  const s = q.toString()
  return s ? `?${s}` : ''
}

/** The companies (slugs) with a tag, or in a list. */
export const tagged = (b: TagBook, tag: string) => new Set(Object.keys(b.tags).filter(s => b.tags[s].includes(tag)))
export const listed = (b: TagBook, list: string) => new Set(b.lists[list] ?? [])

/** A tag, list or index as one choice ('tag:Core', 'list:Q3 review', 'index:Nifty 50', '' for all), for a <select>. */
export const pickOf = (v: { tag: string; list: string; index?: string }) => v.tag ? `tag:${v.tag}` : v.list ? `list:${v.list}` : v.index ? `index:${v.index}` : ''
export const pickTo = (s: string) => {
  const at = (p: string) => s.startsWith(p) ? s.slice(p.length) : ''
  return { tag: at('tag:'), list: at('list:'), index: at('index:') }
}

/** The indices whose companies NSE publishes (backend/indices.py LISTS, in its order; tests/test_library.mjs checks). */
export const INDICES = ['Nifty 50', 'Nifty Next 50', 'Nifty 100', 'Nifty 200', 'Nifty 500', 'Nifty Midcap 50', 'Nifty Midcap 100',
  'Nifty Midcap 150', 'Nifty Smallcap 50', 'Nifty Smallcap 100', 'Nifty Smallcap 250', 'Nifty Microcap 250', 'Nifty LargeMidcap 250',
  'Nifty MidSmallcap 400', 'Nifty Total Market', 'Nifty Auto', 'Nifty Bank', 'Nifty Private Bank', 'Nifty PSU Bank', 'Nifty Financial Services',
  'Nifty Financial Services 25/50', 'Nifty Financial Services Ex-Bank', 'Nifty IT', 'Nifty FMCG', 'Nifty Pharma', 'Nifty Healthcare Index',
  'Nifty Metal', 'Nifty Realty', 'Nifty Energy', 'Nifty Oil & Gas', 'Nifty Media', 'Nifty Consumer Durables', 'Nifty Infrastructure',
  'Nifty Commodities', 'Nifty India Consumption', 'Nifty PSE', 'Nifty CPSE', 'Nifty MNC', 'Nifty India Defence']
/** NSE symbol -> the indices it is in, as /api/indices/members sends it. */
export type Members = Record<string, string[]>
/** A library row's NSE symbol: the one it was added by, else its Yahoo ticker's (TCS.NS); a BSE code is no NSE symbol. */
export const nseSymbol = (m: Pick<ModelSummary, 'symbol' | 'ticker'>) =>
  m.symbol && !/^\d+$/.test(m.symbol) ? m.symbol.toUpperCase() : m.ticker?.toUpperCase().endsWith('.NS') ? m.ticker.slice(0, -3).toUpperCase() : null
/** The companies (slugs) NSE lists in an index today. A company without an NSE symbol is in none. */
export const inIndex = (m: Members, index: string, rows: ModelSummary[]) =>
  new Set(rows.filter(r => m[nseSymbol(r) ?? '']?.includes(index)).map(r => slugOf(r.id)))

/** NSE's sector and industry for a company, as the library row has them. */
const sectorOf = (m: ModelSummary) => m.sector?.trim() || ''
const industryOf = (m: ModelSummary) => m.industry?.trim() || ''

/** Sectors in the library, A to Z, each with its industries; industries of companies without a known sector last. */
export function sectors(rows: ModelSummary[]): [string, string[]][] {
  const m = new Map<string, Set<string>>()
  for (const r of rows) {
    const s = sectorOf(r) || NO_SECTOR, i = industryOf(r)
    if (!sectorOf(r) && !i) continue
    if (!m.has(s)) m.set(s, new Set())
    if (i) m.get(s)!.add(i)
  }
  return [...m].sort(([a], [b]) => a === NO_SECTOR ? 1 : b === NO_SECTOR ? -1 : byName(a, b)).map(([s, is]) => [s, [...is].sort(byName)])
}

/** The rows the view lets through. Before the book (or the index members) has loaded (null), tags and lists (or the
 * index) don't filter. */
export function filterRows(rows: ModelSummary[], b: TagBook | null, v: View, m: Members | null = null): ModelSummary[] {
  const t = b && v.tag ? tagged(b, v.tag) : null, l = b && v.list ? listed(b, v.list) : null, x = m && v.index ? inIndex(m, v.index, rows) : null
  return rows.filter(r => (!t || t.has(slugOf(r.id))) && (!l || l.has(slugOf(r.id))) && (!x || x.has(slugOf(r.id)))
    && (!v.sector || sectorOf(r) === v.sector) && (!v.industry || industryOf(r) === v.industry))
}

/** Upside to the base fair value: base FV over CMP, less one (0.2 = 20%). */
export const upsideOf = (m: ModelSummary) => m.price && m.price > 0 && m.values?.base != null && m.values.base > 0 ? m.values.base / m.price - 1 : null
export function median(xs: number[]): number | null {
  if (!xs.length) return null
  const s = [...xs].sort((a, b) => a - b), h = s.length >> 1
  return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2
}

/** A group on Coverage with its subtotals: how many companies, their median upside (those with a fair value and CMP),
 * and their red flags, in all and how many companies have any. */
export interface Group { name: string; rows: ModelSummary[]; upside: number | null; flags: number; flagged: number }

/** Rows in groups, each keeping the order it was given. By tag, a company with two tags is in both groups, and one
 * with none in "No tag"; by sector, one without a known sector in "Sector not known". Groups A to Z, those two last.
 * 'none' is one group named ''. */
export function groupRows(rows: ModelSummary[], b: TagBook | null, by: GroupBy): Group[] {
  const keys = (r: ModelSummary): string[] => by === 'none' ? [''] : by === 'sector' ? [sectorOf(r) || NO_SECTOR]
    : (b?.tags[slugOf(r.id)] ?? []).length ? b!.tags[slugOf(r.id)] : [NO_TAG]
  const m = new Map<string, ModelSummary[]>()
  for (const r of rows) for (const k of keys(r)) m.set(k, [...(m.get(k) ?? []), r])
  const last = (k: string) => k === NO_TAG || k === NO_SECTOR
  return [...m].sort(([a], [c]) => last(a) !== last(c) ? (last(a) ? 1 : -1) : byName(a, c)).map(([name, rs]) => ({
    name, rows: rs, upside: median(rs.map(upsideOf).filter((x): x is number => x != null)),
    flags: rs.reduce((n, r) => n + (r.flags ?? 0), 0), flagged: rs.filter(r => (r.flags ?? 0) > 0).length,
  }))
}

/** Coverage as shown, for Excel: one row per company (per group, when grouped, so a company with two tags is in two),
 * in the order on screen. Rupees a share; upside in percent. */
export function coverageCsv(groups: Group[], b: TagBook | null, by: GroupBy): string {
  const head = ['Company', 'NSE symbol', 'Sector', 'Industry', 'Tags', 'Lists', 'CMP (Rs)', 'Bear FV (Rs)', 'Base FV (Rs)', 'Bull FV (Rs)',
    'Upside to base FV (%)', 'Red flags', 'Results to', 'Reviewed on']
  const r2 = (x: number | null | undefined) => x == null || !Number.isFinite(x) ? null : Math.round(x * 100) / 100
  const lists = (s: string) => b ? listNames(b).filter(n => b.lists[n].includes(s)).join('; ') : ''
  const line = (m: ModelSummary) => {
    const s = slugOf(m.id), up = upsideOf(m)
    return [m.company, m.symbol ?? m.ticker ?? '', sectorOf(m), industryOf(m), (b?.tags[s] ?? []).join('; '), lists(s),
      r2(m.price), r2(m.values?.bear), r2(m.values?.base), r2(m.values?.bull), up == null ? null : Math.round(up * 1000) / 10,
      m.flags ?? null, m.results_to?.slice(0, 10) ?? '', m.reviewed_at?.slice(0, 10) ?? '']
  }
  const grouped = by !== 'none'
  return csv([grouped ? [by === 'tag' ? 'Tag' : 'Sector', ...head] : head,
    ...groups.flatMap(g => g.rows.map(m => grouped ? [g.name, ...line(m)] : line(m)))])
}
