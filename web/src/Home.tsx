import { TodayPanel } from './Today'
import { CalendarPanel } from './Calendar'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Confirm, DL, Menu, NotAdvice, Scale, ScaleHead, ScaleKey, Verdict, latestOf, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, clock, fmt, postJson, properName, rs, gap, signed, verdict, when, px, type AutoState, type ModelSummary, type VerdictKind, type WatchList } from './lib'
import { ago, streamFetch } from './Fetch'
import { fy, qfy } from './lib'
import { Q_WORD, quarterWords } from './Tracking'
import { T } from './Term'
import { isSimple, word } from './view'
import { Prices, Spark, WatchSection } from './Watch'
import { AddAlert, AlertsSection, targetOf, useAlerts } from './Alerts'
import { NO_SECTOR, coverageCsv, filterRows, groupRows, readView, sectors, viewSearch, type Group, type View } from './library'
import { PickOptions, TagSheet, pickOf, pickTo, useTags } from './Tags'
import { downloadCsv } from './csv'
import { useIndexFilter } from './Indices'
import { compareHref } from './compare'
import AddPage, { type BuildApi, type OnAdd } from './Add'
import { Notice } from './ui/Notice'

const HOSTED = import.meta.env.VITE_DEMO === '1'

interface Props {
  models: ModelSummary[] | null
  error: string | null
  build: BuildApi
  onAdd: OnAdd
  onWatch: (s: string) => void
  watch: WatchList | null
  setWatch: (w: WatchList) => void
  watchMsg: ReactNode
  onDeleted: (ids: string[]) => void
  onChecked: (saved: { id: string; saved_at: string }[]) => void // "Check all for new results" saved these versions
  onReload: () => void // prices were refreshed, or the list failed: list again
}

const SORTS = { cheap: 'Base FV upside', flags: 'Most red flags', changed: 'Recently changed', name: 'A–Z' } as const
type Sort = keyof typeof SORTS
type Chip = 'all' | VerdictKind | 'results' | 'draft' | 'flags'
const PREFS = 'financial-model:coverage' // the sort and chip you last chose, this browser only
function pref<T extends string>(key: 'sort' | 'filter', ok: readonly T[], dflt: T): T {
  try { const v = JSON.parse(localStorage.getItem(PREFS) ?? '{}')[key]; return ok.includes(v) ? v : dflt } catch { return dflt }
}
const CHIPS: [Chip, (n: number) => string][] = [
  ['cheap', n => `${n} ${word('below_bear')}`], ['range', n => `${n} ${word('within_range')}`],
  ['dear', n => `${n} ${word('above_bull')}`], ['fix', n => `${n} valuation${n === 1 ? '' : 's'} unavailable`],
  ['results', n => `${n} new result${n === 1 ? '' : 's'}`], ['flags', n => `${n} with red flags`], ['draft', n => `${n} not reviewed`],
]
const kindOf = (m: ModelSummary) => verdict(m.price, m.values).kind
const matches = (c: Chip, m: ModelSummary) => c === 'all' ? true : c === 'results' ? !!m.new_results?.length : c === 'draft' ? !m.reviewed_at : c === 'flags' ? (m.flags ?? 0) > 0 : kindOf(m) === c

/** Coverage: each company with CMP against fair value on one shared scale, the filter chips, prices, Check all,
 * sort; the watchlist below. With no company yet it is the first-run screen. */
export default function Home({ models, error, build, onAdd, onWatch, watch, setWatch, watchMsg, onDeleted, onChecked, onReload }: Props) {
  const [sort, setSort] = useState<Sort>(() => pref('sort', Object.keys(SORTS) as Sort[], 'cheap'))
  const [chip, setChip] = useState<Chip>(() => pref('filter', ['all', 'cheap', 'range', 'dear', 'fix', 'none', 'results', 'flags', 'draft'], 'all'))
  useEffect(() => { try { localStorage.setItem(PREFS, JSON.stringify({ sort, filter: chip })) } catch { /* private window */ } }, [sort, chip])
  const [view, setView] = useState<View>(() => readView(location.search)) // tag, list, sector and grouping: in the address
  const [picked, setPicked] = useState<Set<string>>(() => new Set()) // companies picked for a change to all of them
  const [tagging, setTagging] = useState<{ slugs: string[]; title: string } | null>(null)
  const book = useTags()
  const alerts = useAlerts()
  const ix = useIndexFilter(models, view.index) // ?index=Nifty 50: NSE's list of it today
  useEffect(() => { // the address keeps the view, so it can be bookmarked; no new Back step for each change
    if (location.pathname !== '/') return
    const url = `/${viewSearch(view, location.search)}${location.hash}`
    if (url !== location.pathname + location.search + location.hash) history.replaceState(history.state, '', url)
  }, [view])
  const [gone, setGone] = useState<ModelSummary | null>(null)
  const [delError, setDelError] = useState<string | null>(null)
  const head = useRef<HTMLHeadingElement>(null)
  useEffect(() => { // back on the list from a company: focus its heading, like any page change (not on a cold load)
    if (models == null) return
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [models == null]) // eslint-disable-line react-hooks/exhaustive-deps

  if (models == null && !error) return (
    <main id="main" className="page" tabIndex={-1}>
      <h1 id="page-h" tabIndex={-1} className="h1">Coverage</h1>
      <ul className="cov skel" aria-label="Loading coverage" aria-busy="true">{[0, 1, 2].map(i => <li key={i} className="cov-row"><i /><i /><i /></li>)}</ul>
    </main>
  )
  if (error && !models?.length) return (
    <main id="main" className="page" tabIndex={-1}>
      <h1 id="page-h" tabIndex={-1} className="h1">Coverage</h1>
      <Notice kind="error" action={<button type="button" className="btn" onClick={onReload}>Try again</button>}>
        Couldn’t load coverage: {error.replace(/\.?$/, '.')} Your saved files are untouched.</Notice>
    </main>
  )
  if (!models!.length) return (
    <main id="main" className="page coverage-page" tabIndex={-1}>
      <p className="label">Library</p>
      <h1 id="page-h" tabIndex={-1} className="h1">Add your first company</h1>
      <p className="purpose">{HOSTED ? 'Upload its annual statements or a financials Excel export' : 'Build it from an NSE symbol, upload an Excel export'}, or
        open the sample. Every page is then built from it: <T k="dcf" /> fair value against <T k="cmp" />, the forecast, forensic checks and the evidence behind each number.</p>
      <AddPage first models={models} build={build} onAdd={onAdd} onWatch={onWatch} watchMsg={watchMsg} />
      {/* tickers watched from a Quick look, and their alerts, before any company is modelled */}
      {(watch?.watch.length || alerts?.alerts.length || location.hash === '#alerts') ? <AlertsSection models={[]} watch={watch?.watch ?? []} /> : null}
      {(!HOSTED || !!watch?.watch.length) && <WatchSection list={watch} models={[]} onChange={setWatch}
        prices={!!watch?.watch.length && <Prices models={[]} watch={watch.watch} onDone={onReload} />} />}
    </main>
  )

  const latest = latestOf(models)
  const scope = filterRows(latest, book, view, ix.members) // the tag, list, index, sector or industry chosen; the chips count within it
  const count = (c: Chip) => scope.filter(m => matches(c, m)).length
  const shown = scope.filter(m => matches(chip, m))
  const ratio = (m: ModelSummary) => (m.price && m.values?.base != null ? m.values.base / m.price : null)
  const by = (f: (m: ModelSummary) => number | null) => (x: ModelSummary, y: ModelSummary) => (f(y) ?? -Infinity) - (f(x) ?? -Infinity)
  shown.sort(sort === 'cheap' ? by(ratio) : sort === 'flags' ? by(m => m.flags ?? null)
    : sort === 'changed' ? by(m => (m.saved_at ? new Date(m.saved_at).getTime() : null)) : (x, y) => x.company.localeCompare(y.company))
  const groups = groupRows(shown, book, view.group)
  const secs = sectors(latest)
  const narrowed = !!(view.tag || view.list || view.index || view.sector || view.industry)
  const what = view.tag ? `tagged “${view.tag}”` : view.list ? `in “${view.list}”` : view.index ? `in ${view.index}` : ''
  const bySlug = new Map(latest.map(m => [slugOf(m.id), m]))
  const pickedRows = [...picked].map(s => bySlug.get(s)).filter((m): m is ModelSummary => !!m)
  const pick = (slug: string) => setPicked(p => { const n = new Set(p); if (!n.delete(slug)) n.add(slug); return n })
  const allPicked = shown.length > 0 && shown.every(m => picked.has(slugOf(m.id)))
  const named = (ms: ModelSummary[]) => [...ms].sort((x, y) => x.company.localeCompare(y.company)).map(m => slugOf(m.id))
  const download = () => downloadCsv(`coverage${view.tag ? `-${view.tag}` : view.list ? `-${view.list}` : view.index ? `-${view.index}` : ''}.csv`.replace(/[^\w.-]+/g, '-'), coverageCsv(groups, book, view.group))
  const versionsOf = (m: ModelSummary) => models!.filter(x => slugOf(x.id) === slugOf(m.id))
  const remove = async (m: ModelSummary) => {
    setDelError(null)
    const ids = versionsOf(m).map(x => x.id)
    try {
      for (const id of ids) await api(`/api/models/${id}`, { method: 'DELETE' })
      onDeleted(ids)
      head.current?.focus()
    } catch (e) { setDelError(`Couldn’t delete ${m.company}: ${(e as Error).message}`) }
  }
  const n = gone ? versionsOf(gone).length : 0

  return (
    <main id="main" className="page coverage-page" tabIndex={-1}>
      <div className="home-head">
        <div>
          <h1 id="page-h" tabIndex={-1} className="h1">Coverage</h1>
          <p className="purpose">Your {latest.length} {latest.length === 1 ? 'company' : 'companies'}: price against fair value, new results and red flags.</p>
          <Prices models={latest} watch={watch?.watch ?? []} onDone={onReload} />
        </div>
        <a className="primary big" href="/add">Add company</a>
      </div>

      <div className="chips" role="group" aria-label="Show only">
        <button type="button" className="chip-b" aria-pressed={chip === 'all'} onClick={() => setChip('all')}>All {scope.length}</button>
        {CHIPS.map(([c, words]) => {
          const k = count(c)
          return k > 0 || chip === c ? <button key={c} type="button" className={`chip-b c-${c}`} aria-pressed={chip === c} onClick={() => setChip(chip === c ? 'all' : c)}>{words(k)}</button> : null
        })}
      </div>

      <section className="cov-box" aria-labelledby="library-head">
        <h2 id="library-head" ref={head} tabIndex={-1} className="sr">Companies, {shown.length} shown</h2>
        <div className="cov-tools cov-org" role="group" aria-label="Filter and sort">
          <label>Show <select className="sel" value={pickOf(view)} onChange={e => setView(v => ({ ...v, ...pickTo(e.target.value) }))}>
            <option value="">All companies</option><PickOptions b={book} value={pickOf(view)} indices /></select></label>
          {(secs.length > 0 || view.sector || view.industry) && <label>Sector <select className="sel" value={view.industry ? `i:${view.industry}` : view.sector ? `s:${view.sector}` : ''}
            onChange={e => { const x = e.target.value; setView(v => ({ ...v, sector: x.startsWith('s:') ? x.slice(2) : '', industry: x.startsWith('i:') ? x.slice(2) : '' })) }}>
            <option value="">All sectors</option>
            {view.sector && !secs.some(([s]) => s === view.sector) && <option value={`s:${view.sector}`}>{view.sector} (none now)</option>}
            {view.industry && !secs.some(([, is]) => is.includes(view.industry)) && <option value={`i:${view.industry}`}>{view.industry} (none now)</option>}
            {secs.map(([s, is]) => <optgroup key={s} label={s}>{s !== NO_SECTOR && <option value={`s:${s}`}>All of {s}</option>}
              {is.map(i => <option key={i} value={`i:${i}`}>{i}</option>)}</optgroup>)}</select></label>}
          <label>Sort <select className="sel" value={sort} onChange={e => setSort(e.target.value as Sort)}>
            {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{k === 'cheap' && isSimple() ? 'Upside to expected estimate' : v}</option>)}</select></label>
          <details className="cov-more">
            <summary>More</summary>
            <div className="cov-more-body">
              <label>Group by <select className="sel" value={view.group} onChange={e => setView(v => ({ ...v, group: e.target.value as View['group'] }))}>
                <option value="none">None</option><option value="tag">Tag</option><option value="sector">NSE sector</option></select></label>
              <button type="button" className="btn" onClick={download} disabled={!shown.length}>{DL}Download CSV</button>
              {latest.some(m => m.symbol) && <AutoChecks />}
            </div>
          </details>
          {latest.some(m => m.symbol) && <CheckAll n={latest.filter(m => m.symbol).length} models={latest} onSaved={onChecked} />}
        </div>
        {book?.damaged && <Notice kind="error">tags.json in the models folder is damaged, so your tags and lists aren’t shown and nothing will be saved over it. Move the file away (or fix it) and reload.</Notice>}
        {ix.note && <p className="small muted" role="status">{ix.note}</p>}
        {narrowed && <p className="cov-for small">
          {what ? <>Companies {what}: </> : 'These companies: '}
          {what && <><a href={`/screens${viewSearch({ tag: view.tag, list: view.list, index: view.index, sector: '', industry: '', group: 'none' })}`}>Screen them</a> · </>}
          {what && <><a href={`/search${viewSearch({ tag: view.tag, list: view.list, index: view.index, sector: '', industry: '', group: 'none' })}`}>Search their filings</a> · </>}
          {scope.length > 1 && <><a href={compareHref(named(scope))}>Compare {scope.length > 5 ? 'the first five, A to Z' : 'them'}</a> · </>}
          {scope.length > 0 && <><AddAlert many={scope.map(targetOf)} label={`Add an alert to each of ${scope.length}`} className="link" /> · </>}
          <button type="button" className="link" onClick={() => setView(v => ({ ...v, tag: '', list: '', index: '', sector: '', industry: '' }))}>Show all</button></p>}
        {pickedRows.length > 0 && <div className="cov-bulk" role="region" aria-label="Picked companies">
          <b>{pickedRows.length} picked</b>
          <button type="button" className="btn" aria-haspopup="dialog"
            onClick={() => setTagging({ slugs: pickedRows.map(m => slugOf(m.id)), title: `Tags and lists for ${pickedRows.length} ${pickedRows.length === 1 ? 'company' : 'companies'}` })}>Tag or add to a list</button>
          {pickedRows.length > 1 && <a className="btn" href={compareHref(named(pickedRows))}>Compare{pickedRows.length > 5 ? ' the first five' : ''}</a>}
          <AddAlert many={pickedRows.map(targetOf)} label="Add an alert to each" />
          <button type="button" className="link" onClick={() => setPicked(new Set())}>Clear picks</button>
        </div>}
        <div className="cov-count small muted"><span>{shown.length} of {latest.length} companies{what ? ` ${what}` : ''}</span>
          <button type="button" className="link" onClick={() => setPicked(allPicked ? new Set() : new Set([...picked, ...shown.map(m => slugOf(m.id))]))}
            disabled={!shown.length}>{allPicked ? 'Unpick all' : `Pick all ${shown.length} shown`}</button>
          <ScaleKey /></div>
        <div className="cov-head" aria-hidden="true"><span>Company / expectations</span><ScaleHead /><span>Valuation</span><span>Risk / reporting</span></div>
        {shown.length === 0
          ? <p className="pad-s">No company matches. <button type="button" className="link" onClick={() => { setChip('all'); setView(v => ({ ...v, tag: '', list: '', index: '', sector: '', industry: '' })) }}>Show all {latest.length}</button></p>
          : groups.map(g => <div key={g.name} className="cov-gr">
            {view.group !== 'none' && <h3 className="cov-g">{g.name} <span className="small muted">{subtotal(g)}</span></h3>}
            <ul className="cov">{g.rows.map(m => <Row key={m.id} m={m} hist={watch?.history[slugOf(m.id)]} versions={versionsOf(m).length} onDelete={() => setGone(m)}
              tags={book?.tags[slugOf(m.id)] ?? []} onTag={t => setView(v => ({ ...v, tag: t, list: '', index: '' }))}
              picked={picked.has(slugOf(m.id))} onPick={() => pick(slugOf(m.id))}
              onTagging={() => setTagging({ slugs: [slugOf(m.id)], title: `Tags and lists for ${properName(m.company)}` })} />)}</ul></div>)}
        {delError && <Notice kind="error" alert>{delError}</Notice>}
      </section>

      <AlertsSection models={latest} watch={watch?.watch ?? []} />

      <TodayPanel models={latest} />

      <CalendarPanel models={latest} />

      <WatchSection list={watch} models={latest} onChange={setWatch} />
      {watchMsg && <p className="small" role="status">{watchMsg}</p>}
      <footer className="foot">
        <p>Valuation basis: FCFF DCF for non-financials; residual income for banks and NBFCs. Prices reflect their stated check time.
          Models save {HOSTED ? 'in this browser' : 'on this computer'}. Review assumptions and source evidence before relying on the analysis.</p>
        <NotAdvice />
      </footer>
      <TagSheet open={!!tagging} onClose={() => setTagging(null)} slugs={tagging?.slugs ?? []} title={tagging?.title ?? ''} />
      <Confirm open={!!gone} onClose={() => setGone(null)} onYes={() => gone && remove(gone)} yes="Delete"
        title={gone ? `Delete ${gone.company}?` : ''}
        body={<p>Its assumptions, research note, documents{n > 1 ? ` and ${n} versions` : ''} are deleted too. This can’t be undone.</p>} />
    </main>
  )
}

/** One company: name and state, the verdict, fair value against CMP on the shared scale, implied growth, red flags
 * and results. */
function Row({ m, hist, versions, onDelete, tags, onTag, picked, onPick, onTagging }: {
  m: ModelSummary; hist?: Parameters<typeof Spark>[0]['pts']; versions: number; onDelete: () => void
  tags: string[]; onTag: (t: string) => void; picked: boolean; onPick: () => void; onTagging: () => void
}) {
  const slug = slugOf(m.id)
  const v = m.values
  const g = gap(m.price, v?.base)
  const state = `${m.symbol || m.ticker || 'Uploaded statements'}${m.reviewed_at ? ' · reviewed' : ''}`
  const signs = m.flags ?? 0
  return (
    <li className="cov-row">
      <div className="c-name">
        <span className="c-top"><input type="checkbox" className="c-pick" checked={picked} onChange={onPick} aria-label={`Pick ${properName(m.company)}`} />
          <a className="c-open" href={pathOf(slug, 'summary')}>{properName(m.company)}</a></span>
        <span className="c-meta">{state}{m.new_results?.length ? <b> · new results</b> : null}</span>
        {tags.length > 0 && <span className="c-tags">{tags.map(t => <button key={t} type="button" className="c-tag" onClick={() => onTag(t)}
          aria-label={`Tag ${t}: show every company tagged ${t}`}>{t}</button>)}</span>}
        {v?.base != null && <p className="c-say">{assumes(m)}</p>}
      </div>
      {v?.base == null
        ? <div className="c-fix"><p className="c-say">Valuation unavailable: {m.why === 'final-year free cash flow is negative'
            ? 'terminal-year FCFF is negative, so TV is undefined.'
            : `${(m.why ?? 'open it for details').replace(/\.$/, '')}.`}</p>
            {m.why === 'final-year free cash flow is negative' || m.why?.startsWith('equity value is negative')
              ? <a className="btn" href={pathOf(slug, 'forecast', '', null, 'capex_pct')}>Review forecast</a>
              : <a className="btn" href={pathOf(slug, 'valuation', '', null, 'how')}>Details</a>}</div>
        : <div className="c-scale"><Scale price={m.price} bear={v.bear} base={v.base} bull={v.bull} /><Spark pts={hist} /></div>}
      <div className="c-vd">
        <span className="c-vd-top"><Verdict price={m.price} values={v} words={false} />{g && <b className="c-gap">{g}</b>}</span>
        {v?.base != null && <span className="c-num">{word('fv')} <b className="num ours">Rs {rs(v.base)}</b> · {m.price != null ? <>{word('cmp')} <b className="num mkt">Rs {rs(m.price)}</b></>
          : <a href={pathOf(slug, 'valuation', '', null, 'v-price')}>Enter {word('cmp')}</a>}</span>}
        <PriceNote m={m} />
      </div>
      <div className="c-look">
        <a href={pathOf(slug, 'risks')} className={signs ? 'warn' : undefined}>{m.flags == null ? 'Red flags' : signs ? `${signs} red flag${signs > 1 ? 's' : ''}` : 'No red flags'}</a>
        {m.results_to && !m.quarter?.status && <span>Results to {qfy(m.results_to)}</span>}
        {m.quarter?.status && <a href={pathOf(slug, 'tracking', '', null, 'quarter')} className={m.quarter.status === 'behind' ? 'warn' : undefined}
          title={quarterWords({ ...m.quarter, rev: m.quarter.revenue, pat: m.quarter.pat })}>
          {m.quarter.period} {fy(m.quarter.year)}: {Q_WORD[m.quarter.status].toLowerCase()}</a>}
      </div>
      <Menu label={`More for ${m.company}`} items={[
        { label: 'Open', href: pathOf(slug, 'summary') },
        { label: `Versions${versions > 1 ? ` (${versions})` : ''}`, href: pathOf(slug, 'versions') },
        { label: 'Tags and lists…', onClick: onTagging },
        { label: `Delete ${m.company}…`, onClick: onDelete, danger: true },
      ]} />
    </li>
  )
}

/** A group's subtotals: "4 companies · median upside +12.0% · 3 red flags in 2". */
function subtotal(g: Group): string {
  const n = g.rows.length
  return [`${n} ${n === 1 ? 'company' : 'companies'}`, g.upside == null ? 'no upside to base FV yet' : `median upside ${signed(g.upside, 'pct')}`,
    g.flags ? `${g.flags} red flag${g.flags === 1 ? '' : 's'}${n > 1 ? ` in ${g.flagged}` : ''}` : 'no red flags'].join(' · ')
}

/** "Price implies 13.5% revenue growth; your base case 5.8%." */
function assumes(m: ModelSummary): ReactNode {
  const ours = m.growth != null ? <>; your {word('base').toLowerCase()} case <span className="num">{fmt(m.growth, 'pct')}</span></> : null
  if (m.price == null) return 'No CMP yet.'
  if (m.implied_kind === 'roe') return m.implied == null ? <>No implied RoE.</>
    : <>Price implies RoE of <b className="num">{fmt(m.implied, 'pct')}</b>{ours}.</>
  if (m.implied == null) return <>Price implies growth outside −30% to +80%{ours}.</>
  return <>Price implies <b className="num">{fmt(m.implied, 'pct')}</b> revenue growth{ours}.</>
}

/** Where CMP came from, in one short line: saved or live (and how far it moved since the save), and NSE's official close. */
function PriceNote({ m }: { m: ModelSummary }) {
  if (!m.symbol && !m.ticker) return null
  const moved = m.price_live && m.price_saved && m.price != null ? m.price / m.price_saved - 1 : null
  const live = !m.price_live ? `CMP as saved, ${ago(m.price_at)}` : moved != null && Math.abs(moved) >= 0.005 ? `Live, ${signed(moved, 'pct')} since saved` : null
  const close = m.eod?.close != null ? `NSE close Rs ${px(m.eod.close)} (${when(m.eod.date).replace(/ \d{4}$/, '')})` : null
  return live || close ? <span className="small muted">{[live, close].filter(Boolean).join(' · ')}</span> : null
}

/** Scheduled checks: prices and new results for every company added by ticker, on app start and once a day while
 * the app runs (server, rules only); the last run in one line, and the setting to turn them off. */
function AutoChecks() {
  const [a, setA] = useState<AutoState | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api<AutoState>('/api/auto').then(setA).catch(() => setA(null)) }, [])
  if (!a) return null
  const flip = () => api<AutoState>('/api/auto', postJson({ enabled: !a.enabled })).then(x => { setA(x); setErr(null) })
    .catch(e => setErr((e as Error).message))
  const l = a.last
  return (
    <p className="small muted auto-line">
      <span>Scheduled checks {a.enabled ? 'on' : 'off'}{a.running ? ': checking now…'
        : l ? <>: last {clock(l.done_at)}, {l.new.length ? <>new results for {l.new.map((r, i) => <span key={r.id}>{i ? ', ' : ''}<a href={pathOf(slugOf(r.id), 'tracking')}>{properName(r.company)}</a></span>)}</> : 'nothing new'}{l.alerts ? <>, <a href="/#alerts">{l.alerts} alert{l.alerts > 1 ? 's' : ''} fired</a></> : null}{l.failed < 0 ? ', the run stopped early' : l.failed ? `, ${l.failed} couldn’t be reached` : ''}{a.next_at ? `; next ${clock(a.next_at)}` : ''}</>
        : a.enabled ? ': first run shortly after the app starts' : ''}.</span>{' '}
      <button type="button" className="link" onClick={flip} aria-describedby="auto-why">{a.enabled ? 'Turn off' : 'Turn on'}</button>
      <span id="auto-why" className="sr"> Checks NSE once a day for prices and new results, adds them and keeps your assumptions.</span>
      {err && <span role="alert"> {err}</span>}
    </p>
  )
}

interface CheckResult {
  id: string; company: string; status: 'new' | 'none' | 'skipped' | 'failed'; text: string; saved_at?: string
  kept?: string | null // failed: when the results the list still shows were last read from NSE
}

/** "Check all for new results": every company added by ticker, one after another (NSE once a second). New results
 * are saved as today's version with the forecast they replace kept for comparison; inputs never change. Stop keeps
 * what was saved so far. */
function CheckAll({ n, models, onSaved }: { n: number; models: ModelSummary[]; onSaved: (saved: { id: string; saved_at: string }[]) => void }) {
  const [state, setState] = useState<'idle' | 'running' | 'done' | 'stopped' | 'failed'>('idle')
  const [results, setResults] = useState<CheckResult[]>([])
  const [error, setError] = useState<string | null>(null)
  const [at, setAt] = useState<string | null>(null)
  const ctl = useRef<AbortController | null>(null)
  useEffect(() => () => ctl.current?.abort(), [])
  const run = () => {
    const c = new AbortController()
    ctl.current = c
    setState('running'); setResults([]); setError(null)
    const saved: { id: string; saved_at: string }[] = []
    streamFetch<{ step?: string; result?: CheckResult; error?: string; done?: true }>({}, c.signal, e => {
      if (e.result) { setResults(r => [...r, e.result!]); if (e.result.status === 'new') saved.push({ id: e.result.id, saved_at: e.result.saved_at! }) }
      if (e.error) { setError(e.error); setState('failed') }
      if (e.done) setState('done')
    }, '/api/track/check')
      .catch(e => { if ((e as Error).name !== 'AbortError') { setError((e as Error).message); setState('failed') } })
      .finally(() => { setAt(clock(new Date().toISOString())); if (saved.length) onSaved(saved) })
  }
  const running = state === 'running'
  const found = results.filter(r => r.status === 'new')
  const failed = results.filter(r => r.status === 'failed')
  const done = results.filter(r => r.status !== 'skipped').length
  const kept = failed.map(r => r.kept).filter((x): x is string => !!x).sort()[0]
  const lastSaved = models.map(m => m.saved_at).filter((x): x is string => !!x).sort().at(-1)
  return (
    <div className="check-all" aria-busy={running}>
      <button type="button" className="btn" onClick={run} disabled={running}>Check all for new results</button>
      <span className="small muted" role="status">{running ? <>Checking {Math.min(done + 1, n)} of {n}… <button type="button" className="link" onClick={() => { ctl.current?.abort(); setState('stopped') }}>Stop</button></>
        : state === 'done' ? <>Checked {at}: {found.length ? <>new results for {found.map((r, i) => <span key={r.id}>{i ? ', ' : ''}<a href={pathOf(slugOf(r.id), 'tracking')}>{r.company}</a></span>)}</> : 'nothing new'}{failed.length
          ? `; couldn’t reach NSE for ${failed.map(r => r.company).join(', ')}${kept ? `, the list shows results as of ${clock(kept)}` : ''}` : ''}.{failed.length ? <> <button type="button" className="link" onClick={run}>Try again</button></> : null}</>
        : state === 'stopped' ? `Stopped after ${done} of ${n}${found.length ? `; ${found.length} saved with new results` : ''}. The rest weren’t checked.`
        : state === 'failed' ? <>Couldn’t reach NSE at {at}: {error} The list shows results as of {lastSaved ? clock(lastSaved) : 'the last save'}. <button type="button" className="link" onClick={run}>Try again</button></>
        : <span className="sr">Polls NSE for the {n === 1 ? 'company' : `${n} companies`} added by ticker and adds any new results; assumptions are kept.</span>}</span>
    </div>
  )
}
