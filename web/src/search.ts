/** Keyword search over document pages, in the browser: the local app's rules (backend/ai.py terms, question_terms,
 * bm25, snippet; backend/search.py) for the shared site, which keeps documents in the browser (demo-documents.ts).
 * Ask the filings (one company) and Search filings (every company) both rank with bm25() here. */
import type { DocKind } from './lib'

// stop words out, a plural's s dropped, analyst synonyms added to a question (backend/ai.py _STOP, _ASK_STOP, SYNONYMS)
const STOP = new Set(('that this with from their them they have been will would which what when while there than into over under about more less also only just ' +
  'such some most much very each other ours year years how why the and for are was were has had does did its our you your any all can could should ' +
  "company companies management mention mentions mentioned what's give tell said says").split(' '))
const SYNONYMS: Record<string, string[]> = { headcount: ['employee'], workforce: ['employee'], staff: ['employee'], attrition: ['turnover'], tcv: ['deal', 'order'],
  capex: ['expenditure'], guidance: ['outlook'], sale: ['revenue'], topline: ['revenue'], debt: ['borrowing'], earning: ['profit'], pat: ['profit'] }
const keep = (w: string) => !STOP.has(w) && (w.length >= 3 || /^\d+$/.test(w))
const stem = (w: string) => (w.length > 4 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w)
/** A page's search terms, as backend/ai.py norm() and terms() read them; a joined word counts whole and as its parts
 * ("lithium-ion" is found by "lithium"). */
export const pageWords = (text: string) => (text.normalize('NFKC').toLowerCase().replace(/­/g, '').replace(/[–—−]/g, '-').match(/[a-z0-9]+(?:[&-][a-z0-9]+)*/g) ?? [])
  .flatMap(w => /[&-]/.test(w) ? [w, ...w.split(/[&-]/)] : [w]).filter(keep).map(stem)
/** A question's terms with the synonyms added, each once. */
export const terms = (text: string) => { const t = [...new Set(pageWords(text))]; return [...new Set([...t, ...t.flatMap(w => SYNONYMS[w] ?? [])])] }

/** A page as bm25() reads it: how many terms it holds and how often each one. */
export interface Counted { length: number; counts: Map<string, number> }
export function count(text: string): Counted {
  const words = pageWords(text), counts = new Map<string, number>()
  for (const w of words) counts.set(w, (counts.get(w) ?? 0) + 1)
  return { length: words.length, counts }
}
const K1 = 1.5, B = 0.75 // backend/ai.py BM25_K1, BM25_B
/** BM25: each page's score for the words (0: none of them on it). A page scores higher when it uses the words more,
 * rare words count more than common ones, and a long page doesn't win only by being long. */
export function bm25(pages: Counted[], words: string[]): number[] {
  const n = pages.length, avg = pages.reduce((s, p) => s + p.length, 0) / (n || 1) || 1
  const idf = words.map(w => { const df = pages.filter(p => p.counts.has(w)).length; return Math.log(1 + (n - df + 0.5) / (df + 0.5)) })
  return pages.map(p => words.reduce((s, w, i) => {
    const c = p.counts.get(w) ?? 0
    return s + (c ? idf[i] * c * (K1 + 1) / (c + K1 * (1 - B + B * p.length / avg)) : 0)
  }, 0))
}

/** The line of a page holding most of the words, with its neighbours, cut to `width` characters (backend/ai.py snippet). */
export function snippet(text: string, words: string[], width = 260) {
  const want = new Set(words), lines = text.split('\n').map(l => l.trim()).filter(Boolean)
  if (!lines.length) return ''
  let best = 0, most = -1
  lines.forEach((l, i) => { const n = new Set(pageWords(l).filter(w => want.has(w))).size; if (n > most) { most = n; best = i } })
  const s = lines.slice(Math.max(0, best - 1), best + 2).join(' ').split(/\s+/).join(' ')
  return s.length <= width ? s : s.slice(0, width).replace(/\s+\S*$/, '') + ' …'
}

/** The snippet in pieces, the words searched for marked (the page shows them in <mark>). Control characters a PDF's
 * text sometimes carries (a bell for a bullet) are dropped: they show as empty boxes. */
export function marks(text: string, words: string[]): { text: string; hit: boolean }[] {
  const want = new Set(words), out: { text: string; hit: boolean }[] = []
  for (const part of text.replace(/[\u0000-\u0008\u000B-\u001F\u007F]/g, '').split(/([A-Za-z0-9]+(?:[&-][A-Za-z0-9]+)*)/)) {
    if (!part) continue
    const hit = pageWords(part).some(w => want.has(w))
    if (out.length && out.at(-1)!.hit === hit) out.at(-1)!.text += part
    else out.push({ text: part, hit })
  }
  return out
}

/** One page found by Search filings, as the local app (backend/search.py) and the shared site's browser both send it. */
export interface SearchHit {
  slug: string; company: string; symbol?: string | null; report: string; file: string; year: string; kind: DocKind; date?: string | null
  page: number; score: number; all: boolean; snippet: string
}
export const PER_COMPANY = 3 // backend/search.py PER_COMPANY
/** A document searched in the browser: its company, and each page's text and counted terms. */
export interface SearchDoc { slug: string; company: string; symbol?: string | null; report: { id: string; file: string; year: string; kind?: DocKind; date?: string | null }; texts: string[]; pages: Counted[] }
/** backend/search.py search(), on documents in memory: pages using all the words first, then by score, at most
 * PER_COMPANY pages a company, companies in the order of their best page; matches and every count each company's
 * pages using any and all of the words. */
export function rank(docs: SearchDoc[], query: string) {
  const words = terms(query), all = [...new Set(pageWords(query))]
  const pages = docs.flatMap(d => d.pages.map((p, i) => ({ d, p, i })))
  const scores = bm25(pages.map(x => x.p), words)
  const ranked = pages.map((x, k) => ({ ...x, score: Math.round(scores[k] * 1000) / 1000, full: all.every(w => x.p.counts.has(w)) }))
    .filter(x => x.score > 0).sort((a, b) => +!a.full - +!b.full || b.score - a.score)
  const matches: Record<string, number> = {}, every: Record<string, number> = {}, hits: SearchHit[] = []
  for (const { d, i, score, full } of ranked) {
    matches[d.slug] = (matches[d.slug] ?? 0) + 1
    every[d.slug] = (every[d.slug] ?? 0) + +full
    if (matches[d.slug] <= PER_COMPANY) hits.push({ slug: d.slug, company: d.company, symbol: d.symbol ?? null, report: d.report.id, file: d.report.file,
      year: d.report.year, kind: d.report.kind ?? 'annual', date: d.report.date ?? null, page: i + 1, score, all: full, snippet: snippet(d.texts[i], words) })
  }
  const first = new Map<string, number>()
  for (const h of hits) if (!first.has(h.slug)) first.set(h.slug, first.size)
  return { terms: [...words].sort(), hits: [...hits].sort((a, b) => first.get(a.slug)! - first.get(b.slug)!), matches, every }
}

/** The pages an answer across companies reads: each company's best page in order, then each one's second, k in all
 * (backend/search.py picks). */
export function picks<T extends { slug: string }>(hits: T[], k = 4): T[] {
  const nth = new Map<string, number>()
  return hits.map((h, i) => { const n = (nth.get(h.slug) ?? -1) + 1; nth.set(h.slug, n); return { h, n, i } })
    .sort((a, b) => a.n - b.n || a.i - b.i).slice(0, k).map(x => x.h)
}
