import { api, money, type ImportMap, type Parsed, type Statement, type WorkbookFixes } from './lib'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

/** The user's fixes to how a workbook is read, by layout (ImportMap.fingerprint), kept in this browser so the next file
 * from the same template reads right straight away. ponytail: per browser; move to the models folder if fixes need
 * to follow the user across machines. */
const KEY = 'workbook-fixes'
const MAX = 200 // layouts the server accepts in one upload; the most recently used are kept

export function savedFixes(): Record<string, WorkbookFixes> {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
  } catch { return {} }
}
const isEmpty = (f: WorkbookFixes) => !Object.keys(f.lines ?? {}).length && !Object.keys(f.scale ?? {}).length
/** Keeps (or, when empty, forgets) the fixes for one layout. */
export function keepFixes(fingerprint: string, fixes: WorkbookFixes) {
  try {
    const all = savedFixes()
    delete all[fingerprint] // re-added last: the most recent layouts survive the cap
    if (!isEmpty(fixes)) all[fingerprint] = fixes
    const keys = Object.keys(all)
    for (const k of keys.slice(0, Math.max(0, keys.length - MAX))) delete all[k]
    localStorage.setItem(KEY, JSON.stringify(all))
  } catch { /* storage blocked: fixes apply to this upload only */ }
}

/** POST /api/parse: an Excel upload, with this browser's saved fixes (or, from the review, the fixes chosen now). A
 * damaged store never blocks an upload: it is cleared and the file read again without it. */
export async function parseWorkbook(file: File, overrides?: WorkbookFixes, signal?: AbortSignal): Promise<Parsed> {
  const send = (saved: boolean) => {
    const body = new FormData()
    body.append('file', file)
    if (overrides) body.append('overrides', JSON.stringify(overrides))
    else if (saved && Object.keys(savedFixes()).length) body.append('saved', JSON.stringify(savedFixes()))
    return api<Parsed>('/api/parse', { method: 'POST', body, signal })
  }
  try { return await send(true) } catch (e) {
    if (overrides || !/^The import fixes/.test((e as Error).message)) throw e
    try { localStorage.removeItem(KEY) } catch { /* nothing to clear */ }
    return send(false)
  }
}

const STATEMENT: Record<Statement, string> = { pl: 'Profit and loss', bs: 'Balance sheet', cf: 'Cash flow' }
const UNITS: [number, string][] = [[1, 'Rs crore'], [0.01, 'Rs lakh'], [0.1, 'Rs million'], [100, 'Rs billion'], [1e-4, 'Rs thousand'], [1e-7, 'Rupees']]
const FROM = { title: 'from the title', assumed: 'assumed: no unit in the title', you: 'your choice' }
const NEED = ['revenue', 'pat', 'dep'] // the model can't do without these: they can be pointed elsewhere, never left out
const fy = (iso: string) => `FY${iso.slice(0, 4)}`
const span = (ds: string[]) => (ds.length > 1 ? `${fy(ds[0])}–${fy(ds[ds.length - 1])}` : ds.map(fy).join(''))

/** "Where each line came from": every model line with its sheet, cell and label, its figures by year, and a choice of
 * row (or "not in this workbook"); each statement's unit; the years used and left out. A change reads the file again
 * at once (onFix) and is kept for this layout when the company is created. */
export function WorkbookReview({ parsed, busy, error, onFix }: {
  parsed: Parsed; busy: boolean; error?: string | null; onFix: (fixes: WorkbookFixes) => void
}) {
  const map = parsed.import_map as ImportMap
  const fixes = map.fixes ?? {}
  const dates = parsed.company.dates.map(d => d.slice(0, 10))
  const setLine = (key: string, value: string, label?: string) => {
    const lines = { ...(fixes.lines ?? {}) }
    if (!value) delete lines[key]
    else lines[key] = { refs: value === 'none' ? [] : [{ ref: value, label: label ?? '' }] }
    onFix({ ...fixes, lines })
  }
  const setUnit = (st: Statement, scale: number) => onFix({ ...fixes, scale: { ...(fixes.scale ?? {}), [st]: scale } })
  const left = map.years.filter(y => !y.used)
  const why = [...new Set(left.map(y => y.why))].join('; ')
  const changed = Object.keys(fixes.lines ?? {}).length + Object.keys(fixes.scale ?? {}).length
  return (
    <section className="wb-review" aria-labelledby="wb-h" aria-busy={busy}>
      <h3 id="wb-h">Where each line came from</h3>
      <p className="small muted">Read by rules from your workbook. If a line came from the wrong row, choose the right one: the figures update at once.
        Your choices are kept for this workbook’s layout, so the next file from the same template reads right straight away.</p>
      {map.applied && <Notice kind="success" title="Your saved choices for this layout were applied"
        action={<button type="button" className="link" disabled={busy} onClick={() => onFix({})}>Read it afresh</button>}>
        {changed} choice{changed === 1 ? '' : 's'} from an earlier file of the same template.</Notice>}
      {map.stale.length > 0 && <Notice kind="warn" title="A saved choice names a row this workbook doesn’t have">
        {map.lines.filter(l => map.stale.includes(l.key)).map(l => l.label).join(', ')}: read by the usual rules instead. Check {map.stale.length === 1 ? 'it' : 'them'} below.</Notice>}
      {error && <Notice kind="error" alert>{error} The previous reading is kept.</Notice>}
      <dl className="wb-meta">
        {(Object.keys(STATEMENT) as Statement[]).map(st => {
          const s = map.statements[st]
          return <div key={st}><dt>{STATEMENT[st]}</dt><dd>{s ? <>
            <span>Sheet “{s.sheet}”</span>
            <span><label><span className="sr">Unit of the {STATEMENT[st].toLowerCase()} figures</span>
              <select value={s.scale} disabled={busy} onChange={e => setUnit(st, Number(e.target.value))}>
                {UNITS.map(([x, w]) => <option key={x} value={x}>{w}</option>)}</select></label>{' '}
              <span className="muted">{FROM[s.scale_from]}</span></span></> : <span className="muted">Not in this workbook</span>}</dd></div>
        })}
        <div><dt>Years</dt><dd><span>{span(map.years.filter(y => y.used).map(y => y.date))} used</span>
          {left.length > 0 && <span className="muted">{span(left.map(y => y.date))} left out ({why})</span>}</dd></div>
      </dl>
      <TableWrap title="Each line by year" units="Rs crore, as the model reads it" className="wb-table">
        <table>
          <thead><tr><th scope="col">Line</th><th scope="col" className="wb-from">From</th>{dates.map(d => <th scope="col" key={d} className="num">{fy(d)}</th>)}<th scope="col" className="wb-change">Change</th></tr></thead>
          <tbody>{map.lines.map((l, i) => {
            const home = l.statement
            const pool = (l.key === 'dividend' ? ['pl', 'cf'] as Statement[] : [home]).flatMap(st => map.statements[st]?.rows ?? [])
            const current = l.fixed ? (l.refs[0]?.ref ?? 'none') : ''
            const last = dates[dates.length - 1]
            return <tr key={l.key} className={i === 0 || map.lines[i - 1].statement !== home ? 'wb-first' : undefined}>
              <th scope="row">{l.label}</th>
              <td className="wb-from">{l.refs.map((r, k) => <span key={r.ref}>{k > 0 && '+ '}{r.sheet} {r.cell} · {r.label}</span>)}
                {l.how === 'close' && <small className="tag">close spelling</small>}
                {l.how === 'you' && <small className="tag you">your choice</small>}
                {l.note && <small className={l.how === 'none' ? 'muted' : undefined}>{l.note}</small>}</td>
              {parsed.company.hist.map((h, j) => <td key={j} className="num">{h[l.key] == null ? '–' : money(h[l.key] as number)}</td>)}
              <td><select aria-label={`Where ${l.label.toLowerCase()} comes from`} value={current} disabled={busy}
                onChange={e => setLine(l.key, e.target.value, pool.find(r => r.ref === e.target.value)?.label)}>
                <option value="">{l.fixed ? 'Back to the rules’ reading' : 'As read'}</option>
                {!NEED.includes(l.key) && <option value="none">Not in this workbook</option>}
                {current && current !== 'none' && !pool.some(r => r.ref === current) && <option value={current}>{l.refs[0].sheet} {l.refs[0].cell} · {l.refs[0].label}</option>}
                {pool.map(r => <option key={r.ref} value={r.ref}>{r.sheet} {r.cell} · {r.label.slice(0, 60)}{r.values[last] != null ? ` · ${money(r.values[last])}` : ''}</option>)}
              </select></td>
            </tr>
          })}</tbody>
        </table>
      </TableWrap>
    </section>
  )
}
