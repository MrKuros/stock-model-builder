/** Attach a document the exchange lists (an annual report, call transcript or presentation on NSE's archive or a BSE
 * filing attachment) in one click. On this computer the server fetches and reads it (/api/report/link). On the shared
 * site the server can pass on at most 4 MB at a time, so this browser takes the PDF in parts (/api/report/part), puts
 * them together and reads the file as if you had uploaded it. No imports: web/tests/test_attach.mjs runs it in node. */

/** A listed document: its link, and a call's date (it names the call by its quarter). */
export interface Listed { url: string; kind: 'annual' | 'transcript' | 'presentation'; title?: string; date?: string | null }

/** Set by Today's "Add to Documents" just before it opens that company's Documents page, which attaches it. */
export const pending: { doc: (Listed & { slug: string }) | null } = { doc: null }

/** The file's name in the link: what the attached document is called, as if you had downloaded it. */
export function fileName(url: string) {
  const f = url.split('/').pop() || 'document.pdf'
  try { return decodeURIComponent(f) } catch { return f }
}

/** The financial year a listed document belongs to: an annual report's from its title ("Annual report FY2026") or its
 * file name (AR_32268_VIKASECO_2025_2026_…); a call's or presentation's from its date (14 Oct 2026 → FY2027, as
 * sources.fy_of). null when neither says. */
export function listedYear(d: { url: string; kind: string; title?: string; date?: string | null }): string | null {
  if (d.kind !== 'annual' && d.date && /^\d{4}-\d\d/.test(d.date)) {
    const y = +d.date.slice(0, 4), m = +d.date.slice(5, 7)
    return `FY${m > 3 ? y + 1 : y}`
  }
  const t = d.title?.match(/\bFY(\d{4})\b/)
  if (t) return `FY${t[1]}`
  const f = fileName(d.url).match(/(?:^|_)(\d{4})_(\d{4})(?:_|\.)/)
  return f && +f[2] === +f[1] + 1 ? `FY${f[2]}` : null
}

/** The whole PDF from the shared site, part by part; progress says how far it has got. */
export async function downloadListed(url: string, progress?: (m: string) => void, signal?: AbortSignal): Promise<File> {
  const parts: ArrayBuffer[] = []
  let got = 0, size = Infinity
  const mb = (n: number) => (n / 1048576).toFixed(1)
  for (let part = 0; got < size; part++) {
    const res = await fetch('/api/report/part', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url, part }), signal })
    if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `Server error (${res.status}). Try again.`)
    const buf = await res.arrayBuffer()
    size = Number(res.headers.get('X-File-Size'))
    if (!buf.byteLength || !Number.isFinite(size)) throw new Error('The exchange sent an empty or incomplete file. Try again.')
    parts.push(buf); got += buf.byteLength
    progress?.(`Downloading ${fileName(url)}: ${mb(Math.min(got, size))} of ${mb(size)} MB…`)
  }
  if (got !== size) throw new Error('The download came out the wrong size. Try again.')
  return new File(parts, fileName(url), { type: 'application/pdf' })
}
