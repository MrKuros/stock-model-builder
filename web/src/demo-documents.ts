import type { Report } from './lib'
import { needsScanRecognition, readingQuality } from './pdf-financials'
import { bm25, count, pageWords, picks, rank, snippet, terms, type Counted, type SearchDoc } from './search'

type StoredReport = { id: string; file: string; pages: string[]; layoutVersion?: number; ocrPages?: number[]; lowConfidencePages?: number[]; unreadablePages?: number[]; skippedScanPages?: number[] }
// Bump when page reading changes, so cached text from an older reader is read again.
const LAYOUT_VERSION = 4
const response = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } })
let database: Promise<IDBDatabase> | null = null
function db() {
  database ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('stock-model-browser-documents-v1', 1)
    request.onupgradeneeded = () => { request.result.createObjectStore('reports', { keyPath: 'id' }); request.result.createObjectStore('answers') }
    request.onsuccess = () => {
      // Cleared site data or eviction closes the connection; reopen on next use instead of failing until reload.
      request.result.onclose = request.result.onversionchange = () => { request.result.close(); database = null }
      resolve(request.result)
    }
    request.onerror = () => { database = null; reject(new Error('Browser document storage is unavailable. Enable site storage and try again.')) }
  })
  return database
}
async function read<T>(store: string, key: string): Promise<T | undefined> {
  const database = await db()
  return new Promise((resolve, reject) => {
    const request = database.transaction(store).objectStore(store).get(key)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(new Error('Could not read this browser’s document library.'))
  })
}
async function put(store: string, value: unknown, key?: string) {
  const database = await db()
  return new Promise<void>((resolve, reject) => {
    const tx = database.transaction(store, 'readwrite')
    if (key == null) tx.objectStore(store).put(value)
    else tx.objectStore(store).put(value, key)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(new Error('Could not save the document in this browser. Check available site storage.'))
    tx.onabort = () => reject(new Error('Document storage was interrupted. Try again.'))
  })
}

const visible = (text: string) => text.replace(/\s/g, '').length
const noisy = (text: string) => visible(text) >= 80 && needsScanRecognition(text)
const STATEMENT_WORDS = /balance sheet|profit (and|&) loss|cash flows?|financial position|statement of|income statement|total assets|revenue from operations/i
type PDFModule = typeof import('pdfjs-dist/legacy/build/pdf.mjs')
type PDFPage = Awaited<ReturnType<Awaited<ReturnType<PDFModule['getDocument']>['promise']>['getPage']>>

type Cell = { x: number; y: number; end: number; size: number; text: string }
/** Cells -> text rows by the printed gap: split glyphs rejoin, words get one space, table columns three. */
function rows(cells: Cell[]) {
  const lines: { y: number; cells: Cell[] }[] = []
  for (const c of cells) {
    let line = lines.find(l => Math.abs(l.y - c.y) < 2)
    if (!line) { line = { y: c.y, cells: [] }; lines.push(line) }
    line.cells.push(c)
  }
  return lines.sort((a, b) => b.y - a.y).map(l => l.cells.sort((a, b) => a.x - b.x).map((c, i, row) => {
    if (!i) return c.text
    const gap = c.x - row[i - 1].end, size = Math.max(c.size, row[i - 1].size)
    return (row[i - 1].end <= row[i - 1].x || gap > size * 1.2 ? '   ' : gap > size * .12 ? ' ' : '') + c.text
  }).join('')).join('\n')
}
/** Two portrait pages printed side by side on one landscape sheet (some annual reports): an empty
 * gutter near the middle with text on both sides. Its x, so each half reads as its own page; else null. */
export function spreadGutter(cells: { x: number; y: number; end: number; text: string }[], left: number, width: number): number | null {
  const [from, to] = [left + width * .4, left + width * .6]
  const spans = cells.filter(c => c.end > from && c.x < to).map(c => [Math.max(c.x, from), Math.min(c.end, to)]).sort((a, b) => a[0] - b[0])
  let best: [number, number] = [0, 0], at = from
  for (const [a, b] of [...spans, [to, to]]) { if (a - at > best[1] - best[0]) best = [at, a]; at = Math.max(at, b) }
  if (best[1] - best[0] < width * .01) return null
  const mid = (best[0] + best[1]) / 2, chars = (side: boolean) => cells.filter(c => (c.x < mid) === side).reduce((n, c) => n + c.text.length, 0)
  const all = chars(true) + chars(false)
  if (!all || Math.min(chars(true), chars(false)) < all * .25) return null
  // A second page has its own rows: lines starting with words near its left edge. One wide table split between
  // two amount columns has only numbers there.
  const rowStarts = new Map<number, { x: number; text: string }>()
  for (const c of cells) if (c.x >= mid) { const y = Math.round(c.y), first = rowStarts.get(y); if (!first || c.x < first.x) rowStarts.set(y, c) }
  const labelled = [...rowStarts.values()].filter(c => c.x < mid + width * .15 && /[A-Za-z]{3}/.test(c.text)).length
  return labelled >= 5 ? mid : null
}
/** Largest share of the page covered by one image, following the drawing transforms. */
async function imageCoverage(page: PDFPage, { OPS, Util }: PDFModule) {
  const { fnArray, argsArray } = await page.getOperatorList()
  const [x0, y0, x1, y1] = page.view, area = Math.abs((x1 - x0) * (y1 - y0)) || 1
  const images = new Set<number>([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageMaskXObject, OPS.paintImageXObjectRepeat])
  const stack: number[][] = []
  let ctm = [1, 0, 0, 1, 0, 0], best = 0
  fnArray.forEach((fn, i) => {
    const args = argsArray[i]
    if (fn === OPS.save) stack.push(ctm)
    else if (fn === OPS.restore) ctm = stack.pop() ?? ctm
    else if (fn === OPS.transform) ctm = Util.transform(ctm, args)
    else if (fn === OPS.paintFormXObjectBegin) { stack.push(ctm); if (Array.isArray(args?.[0])) ctm = Util.transform(ctm, args[0]) }
    else if (fn === OPS.paintFormXObjectEnd) ctm = stack.pop() ?? ctm
    else if (images.has(fn)) best = Math.max(best, Math.abs(ctm[0] * ctm[3] - ctm[1] * ctm[2]) / area)
  })
  return Math.min(best, 1)
}

async function upload(form: FormData, progress?: (message: string) => void, signal?: AbortSignal) {
  signal?.throwIfAborted()
  const file = form.get('file')
  if (!(file instanceof File) || !file.name.toLowerCase().endsWith('.pdf')) return response({ detail: 'Choose a PDF annual report, transcript or presentation.' }, 422)
  if (file.size > 60 * 1024 * 1024) return response({ detail: 'Choose a PDF under 60 MB.' }, 413)
  const year = String(form.get('year') ?? ''), kind = String(form.get('kind') ?? 'annual')
  if (!['annual', 'transcript', 'presentation'].includes(kind) || !year || year.length > 20) return response({ detail: 'Choose the document type and financial year.' }, 422)
  const data = await file.arrayBuffer()
  const hash = await crypto.subtle.digest('SHA-1', data)
  const id = Array.from(new Uint8Array(hash)).map(n => n.toString(16).padStart(2, '0')).join('').slice(0, 12)
  let existing = await read<StoredReport>('reports', id)
  // Text read while the scan reader was unavailable is incomplete: read it again.
  if (existing?.layoutVersion !== LAYOUT_VERSION || existing.skippedScanPages?.length) {
    // Legacy build: the modern one needs very recent browser APIs (Map.getOrInsertComputed,
    // Math.sumPrecise) and fails only on PDFs whose fonts/structure reach those paths.
    const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs')
    const { default: worker } = await import('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url')
    pdfjs.GlobalWorkerOptions.workerSrc = worker
    const assets = new URL('/pdfjs/', location.origin).href
    const task = pdfjs.getDocument({ data: new Uint8Array(data), useSystemFonts: true, cMapUrl: `${assets}cmaps/`, cMapPacked: true,
      standardFontDataUrl: `${assets}standard_fonts/`, wasmUrl: `${assets}wasm/`, iccUrl: `${assets}iccs/` })
    let ocr: Awaited<ReturnType<typeof import('./pdf-ocr').createPDFReader>> | undefined
    let ocrUnavailable = false
    const abort = () => { void task.destroy() }
    signal?.addEventListener('abort', abort, { once: true })
    try {
      const pdf = await task.promise
      if (pdf.numPages > 1000) return response({ detail: 'This report has more than 1,000 pages. Split it into smaller PDFs.' }, 413)
      const pages: string[] = []
      let chars = 0
      let turnProbes = 0, turnMisses = 0, lastTurn = 0
      const ocrPages: number[] = [], lowConfidencePages: number[] = [], unreadablePages: number[] = [], skippedScanPages: number[] = []
      for (let n = 1; n <= pdf.numPages; n++) {
        signal?.throwIfAborted()
        progress?.(`Reading ${file.name} · page ${n} of ${pdf.numPages}`)
        let text = '', failed = false, page: Awaited<ReturnType<typeof pdf.getPage>> | undefined
        try {
          page = await pdf.getPage(n)
          const content = await page.getTextContent()
          // Rows follow the page's dominant text direction, so landscape tables drawn
          // rotated (and pages turned with /Rotate) still read as rows.
          // Control characters (some fonts emit \u0007 between words) would read as garbage.
          const items = (content.items.filter(item => 'str' in item) as { str: string; transform: number[]; width: number }[])
            .map(item => ({ ...item, str: item.str.replace(/[\u0000-\u001F]/g, ' ') })).filter(item => item.str.trim())
          const weight = [0, 0, 0, 0]
          for (const item of items) weight[Math.round(Math.atan2(item.transform[1], item.transform[0]) / (Math.PI / 2)) & 3] += item.str.length
          const turn = weight.indexOf(Math.max(...weight))
          const cells = items.map(item => {
            const [px, py] = [item.transform[4], item.transform[5]]
            const [x, y] = [[px, py], [py, -px], [-px, -py], [-py, px]][turn]
            return { x, y, end: x + (item.width || 0), size: Math.hypot(item.transform[0], item.transform[1]) || 10, text: item.str }
          })
          const [width, height] = [page.view[2] - page.view[0], page.view[3] - page.view[1]]
          const gutter = turn === 0 && width > height * 1.2 ? spreadGutter(cells, page.view[0], width) : null
          text = (gutter == null ? [cells] : [cells.filter(c => c.x < gutter), cells.filter(c => c.x >= gutter)]).map(rows).join('\n\f\n').trim()
        } catch (error) { if (signal?.aborted) throw error; failed = true }
        // Scans, header-only pages and fonts without a Unicode map need raster reading; so does a
        // statement printed as an image under a searchable header or footer.
        const sparse = needsScanRecognition(text)
        let coverage: number | undefined
        const covered = async () => coverage ??= page ? await imageCoverage(page, pdfjs).catch(() => 0) : 0
        const imageTable = !sparse && !!page && visible(text) < 600 && STATEMENT_WORDS.test(text) && await covered() >= .35
        // A full-page scan that carries the scanner's own OCR text ("Statcmcnt", "Mrrch 3L"): exchange
        // filings are often signed scans. Re-read figure-heavy pages and keep whichever text reads better.
        const scannerText = !sparse && !imageTable && !!page && (text.match(/\d[\d,]*\.\d+|\d{1,3}(?:,\d{2,3})+/g) ?? []).length >= 20 && await covered() >= .8
        if (page && !ocrUnavailable && (sparse || imageTable || scannerText)) {
          try {
            ocr ??= await (await import('./pdf-ocr')).createPDFReader(progress, signal)
            let scanned = await ocr.read(page, n)
            // A sideways or upside-down scan reads as noise: try the other orientations. Photo pages also
            // read as noise, so stop probing after a few pages where turning never helped.
            if (!text.trim() && turnProbes < 60 && (turnMisses < 4 || lastTurn) && visible(scanned.text) >= 20 && (scanned.confidence < 70 || noisy(scanned.text))) {
              let found = 0
              for (const turn of [lastTurn, 90, 270, 180].filter((t, i, all) => t && all.indexOf(t) === i)) {
                turnProbes++
                const turned = await ocr.read(page, n, turn)
                if (!noisy(turned.text) && turned.confidence > scanned.confidence + 15) { scanned = turned; found = turn }
                if (scanned.confidence >= 75) break
              }
              if (found) lastTurn = found; else turnMisses++
            }
            // Keep OCR only when it reads as text (photos produce symbol noise); a garbled text layer is always replaced.
            const garbled = sparse && visible(text) >= 80
            // A short real caption beats low-confidence OCR of the photo around it.
            const weak = !garbled && !scannerText && text.trim() !== '' && scanned.confidence < 60
            const better = garbled || (scannerText ? readingQuality(scanned.text) >= readingQuality(text) - .05
              : imageTable ? visible(scanned.text) > visible(text) * 1.5 : scanned.text.length > text.length)
            if (!noisy(scanned.text) && !weak && better) {
              text = scanned.text; ocrPages.push(n)
              if (scanned.confidence < 85) lowConfidencePages.push(n)
            }
          } catch (error) {
            if (signal?.aborted) throw error
            if (!ocr) ocrUnavailable = true // engine failed to load; keep the text layer for the remaining pages
          }
        }
        if (page && ocrUnavailable && needsScanRecognition(text)) skippedScanPages.push(n)
        // Picture and blank pages are normal; flag only failed pages and text that stayed garbled.
        if (failed && !ocrPages.includes(n) || text.replace(/\s/g, '').length >= 80 && needsScanRecognition(text)) unreadablePages.push(n)
        chars += text.length
        if (chars > 4_000_000) return response({ detail: 'This PDF contains too much text. Split it into smaller documents.' }, 413)
        pages.push(text)
        page?.cleanup()
      }
      if (chars < 20) return response({ detail: ocrUnavailable ? 'This PDF has no searchable text and the scan reader could not start in this browser. Try a current Chrome, Edge, Firefox or Safari, or a searchable PDF export.' : 'No readable text was found after scan recognition. Try a clearer, upright scan or a searchable PDF export.' }, 422)
      existing = { id, file: file.name.slice(0, 200), pages, layoutVersion: LAYOUT_VERSION, ocrPages, lowConfidencePages, unreadablePages, skippedScanPages }
      await put('reports', existing)
      counted.delete(id)
    } catch (error) {
      if (signal?.aborted) throw error
      const name = (error as Error)?.name ?? '', message = (error as Error)?.message ?? ''
      if (name === 'PasswordException' || /password/i.test(message)) return response({ detail: 'This PDF is password protected. Save an unlocked copy and upload it again.' }, 422)
      if (name === 'InvalidPDFException' || /invalid pdf|pdf structure|missing pdf/i.test(message)) return response({ detail: 'This file is damaged or is not a valid PDF. Download it again, or re-save it with a PDF viewer’s “Print to PDF”.' }, 422)
      if (/storage|indexeddb|quota/i.test(message)) throw error
      return response({ detail: `This PDF could not be read${message ? ` (${message.slice(0, 160)})` : ''}. Re-save it with a PDF viewer’s “Print to PDF” and try again.` }, 422)
    } finally { signal?.removeEventListener('abort', abort); await ocr?.destroy().catch(() => {}); await task.destroy() }
  }
  return response({ id, file: existing.file, year, kind, pages: existing.pages.length, ocrPages: existing.ocrPages ?? [], lowConfidencePages: existing.lowConfidencePages ?? [], unreadablePages: existing.unreadablePages ?? [], skippedScanPages: existing.skippedScanPages ?? [] })
}

type Body = { reports?: Report[]; question?: string; search_only?: boolean; slug?: string; company?: { name?: string }; filings?: unknown[]; notes?: Record<string, unknown> }
// ponytail: the page text one AI answer reads (demo_server.ASK_CHARS), split evenly over the best pages and centred
// on the first matching word; a question needing more of a page is asked narrower.
const ASK_CHARS = 12_000, ASK_AI_PAGES = 4 // backend/ai.py ASK_CHARS, ASK_AI_PAGES
/** backend/ai.py window(): spaces collapsed, then the run of whole lines holding most of the question's terms. */
function window(raw: string, q: string[], share: number) {
  const text = raw.replace(/[ \t]+/g, ' ')
  if (text.length <= share) return text
  const want = new Set(q), lines = text.split(/(?<=\n)/)
  const hits = lines.map(l => pageWords(l).filter(w => want.has(w)).length)
  let best = -1, at = 0, i = 0, size = 0, score = 0
  lines.forEach((l, j) => {
    size += l.length; score += hits[j]
    while (size > share && i < j) { size -= lines[i].length; score -= hits[i]; i++ }
    if (score > best) { best = score; at = i }
  })
  let out = ''
  for (const l of lines.slice(at)) { if (out.length + l.length > share) break; out += l }
  return out || text.slice(0, share)
}
async function search(body: Body, fallbackFetch?: typeof fetch, signal?: AbortSignal | null) {
  const words = terms(body.question ?? '')
  if (!words.length) return response({ hits: [], answer: null, missing: [], message: 'Enter a few specific words to search, such as capex, guidance or operating margin.' })
  const all: ({ report: Report; text: string; page: number } & Counted)[] = [], missing: string[] = []
  for (const report of body.reports ?? []) {
    const stored = await read<StoredReport>('reports', report.id)
    if (!stored) { missing.push(report.file); continue }
    stored.pages.forEach((text, i) => all.push({ report, text, page: i + 1, ...count(text) }))
  }
  // the model's own statements are always a source: the API writes them as pages, kept here like an attached PDF's
  if (fallbackFetch && body.company) {
    try {
      const r = await fallbackFetch('/api/ask/statements', { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
        body: JSON.stringify({ company: body.company, filings: body.filings ?? [], notes: body.notes ?? {} }) })
      if (r.ok) {
        const st = await r.json() as { report: Report; pages: string[] }
        await put('reports', { id: st.report.id, file: st.report.file, pages: st.pages, layoutVersion: LAYOUT_VERSION } satisfies StoredReport)
        st.pages.forEach((text, i) => all.push({ report: st.report, text, page: i + 1, ...count(text) }))
      }
    } catch (error) { if ((error as Error).name === 'AbortError') throw error } // documents alone still answer
  }
  const scores = bm25(all, words)
  const ranked = all.map((p, i) => ({ p, score: scores[i] })).filter(h => h.score > 0).sort((a, b) => b.score - a.score).slice(0, 6)
  const hits = ranked.map(({ p, score }) => ({ report: p.report.id, file: p.report.file, year: p.report.year, kind: p.report.kind ?? 'annual',
    date: p.report.date ?? null, page: p.page, score, snippet: snippet(p.text, words) }))
  const pagesOnly = 'Matching source pages, ranked by keyword relevance. Open a page to read the original text.'
  if (!hits.length) return response({ hits, answer: null, missing, message: 'No source pages use those words. Try a different term.' })
  if (body.search_only || !fallbackFetch || !body.slug) return response({ hits, answer: null, missing, message: pagesOnly })
  // AI answer: the best pages' text goes to the stateless API, which answers from it only and checks every quote
  // and number by rules; the answer is kept in this browser like the page text.
  const got = await answer(fallbackFetch, signal, { question: body.question, company: (body.company?.name ?? 'the company').slice(0, 200) },
    ranked.slice(0, ASK_AI_PAGES).map(({ p }) => ({ report: p.report, page: p.page, text: p.text })), words)
  if (got.value) {
    const saved = await read<{ id: string }[]>('answers', body.slug) ?? []
    await put('answers', [got.value, ...saved.filter(a => a.id !== got.value!.id)].slice(0, 200), body.slug)
    return response({ hits, answer: got.value, missing, message: '' })
  }
  return response({ hits, answer: null, missing, message: `No AI answer this time: ${got.why} ${pagesOnly}` })
}

/** The best pages (each cut to its share of ASK_CHARS by window()) sent to the site's stateless answer API
 * (demo_server ask_answer): the answer, or why there is none. */
async function answer(fallbackFetch: typeof fetch, signal: AbortSignal | null | undefined, ask: Record<string, unknown>,
  best: { report: Report & { company?: string }; page: number; text: string }[], words: string[]): Promise<{ value?: { id: string }; why: string }> {
  const share = Math.floor(ASK_CHARS / best.length)
  const pages = best.map(b => ({ report: b.report.id, page: b.page, text: window(b.text, words, share) }))
  const reports = [...new Map(best.map(b => [b.report.id, b.report])).values()]
  let why = 'the AI service did not respond.'
  try {
    const result = await fallbackFetch('/api/ask/answer', { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
      body: JSON.stringify({ ...ask, reports, pages }) })
    const value = await result.json().catch(() => null)
    if (result.ok && value?.id) return { value, why }
    if (typeof value?.detail === 'string') why = value.detail
  } catch (error) { if ((error as Error).name === 'AbortError') throw error }
  return { why }
}

/** Search filings on the shared site: every company in this browser's library, its documents' pages counted once
 * while the tab is open (backend/search.py keeps them in memory the same way), ranked by search.ts rank(). */
const counted = new Map<string, { texts: string[]; pages: Counted[] }>()
export interface LibraryCompany { slug: string; company: string; symbol?: string | null; reports: Report[] }
type SearchBody = { query?: string; kind?: string | null; year?: string | null; slugs?: string[] | null; answer?: boolean }
export async function searchLibrary(body: SearchBody, library: LibraryCompany[], fallbackFetch?: typeof fetch, signal?: AbortSignal | null) {
  const t0 = performance.now(), query = (body.query ?? '').split(/\s+/).filter(Boolean).join(' ')
  const cos = library.map(c => ({ ...c, reports: c.reports.filter(r => ['annual', 'transcript', 'presentation'].includes(r.kind ?? 'annual')) }))
  const documents = Object.fromEntries(cos.map(c => [c.slug, c.reports.length]))
  const years = [...new Set(cos.flatMap(c => c.reports.map(r => r.year)))].sort().reverse()
  const docs: SearchDoc[] = [], missing: string[] = [], searched = new Set<string>()
  let n = 0, pages = 0
  for (const c of cos) {
    if (body.slugs && !body.slugs.includes(c.slug)) continue
    for (const report of c.reports) {
      if (body.kind && (report.kind ?? 'annual') !== body.kind || body.year && report.year !== body.year) continue
      if (query) {
        let got = counted.get(report.id)
        if (!got) {
          const stored = await read<StoredReport>('reports', report.id)
          if (!stored) { missing.push(`${c.company}: ${report.file}`); continue }
          got = { texts: stored.pages, pages: stored.pages.map(count) }
          counted.set(report.id, got)
        }
        docs.push({ slug: c.slug, company: c.company, symbol: c.symbol, report, ...got })
      }
      n++; pages += report.pages; searched.add(c.slug)
    }
  }
  const found = query ? rank(docs, query) : { terms: [], hits: [], matches: {}, every: {} }
  let answered: { id: string } | null = null, message = ''
  if (query && body.answer && found.hits.length) {
    if (!fallbackFetch) message = 'AI answers are unavailable here, so these are the pages that use your words.'
    else {
      const text = (h: typeof found.hits[number]) => counted.get(h.report)!.texts[h.page - 1]
      const report = (h: typeof found.hits[number]) => ({ ...cos.find(c => c.slug === h.slug)!.reports.find(r => r.id === h.report)!, company: h.company })
      const got = await answer(fallbackFetch, signal, { question: query, company: 'the companies in this browser', across: true },
        picks(found.hits).map(h => ({ report: report(h), page: h.page, text: text(h) })), terms(query))
      if (got.value) answered = got.value
      else message = `No AI answer this time: ${got.why}`
    }
  }
  return response({ query, ...found, documents, years, searched: { companies: searched.size, documents: n, pages }, missing, answer: answered, message,
    ms: Math.round(performance.now() - t0) })
}

/** What changed: both documents' page text from this browser, gzipped, to the stateless API, which compares them by
 * rules and keeps nothing. */
async function compareDocuments(body: { old?: Report; new?: Report; company?: string; summary?: boolean }, fallbackFetch: typeof fetch, signal?: AbortSignal | null) {
  const form = new FormData()
  for (const side of ['old', 'new'] as const) {
    const ref = body[side], stored = ref && await read<StoredReport>('reports', ref.id)
    if (!ref || !stored) return response({ detail: `${ref?.file ?? 'A document'} is not stored in this browser. Attach it again.` }, 404)
    const gz = await new Response(new Blob([JSON.stringify(stored.pages)]).stream().pipeThrough(new CompressionStream('gzip'))).blob()
    form.append(side, JSON.stringify(ref))
    form.append(`${side}_text`, gz, `${side}.json.gz`)
  }
  form.append('company', (body.company || 'the company').slice(0, 200))
  form.append('summary', body.summary ? 'true' : 'false')
  let size = 0
  form.forEach(v => { size += typeof v === 'string' ? v.length : v.size })
  if (size > 4_000_000) return response({ detail: 'These two documents are too large to compare on the shared site. Use the app on your computer.' }, 413)
  return fallbackFetch('/api/changes/files', { method: 'POST', body: form, signal })
}

/** Only document-specific endpoints; all other requests remain with the browser library/API adapter. */
export async function handleDemoDocumentRequest(url: URL, init: RequestInit, fallbackFetch?: typeof fetch): Promise<Response | null> {
  const path = url.pathname, method = (init.method ?? 'GET').toUpperCase()
  if (path === '/api/report' && method === 'POST') {
    const form = init.body instanceof FormData ? init.body : await new Response(init.body, { headers: init.headers }).formData()
    return upload(form)
  }
  const page = /^\/api\/reports\/([a-f0-9]{12})\/(\d+)$/.exec(path)
  if (page) {
    const report = await read<StoredReport>('reports', page[1]), index = +page[2] - 1
    if (!report || index < 0 || index >= report.pages.length) return response({ detail: 'That page is not stored in this browser. Attach the report again.' }, 404)
    return response({ file: report.file, text: report.pages[index], page: index + 1, pages: report.pages.length })
  }
  if (path === '/api/ask' && method === 'POST') return search(await jsonBody(init), fallbackFetch, init.signal)
  if (path === '/api/changes' && method === 'POST' && fallbackFetch) return compareDocuments(await jsonBody(init), fallbackFetch, init.signal)
  const answers = /^\/api\/answers\/([^/]+)(?:\/([^/]+))?$/.exec(path)
  if (answers) {
    const saved = await read<{ id: string }[]>('answers', answers[1]) ?? []
    if (method === 'DELETE') { await put('answers', saved.filter(a => a.id !== answers[2]), answers[1]); return response({ ok: true }) }
    return response({ answers: saved })
  }
  if (['/api/guidance/check', '/api/assumptions/check', '/api/notes/plan', '/api/notes/approve', '/api/notes/asset_quality'].includes(path) && method === 'POST' && fallbackFetch) {
    const body = await jsonBody(init)
    const page_text: Record<string, string[]> = {}
    const reports: Report[] = body.reports ?? (body.report ? [body.report] : [])
    for (const ref of reports) {
      const report = await read<StoredReport>('reports', ref.id)
      if (!report) continue
      if (path === '/api/guidance/check') {
        const pages = Array(report.pages.length).fill('')
        const n = Number(body.item?.page) - 1
        if (report.id === body.item?.report && n >= 0 && n < pages.length) pages[n] = report.pages[n]
        page_text[report.id] = pages
      } else if (path === '/api/notes/asset_quality' || body.proposal?.field === 'asset_quality') {
        // rules read only the RBI disclosure pages (lender.read_asset_quality): send those, the rest blank, as a page count
        page_text[report.id] = report.pages.map(p => (/net\s+npas?|crar|risk[\s-]+weighted/i.test(p) ? p : ''))
      } else page_text[report.id] = report.pages
    }
    body.page_text = page_text
    const payload = JSON.stringify(body)
    if (new Blob([payload]).size > 1_000_000) return response({ detail: 'The source text is too large for one check. Attach a smaller report section and try again.' }, 413)
    return fallbackFetch(url, { ...init, body: payload })
  }
  return null
}

async function jsonBody(init: RequestInit) {
  const text = typeof init.body === 'string' ? init.body : await new Response(init.body).text()
  return JSON.parse(text)
}

/** Remove only explicitly unreferenced reports after deleting a saved model. */
export async function removeDemoReports(ids: string[]) {
  if (!ids.length) return
  const database = await db()
  await new Promise<void>((resolve, reject) => {
    const tx = database.transaction('reports', 'readwrite')
    for (const id of ids) tx.objectStore('reports').delete(id)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(new Error('The model was deleted, but some document text could not be removed. Clear this site’s data to remove all local records.'))
  })
}

export type ReadReport = Report & { ocrPages: number[]; lowConfidencePages: number[]; unreadablePages: number[]; skippedScanPages: number[] }
/** Read and store one PDF with progress and cancellation (hosted mode). */
export async function readReport(file: File, year: string, kind: string, progress?: (message: string) => void, signal?: AbortSignal): Promise<ReadReport> {
  const form = new FormData()
  form.append('file', file); form.append('year', year); form.append('kind', kind)
  const result = await upload(form, progress, signal)
  const value = await result.json()
  if (!result.ok) throw new Error(value.detail ?? 'The PDF could not be read.')
  return value
}

/** Read one annual report before a company exists, for the unified import review. */
export async function importFinancialPDF(file: File, progress?: (message: string) => void, signal?: AbortSignal): Promise<{ report: Report; pages: string[]; ocrPages: number[]; lowConfidencePages: number[]; unreadablePages: number[]; skippedScanPages: number[] }> {
  const value = await readReport(file, 'FY pending review', 'annual', progress, signal)
  const stored = await read<StoredReport>('reports', value.id)
  if (!stored) throw new Error('The extracted PDF could not be saved. Check browser storage and try again.')
  return { report: value as Report, pages: stored.pages, ocrPages: stored.ocrPages ?? [], lowConfidencePages: stored.lowConfidencePages ?? [], unreadablePages: stored.unreadablePages ?? [], skippedScanPages: stored.skippedScanPages ?? [] }
}
