/** A credit-rating letter's text, read in the browser with pdf.js, for the hosted site (it has no pdftotext). The
 * server's rules (backend/ratings.py) read each page as `pdftotext -layout` prints it: a printed line stays one line
 * and each word sits at the column its place on the page gives, so a table's columns line up. layoutPage does that. */
export type TextItem = { str: string; transform: number[]; width: number }

export const MAX_PAGES = 15 // a letter with the agency’s rationale runs to a dozen pages; the rules read the first few (and the hosted server takes 1 MB)
export const MAX_CHARS = 20000 // per page: far more than a letter's page holds

/** One page's items (pdf.js getTextContent) as layout text. */
export function layoutPage(items: TextItem[]): string {
  const cells = items.map(i => ({ s: i.str.replace(/[\u0000-\u001F]/g, ' '), x: i.transform[4], y: i.transform[5], w: i.width || 0, h: Math.hypot(i.transform[2], i.transform[3]) || 10 }))
    .filter(c => c.s.trim())
  if (!cells.length) return ''
  // one character's width on this page, so a column's place in points becomes a place in characters: a little under
  // the typical glyph, as pdftotext spaces columns (0.7 to 0.9 all gave pdftotext's readings on nine real letters)
  const per = cells.filter(c => c.w > 0).map(c => c.w / c.s.length).sort((a, b) => a - b)
  const cw = Math.max((per[per.length >> 1] ?? 5) * .8, 1)
  const left = Math.min(...cells.map(c => c.x))
  const lines: { y: number; h: number; cells: typeof cells }[] = []
  for (const c of [...cells].sort((a, b) => b.y - a.y)) {
    const line = lines.find(l => Math.abs(l.y - c.y) < Math.min(l.h, c.h) * .5)
    if (line) line.cells.push(c)
    else lines.push({ y: c.y, h: c.h, cells: [c] })
  }
  lines.sort((a, b) => b.y - a.y)
  const out: string[] = []
  lines.forEach((l, k) => {
    // a wide gap above a line is a blank line, as pdftotext leaves it (a table's rows stay apart from the prose)
    if (k && lines[k - 1].y - l.y > Math.max(l.h, lines[k - 1].h) * 2) out.push('')
    let text = '', end = -Infinity
    for (const c of l.cells.sort((a, b) => a.x - b.x)) {
      const gap = c.x - end, word = text.endsWith(' ') || c.s.startsWith(' ') ? '' : ' '
      // touching: the same word (a font change mid-word); a word's space apart: one space; further: its column
      text = !text ? ''.padEnd(Math.round((c.x - left) / cw)) + c.s
        : gap < cw * .3 ? text + c.s
        : gap < cw ? text + word + c.s
        : text.padEnd(Math.max(Math.round((c.x - left) / cw), text.length + 2)) + c.s
      end = c.x + c.w
    }
    out.push(text.trimEnd())
  })
  return out.join('\n').slice(0, MAX_CHARS)
}

/** Each page's layout text, from a PDF's bytes. Errors in plain words. */
export async function letterPages(data: ArrayBuffer): Promise<string[]> {
  if (new TextDecoder().decode(new Uint8Array(data, 0, Math.min(5, data.byteLength))) !== '%PDF-') throw new Error('That isn’t a PDF file.')
  // the legacy build, as for annual reports (demo-documents.ts): the modern one needs very recent browsers
  const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs')
  const { default: worker } = await import('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url')
  pdfjs.GlobalWorkerOptions.workerSrc = worker
  const assets = new URL('/pdfjs/', location.origin).href
  const task = pdfjs.getDocument({ data: new Uint8Array(data), useSystemFonts: true, cMapUrl: `${assets}cmaps/`, cMapPacked: true,
    standardFontDataUrl: `${assets}standard_fonts/`, wasmUrl: `${assets}wasm/`, iccUrl: `${assets}iccs/` })
  try {
    const pdf = await task.promise
    const pages: string[] = []
    for (let n = 1; n <= Math.min(pdf.numPages, MAX_PAGES); n++) {
      const content = await (await pdf.getPage(n)).getTextContent()
      pages.push(layoutPage(content.items.filter(i => 'str' in i) as TextItem[]))
    }
    if (!pages.some(p => p.trim())) throw new Error('No text in that PDF (a scanned letter?). Open it to read the rating.')
    return pages
  } finally { void task.destroy() }
}
