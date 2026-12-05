import { useState } from 'react'

const HOSTED = import.meta.env.VITE_DEMO === '1'

/** Statements: addresses Excel can load a table from and reload later (server /api/table, backend/tables.py). They
 * read the saved model on this computer, so on the shared site, where models live in the browser, it says so instead. */
export function ExcelRefresh({ slug, tables }: { slug: string; tables: (readonly [id: string, label: string])[] }) {
  const [copied, setCopied] = useState<string | null>(null)
  const base = `${location.origin}/api/table`
  const rows: [string, string][] = [
    ...tables.map(([id, label]): [string, string] => [label, `${base}/${encodeURIComponent(slug)}/${id}`]),
    ['Library: every company, CMP and fair values', `${base}/library`],
  ]
  const copy = async (label: string, url: string) => {
    try { await navigator.clipboard.writeText(url); setCopied(`${label}: address copied.`) }
    catch { setCopied('Copy didn’t work here. Select the address in the box and copy it.') }
  }
  return (
    <details className="fold xl-refresh" id="refresh-in-excel" open={location.hash === '#refresh-in-excel' || undefined}>
      <summary><span><b>Refresh in Excel</b>{HOSTED ? '' : ` · live table addresses (${rows.length})`}</span></summary>
      <div>
      {HOSTED ? <p className="small">This works with the app on your computer: Excel reads the tables from it while it runs. On this shared
        site your models are kept only in your browser, so Excel has nothing to read. Use Download Excel for a copy.</p> : <>
        <p className="small">Load a table into your own workbook once, then update it with one click whenever the model changes.
          Excel reads the latest saved version from this app, so keep the app running when you refresh.</p>
        <ol className="small xlr-steps">
          <li>Copy a table’s address below.</li>
          <li>In Excel: <b>Data › Get Data › From Web</b> (older Excel: Data › From Web), paste the address, then <b>Load</b>.</li>
          <li>Later, <b>Data › Refresh All</b> brings in the new numbers.</li>
        </ol>
        <ul className="xlr-list" aria-label="Table addresses for Excel">{rows.map(([label, url], i) => <li key={url}>
          <label className="xlr-name" htmlFor={`xlr-${i}`}>{label}</label>
          <span className="xlr-row">
            <input id={`xlr-${i}`} className="xlr-url" readOnly value={`${url}.csv`} onFocus={e => e.currentTarget.select()} />
            <button type="button" className="btn" onClick={() => copy(label, `${url}.csv`)} aria-label={`Copy the ${label} address`}>Copy</button>
            <a href={`${url}.iqy`} download title="An Excel web query file: open it in Excel to load this table">Web query (.iqy)</a>
          </span>
        </li>)}</ul>
        <p className="small-note" role="status">{copied}</p>
        <p className="small-note">Each table is a list with one row per line and year (columns: line, period, type, value…), so new years
          never break a refresh; a PivotTable turns it into years across. Amounts in Rs crore; ratios as fractions (0.15 = 15%). Forecast
          years follow the case the model is set to. The .iqy file is the older Excel web query: open it in Excel and it loads the same
          table with years across.</p>
      </>}
      </div>
    </details>
  )
}
