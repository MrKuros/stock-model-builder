import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { DL, Menu, PageHead, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, fmt, money, postJson, properName, rs, signed, type ModelSummary } from './lib'
import { METRICS, OPS, PRESETS, colKey, metric, notRead, run, tradesNotRead, type Condition, type Group, type Hit, type Metric, type Screen } from './screens'
import { T } from './Term'
import { EmptyState } from './ui/EmptyState'
import { TableWrap } from './ui/Table'
import { PickOptions, pickOf, pickTo, useTags } from './Tags'
import { filterRows, readView, viewSearch } from './library'
import { csv, downloadCsv } from './csv'
import { useIndexFilter } from './Indices'

const HOSTED = import.meta.env.VITE_DEMO === '1'
type Saved = { screens: Screen[]; damaged: boolean }
const name = (r: ModelSummary) => properName(r.company).replace(/\s+(ltd\.?|limited)$/i, '')
const UNIT: Record<Metric['unit'], string> = { cr: 'Rs cr', pct: '%', pp: 'pp', x: 'x', n: 'years', d: 'days', num: '' }
const newId = (n: string) => `${n.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 28) || 'screen'}-${Date.now().toString(36)}`
const blank = (): Condition => ({ metric: 'roce', op: '>', value: 15 })
const fromPreset = (p: typeof PRESETS[number]): Screen => ({ id: '', name: p.name, join: p.join, year: p.year, groups: structuredClone(p.groups) })
const same = (a: Screen, b: Screen) => JSON.stringify([a.name, a.join, a.year, a.groups]) === JSON.stringify([b.name, b.join, b.year, b.groups])
/** A typed value as a number: commas and a trailing unit (15%, 1.5x) allowed; null when it isn't one. */
const parse = (t: string) => { const v = Number(t.replace(/,/g, '').replace(/\s*(%|x|pp|days|cr)$/i, '').trim()); return t.trim() !== '' && Number.isFinite(v) ? v : null }
/** A condition in words: "Revenue CAGR (5Y) > 15%". */
const words = (c: Condition) => {
  const m = metric(c.metric)!
  const k = m.years ? c.years ?? m.years[0] : null
  return `${m.short}${k && m.unit !== 'n' ? ` ${k}Y` : ''} ${OPS.find(o => o[0] === c.op)![1]} ${c.value}${m.unit === 'pct' ? '%' : m.unit === 'pp' ? ' pp' : m.unit === 'x' ? 'x' : m.unit === 'n' ? ` of ${k}` : m.unit === 'd' ? ' days' : m.unit === 'num' ? '' : ' cr'}`
}
function show(v: number | null, c: Condition) {
  const m = metric(c.metric)!
  if (v == null) return '–'
  if (m.unit === 'cr') return money(v)
  if (m.unit === 'pct') return fmt(v, 'pct')
  if (m.unit === 'pp') return signed(v, 'pp')
  if (m.unit === 'x') return `${v.toFixed(2)}x`
  if (m.unit === 'd') return `${v} days`
  if (m.unit === 'num') return v.toFixed(1)
  return `${v} of ${c.years ?? m.years![0]}`
}

/** Screens: a query builder over the companies in your library, by rules, in the browser (screens.ts). */
export default function Screens({ models, error }: { models: ModelSummary[] | null; error: string | null }) {
  const [saved, setSaved] = useState<Saved | null>(null)
  const [loadErr, setLoadErr] = useState<string | null>(null)
  const [draft, setDraft] = useState<Screen>(() => fromPreset(PRESETS[0]))
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 }>({ key: 'upside', dir: -1 })
  const [msg, setMsg] = useState<ReactNode>(null)
  const [on, setOn] = useState(() => { const v = readView(location.search); return { tag: v.tag, list: v.list, index: v.index } }) // run on a tag, list or index: ?tag=, ?list=, ?index=
  const book = useTags()
  const ix = useIndexFilter(models, on.index)
  useEffect(() => { // the address keeps the tag or list, so Coverage can link here and it can be bookmarked
    if (location.pathname !== '/screens') return
    const url = `/screens${viewSearch({ ...on, sector: '', industry: '', group: 'none' }, location.search)}${location.hash}`
    if (url !== location.pathname + location.search + location.hash) history.replaceState(history.state, '', url)
  }, [on])
  const load = () => api<Saved>('/api/screens').then(s => { setSaved(s); setLoadErr(null) }).catch(e => setLoadErr((e as Error).message))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [])

  const rows = useMemo(() => on.tag || on.list || on.index ? filterRows(models ?? [], book, { ...on, sector: '', industry: '', group: 'none' }, ix.members) : models ?? [], [models, book, on, ix.members])
  const among = on.tag ? ` tagged “${on.tag}”` : on.list ? ` in the list “${on.list}”` : on.index ? ` in ${on.index}` : ''
  const hits = useMemo(() => run(draft, rows), [draft, rows])
  const passing = hits.filter(h => h.pass)
  const conds = draft.groups.flatMap(g => g.conditions)
  const cols = [...new Map(conds.filter(c => !['upside'].includes(c.metric)).map(c => [colKey(c), c])).values()]
  const sorted = [...passing].sort((a, b) => {
    const v = (h: Hit) => sort.key === 'name' ? null : sort.key === 'upside' ? upside(h.row) : sort.key === 'cmp' ? h.row.price ?? null
      : sort.key === 'fv' ? h.row.values?.base ?? null : h.values[sort.key] ?? null
    if (sort.key === 'name') return sort.dir * name(a.row).localeCompare(name(b.row))
    const x = v(a), y = v(b)
    return x == null ? (y == null ? 0 : 1) : y == null ? -1 : sort.dir * (x - y)
  })
  const untested = hits.filter(h => !h.pass && h.missing)
  const years = [...new Set(rows.flatMap(r => r.history?.years ?? []))].filter(y => /^FY\d{4}$/.test(y)).sort().reverse()
  const yearOk = draft.year == null || draft.year === years[0] ? null : draft.year

  const put = async (screens: Screen[], done: ReactNode) => {
    try { setSaved(await api<Saved>('/api/screens', postJson({ screens }))); setMsg(done); return true }
    catch (e) { setMsg(<span className="bad">Not saved: {(e as Error).message}</span>); return false }
  }
  const list = saved?.screens ?? []
  const mine = list.find(s => s.id === draft.id)
  const saveIt = async (asNew: boolean) => {
    let n = draft.name.trim()
    if (!n) { setMsg(<span className="bad">Name the screen first.</span>); document.getElementById('scr-name')?.focus(); return }
    // no two saved screens share a name: a copy of "Mine (2)" becomes "Mine (3)", not "Mine (2) (2)"
    const base = n.replace(/ \(\d+\)$/, '')
    for (let k = 2; list.some(x => x.name === n && (asNew || x.id !== mine?.id)); k++) n = `${base} (${k})`
    const s = { ...draft, name: n, id: !asNew && mine ? draft.id : newId(n) }
    if (await put(mine && !asNew ? list.map(x => x.id === s.id ? s : x) : [...list, s], `Saved “${n}”.`)) setDraft(s)
  }
  const remove = () => {
    if (!mine) return
    const before = list
    put(list.filter(x => x.id !== mine.id), <>Deleted “{mine.name}”. <button type="button" className="link" onClick={() => put(before, `Restored “${mine.name}”.`)}>Undo</button></>)
      .then(ok => { if (ok) setDraft(d => ({ ...d, id: '' })) })
  }
  const setGroup = (i: number, f: (g: Group) => Group) => setDraft(d => ({ ...d, groups: d.groups.map((g, j) => j === i ? f(g) : g) }))
  const setCond = (gi: number, ci: number, c: Partial<Condition>) => setGroup(gi, g => ({ ...g, conditions: g.conditions.map((x, j) => j === ci ? { ...x, ...c } : x) }))
  const n = hits.length
  const edited = !draft.id && PRESETS.some(p => p.name === draft.name && !same(draft, fromPreset(p))) // a ready-made screen with its conditions changed
  const addGroup = <button type="button" className="btn" onClick={() => setDraft(d => ({ ...d, groups: [...d.groups, { join: 'and', conditions: [blank()] }] }))} disabled={draft.groups.length >= 10}>+ Group</button>

  const answer = models == null ? null : !n && among ? <>No company in your library is{among}. Run the screen on every company instead, or tag some on Coverage.</>
    : !n ? 'Your library is empty: add companies, then screen them here.'
    : !conds.length ? <>No conditions yet: {n === 1 ? <>the one company in your library is listed</> : <>all <b className="num">{n}</b> companies in your library are listed</>}.</>
    : <><b className="num">{passing.length}</b> of {n} {n === 1 ? 'company' : 'companies'} in your library{among} pass{passing.length === 1 ? 'es' : ''} <b>{draft.name || 'this screen'}</b>{edited ? ' (edited)' : ''}
      {yearOk ? ` (reported figures for ${yearOk})` : ''}{untested.length ? `; ${untested.length} could not be tested on every condition for lack of data` : ''}.</>

  return (
    <main id="main" className="page screens" tabIndex={-1}>
      <PageHead label="Library" title="Screens"
        purpose={<>Find companies in your library by reported figures, valuation at <T k="cmp" />, price technicals and shareholding, combined with AND and OR.</>}
        loading={models == null} answer={answer}
        next={<a className="btn" href="/add">Add company</a>} />
      {error && <p className="notice-bar inline bad" role="alert">{error}</p>}
      {saved?.damaged && <p className="notice-bar inline bad" role="alert"><code>screens.json</code> in the models folder is damaged, so no saved screens are
        shown and nothing will be saved over it. Move the file away (or fix it) and reload.</p>}

      <section className="blk" aria-labelledby="scr-pre-h">
        <h2 id="scr-pre-h">Ready-made screens</h2>
        <ul className="scr-cards">{PRESETS.map(p => {
          const k = p.pending ? null : run(fromPreset(p), rows).filter(h => h.pass).length
          const on = !p.pending && !draft.id && same(draft, fromPreset(p)) // an edited preset is no longer this card
          return <li key={p.name}><button type="button" className="scr-card" aria-pressed={on} aria-disabled={!!p.pending || undefined}
            onClick={() => { if (!p.pending) { setDraft(fromPreset(p)); setMsg(null) } }}>
            <b>{p.name}</b><span className="small muted">{p.why}</span>
            <span className="scr-n">{p.pending ? p.pending : models == null ? '…' : `${k} of ${n} pass`}</span></button></li>
        })}</ul>
      </section>

      {(loadErr || list.length > 0) && <section className="blk" aria-labelledby="scr-saved-h">
        <h2 id="scr-saved-h">Your screens <span className="cnt">{list.length}</span></h2>
        {loadErr ? <p className="bad" role="alert">Couldn’t load saved screens: {loadErr} <button type="button" className="link" onClick={load}>Try again</button></p>
          : <ul className="scr-saved">{list.map(s => <li key={s.id}>
              <button type="button" className="btn" aria-pressed={draft.id === s.id} onClick={() => { setDraft(structuredClone(s)); setMsg(null) }}>{s.name}</button>
              <span className="small muted">{run(s, rows).filter(h => h.pass).length} pass · {s.groups.flatMap(g => g.conditions).map(words).join(s.join === 'or' || s.groups.some(g => g.join === 'or') ? '; ' : ' and ')}</span></li>)}</ul>}
      </section>}

      <section className="blk scr-build" aria-labelledby="scr-b-h">
        <h2 id="scr-b-h">Conditions</h2>
        <div className="scr-top">
          <div className="field"><label className="field-l" htmlFor="scr-name">Screen name</label><span className="field-box">
            <input id="scr-name" className="field-in" value={draft.name} maxLength={80} onChange={e => setDraft(d => ({ ...d, name: e.target.value }))} autoComplete="off" /></span></div>
          <div className="field"><label className="field-l" htmlFor="scr-year">Reported year</label>
            <select id="scr-year" className="sel" value={draft.year ?? ''} onChange={e => setDraft(d => ({ ...d, year: e.target.value || null }))}>
              <option value="">Latest reported (each company)</option>
              {years.map(y => <option key={y} value={y}>{y}</option>)}</select>
            <span className="field-hint">Valuation at CMP is always today’s</span></div>
          <div className="field"><label className="field-l" htmlFor="scr-on">Run on</label>
            <select id="scr-on" className="sel" value={pickOf(on)} onChange={e => setOn(pickTo(e.target.value))}>
              <option value="">Every company in your library</option><PickOptions b={book} value={pickOf(on)} indices /></select>
            <span className="field-hint">Your tags and lists (make them on Coverage), or an NSE index</span>
            {ix.note && <span className="field-hint" role="status">{ix.note}</span>}</div>
          {draft.groups.length > 1 && <div className="field"><label className="field-l" htmlFor="scr-join">Companies must pass</label>
            <select id="scr-join" className="sel" value={draft.join} onChange={e => setDraft(d => ({ ...d, join: e.target.value as 'and' | 'or' }))}>
              <option value="and">All groups (AND)</option><option value="or">Any group (OR)</option></select></div>}
        </div>
        {draft.groups.map((g, gi) => <fieldset key={gi} className={draft.groups.length > 1 ? 'scr-group' : 'scr-group one'}>
          <legend className={draft.groups.length > 1 ? undefined : 'sr'}>{draft.groups.length > 1 ? <>Group {gi + 1}{gi > 0 && <span className="scr-join"> {draft.join === 'or' ? 'OR' : 'AND'}</span>}</> : 'Conditions'}</legend>
          {g.conditions.length > 1 && <label className="scr-gjoin">Pass <select className="sel" value={g.join} onChange={e => setGroup(gi, x => ({ ...x, join: e.target.value as 'and' | 'or' }))}>
            <option value="and">all of these (AND)</option><option value="or">any of these (OR)</option></select></label>}
          {!g.conditions.length && <p className="small muted">No conditions in this group, so it is skipped. Add one, or remove the group.</p>}
          <ol className="scr-conds">{g.conditions.map((c, ci) => <Cond key={ci} c={c} n={ci + 1} of={draft.groups.length > 1 ? gi + 1 : null} uid={`${gi}-${ci}`} join={ci ? g.join : null}
            onChange={x => setCond(gi, ci, x)} onRemove={() => setGroup(gi, x => ({ ...x, conditions: x.conditions.filter((_, j) => j !== ci) }))} />)}</ol>
          <div className="scr-gact">
            <button type="button" className="btn" onClick={() => setGroup(gi, x => ({ ...x, conditions: [...x.conditions, blank()] }))} disabled={g.conditions.length >= 20}>+ Condition</button>
            {draft.groups.length === 1 && addGroup}
            {draft.groups.length > 1 && <button type="button" className="btn scr-quiet" onClick={() => setDraft(d => ({ ...d, groups: d.groups.filter((_, j) => j !== gi) }))}>Remove group {gi + 1}</button>}
          </div>
        </fieldset>)}
        <div className="scr-act">
          {draft.groups.length > 1 && addGroup}
          {msg ? <p className="small" role="status">{msg}</p> : saved && !list.length && <p className="small muted">Saved screens show above, under Your screens.</p>}
          <span className="scr-save">
            <button type="button" className="primary" onClick={() => saveIt(false)}>{mine ? 'Save' : 'Save screen'}</button>
            <Menu label="More: save as new, delete, start over" items={[
              ...mine ? [{ label: 'Save as new', onClick: () => void saveIt(true) }] : [],
              { label: 'Start over', onClick: () => { setDraft({ id: '', name: 'New screen', join: 'and', year: null, groups: [{ join: 'and', conditions: [blank()] }] }); setMsg(null) } },
              ...mine ? [{ label: `Delete “${mine.name}”`, onClick: remove, danger: true }] : []]} />
          </span>
        </div>
      </section>

      <section className="blk" aria-labelledby="scr-r-h">
        <div className="strip-head"><h2 id="scr-r-h">Results <span className="cnt">{passing.length}</span></h2>
          {passing.length > 0 && <button type="button" className="btn" onClick={() => downloadCsv(`screen-${(draft.name || 'results').replace(/[^\w-]+/g, '-').slice(0, 60)}.csv`, resultsCsv(sorted, cols))}>{DL}Download CSV</button>}</div>
        {models != null && !n ? <EmptyState title="No companies in your library yet" action={<a className="primary" href="/add">Add company</a>}>
            Screens run over the companies you have added; each one brings its reported years, CMP and fair values.</EmptyState>
          : !passing.length ? <p className="muted scr-none">No company in your library passes. Loosen a condition, switch AND to OR, or add more companies.</p>
          : <TableWrap label="Companies that pass">
            <table className="scr-table">
              <thead><tr>
                <Th k="name" sort={sort} setSort={setSort} first>Company</Th>
                <Th k="cmp" sort={sort} setSort={setSort}><T k="cmp" /></Th>
                <Th k="fv" sort={sort} setSort={setSort}>Base <T k="fv" /></Th>
                <Th k="upside" sort={sort} setSort={setSort}><T k="updown">Upside</T></Th>
                {cols.map(c => <Th key={colKey(c)} k={colKey(c)} sort={sort} setSort={setSort}>{head(c)}</Th>)}
              </tr></thead>
              <tbody>{sorted.map(h => <tr key={h.row.id}>
                <th scope="row"><a href={pathOf(slugOf(h.row.id), 'summary')}>{name(h.row)}</a>
                  <span className="pf-sym">{[h.row.symbol, h.row.industry].filter(Boolean).join(' · ')}</span></th>
                <td className="mkt">{h.row.price != null ? rs(h.row.price) : '–'}</td>
                <td className="ours">{h.row.values?.base != null ? rs(h.row.values.base) : '–'}</td>
                <td className="ours">{fmt(upside(h.row), 'pct')}</td>
                {cols.map(c => <td key={colKey(c)}>{h.values[colKey(c)] == null && notRead(h.row, c.metric)
                  ? <a href={pathOf(slugOf(h.row.id), 'ownership')}>Not read yet</a>
                  : h.values[colKey(c)] == null && tradesNotRead(h.row, c.metric) ? <a href="/insiders">Not read yet</a> : show(h.values[colKey(c)] ?? null, c)}</td>)}
              </tr>)}</tbody>
            </table>
          </TableWrap>}
        {untested.length > 0 && <details className="fold"><summary>Not tested on every condition for lack of data ({untested.length})</summary>
          <ul className="kpi-list">{untested.map(h => {
            const gap = cols.filter(c => h.values[colKey(c)] == null), unread = gap.some(c => notRead(h.row, c.metric)),
              trades = gap.some(c => tradesNotRead(h.row, c.metric)), rest = gap.filter(c => !notRead(h.row, c.metric) && !tradesNotRead(h.row, c.metric))
            return <li key={h.row.id}><span><a href={pathOf(slugOf(h.row.id), rest.length ? 'financials' : unread ? 'ownership' : 'events')}>{name(h.row)}</a>:{' '}
              {rest.length > 0 && <>no {rest.map(c => metric(c.metric)!.short).join(', ')}{yearOk ? ` for ${yearOk}` : ''}{unread || trades ? '; ' : ''}</>}
              {unread && <>shareholding not read yet: <a href={pathOf(slugOf(h.row.id), 'ownership')}>open its Shareholding page</a>{trades ? '; ' : ''}</>}
              {trades && (HOSTED ? <>insider trades are read only by the app on your computer</>
                : <>insider trades not read yet: <a href="/insiders">Refresh all on Insiders &amp; deals</a></>)}</span></li>
          })}</ul></details>}
        <details className="fold"><summary>How screens read each company</summary>
        <p className="small">{HOSTED ? 'Saved screens stay in this browser.' : <>Saved screens are kept in <code>models/screens.json</code>.</>} Rules only; analysis, not a recommendation.</p>
        <p className="small">Each company is read at its latest saved version: reported figures for {yearOk ?? 'its latest reported year'} (consolidated where filed;
          ROE, ROCE and net debt/EBITDA as the model computes them), CMP and bear/base/bull fair values as on Coverage, and P/E, EV/EBITDA and P/B at CMP on the last
          reported year. A CAGR needs both ends positive; “years grew” counts the years with growth in the window; CFO/PAT is cumulative over the window.
          Technicals (moving averages, RSI, crosses, 52-week range, relative strength against the Nifty 50, traded value)
          are read on the daily prices saved with each model, as of their last day; fetch prices on Price &amp; market risk to add or refresh them.
          Delivery % (the share of traded shares actually delivered, not bought and sold again the same day) and turnover are NSE’s own figures for the last trading day, from its published end-of-day file.
          Shareholding (promoter, FPI, DII and mutual fund stakes as % of all shares; pledge as % of the promoter holding) is the latest quarter’s filing read for each company,
          against the same quarter a year earlier; it is kept when you open a company’s Shareholding page{HOSTED ? '' : ' and refreshed by the scheduled checks once a quarter'}.
          A company whose shareholding hasn’t been read yet is not counted as zero: it fails the condition and is listed above with a link to read it.
          Promoter net buying is the promoters’ purchases less their sales in NSE’s insider-trade filings (<T k="pit">SEBI PIT</T>), as last read on this computer
          ({HOSTED ? 'the online app doesn’t read them' : <>Refresh all on <a href="/insiders">Insiders &amp; deals</a>, or a company’s Events page</>}); % of all shares uses the share count in those filings.
          A company without a value for a condition fails it. EBITDA, ROCE, debt and net cash are not tested for banks and NBFCs.</p>
        </details>
      </section>
    </main>
  )
}

/** The results as shown, for Excel: CMP and fair value in rupees a share, percentages as 12.5. */
function resultsCsv(hits: Hit[], cols: Condition[]): string {
  const r2 = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? null : Math.round(v * 100) / 100
  const val = (v: number | null | undefined, c: Condition) => { const u = metric(c.metric)!.unit; return r2(v == null ? null : u === 'pct' || u === 'pp' ? v * 100 : v) }
  const label = (c: Condition) => { const m = metric(c.metric)!, k = m.years ? c.years ?? m.years[0] : null; return `${m.short}${k ? ` ${k}Y` : ''}${UNIT[m.unit] ? ` (${UNIT[m.unit]})` : ''}` }
  return csv([['Company', 'NSE symbol', 'Industry', 'CMP (Rs)', 'Base FV (Rs)', 'Upside to base FV (%)', ...cols.map(label)],
    ...hits.map(h => { const u = upside(h.row); return [h.row.company, h.row.symbol ?? h.row.ticker ?? '', h.row.industry ?? '', r2(h.row.price), r2(h.row.values?.base),
      u == null ? null : Math.round(u * 1000) / 10, ...cols.map(c => val(h.values[colKey(c)], c))] })])
}

const upside = (r: ModelSummary) => r.price && r.price > 0 && r.values?.base && r.values.base > 0 ? r.values.base / r.price - 1 : null
const head = (c: Condition) => {
  const m = metric(c.metric)!, k = m.years ? c.years ?? m.years[0] : null
  return <>{m.short}{k ? <span className="pf-sub">{m.unit === 'n' ? `last ${k}Y` : `${k}Y`}</span> : null}</>
}

/** A sortable column head: a button, with aria-sort on the cell. */
function Th({ k, sort, setSort, first, children }: { k: string; sort: { key: string; dir: 1 | -1 }; setSort: (s: { key: string; dir: 1 | -1 }) => void; first?: boolean; children: ReactNode }) {
  const on = sort.key === k
  return <th scope="col" aria-sort={on ? (sort.dir === 1 ? 'ascending' : 'descending') : undefined} className={first ? 'scr-first' : undefined}>
    <button type="button" className="scr-sort" onClick={() => setSort({ key: k, dir: on ? (sort.dir === 1 ? -1 : 1) : k === 'name' ? 1 : -1 })}>
      {children}<span aria-hidden="true">{on ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}</span></button></th>
}

/** One condition: metric, window (where it has one), operator, value in the metric's unit, remove. */
function Cond({ c, n, of, uid, join, onChange, onRemove }: { c: Condition; n: number; of: number | null; uid: string; join: 'and' | 'or' | null; onChange: (c: Partial<Condition>) => void; onRemove: () => void }) {
  const m = metric(c.metric)!
  const [text, setText] = useState(String(c.value))
  useEffect(() => { if (parse(text) !== c.value) setText(String(c.value)) }, [c]) // a new condition in this row (one removed above it, a screen loaded) brings its own value // eslint-disable-line react-hooks/exhaustive-deps
  const bad = parse(text) == null
  const groups = [...new Set(METRICS.map(x => x.group))]
  const id = (s: string) => `scr-${s}-${uid}`
  return (
    <li className="scr-cond">
      <span className="scr-j" aria-hidden="true">{join ? join.toUpperCase() : ''}</span>
      <label className="sr" htmlFor={id('m')}>Condition {n}: metric</label>
      <select id={id('m')} className="sel scr-m" value={c.metric} onChange={e => {
        const x = metric(e.target.value)!
        onChange({ metric: x.key, years: x.years?.[0], value: x.key === c.metric ? c.value : x.unit === 'pct' ? 15 : x.unit === 'pp' ? 5 : x.unit === 'x' ? 1 : x.unit === 'n' ? x.years![0] : x.unit === 'num' ? 50 : x.unit === 'd' ? 30 : 0 })
      }}>
        {groups.map(g => <optgroup key={g} label={g}>{METRICS.filter(x => x.group === g).map(x =>
          <option key={x.key} value={x.key} disabled={!!x.pending}>{x.label}{x.pending ? ` (${x.pending.toLowerCase()})` : ''}</option>)}</optgroup>)}
      </select>
      {m.years ? <><label className="sr" htmlFor={id('y')}>Window</label>
        <select id={id('y')} className="sel scr-y" value={c.years ?? m.years[0]} onChange={e => onChange({ years: Number(e.target.value), ...(m.unit === 'n' ? { value: Number(e.target.value) } : {}) })}>
          {[...m.years].sort((a, b) => a - b).map(k => <option key={k} value={k}>{m.unit === 'n' ? `of last ${k} years` : k === 1 ? 'over 1 year' : `over ${k} years`}</option>)}</select></> : <span className="scr-y" aria-hidden="true" />}
      <label className="sr" htmlFor={id('o')}>Operator</label>
      <select id={id('o')} className="sel scr-o" value={c.op} onChange={e => onChange({ op: e.target.value as Condition['op'] })}>
        {OPS.map(([o, s]) => <option key={o} value={o}>{s}</option>)}</select>
      <span className="field-box scr-v"><label className="sr" htmlFor={id('v')}>Value, {UNIT[m.unit]}</label>
        <input id={id('v')} className="field-in" value={text} inputMode="decimal" autoComplete="off" aria-invalid={bad || undefined}
          aria-describedby={bad ? id('e') : undefined}
          onChange={e => { setText(e.target.value); const v = parse(e.target.value); if (v != null) onChange({ value: v }) }} />
        <span className="field-u" aria-hidden="true">{UNIT[m.unit]}</span></span>
      <button type="button" className="btn scr-x" onClick={onRemove} aria-label={`Remove condition ${n}${of ? ` of group ${of}` : ''}`}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg></button>
      {bad && <span id={id('e')} className="field-hint scr-hint bad">Type a number; the screen uses {c.value} until then.</span>}
      {m.cmp && <span className="field-hint scr-hint">{m.hint ?? 'at today’s CMP'}</span>}
    </li>
  )
}
