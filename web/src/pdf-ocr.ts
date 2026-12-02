import type { PDFPageProxy } from 'pdfjs-dist'
import type { Worker } from 'tesseract.js'

function abortable<T>(work: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return work
  return new Promise((resolve, reject) => {
    const abort = () => reject(signal.reason ?? new DOMException('Reading cancelled', 'AbortError'))
    if (signal.aborted) { abort(); return }
    signal.addEventListener('abort', abort, { once: true })
    work.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort))
  })
}

/** Whiten long horizontal and vertical table rules: OCR reads them as "|", "[" and "]" and
 * merges cells across them. Rows/columns that are mostly dark over half the page are rules. */
function eraseRules(context: CanvasRenderingContext2D, width: number, height: number) {
  const image = context.getImageData(0, 0, width, height), data = image.data
  const dark = (i: number) => data[i] + data[i + 1] + data[i + 2] < 384
  const rows: number[] = [], columns: number[] = []
  for (let y = 0; y < height; y++) {
    let run = 0, longest = 0
    for (let x = 0; x < width; x++) { run = dark((y * width + x) * 4) ? run + 1 : 0; if (run > longest) longest = run }
    if (longest > width * .25) rows.push(y)
  }
  for (let x = 0; x < width; x++) {
    let run = 0, longest = 0
    for (let y = 0; y < height; y++) { run = dark((y * width + x) * 4) ? run + 1 : 0; if (run > longest) longest = run }
    if (longest > height * .15) columns.push(x)
  }
  // Only thin rules: a thick dark band is a filled header with white text, which must stay.
  const thin = (lines: number[], limit: number) => lines.filter(v => {
    let start = v, end = v
    while (lines.includes(start - 1)) start--
    while (lines.includes(end + 1)) end++
    return end - start < limit
  })
  rows.splice(0, rows.length, ...thin(rows, Math.max(4, height * .004)))
  columns.splice(0, columns.length, ...thin(columns, Math.max(4, width * .004)))
  if (!rows.length && !columns.length) return
  for (const y of rows) data.fill(255, y * width * 4, (y + 1) * width * 4)
  for (const x of columns) for (let y = 0; y < height; y++) { const i = (y * width + x) * 4; data[i] = data[i + 1] = data[i + 2] = 255 }
  context.putImageData(image, 0, 0)
}

/** One local worker per import. Document pixels never leave the browser. */
export async function createPDFReader(progress?: (message: string) => void, signal?: AbortSignal) {
  const { createWorker } = await import('tesseract.js')
  signal?.throwIfAborted()
  let terminated = false
  let worker: Worker | undefined
  const cancel = () => { terminated = true; void worker?.terminate() }
  signal?.addEventListener('abort', cancel, { once: true })
  let pageNumber = 0
  let lastProgress = ''
  try {
    worker = await createWorker('eng', 1, {
      workerPath: new URL('/ocr/worker.min.js', location.origin).href,
      corePath: new URL('/ocr', location.origin).href,
      langPath: new URL('/ocr', location.origin).href,
      logger: event => {
        const message = pageNumber ? `Reading scanned page ${pageNumber} · ${Math.floor(event.progress * 10) * 10}%` : 'Preparing scan reader…'
        if (message !== lastProgress) { lastProgress = message; progress?.(message) }
      },
    })
    if (terminated) { await worker.terminate(); signal?.throwIfAborted() }
  } catch (error) { signal?.removeEventListener('abort', cancel); throw error }
  return {
    /** `turn` adds a clockwise rotation, for scans placed sideways or upside down. */
    async read(page: PDFPageProxy, n: number, turn = 0) {
      signal?.throwIfAborted(); pageNumber = n
      const rotation = (page.rotate + turn) % 360
      const base = page.getViewport({ scale: 1, rotation })
      // About 200 DPI, bounded for very large page sizes and mobile memory.
      const scale = Math.min(2.8, 2800 / Math.max(base.width, base.height))
      const viewport = page.getViewport({ scale, rotation })
      const canvas = document.createElement('canvas')
      canvas.width = Math.ceil(viewport.width); canvas.height = Math.ceil(viewport.height)
      const context = canvas.getContext('2d', { willReadFrequently: true })
      if (!context) throw new Error('This browser cannot render scanned pages. Try a current browser.')
      const render = page.render({ canvasContext: context, canvas, viewport })
      const abortRender = () => render.cancel()
      signal?.addEventListener('abort', abortRender, { once: true })
      try {
        await render.promise
        signal?.throwIfAborted()
        eraseRules(context, canvas.width, canvas.height)
        const result = await abortable(worker!.recognize(canvas, {}, { blocks: true, text: true }), signal)
        signal?.throwIfAborted()
        // Reassemble across OCR blocks: financial column values must stay on
        // the same physical row as their labels, including multi-column pages.
        const words = (result.data.blocks?.flatMap(b => b.paragraphs.flatMap(p => p.lines.flatMap(l => l.words))) ?? [])
          .map(w => ({ ...w, text: w.text.replace(/[|[\]{}]/g, '') })).filter(w => w.text)
        const lines: { y: number; height: number; words: typeof words }[] = []
        for (const word of [...words].sort((a, b) => a.bbox.y0 - b.bbox.y0)) {
          const y = (word.bbox.y0 + word.bbox.y1) / 2, height = word.bbox.y1 - word.bbox.y0
          let line = lines.find(l => Math.abs(l.y - y) < Math.max(4, Math.min(height, l.height) * .45))
          if (!line) { line = { y, height, words: [] }; lines.push(line) }
          line.words.push(word)
        }
        const text = lines.map(l => l.words.sort((a, b) => a.bbox.x0 - b.bbox.x0).map((w, i, all) => {
          const gap = i ? w.bbox.x0 - all[i - 1].bbox.x1 : 0
          return (i ? gap > l.height * .9 ? '   ' : ' ' : '') + w.text
        }).join('')).join('\n').trim() || result.data.text.trim()
        return { text, confidence: result.data.confidence }
      } finally {
        signal?.removeEventListener('abort', abortRender)
        canvas.width = canvas.height = 0
      }
    },
    async destroy() {
      signal?.removeEventListener('abort', cancel)
      if (!terminated) { terminated = true; await worker!.terminate() }
    },
  }
}
