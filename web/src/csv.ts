/** CSV for Excel, built in the browser: Compare, Coverage and Screens download their tables with these. */

type Cell = string | number | null | undefined

/** Rows as CSV text: a cell with a comma, quote or line break is quoted; a number as it is; nothing as blank. A text
 * cell that Excel would read as a formula (=, @, or + or − before a letter) gets a leading ' so it stays text. */
export function csv(lines: Cell[][]): string {
  const q = (x: Cell) => {
    if (x == null) return ''
    if (typeof x === 'number') return Number.isFinite(x) ? String(x) : ''
    const s = /^[=@]|^[+-][^\d.]/.test(x) ? `'${x}` : x
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return lines.map(l => l.map(q).join(',')).join('\r\n') + '\r\n'
}

/** Save CSV text as a file. The byte-order mark tells Excel the text is UTF-8, so names keep their letters. */
export function downloadCsv(file: string, text: string) {
  const url = URL.createObjectURL(new Blob(['﻿', text], { type: 'text/csv;charset=utf-8' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: file })
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 60000)
}
