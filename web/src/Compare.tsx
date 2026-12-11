import { useEffect, useId, useState } from 'react'
import { DL, PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { fmt, properName, rs, signed, type ModelSummary } from './lib'
import { LineChart } from './Risk'
import { GROUPS, MAX, best, chartTags, compareHref, groupPicks, indexed, marginAt, picked, revenueAt, rowsFor, series, slugsOf, toCsv, type Row } from './compare'
import { latestRows, notRead } from './screens'
import { TableWrap } from './ui/Table'
import { downloadCsv } from './csv'
import { inIndex, listed, tagged } from './library'
import { PickOptions, pickTo, useTags } from './Tags'
import { useIndexFilter } from './Indices'

const name = (r: ModelSummary) => properName(r.company).replace(/\s+(ltd\.?|limited)$/i, '')

function show(row: Row, v: number | null, r: ModelSummary): string {
  if (v == null) return '–'
  if (row.key === 'piotroski') return `${v} of ${r.quality?.piotroski?.tested ?? 9}`
  if (row.key === 'altman') return `${v.toFixed(2)} (${r.quality?.altman?.model.startsWith("Z''") ? "Z''" : 'Z'})`
  switch (row.unit) {
    case 'rs': return rs(v)
    case 'pct': return fmt(v, 'pct')
    case 'pp': return signed(v, 'pp')
    case 'x': return fmt(v, 'x')
    case 'd': return `${Math.round(v)} days`.replace('-', '−')
    case 'n': return String(v)
    default: return v.toFixed(1)
  }
}

/** Compare companies: 2 to 5 companies from your library side by side (compare.ts), the best value on each row marked;
 * the address keeps the picks (?c=tcs,infosys) so it can be shared or bookmarked. */
export default function Compare({ models, error }: { models: ModelSummary[] | null; error: string | null }) {
  const [slugs, setSlugs] = useState(() => slugsOf(location.search))
  const [chart, setChart] = useState<'abs' | 'idx'>('abs')
  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [])
  useEffect(() => { // the address follows the picks, without a new Back step for each
    const url = compareHref(slugs)
    if (url !== location.pathname + location.search) history.replaceState(history.state, '', url)
  }, [slugs])
  const all = latestRows(models ?? []).sort((a, b) => name(a).localeCompare(name(b)))
  const cos = models ? picked(models, slugs) : []
  const [gone, setGone] = useState<string[]>([]) // picks in the address that aren't in the library: dropped once, and said
  useEffect(() => {
    if (!models) return
    const have = new Set(cos.map(r => slugOf(r.id))), miss = slugs.filter(s => !have.has(s))
    if (miss.length) { setGone(miss); setSlugs(slugs.filter(s => have.has(s))) }
  }, [models]) // eslint-disable-line react-hooks/exhaustive-deps
  const names = cos.map(name)
  const { rows, mixed } = rowsFor(cos)
  // a measure none of them has (no saved prices: RSI) is left out; shareholding stays, to link the pages that read it
  const shown = rows.filter(r => cos.some(c => r.of(c) != null || notRead(c, r.key)))
  const wins = cos.map((_, i) => rows.filter(r => best(r, cos).has(i)).length)
  const ranked = rows.filter(r => best(r, cos).size > 0).length
  const top = Math.max(...wins), leads = cos.map((_, i) => i).filter(i => wins[i] === top) // ties all lead

  const answer = models == null ? null : all.length < 2 ? <>Your library has {all.length ? 'one company' : 'no companies'}: add at least two to compare them.</>
    : cos.length < 2 ? <>Pick {cos.length ? 'at least one more company' : 'two to five companies'} from your library to see them side by side.</>
    : !ranked ? <>{names.join(', ')}: no measure has values for two of them yet.</>
    : <>Of {ranked} measures with a better direction, {leads.map((i, k) => <span key={i}>{k ? (k === leads.length - 1 ? ' and ' : ', ') : ''}<b>{names[i]}</b></span>)}{' '}
      {leads.length > 1 ? `tie with the best value on ${top} each` : `has the best value on ${top}`}{cos.length > leads.length ? '; ' : ''}{cos.map((_, i) => i).filter(i => !leads.includes(i))
      .map(i => `${names[i]} on ${wins[i]}`).join(', ')}.</>

  const download = () => downloadCsv(`compare-${slugs.join('-').slice(0, 80)}.csv`, toCsv(cos, names))

  return (
    <main id="main" className="page cmp-page" tabIndex={-1}>
      <PageHead label="Library" title="Compare companies"
        purpose={<>Two to five companies from your library side by side, the better value on each row marked.</>}
        loading={models == null} answer={answer}
        next={cos.length > 1 ? <button type="button" className="btn" onClick={download}>{DL}Download for Excel (CSV)</button> : <a className="btn" href="/add">Add company</a>} />
      {error && <p className="notice-bar inline bad" role="alert">{error}</p>}
      {gone.length > 0 && <p className="notice-bar inline" role="status">Not in your library, so left out: {gone.join(', ')}.</p>}

      {models != null && <Picker all={all} cos={cos} pick={setSlugs} add={s => setSlugs(x => [...x, s].slice(0, MAX))} remove={s => setSlugs(x => x.filter(y => y !== s))} />}

      {cos.length > 1 && <>
        {mixed && <p className="notice-bar inline" role="note">Banks and NBFCs earn from lending, so EBITDA, ROCE, net debt and working capital don’t mean
          the same for them. With a lender and another kind of company picked, only the measures that mean the same for both are shown.</p>}
        <section className="blk" aria-labelledby="cmp-t-h">
          <h2 id="cmp-t-h">Side by side</h2>
          <TableWrap label="Companies compared, one column each" units="each company’s last reported year · CMP today">
            <table className="cmp-table">
              <thead><tr><th scope="col">Measure</th>{cos.map((r, i) => <th key={r.id} scope="col"><a href={pathOf(slugOf(r.id))}>{names[i]}</a>
                {r.history?.years.at(-1) && <span className="col-dir">{r.history.years.at(-1)}{r.lender ? ' · lender' : ''}</span>}</th>)}</tr></thead>
              {GROUPS.map(g => {
                const inG = shown.filter(r => r.group === g)
                return inG.length > 0 && <tbody key={g}>
                  <tr className="cmp-g"><th scope="colgroup" colSpan={cos.length + 1}>{g}</th></tr>
                  {inG.map(r => {
                    const top = best(r, cos)
                    return <tr key={r.key}><th scope="row">{r.label}{r.better && <span className="col-dir">{r.better}</span>}</th>
                      {cos.map((c, i) => <td key={c.id} className={top.has(i) ? 'cmp-best' : undefined}>{r.of(c) == null && notRead(c, r.key)
                        ? <a href={pathOf(slugOf(c.id), 'ownership')}>Not read yet</a> : show(r, r.of(c), c)}{top.has(i) && <span className="sr"> (best)</span>}</td>)}</tr>
                  })}
                </tbody>
              })}
            </table>
          </TableWrap>
          <details className="fold"><summary>How the table is read</summary>
          <p className="small">Rules only, from each company’s saved model; analysis, not a recommendation. The best value on a row is shaded and marked “best” for screen readers; ties all count, and a row with one value or no better
            direction (a price, RSI) marks none. Reported figures are each company’s last reported year (a bank’s or NBFC’s revenue is its total income). P/E, EV/EBITDA
            and P/B at CMP on that year; a multiple on a loss reads –. Dividend yield: dividends paid in that year over today’s market cap. Interest cover: profit before
            interest and tax over interest. Altman’s Z (manufacturers) and Z’’ (others) use different scales, so they are ranked only against the same kind.
            Technicals from the daily prices saved with each model. Shareholding: the latest quarter’s filing read on each company’s Shareholding page (stakes as %
            of all shares, pledge as % of the promoter holding, change against the same quarter a year earlier, in percentage points); “Not read yet” links that page. More on each company’s Ownership page:{' '}
            {cos.map((c, i) => <span key={c.id}>{i ? ', ' : ''}<a href={pathOf(slugOf(c.id), 'ownership')}>{names[i]}</a></span>)}.</p>
          </details>
        </section>
        <Charts cos={cos} names={names} chart={chart} setChart={setChart} />
      </>}
    </main>
  )
}

/** Pick companies: a search box over your library (the browser's own suggestions) and the picks as removable chips. */
function Picker({ all, cos, pick, add, remove }: { all: ModelSummary[]; cos: ModelSummary[]; pick: (slugs: string[]) => void; add: (slug: string) => void; remove: (slug: string) => void }) {
  const id = useId()
  const b = useTags()
  const [note, setNote] = useState<string | null>(null)
  const [index, setIndex] = useState('') // an NSE index picked: its companies are picked once NSE's list is read
  const ix = useIndexFilter(all, index)
  const byGroup = (v: string) => { // a tag, list or index: its companies in your library, A to Z, the first five
    if (!b || !v) return
    const { tag, list, index: x } = pickTo(v)
    setIndex(x); setNote(null)
    if (x) return
    const g = groupPicks(all, tag ? tagged(b, tag) : listed(b, list), `“${tag || list}”`)
    pick(g.slugs); setNote(g.note)
  }
  useEffect(() => {
    if (!index || !ix.members) return
    const g = groupPicks(all, inIndex(ix.members, index, all), index)
    pick(g.slugs); setNote(g.note); setIndex('')
  }, [index, ix.members]) // eslint-disable-line react-hooks/exhaustive-deps
  // reading NSE's list, or why it couldn't be read (here nothing is picked then, unlike a filter that shows everyone)
  const shown = index && ix.note ? ix.note.replace(', so every company is shown', '') : note
  const [q, setQ] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const have = new Set(cos.map(r => slugOf(r.id)))
  const left = all.filter(r => !have.has(slugOf(r.id)))
  const full = cos.length >= MAX
  const submit = () => {
    const t = q.trim().toLowerCase()
    const sym = (r: ModelSummary) => (r.symbol ?? '').toLowerCase(), nm = (r: ModelSummary) => name(r).toLowerCase()
    // closest first: the exact name or symbol, then a symbol or name that starts with the words, then a name that has them
    const find = (rs: ModelSummary[]) => rs.find(r => nm(r) === t || sym(r) === t) ?? rs.find(r => sym(r).startsWith(t)) ?? rs.find(r => nm(r).startsWith(t))
      ?? rs.find(r => nm(r).includes(t))
    const hit = t ? find(left) : undefined
    if (!t || !hit) {
      const had = t ? find(cos) : undefined
      setMsg(!t ? 'Type a company’s name or NSE symbol.' : had ? `${name(had)} is already picked.` : `No company in your library matches “${q.trim()}”.`); return
    }
    add(slugOf(hit.id)); setQ(''); setMsg(null)
  }
  return (
    <section className="blk" aria-labelledby="cmp-pick-h">
      <h2 id="cmp-pick-h">Companies <span className="cnt">{cos.length} of {MAX}</span></h2>
      {cos.length > 0 && <ul className="chips cmp-picks" aria-label="Picked companies">{cos.map(r => <li key={r.id}>
        <span className="chip-b">{name(r)}{r.symbol && <span className="muted"> {r.symbol}</span>}
          <button type="button" className="cmp-x" onClick={() => remove(slugOf(r.id))} aria-label={`Remove ${name(r)}`}>×</button></span></li>)}</ul>}
      <div className="cmp-ways">
      <form className="cmp-add" onSubmit={e => { e.preventDefault(); submit() }}>
        <label htmlFor={`${id}-q`}>{full ? `Five companies picked: remove one to add another` : 'Add a company from your library'}</label>
        <span className="cmp-row">
          <input id={`${id}-q`} type="search" list={`${id}-l`} value={q} disabled={full || !left.length} autoComplete="off" spellCheck={false}
            placeholder={left[0] ? `e.g. ${name(left[0])}${left[0].symbol ? ` or ${left[0].symbol}` : ''}` : 'Every company is picked'}
            onChange={e => { setQ(e.target.value); setMsg(null) }} aria-describedby={msg ? `${id}-m` : undefined} />
          <datalist id={`${id}-l`}>{left.map(r => <option key={r.id} value={name(r)}>{r.symbol ?? ''}</option>)}</datalist>
          <button type="submit" className="btn" disabled={full || !left.length}>Add</button>
        </span>
        {msg && <span id={`${id}-m`} className="small bad" role="status">{msg}</span>}
      </form>
      {b && <p className="cmp-add cmp-group">
        <label htmlFor={`${id}-g`}>Or compare a tag, list or index</label>
        <select id={`${id}-g`} className="sel" value="" onChange={e => byGroup(e.target.value)} aria-describedby={shown ? `${id}-n` : undefined}>
          <option value="">Pick a tag, list or index…</option><PickOptions b={b} value="" indices /></select>
        {shown && <span id={`${id}-n`} className="small" role="status">{shown}</span>}</p>}
      </div>
      {!full && left.length > 0 && left.length <= 12 && <p className="small cmp-quick">Or pick: {left.map((r, i) => <span key={r.id}>{i ? ' · ' : ''}
        <button type="button" className="link" onClick={() => add(slugOf(r.id))}>{name(r)}</button></span>)}</p>}
    </section>
  )
}

/** Revenue and EBITDA margin over the last ten reported years, one line per company (LineChart, Risk.tsx). */
function Charts({ cos, names, chart, setChart }: { cos: ModelSummary[]; names: string[]; chart: 'abs' | 'idx'; setChart: (c: 'abs' | 'idx') => void }) {
  const rev = series(cos, revenueAt)
  const mar = series(cos.filter(r => !r.lender), marginAt)
  const marCos = cos.filter(r => !r.lender)
  const dates = (ys: string[]) => ys.map(y => `${y.slice(2)}-03-31`) // FY2024 ends 31 March 2024
  const tags = chartTags(names)
  const lines = (vs: (number | null)[][], set: ModelSummary[]) => vs.map((v, i) => ({ key: set[i].id, cls: `s${cos.indexOf(set[i]) + 1}`, values: v, main: i === 0, tag: tags[cos.indexOf(set[i])] }))
  // the key lists only the companies drawn (lenders are left out of the margin chart), each with its line's colour and end tag
  const key = (set: ModelSummary[]) => <p className="chart-legend cmp-key" aria-hidden="true">{set.map(r => { const i = cos.indexOf(r)
    return <span key={r.id}><svg width="18" height="8"><line className={`s${i + 1}`} x1="1" x2="17" y1="4" y2="4" /></svg>{names[i]}{tags[i] !== names[i] ? ` (${tags[i]})` : ''}</span> })}</p>
  const has = (vs: (number | null)[][]) => vs.some(v => v.some(x => x != null))
  return <>
    <section className="blk" aria-labelledby="cmp-rev-h">
      <div className="strip-head">
        <h2 id="cmp-rev-h">Revenue, last ten years</h2>
        <div className="chips" role="group" aria-label="Revenue as">
          <button type="button" className="chip-b" aria-pressed={chart === 'abs'} onClick={() => setChart('abs')}>Rs crore</button>
          <button type="button" className="chip-b" aria-pressed={chart === 'idx'} onClick={() => setChart('idx')}>Growth, first year = 100</button>
        </div>
      </div>
      {rev.years.length > 1 && has(rev.values)
        ? <div className="cmp-chart"><LineChart dates={dates(rev.years)} step="year" label={chart === 'abs' ? 'Revenue, Rs crore' : 'Revenue, each company’s first year = 100'}
            fmtY={v => v === 0 ? '0' : chart === 'abs' ? rs(v) : v.toFixed(0)} lines={lines(chart === 'abs' ? rev.values : rev.values.map(indexed), cos)} />{key(cos)}</div>
        : <p className="small muted">Not enough reported years to draw.</p>}
      <p className="small-note">Reported revenue (a lender’s total income). Sizes can differ a lot; “Growth, first year = 100” puts each company’s first year at 100 so the paths compare.</p>
    </section>
    <section className="blk" aria-labelledby="cmp-mar-h">
      <h2 id="cmp-mar-h">EBITDA margin, last ten years</h2>
      {marCos.length && mar.years.length > 1 && has(mar.values)
        ? <div className="cmp-chart"><LineChart dates={dates(mar.years)} step="year" label="EBITDA margin" fmtY={v => fmt(v, 'pct')} lines={lines(mar.values, marCos)} />{key(marCos)}</div>
        : <p className="small muted">{marCos.length ? 'Not enough reported years to draw.' : 'Banks and NBFCs don’t report EBITDA.'}</p>}
      {marCos.length > 0 && marCos.length < cos.length && <p className="small-note">Banks and NBFCs are left out: they don’t report EBITDA.</p>}
    </section>
  </>
}
