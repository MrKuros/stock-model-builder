import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { useAi, withFlagNotes, withNotes } from './Sources'
import NotePage, { shortName, subjectOf } from './Note'
import ModelView, { UPGRADED, inputName, type Upgrade } from './Model'
import Summary from './Summary'
import RisksPage from './Risks'
import Documents from './Documents'
import AskPage, { AskDock } from './Ask'
import { CompsValuation, FootballPage, PrecedentsPage } from './Deals'
import { LboPage, LenderNA } from './Lbo'
import { MergerPage } from './Merger'
import { QualityPage } from './Quality'
import { QoePage, SotpPage } from './Sotp'
import { RiskPage } from './Risk'
import { EventsPage } from './Events'
import { OwnershipPage } from './Ownership'
import { DividendsPage } from './Dividends'
import { GovernancePage } from './Governance'
import { SegmentsPage } from './Segments'
import { WhatChangedPage } from './WhatChanged'
import { MonteCarloPage, TearSheetPage } from './Outputs'
import Fundamentals from './Fundamentals'
import StatementsPage from './Statements'
import ValuationPage, { PricedIn } from './Valuation'
import { PeersSection, peerWords } from './Peers'
import BrowserPeers from './BrowserPeers'
import Scorecard from './Scorecard'
import { compareHref, peerSlugs } from './compare'
import { LenderFinancials, LenderImpliedPage, LenderValuationPage, isLender, lenderOf } from './Lender'
import { InsurerFinancials, InsurerValuationPage, LifeImpliedPage, insurerOf } from './Insurer'
import { BottomBar, CHECK, ViewChooser, ViewSwitch, Confirm, DL, GoTo, MARK, Menu, Next, PageHead, PhoneTop, Rail, Sheet, openFinder, openKeys, slugOf, toggleTheme, verdictWord, type Here, type MenuItem, type RailNote } from './Shell'
import { AddAlert, AlertBell, targetOf } from './Alerts'
import { TagSheet } from './Tags'
import { ago, pendingMerge, streamFetch } from './Fetch'
import { FeedResults } from './FeedResults'
import { Accuracy, Changed, QuarterCard, ResultsReview, VarianceSheet, latestScored, quarterWords, unreviewed } from './Tracking'
import { path } from './Draft'
import { HrefCtx, PAGES, REPORTED, STATEMENTS, pathOf, placed, type Href, type Page, type Route } from './route'
import type { SaveState } from './App'
import { T } from './Term'
import { isSimple, word } from './view'
import { EmptyState } from './ui/EmptyState'
import {
  NAMES, api, clock, fy, signed, qfy, defaultPaths, flat, fmt, gap, groupKeys, isAnnual, postJson, rs, seed, sevCounts, verdict, when, SCENARIOS,
  type Company, type Kind, type Filing, type ModelDoc, type ModelSummary, type Parsed, type Projection, type Proposal, type Scenario,
} from './lib'

const ORDER: Scenario[] = ['bear', 'base', 'bull']
/** Pages that read Indian exchange data (NSE/BSE filings, prices, F&O, holdings): "Indian companies only" for a US one. */
const INDIA_ONLY: Page[] = ['peers', 'scorecard', 'segments', 'market', 'ownership', 'board', 'events', 'dividends']
interface Effect { from: number | null; active: Scenario; at: number; undo: Pick<ModelDoc, 'scenarios' | 'assumption_sources' | 'valuation'> }
const HORIZONS = [3, 5, 7, 10]

interface Props {
  route: Route
  models: ModelSummary[] | null
  parsed: Parsed
  doc: ModelDoc
  setDoc: (f: (d: ModelDoc) => ModelDoc) => void
  setDefaults: (d: Record<string, number>) => void
  setParsed: (p: Parsed) => void // the dashboard payload again, after the filings changed
  save: SaveState
  notice: string | null
  onRetry: () => Promise<string | false>
  onRestore: (id?: string) => void // the open older version (or the one named) becomes today's (today's is kept)
  onNotice: () => void // dismiss the other-tab notice
  onDelete: () => Promise<void> // delete every version of this company (after a confirm), then go to the list
}

type Check = { state: 'idle' | 'running' | 'done'; msg: ReactNode }

/** One company: the rail, the company bar, the phone bars and its pages. Stays mounted while you move between pages,
 * so the projection and every input are kept; /api/project runs again only when an input changes. */
export default function Workspace({ route, models, parsed, doc, setDoc: setDocRaw, setDefaults, setParsed, save, notice, onRetry, onRestore, onNotice, onDelete }: Props) {
  const { company, years: histYears, drivers } = parsed
  const lender = isLender(parsed), life = insurerOf(parsed) === 'life'
  const { n, scenarios, valuation, filings, notes, flag_notes, assumption_sources, excluded_years } = doc
  const peers = doc.peers ?? null
  const track = doc.track ?? []
  const deals = doc.deals ?? null
  const slug = route.slug!
  const ai = useAi()
  // any change to what the numbers come from puts the note back to draft; an input changed without a new source
  // (a strip, a typed value) is yours: its source flips to "manual"
  // the effect bar: the value before an edit (a burst of edits to one case counts as one) and one level of Undo
  const effRef = useRef<Effect | null>(null)
  const mineRef = useRef<number | null>(null)
  const [effect, setEffect] = useState<Effect | null>(null)
  const setDoc = (f: (d: ModelDoc) => ModelDoc) => setDocRaw(d => {
    let x = f(d)
    if (x.scenarios !== d.scenarios && x.assumption_sources === d.assumption_sources) {
      const src = { ...d.assumption_sources }
      for (const s of SCENARIOS) for (const k of Object.keys(x.scenarios[s]))
        if (JSON.stringify(x.scenarios[s][k]) !== JSON.stringify(d.scenarios[s][k])) src[s] = { ...src[s], [k]: 'manual' }
      x = { ...x, assumption_sources: src }
    }
    if (x.scenarios !== d.scenarios || x.valuation !== d.valuation) {
      const e = effRef.current
      const keep = e && Date.now() - e.at < 1500 && e.active === d.active
      effRef.current = { from: keep ? e.from : mineRef.current, active: d.active, at: Date.now(),
        undo: keep ? e.undo : { scenarios: d.scenarios, assumption_sources: d.assumption_sources, valuation: d.valuation } }
      const now = effRef.current
      queueMicrotask(() => setEffect(now))
    }
    const moved = x.scenarios !== d.scenarios || x.valuation !== d.valuation || x.n !== d.n || x.filings !== d.filings
      || x.excluded_years !== d.excluded_years
    return moved && x.reviewed_at ? { ...x, reviewed_at: null } : x
  })
  const undo = () => {
    const e = effRef.current
    if (!e) return
    effRef.current = null
    setEffect(null)
    setDocRaw(d => ({ ...d, ...e.undo }))
  }
  const [projection, setProjection] = useState<{ data: Projection; signature: string } | null>(null)
  const projectionSignature = JSON.stringify({ company, scenarios, n, valuation, filings, notes, flag_notes, assumption_sources, excluded_years, peers, track, deals })
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [sheet, setSheet] = useState(false)
  const [tagging, setTagging] = useState(false) // Tags and lists, from the ⋯ menu
  const nHist = histYears.length

  useEffect(() => {
    const ctl = new AbortController()
    // the words' sources go too: they don't move a number, only the note's inputs hash (stale words)
    api<Projection>('/api/project', postJson({ company, scenarios, n, valuation, filings, notes, flag_notes, assumption_sources, excluded_years, peers, track, deals }, ctl.signal))
      .then(p => { if (!ctl.signal.aborted) { setProjection({ data: p, signature: projectionSignature }); setError(null) } })
      .catch(e => { if (e.name !== 'AbortError') { setProjection(null); setError(e.message) } })
    return () => ctl.abort()
  }, [projectionSignature]) // eslint-disable-line react-hooks/exhaustive-deps -- the same inputs as a new object (the doc normalised on open) must not ask twice

  // A filing attached or removed changes the history (payables, leases, cash-flow capex) and so the defaults; like
  // excluding a year, it never changes the assumptions by itself. The upgraded defaults are offered in one click.
  const filingIds = JSON.stringify([filings.map(f => [f.id, f.facts]), Object.entries(notes).filter(([k]) => k.startsWith('ar:') || k.startsWith('adj:'))])
  const seenIds = useRef(filingIds)
  const [upgrades, setUpgrades] = useState<Upgrade[]>([])
  const byKey = Object.fromEntries(drivers.map(d => [d[0], d]))
  useEffect(() => {
    if (filingIds === seenIds.current) return
    seenIds.current = filingIds
    const before = parsed.defaults
    api<Parsed>('/api/company', postJson({ company, excluded_years: doc.excluded_years, filings, notes }))
      .then(p => {
        setParsed(p)
        const keys = UPGRADED.filter(k => upgrades.some(u => u.key === k) || Math.abs((p.defaults[k] ?? 0) - (before[k] ?? 0)) > 1e-9)
        // a move too small to show (15.3% to 15.3%) isn't offered: the button would change nothing you can see
        const kind = (k: string) => (byKey[k]?.[2] ?? 'pct') as Upgrade['kind']
        setUpgrades(keys.filter(k => p.defaults[k] != null && fmt(scenarios.base[k]?.start ?? 0, kind(k)) !== fmt(p.defaults[k], kind(k)))
          .map(k => ({ key: k, label: byKey[k]?.[1] ?? k, kind: byKey[k]?.[2] ?? 'pct', from: scenarios.base[k]?.start ?? 0, to: p.defaults[k] })))
      })
      .catch(e => setError((e as Error).message))
  }, [filingIds]) // eslint-disable-line react-hooks/exhaustive-deps
  const applyUpgrades = () => {
    const next = Object.fromEntries(upgrades.map(u => [u.key, flat(u.to)]))
    const hist = Object.fromEntries(upgrades.map(u => [u.key, 'history']))
    setDoc(d => ({ ...d, scenarios: { base: { ...d.scenarios.base, ...next }, bull: { ...d.scenarios.bull, ...next },
      bear: { ...d.scenarios.bear, ...next } }, assumption_sources: Object.fromEntries(SCENARIOS.map(s => [s, { ...d.assumption_sources[s], ...hist }])) }))
    setUpgrades([])
  }
  const onProposals = (f: (ps: Proposal[]) => Proposal[]) =>
    setDoc(d => {
      const proposals = f(d.proposals)
      return { ...d, proposals, notes: withNotes(d.notes, proposals), flag_notes: withFlagNotes(proposals) }
    })

  const [pendingYear, setPendingYear] = useState<string | null>(null)
  const toggleYear = async (year: string) => {
    if (pendingYear) return
    const ex = doc.excluded_years
    const next = ex.includes(year) ? ex.filter(y => y !== year) : [...ex, year]
    setPendingYear(year)
    try {
      const d = await api<Record<string, number>>('/api/defaults', postJson({ company, excluded_years: next, filings, notes }))
      setDefaults(d)
      setDoc(doc => ({ ...doc, excluded_years: next }))
      // the rules' figures that moved are offered in one click (Use the new figures · Keep mine); nothing changes by itself
      const kind = (k: string) => (byKey[k]?.[2] ?? 'pct') as Upgrade['kind']
      setUpgrades(drivers.map(x => x[0]).filter(k => d[k] != null && fmt(d[k], kind(k)) !== fmt(scenarios.base[k]?.start ?? 0, kind(k))
        && fmt(d[k], kind(k)) !== fmt(parsed.defaults[k] ?? 0, kind(k)))
        .map(k => ({ key: k, label: byKey[k]?.[1] ?? k, kind: kind(k), from: scenarios.base[k]?.start ?? 0, to: d[k] })))
    } catch (e) { setError((e as Error).message) } finally { setPendingYear(null) }
  }

  // Check for new results (today's price, new results) or an Excel export's years: a new company; the assumptions stay
  // as they are (new filings move the defaults, which the Forecast and Risks pages then offer in one click)
  const onCompany = (p: Parsed | null, c: Company) => {
    if (p) setParsed({ ...p, company: c })
    else setParsed({ ...parsed, company: c })
    const add = p?.fetched?.filings ?? []
    setDoc(d => ({ ...d, company: c, filings: add.length ? [...d.filings, ...add.filter((f: Filing) => !d.filings.some(x => x.id === f.id))] : d.filings }))
  }
  // new results came in: the server recorded the forecast they replace (/api/track/apply); assumptions as they were
  const onResults = (p: Parsed, nd: ModelDoc) => {
    setParsed(p)
    setDoc(d => ({ ...d, company: nd.company, filings: nd.filings, track: nd.track, reviewed_at: nd.reviewed_at }))
  }

  // ---- Check for new results: today's price, then any results filed since; never changes an assumption ----
  const sym = company.source?.symbol || null
  // a US company (backend/sec.py) is checked at the SEC by its ticker, its price from Yahoo; '' symbol, so no NSE call
  const us = company.currency === 'USD' ? company.source?.ticker || null : null
  const ex = us ? 'us' : 'nse'
  const [chk, setChk] = useState<Check>({ state: 'idle', msg: null })
  const chkCtl = useRef<AbortController | null>(null)
  useEffect(() => () => chkCtl.current?.abort(), [])
  const href: Href = (page, anchor = '', sub = '') => pathOf(slug, page, sub, route.version, anchor)
  const check = async () => {
    if (!sym && !us) {
      if (import.meta.env.VITE_DEMO === '1') { setChk({ state: 'done', msg: <>This model uses your uploaded statements. <a href="/add#upload">Add a newer PDF or Excel file</a> to review updated financials. Live exchange checks are not connected.</> }); return }
      setChk({ state: 'done', msg: <>{shortName(company.name)} came from an Excel export, so there’s no NSE symbol to check. Add newer years from a newer export on <a href={href('documents')}>Documents</a>.</> })
      return
    }
    const s = company.source!
    const ctl = new AbortController()
    chkCtl.current = ctl
    setChk({ state: 'running', msg: null })
    try {
      const r = await api<{ price: number | null; shares: number | null; face_value: number | null; at: string; stale: boolean }>(`/api/${ex}/price`, postJson({ symbol: sym ?? us }, ctl.signal))
      if (r.stale) { // NSE didn't answer: the cache did. Never say "nothing new" for that
        setChk({ state: 'done', msg: <span className="bad">Couldn’t reach NSE: CMP is from {clock(r.at)} and new results weren’t checked. Model unchanged. <button type="button" className="link" onClick={check}>Try again</button></span> })
        return
      }
      const m = company.market ?? { price: null, shares: null, price_hist: [], shares_hist: [] }
      const c: Company = { ...company, market: { ...m, price: r.price ?? m.price, shares: r.shares ?? m.shares, face_value: r.face_value ?? m.face_value },
        source: { ...s, price_at: r.at } }
      let got: Parsed | null = null
      await streamFetch({ symbol: sym ?? us, company: c, documents: false, fresh: true }, ctl.signal, e => {
        if (e.company) got = e.company
        if (e.error) throw new Error(e.error)
      }, `/api/${ex}/fetch`)
      const p = got as Parsed | null
      const a = p && await api<{ doc: ModelDoc | null; years: string[]; quarter: string | null }>('/api/track/apply',
        postJson({ doc: { ...doc, company: c }, company: p.company, filings: p.fetched?.filings ?? [] }, ctl.signal))
      const at = clock(new Date().toISOString())
      if (p && a?.doc) {
        onResults({ ...p, company: a.doc.company }, a.doc)
        setChk({ state: 'done', msg: <>New results: {a.years.length ? a.years.map(fy).join(', ') : qfy(a.quarter!)}. Assumptions unchanged. <a href={href('tracking')}>Results tracking</a></> })
      } else {
        onCompany(null, c)
        setChk({ state: 'done', msg: `Checked ${at}: nothing new${Date.now() - new Date(r.at).getTime() > 60_000 ? ` (CMP from ${clock(r.at)}; NSE is polled at most every 15 minutes)` : ''}.` })
      }
    } catch (e) {
      if ((e as Error).name === 'AbortError') { setChk({ state: 'done', msg: 'Stopped. Nothing changed.' }); return }
      setChk({ state: 'done', msg: <span className="bad">Couldn’t check: {(e as Error).message} Model unchanged. <button type="button" className="link" onClick={check}>Try again</button></span> })
    }
  }
  const stopCheck = () => chkCtl.current?.abort()

  // ---- "Add these years to it" from Add company: merged here, so your inputs, notes and review stay ----
  const [merging, setMerging] = useState<string | null>(null)
  useEffect(() => {
    const i = pendingMerge.findIndex(x => x.company === company.name)
    if (i < 0) return
    const m = pendingMerge.splice(i, 1)[0]
    const symbol = m.symbol ?? sym
    if (!symbol) { if (m.parsed) onCompany(m.parsed, { ...m.parsed.company, name: company.name }); return } // two exports: the newer one's years
    setMerging(`Adding ${m.parsed ? 'the export’s' : 'NSE’s'} years to ${shortName(company.name)}…`)
    let got: Parsed | null = null
    streamFetch({ symbol, company: m.parsed?.company ?? company, documents: false }, new AbortController().signal, e => {
      if (e.company) got = e.company
      if (e.error) throw new Error(e.error)
    }).then(() => {
      const g = got as Parsed | null
      if (!g) throw new Error('The server stopped before the years were ready. Try again from Add company.')
      const c = { ...g.company, name: company.name, source: g.company.source && { ...g.company.source, from: m.parsed ? 'your Excel export' : g.company.source.from } }
      onCompany({ ...g, company: c }, c)
      setMerging(null)
    }).catch(e => setMerging(`Couldn’t add the years: ${(e as Error).message}`))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const exportXlsx = async () => {
    setExporting(true)
    try {
      const res = await fetch('/api/export', postJson({ company, scenarios, active: doc.active, n, valuation, filings, notes, peers, deals }))
      if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? 'Export failed. Try again.')
      const url = URL.createObjectURL(await res.blob())
      const link = Object.assign(document.createElement('a'), { href: url, download: `${company.name} model.xlsx` })
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) { setError((e as Error).message) } finally { setExporting(false) }
  }

  const proj = projection?.signature === projectionSignature ? projection.data : null // stale values never describe newly edited inputs
  const v = proj?.valuation ?? null
  const m = company.market
  const price = v?.price ?? valuation.price ?? m?.price ?? null
  const pos = (x: number | null | undefined) => (x != null && x > 0 ? x : null) // zero or below is no value: the bar says so
  const values = { bear: pos(v?.scenarios.bear.per_share), base: pos(v?.scenarios.base.per_share), bull: pos(v?.scenarios.bull.per_share) }
  const mine = values[doc.active]
  const short = sym ?? us ?? shortName(company.name)
  const row = models?.find(x => slugOf(x.id) === slug) // the library's row: alerts use its key, as Coverage checks them
  const hasQuarters = !!company.quarters?.dates.length
  const tracking = proj?.tracking
  const mineSrc = doc.assumption_sources[doc.active] ?? {}
  const yoursKeys = Object.keys(mineSrc).filter(k => mineSrc[k] !== 'history')
  const yours = yoursKeys.length
  mineRef.current = mine
  // the effect bar goes with a page change; Undo is for the edit you just made
  useEffect(() => { effRef.current = null; setEffect(null) }, [route.page, slug])
  const vd = verdict(price, values)
  const rules = useMemo(() => seed(defaultPaths(parsed.defaults, parsed.default_ends)), [parsed.defaults, parsed.default_ends])
  const sev = sevCounts(parsed.forensic)
  const versions = (models ?? []).filter(x => slugOf(x.id) === slug)
  const fresh = !!latestScored(tracking) && unreviewed(doc, tracking)
  const lastQ = company.quarters?.dates.at(-1)
  const deal = proj?.deals, lv = lenderOf(proj), q = proj?.quality, risk = proj?.risk
  const nDeals = deals?.precedents?.length ?? 0, nParts = deals?.sotp?.parts?.length ?? 0, nAdj = deals?.qoe?.adjustments?.length ?? 0
  const implied = life ? lv?.implied_vnb_g : lender ? lv?.implied_roe : v?.scenarios?.base?.implied_growth
  const irr = deal?.lbo?.returns?.irr, accretion = deal?.merger?.years?.[0]?.accretion // an output can be { error } only
  const nDocs = doc.reports.length
  const railNotes: Partial<Record<Page, RailNote>> = {
    ...(gap(price, mine) ? { summary: { text: gap(price, mine)! } } : {}),
    ...(vd.kind === 'none' ? { valuation: { text: 'no CMP', tone: 'warn' as const } } : {}),
    ...(implied != null ? { 'reverse-dcf': { text: `${fmt(implied, 'pct')}${lender ? '' : ' implied'}` } } : {}),
    ...(doc.peers?.approved_at ? { peers: { text: `${doc.peers.chosen.length} peers` } } : {}),
    ...(nDeals ? { precedents: { text: `${nDeals} deal${nDeals > 1 ? 's' : ''}` } } : {}),
    ...(nParts ? { sotp: { text: `${nParts} part${nParts > 1 ? 's' : ''}` } } : {}),
    ...(yours ? { forecast: { text: `${yours} edited` } } : {}),
    ...(sev.signs ? { risks: { text: String(sev.signs), tone: 'warn' as const } } : {}),
    ...(nAdj ? { qoe: { text: `${nAdj} adj.` } } : {}),
    ...(q?.altman || q?.piotroski ? { quality: { text: [q.altman?.z != null && `Z ${q.altman.z.toFixed(1)}`, q.piotroski?.score != null && `F ${q.piotroski.score}/${q.piotroski.tested}`].filter(Boolean).join(' · ') } } : {}),
    ...(risk && !risk.error && risk.beta != null ? { market: { text: `beta ${risk.beta.toFixed(2)}` } } : {}),
    ...(irr != null ? { lbo: { text: `${fmt(irr, 'pct')} IRR` } } : {}),
    ...(accretion != null ? { merger: { text: `${signed(accretion, 'pct')} EPS` } } : {}),
    tracking: fresh ? { text: 'New', tone: 'new' } : { text: lastQ ? qfy(lastQ) : fy(histYears[nHist - 1]) },
    ...(doc.note ? { note: { text: when(doc.note.written_at).replace(/ \d{4}$/, '') } } : {}),
    ...(nDocs ? { documents: { text: `${nDocs} doc${nDocs === 1 ? '' : 's'}` } } : {}),
    ...(versions.length > 1 ? { versions: { text: String(versions.length) } } : {}),
    ...(us ? Object.fromEntries(INDIA_ONLY.map(p => [p, { text: 'India only' }])) : {}),
  }
  const here: Here = { slug, version: route.version, page: route.page, sub: route.sub, name: company.name, short, models, hasQuarters, notes: railNotes, lender, implied: life ? 'Implied VNB growth' : undefined }

  // ---- page change: title, place (Back returns to it), anchor, focus on the heading ----
  const label = lender && route.page === 'reverse-dcf' ? (life ? 'Implied VNB growth' : 'Implied RoE') : PAGES.find(p => p[0] === route.page)![1]
  const stmt = route.page === 'statements' ? STATEMENTS.find(s => s[0] === route.sub)?.[1] : null
  useEffect(() => { document.title = `${short} · ${label}${stmt ? ` · ${stmt}` : ''} · Stock Model Lab` }, [short, label, stmt])
  const shown = useRef<string | null>(null) // with placed.once, a remount (another company) still counts as a move
  const done = useRef<Route | null>(null) // each navigation is placed once, not again when the projection refreshes
  const ready = proj != null
  useEffect(() => {
    if (done.current === route || ((route.anchor || route.y != null) && !ready)) return // a place below the fold waits for the numbers
    done.current = route
    const where = `${route.page}/${route.sub}`
    const moved = placed.once && shown.current !== where
    placed.once = true
    shown.current = where
    if (!route.anchor || route.y != null) {
      if (moved) document.getElementById('page-h')?.focus({ preventScroll: true }) // a screen reader reads the new page's name
      window.scrollTo({ top: route.y ?? 0, behavior: 'instant' }) // a page change jumps; only in-page links glide
      return
    }
    const t = window.setTimeout(() => {
      const el = document.getElementById(`a-${route.anchor}`) ?? document.getElementById(route.anchor)
      if (!el) return
      for (let d = el.closest('details'); d; d = d.parentElement?.closest('details') ?? null) d.open = true // e.g. the audit trail
      // a tall section starts at the top (under the sticky bars: scroll-padding-top); a small target is centred
      el.scrollIntoView({ block: el.offsetHeight > innerHeight * 0.6 || el.tagName === 'SECTION' ? 'start' : 'center' })
      const f = el.matches('button, a, input, [tabindex]') ? el : el.querySelector<HTMLElement>('button, a, input, [tabindex]') ?? el
      f.focus?.({ preventScroll: true })
    }, 30)
    return () => window.clearTimeout(t)
  }, [route, ready]) // eslint-disable-line react-hooks/exhaustive-deps

  const common = { parsed, doc, setDoc, projection: proj }
  const review = () => setDocRaw(d => ({ ...d, reviewed_at: d.reviewed_at ? null : new Date().toISOString() }))
  const excelButton = (cls: string, word = 'Excel') => <button type="button" className={cls} onClick={exportXlsx} disabled={!proj || exporting}
    aria-label={exporting ? 'Exporting to Excel' : 'Download as Excel, with live formulas'}>{DL}<span>{exporting ? 'Exporting…' : word}</span></button>
  // The hosted demo has no exchange connection, so there is nothing to check.
  const checkButton = (cls = 'btn') => import.meta.env.VITE_DEMO === '1' && !us ? null : chk.state === 'running'
    ? <span className="chk-run" role="status">Checking {us ? 'the SEC' : 'NSE'}… <button type="button" className="link" onClick={stopCheck}>Stop</button></span>
    : <button type="button" className={cls} onClick={check} aria-disabled={!sym && !us || undefined}
        title={sym || us ? `Fetches CMP and any results filed since ${lastQ ? qfy(lastQ) : fy(histYears[nHist - 1])}` : 'Added from an Excel export: no NSE symbol to check'}>
        {CHECK}<span>Check for new results</span></button>
  let page: ReactNode
  switch (route.page) {
    case 'financials': page = insurerOf(parsed) ? <InsurerFinancials parsed={parsed} /> : lender ? <LenderFinancials parsed={parsed} />
      : <Fundamentals parsed={parsed} tracking={tracking} notes={doc.notes} hasAnnual={doc.reports.some(isAnnual)} />; break
    case 'statements': page = <StatementsPage parsed={parsed} doc={doc} projection={proj} sub={route.sub} slug={slug} excel={excelButton('primary', 'Download Excel')} />; break
    case 'forecast': page = <ModelView {...common} anchor={route.anchor} upgrades={upgrades} onApply={applyUpgrades} onKeep={() => setUpgrades([])} />; break
    case 'valuation': page = insurerOf(parsed) ? <InsurerValuationPage {...common} /> : lender ? <LenderValuationPage {...common} /> : <ValuationPage {...common} />; break
    case 'reverse-dcf': page = life ? <LifeImpliedPage {...common} /> : lender ? <LenderImpliedPage {...common} /> : <PricedIn {...common} />; break
    case 'risks': page = <RisksPage parsed={parsed} doc={doc} setDoc={setDoc} upgrades={upgrades} onApply={applyUpgrades} onKeep={() => setUpgrades([])}
      onProposals={onProposals} toggleYear={toggleYear} pendingYear={pendingYear} />; break
    case 'documents': page = <Documents {...common} versions={versions} upgrades={upgrades} onApply={applyUpgrades} onProposals={onProposals}
      onCompany={onCompany} onDelete={onDelete} slug={slug} />; break
    case 'ask': page = <AskPage parsed={parsed} doc={doc} setDoc={setDoc} slug={slug} />; break
    case 'note': page = <NotePage {...common} />; break
    case 'football': page = lender ? <LenderNA page="football" what="The football field" /> : <FootballPage {...common} />; break
    case 'precedents': page = lender ? <LenderNA page="precedents" what="Precedent transactions" /> : <PrecedentsPage {...common} />; break
    case 'lbo': page = lender ? <LenderNA page="lbo" what="The LBO" /> : <LboPage {...common} />; break
    case 'merger': page = lender ? <LenderNA page="merger" what="The merger model" /> : <MergerPage slug={slug} {...common} />; break
    case 'sotp': page = lender ? <LenderNA page="sotp" what="Sum of the parts" /> : <SotpPage {...common} />; break
    case 'quality': page = lender ? <LenderNA page="quality" what="Credit & scores" /> : <QualityPage parsed={parsed} projection={proj} />; break
    case 'qoe': page = lender ? <LenderNA page="qoe" what="Quality of earnings" /> : <QoePage {...common} />; break
    case 'market': page = <RiskPage {...common} />; break
    case 'events': page = <EventsPage parsed={parsed} doc={doc} />; break
    case 'ownership': page = <OwnershipPage parsed={parsed} slug={slug} />; break
    case 'dividends': page = <DividendsPage parsed={parsed} doc={doc} projection={proj} />; break
    case 'board': page = <GovernancePage parsed={parsed} />; break
    case 'segments': page = <SegmentsPage parsed={parsed} />; break
    case 'what-changed': page = <WhatChangedPage parsed={parsed} doc={doc} setDoc={setDoc} />; break
    case 'montecarlo': page = lender ? <LenderNA page="montecarlo" what="The Monte Carlo" /> : <MonteCarloPage parsed={parsed} doc={doc} projection={proj} />; break
    case 'tearsheet': page = lender ? <LenderNA page="tearsheet" what="The tear sheet" /> : <TearSheetPage parsed={parsed} doc={doc} projection={proj} />; break
    case 'peers': {
      const t = proj?.peers, read = t && peers?.approved_at ? t.peers.filter(r => r.metrics && peers.chosen.includes(r.symbol ?? '')).length : 0
      // Compare companies: this company and those of its peers that are in your library
      const cmp = peerSlugs(models ?? [], slug, [...(peers?.chosen ?? []), ...(peers?.rows ?? []).filter(r => peers?.chosen.includes(r.symbol ?? r.name)).map(r => r.name)])
      page = <>
        <PageHead page="peers" purpose={<>Relative valuation: {shortName(company.name)} against listed peers on
          multiples, scale, growth, margins, returns and leverage.</>}
          actions={<a className="btn" href={compareHref(cmp)} title={cmp.length > 1 ? `${cmp.length - 1} of the peers are in your library` : 'Pick companies from your library to compare with'}>Compare side by side</a>}
          answer={!peers?.approved_at && import.meta.env.VITE_DEMO === '1' ? <>No peer set yet. Choose 3–12 peers{lender ? '' : ' by ticker from Yahoo Finance, or'} from the companies saved in this browser.</> : !peers?.approved_at ? <>No peer set yet. Rules shortlist listed companies in the same NSE industry{ai?.available ? '; AI can pick the closest' : ''}; you approve the set.</>
            : read && t ? peerWords(t, read, subjectOf(company)) : <>Peer set chosen; financials not read yet.</>} />
        {import.meta.env.VITE_DEMO === '1' ? <BrowserPeers slug={slug} parsed={parsed} doc={doc} setDoc={setDoc} projection={proj} /> : <PeersSection parsed={parsed} doc={doc} setDoc={setDoc} projection={proj} short={shortName(company.name)} />}
        {!lender && <CompsValuation deals={proj?.deals} short={shortName(company.name)} />}
        <Next lead="Multiples at CMP and at fair value, against the peer median."><a className="btn" href={href('valuation', 'yardsticks')}>Valuation</a></Next></>
      break
    }
    case 'scorecard': page = <Scorecard slug={slug} name={company.name} models={models} />; break
    case 'tracking': {
      const since = company.source?.fetched_at ?? doc.saved_at
      const scored = latestScored(tracking)
      const qt = proj?.quarter
      const qline = qt && quarterWords({ ...qt, rev: qt.lines.find(l => l.key === 'revenue')?.gap ?? null, pat: qt.lines.find(l => l.key === 'pat')?.gap ?? null, lines: qt.lines })
      page = <div className="trk-page">
        <PageHead page="tracking"
          answer={scored ? <><Changed doc={doc} setDoc={setDoc} projection={proj} answerOnly />{qline ? ` ${qline}.` : ''}</>
            : qline ? <>{qline}.</>
            : <>No new results since the model was built{since ? ` (${when(since).replace(/ \d{4}$/, '')})` : ''}. Latest filed: {lastQ ? qfy(lastQ) : fy(histYears[nHist - 1])}.</>} />
        {qt && <QuarterCard q={qt} />}
        {company.quarters?.dates.length ? <VarianceSheet name={company.name} quarters={company.quarters} lender={lender ? parsed.q_ratios ?? true : undefined} /> : null}
        <ResultsReview doc={doc} setDoc={setDoc} projection={proj} />
        <FeedResults company={company} doc={doc} setDoc={setDoc} onResults={onResults} />
        {scored
          ? <><Changed doc={doc} setDoc={setDoc} projection={proj} full />
              <section className="blk" id="by-input" tabIndex={-1}><Accuracy doc={doc} setDoc={setDoc} projection={proj} /></section>
              <p className="chk-line">{checkButton()} {chk.msg && <span className="small" role="status">{chk.msg}</span>}</p></>
          : <div className="empty-state">
              <p>{import.meta.env.VITE_DEMO === '1' ? <>To add a new year, upload the next annual report from <a href="/add#upload">Add company</a> and choose “Update financials”.</> : lender ? 'Checking fetches CMP and any results filed since: a new quarter joins the quarters above, a new year the history (the forecast it replaces is recorded first).' : 'Quarterly results are due within 45 days of quarter-end (60 for Q4). Checking fetches CMP and any results filed since.'}</p>
              <p className="chk-line">{checkButton('primary')} {chk.msg && <span className="small" role="status">{chk.msg}</span>}</p>
            </div>}
        <Next lead="Earlier versions of this model, one per day it changed."><a className="btn" href={href('versions')}>Versions</a></Next></div>
      break
    }
    case 'versions': page = <Versions versions={versions} slug={slug} open={route.version} name={shortName(company.name)} onRestore={onRestore} href={href} />; break
    default: page = <Summary {...common} check={checkButton()} checkMsg={chk.msg} onReview={review}
      alert={<AddAlert target={{ ...(row ? targetOf(row) : { key: sym || slug, name: company.name, slug, model: true }), price, values }} />} />
  }

  if (us && INDIA_ONLY.includes(route.page)) page = <>
    <PageHead page={route.page} answer={<>Indian companies only: this page reads NSE’s and BSE’s filings and market data, which {short} doesn’t have.</>} />
    <EmptyState title="Indian companies only" action={<a className="primary" href={href('summary')}>Summary</a>}
      secondary={<a className="btn" href={href('documents')}>The SEC filings read</a>}>
      {short} is a US company, built from its 10-K and 10-Q figures at the SEC. The valuation, forecast, statements, risks and deal pages all work; this one needs Indian exchange data.
    </EmptyState></>

  // ---- the tape: one line, the same place on every page: who, CMP against fair value, case, years, go to, Excel, ⋯ ----
  const HOSTED = import.meta.env.VITE_DEMO === '1'
  const inert = REPORTED.includes(route.page)
  const quoteExchange = HOSTED ? 'Yahoo Finance' : company.source?.exchange ?? 'NSE' // the shared site's CMPs are Yahoo's
  // where CMP came from, said truthfully: nothing here claims a review (doc.reviewed_at is the only review status)
  const priceSrc = valuation.price != null ? 'typed on DCF valuation' : sym ? `${quoteExchange}, ${ago(company.source?.price_at)}`
    : us ? `Yahoo Finance, ${ago(company.source?.price_at)}`
    : company.source?.exchange === 'Uploaded statements' ? 'typed at import; not a live quote' : 'from the Excel export'
  const tv = verdict(price, { ...values, base: mine }), tg = gap(price, mine)
  const menu: MenuItem[] = [
    ...(HOSTED ? [] : [{ label: 'Check for new results', onClick: check }]),
    { label: doc.reviewed_at ? 'Mark as draft' : 'Mark as reviewed', onClick: review },
    { label: 'Tags and lists…', onClick: () => setTagging(true) },
  ]
  const tape = (
    <header className="tape" aria-label={`${company.name}: CMP, fair value, scenario and forecast years`}>
      <a className="t-mark" href="/" aria-label="All companies">{MARK}</a>
      <button type="button" className="t-co" onClick={() => openFinder('switch')} aria-label={`Company: ${company.name}. Switch company`} title={company.name}>
        <b>{short}</b><span aria-hidden="true">▾</span></button>
      <div className="t-facts">
        {price != null
          ? <span className="tf" title={`CMP source: ${priceSrc}`}><span className="tl"><T k="cmp" /></span> <b className="num mkt">Rs {rs(price)}</b></span>
          : <a className="tf t-nocmp" href={href('valuation', 'v-price')}>Enter {word('cmp')}</a>}
        <span className={`tf${yours ? ' you' : ''}`} title={yours ? `Includes ${yours} edited driver${yours > 1 ? 's' : ''}` : undefined}>
          <span className="tl">{isSimple() ? <T k="fv">Fair value</T> : <><span className="t-cs">{word(doc.active)} </span><T k="fv" /></>}</span>{' '}
          {mine != null ? <b className="num ours">Rs {rs(mine)}</b> : <b>{proj ? 'n/a' : '…'}</b>}</span>
        {proj && price != null && <span className={`vd ${tv.kind}`} title={`${verdictWord(tv)}${tg ? ` · ${tg} to ${word(doc.active).toLowerCase()} ${isSimple() ? 'estimate' : 'FV'}` : ''}`}>
          <span className="sr">{verdictWord(tv)}: </span><span className={mine != null ? 't-long' : undefined}>{tg ?? tv.word}</span>
          {mine != null && <span className="t-short" aria-hidden="true">{mine >= price ? '+' : '−'}{Math.abs(Math.round((mine / price - 1) * 100))}%</span>}</span>}
      </div>
      <div className="t-ctl"><Controls where="bar" doc={doc} setDoc={setDoc} inert={inert} lender={lender} /></div>
      <button type="button" className="t-case btn" onClick={() => setSheet(true)} aria-haspopup="dialog">
        {inert ? 'Reported years' : `${word(doc.active)} · ${n}Y`} ▾</button>
      <ViewSwitch label className="t-vs" />
      <GoTo className="t-go" />
      {excelButton('btn t-xl')}
      <AlertBell className="bell t-bell" />
      <Menu label="More: results check, review, theme and keys" items={[...menu, { label: 'Switch light or dark theme', onClick: toggleTheme }, { label: 'Keyboard keys', onClick: openKeys }]} />
    </header>
  )
  const foot = (
    <div className="workspace-status">
      <p>{doc.reviewed_at ? <span className="reviewed">● Reviewed {when(doc.reviewed_at).replace(/ \d{4}$/, '')}</span> : <span className="draft">○ Draft</span>}{' · '}
        <button type="button" className="link" onClick={review}>{doc.reviewed_at ? 'Mark as draft' : 'Mark reviewed'}</button></p>
      <p className={save.error ? 'bad' : 'saved'}>{save.error
        ? <>Couldn’t save · <button type="button" className="link" onClick={onRetry}>Try again</button></>
        : route.version ? 'Older version: read only' : save.at ? `✓ Saved ${clock(save.at)}${HOSTED ? ' in this browser' : ''}` : 'Not changed yet'}</p>
    </div>
  )
  const verLabel = route.version ? when(versions.find(x => x.id.endsWith(`/${route.version}`))?.saved_at ?? route.version.slice(0, 10)).replace(/ \d{4}$/, '') : ''
  const inPage = route.page === 'tracking' || route.page === 'summary' // these pages show the check and its message themselves
  const msg = merging ?? (inPage ? null : chk.state === 'running' ? <>Checking NSE… <button type="button" className="link" onClick={stopCheck}>Stop</button></> : chk.msg)

  return (
    <HrefCtx.Provider value={href}>
      <div className="app co">
        <a className="skip" href="#main" onClick={e => { e.preventDefault(); document.getElementById('main')?.focus() }}>Skip to the page</a>
        <PhoneTop short={short} menu={menu} />
        {tape}
        <Rail here={here} foot={foot} />
        <div className="col">
          <ViewChooser />
          {effect && <EffectBar e={effect} now={mine} price={price} active={doc.active} save={save} onUndo={undo}
            changes={yoursKeys.map(k => {
              const kind = (byKey[k]?.[2] ?? 'pct') as Kind, p = scenarios[doc.active][k], d = rules[doc.active][k]
              return p && d ? `${inputName(k, byKey[k]?.[1], lender)} ${path(d, kind, lender)} → ${path(p, kind, lender)}` : null
            }).filter((x): x is string => !!x)}
            onReset={() => setDoc(d => ({ ...d, scenarios: { ...d.scenarios, [d.active]: rules[d.active] }, assumption_sources: { ...d.assumption_sources, [d.active]: {} } }))} />}
          <Sheet open={sheet} title="Scenario, forecast years, results and Excel" onClose={() => setSheet(false)}>
            <Controls where="sheet" doc={doc} setDoc={setDoc} inert={inert} lender={lender} check={checkButton('btn wide')} excel={excelButton('btn wide')} /></Sheet>
          <TagSheet open={tagging} onClose={() => setTagging(false)} slugs={[slug]} title={`Tags and lists for ${short}`} />
          {msg && <p className="notice-bar" role="status">{msg}</p>}
          {route.version && <div className="notice-bar ro" role="region" aria-label="Older version">
            Viewing the {verLabel} version, read-only.{' '}
            <a href={pathOf(slug, route.page, route.sub, null, '')}>Back to current</a> · <button type="button" className="link" onClick={() => onRestore()}>Restore this version</button></div>}
          {save.error && <div className="notice-bar bad" role="alert">Couldn’t save{save.at ? ` after ${clock(save.at)}` : ''}: {save.error}. Your changes are kept in this tab.{' '}
            <button type="button" className="link" onClick={onRetry}>Try again</button></div>}
          {notice && <div className="notice-bar" role="status">{notice} <button type="button" className="link" onClick={onNotice}>OK</button></div>}
          {error && <div className="notice-bar bad" role="alert">{error}</div>}
          {proj?.deal_input_error && <div className="notice-bar bad" role="alert">{proj.deal_input_error}</div>}
          <main id="main" className="page" data-page={route.page} tabIndex={-1}>{page}</main>
        </div>
        <BottomBar here={here} />
        {!route.version && route.page !== 'ask' && <AskDock parsed={parsed} doc={doc} setDoc={setDoc} slug={slug} />}
      </div>
    </HrefCtx.Provider>
  )
}

/** Scenario, forecast years, Check for new results and Excel: the same four, in the same order, on every page. On pages
 * that show reported years only, scenario and years are dimmed (still focusable) and say so. */
// the same words as the Forecast's "Copy or reset scenarios"
const CASE_HINT = 'Base is the central forecast. Bear and bull start at base revenue growth ∓/±3 pp and EBITDA margin ∓/±1.5 pp.'
const LENDER_HINT = 'Base is the central forecast. Bear and bull start at base loan growth ∓/±3 pp, NIM ∓/±15 bps and credit cost ±/∓25 bps.'

function Controls({ where, doc, setDoc, inert, lender, check, excel }: {
  where: 'bar' | 'sheet'; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; inert: boolean; lender: boolean; check?: ReactNode; excel?: ReactNode
}) {
  const id = useId()
  const hint = isSimple() ? `${word('base')} is the central forecast; ${word('bear').toLowerCase()} and ${word('bull').toLowerCase()} start from it with ${lender ? 'slower and faster loan growth' : 'lower and higher sales growth and margins'}.`
    : lender ? LENDER_HINT : CASE_HINT
  const pick = (s: Scenario) => { if (!inert) setDoc(d => ({ ...d, active: s })) }
  return (
    <div className={`ctl ${where}${inert ? ' inert' : ''}`} title={inert ? 'Reported years only: this page shows no forecast' : undefined}>
      <div className="ctl-g">
        <span className={where === 'bar' ? 'sr' : 'ctl-l'} id={`${id}-c`} title={hint}>Scenario</span>
        <div className="seg" role="group" aria-labelledby={`${id}-c`} aria-describedby={`${id}-ch`}>
          {ORDER.map(s => (
            <button key={s} type="button" aria-pressed={doc.active === s} aria-disabled={inert || undefined}
              onClick={() => pick(s)} onKeyDown={e => groupKeys(e, ORDER, doc.active, pick)}>{word(s)}</button>
          ))}
        </div>
      </div>
      <div className="ctl-g">
        <label className={where === 'bar' ? 'sr' : 'ctl-l'} htmlFor={`${id}-y`} title="Explicit forecast period, years">Forecast years</label>
        <select id={`${id}-y`} className="sel" value={doc.n} aria-disabled={inert || undefined}
          onChange={e => { if (!inert) setDoc(d => ({ ...d, n: +e.target.value })) }}>
          {HORIZONS.map(h => <option key={h} value={h}>{where === 'bar' ? `${h}Y` : `${h} years`}</option>)}
        </select>
      </div>
      <p id={`${id}-ch`} className={where === 'sheet' ? 'small muted ctl-hint' : 'sr'}>{hint}</p>
      {inert && where === 'sheet' && <p className="small muted ctl-hint">Reported years only: this page shows no forecast.</p>}
      {(check || excel) && <div className="ctl-actions" role="group" aria-label="Model actions">{check}{excel}</div>}
    </div>
  )
}

/** The effect of the edit you just made: fair value before and now, against CMP, saved, Undo; then every driver
 * edited in this scenario, with Reset all to rule defaults. role=status, so a screen reader hears the new value. */
function EffectBar({ e, now, price, active, save, changes, onUndo, onReset }: {
  e: Effect; now: number | null; price: number | null; active: Scenario; save: SaveState; changes: string[]; onUndo: () => void; onReset: () => void
}) {
  const ch = e.from != null && now != null && e.from > 0 ? now / e.from - 1 : null
    const saved = save.error ? <span className="bad">Couldn’t save</span> : save.at && Date.parse(save.at) >= e.at - 1000 ? <>✓ Saved</> : <>Saving…</>
  const bar = useRef<HTMLDivElement>(null)
  // the bar is pinned to the window's bottom: lift the input you're editing above it instead of covering it
  useEffect(() => {
    const row = document.activeElement?.closest('.drow') ?? document.querySelector('.drow.open')
    const top = bar.current?.getBoundingClientRect().top
    const bottom = row?.getBoundingClientRect().bottom
    if (top != null && bottom != null && bottom > top - 8) window.scrollBy({ top: bottom - top + 16 })
  }, [e.at])
  return (
    <div className="eff-wrap"><div className="effect" ref={bar} role="status" aria-live="polite">
      <p className="eff-1">
        <span>{word(active)}-case fair value</span>{' '}
        {e.from != null && <s className="num">Rs {rs(e.from)}</s>} → <b className="num ours">{now != null ? `Rs ${rs(now)}` : 'n/a'}</b>
        {ch != null && Math.abs(ch) >= 0.0005 && <span className="num"> {ch > 0 ? '+' : '−'}{fmt(Math.abs(ch), 'pct')}</span>}
        {price != null && now != null && <span className="eff-p"> · {gap(price, now)} vs CMP <span className="num mkt">Rs {rs(price)}</span></span>}
        <span className="eff-s"> · {saved} · </span><button type="button" className="btn small-btn" onClick={onUndo}>Undo</button>
      </p>
      {changes.length > 0 && <details className="eff-2"><summary>Edited drivers, {NAMES[active]} ({changes.length})</summary>
        <p>{changes.join(' · ')} · <button type="button" className="link" onClick={onReset}>Reset all to rule defaults</button></p></details>}
    </div></div>
  )
}

/** Versions: one copy per day it changed, plus copies kept on a replace or restore. */
function Versions({ versions, slug, open, name, onRestore, href }: {
  versions: ModelSummary[]; slug: string; open: string | null; name: string; onRestore: (id?: string) => void; href: Href
}) {
  const [ask, setAsk] = useState<ModelSummary | null>(null)
  const label = (x: ModelSummary) => { const ver = x.id.split('/')[1]; return x.saved_at ? `${when(x.saved_at)}${ver.length > 10 ? `, ${clock(x.saved_at).slice(-5)}` : ''}` : ver }
  return <>
    <PageHead page="versions"
      answer={versions.length <= 1 ? <>Only the current version so far. A new one is kept each day the model changes.</>
        : <>{versions.length} versions, the newest {versions[0].saved_at ? when(versions[0].saved_at) : 'today'}.</>} />
    {versions.length > 1 && <ul className="ver-list">{versions.map((x, i) => {
      const ver = x.id.split('/')[1], now = i === 0, here = (open ?? versions[0].id.split('/')[1]) === ver
      return <li key={x.id}>
        <span><b>{label(x)}</b><span className="small muted">{now ? ' · current (editable)' : ver.length > 10 ? ' · kept on replace' : ''}{here ? ' · open now' : ''}</span>
          {x.values?.base != null && <span className="small muted"> · base FV Rs {rs(x.values.base)}</span>}</span>
        <span className="next-act">{now ? <a className="btn" href={pathOf(slug, 'summary')}>Open</a> : <>
          <a className="btn" href={pathOf(slug, 'summary', '', ver)}>Open read-only</a>
          <button type="button" className="btn" onClick={() => setAsk(x)}>Restore this version</button></>}</span>
      </li>
    })}</ul>}
    <Confirm open={!!ask} title={ask ? `Restore the ${label(ask)} version?` : ''} yes="Restore it" no="Cancel"
      body="The current version is kept here, so you can go back." onYes={() => ask && onRestore(ask.id)} onClose={() => setAsk(null)} />
    <Next lead="Latest results against the forecast."><a className="btn" href={href('tracking')}>Results tracking</a></Next>
  </>
}

