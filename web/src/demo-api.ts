/** Browser-owned persistence for the hosted workstation. Installed only by the hosted entry point.
 * No saved library/portfolio state is sent to another visitor or written to the API filesystem. */
import type { Holding, HoldingRow, Ledger, LenderValuation, Txn, ModelDoc, ModelSummary, Multiples, Parsed, PortfolioView, Projection, ScreenHistory, WatchList } from './lib'
import { handleDemoDocumentRequest, removeDemoReports, searchLibrary } from './demo-documents'
import { cleanBook, type TagBook } from './library'

const KEY = 'stock-model-builder:browser-library:v1'  // old app name kept on purpose: a new key would empty saved data
const MODEL_ID = /^[a-z0-9]+(?:-[a-z0-9]+)*\/\d{4}-\d{2}-\d{2}(?:-\d{4})?$/
const SYMBOL = /^[A-Z0-9&-]{1,20}$/
const TICKER = /^[A-Z0-9&-]{1,20}(\.(NS|BO))?$/
const SCENARIOS = ['base', 'bear', 'bull'] as const
const OFFLINE = 'Live exchange access is not configured on this shared site. Upload an Excel financials export instead. Your uploaded models and calculations still work.'
type Live = { price: number; at: string }
// prices: the last Yahoo quote per ticker from Refresh prices on Coverage; it reprices the list, never a saved model
type Store = { version: 1; models: Record<string, ModelDoc>; watch: WatchList['watch']; holdings: Holding[]; transactions?: Txn[]; prices?: Record<string, Live>; screens?: unknown[]; alerts?: unknown[]; tags?: TagBook }
type Detail = { parsed: Parsed; projection: Projection; summary: Summary }
type Summary = ModelSummary & { lender: boolean; multiples: Multiples }
const cache = new Map<string, { raw: string; result: Promise<Detail> }>()
let installed = false
let alertsQueue: Promise<unknown> = Promise.resolve() // alert changes, one after another (see /api/alerts below)

class ApiError extends Error {
  constructor(message: string, readonly status = 422) { super(message) }
}
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } })
const empty = (): Store => ({ version: 1, models: {}, watch: [], holdings: [] })
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T
function read(): Store {
  let raw: string | null
  try { raw = localStorage.getItem(KEY) }
  catch { throw new ApiError('Browser storage is unavailable. Allow site storage to save models on this device.', 503) }
  if (raw == null) return empty()
  try {
    const data = JSON.parse(raw)
    if (data.version !== 1 || !data.models || typeof data.models !== 'object' || Array.isArray(data.models) || !Array.isArray(data.watch) || !Array.isArray(data.holdings)) throw new Error()
    return data as Store
  } catch { throw new ApiError('This browser’s saved library is damaged. Existing data has been preserved; export or restore a browser backup before clearing site storage.', 409) }
}
function write(data: Store) {
  try { localStorage.setItem(KEY, JSON.stringify(data)) }
  catch { throw new ApiError('This browser could not save the model, usually because site storage is full or disabled. Download Excel to keep your work, then free site storage and retry.', 507) }
}
function slug(name: string): string {
  const basic = name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60).replace(/-$/, '')
  return basic || `company-${hash(name)}`
}
function hash(text: string) {
  let n = 2166136261
  for (const char of text) n = Math.imul(n ^ char.charCodeAt(0), 16777619)
  return (n >>> 0).toString(16).padStart(8, '0')
}
const folder = (id: string) => id.slice(0, id.indexOf('/'))
/** Shareholding snapshots compare by their latest quarter, then by when they were read (server._holding_key). */
const heldKey = (h: ModelDoc['holding']) => h?.latest?.date && h.read_at ? `${h.latest.date} ${h.read_at}` : ''
const fiscal = (date: string) => `FY${new Date(date).getFullYear()}`
function validateDoc(doc: ModelDoc) {
  if (!doc || doc.version !== 6 || !doc.company || typeof doc.company.name !== 'string' || !doc.company.name.trim() || !Array.isArray(doc.company.hist) || !doc.company.hist.length || doc.company.hist.length !== doc.company.dates?.length || !Number.isInteger(doc.n) || doc.n < 1 || doc.n > 15 || !SCENARIOS.includes(doc.active)) throw new ApiError('The model is incomplete and cannot be saved. Check the company, scenarios and forecast horizon.')
  for (const scenario of SCENARIOS) {
    const paths = doc.scenarios?.[scenario]
    if (!paths || !Object.keys(paths).length) throw new ApiError(`The ${scenario} assumptions are missing.`)
    for (const value of Object.values(paths)) if (!value || !Number.isFinite(value.start) || (value.end != null && !Number.isFinite(value.end))) throw new ApiError('Forecast assumptions must contain finite start and end values.')
  }
  if (JSON.stringify(doc).length > 512 * 1024) throw new ApiError('That model is too large to save (512 KiB maximum).', 413)
}
function localSymbol(id: string, doc: ModelDoc) {
  if (doc.company.source?.symbol) return doc.company.source.symbol
  const name = folder(id).toUpperCase()
  return name.length <= 20 ? name : `${name.slice(0, 13)}-${hash(name).slice(0, 6).toUpperCase()}`
}
function latest(store = read()) {
  const found = new Map<string, [string, ModelDoc]>()
  for (const entry of Object.entries(store.models).sort(([a], [b]) => b.localeCompare(a))) {
    const current = found.get(folder(entry[0]))
    // A day's working version sorts after kept copies when dates are equal.
    if (!current || entry[0].slice(entry[0].indexOf('/') + 1) === current[0].slice(current[0].indexOf('/') + 1, current[0].indexOf('/') + 11)) found.set(folder(entry[0]), entry)
  }
  return [...found.values()]
}
/** A watched symbol's Yahoo ticker, as lib.ts yahooOf (repeated: this file is tested on its own, without lib.ts). */
const yahooOf = (symbol: string) => `${symbol}.${/^\d+$/.test(symbol) ? 'BO' : 'NS'}`
/** The Yahoo ticker a model's prices come from (Market risk's feed, else an exchange listing), as MarketFeed reads it. */
export function tickerOf(doc: ModelDoc): string | null {
  const s = doc.deals?.market?.symbol ?? doc.company.source
  const t = typeof s === 'string' ? s : !s || s.exchange === 'Uploaded statements' || !s.symbol ? null
    : s.exchange === 'BSE' ? `${s.bse_code ?? s.symbol}.BO` : `${s.symbol}.NS`
  return t && TICKER.test(t) ? t : null
}
/** Actual exchange symbols where known; otherwise local upload identifiers, never purported NSE identifiers. */
export function browserCompanies(): { id: string; name: string; symbol: string }[] {
  return latest().map(([id, doc]) => ({ id, name: doc.company.name, symbol: localSymbol(id, doc) }))
}

async function checked<T>(fetcher: typeof fetch, path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const result = await fetcher(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })
  if (!result.ok) {
    const error = await result.json().catch(() => null)
    throw new ApiError(typeof error?.detail === 'string' ? error.detail : `Calculation failed (${result.status}). Try again.`, result.status)
  }
  return result.json() as Promise<T>
}
async function detail(id: string, saved: ModelDoc, fetcher: typeof fetch, prices?: Store['prices']): Promise<Detail> {
  // A refreshed quote replaces the CMP for the coverage row only (the feed writes its fetched price as the CMP, so a
  // ticker model's saved CMP is that fetch's price); opening the model still reads its saved CMP.
  const ticker = tickerOf(saved), quote = ticker ? prices?.[ticker] : undefined, live = typeof quote?.price === 'number' ? quote : undefined
  const doc = live ? { ...saved, valuation: { ...saved.valuation, price: live.price } } : saved
  const raw = JSON.stringify([{ ...doc, holding: undefined }, live?.at]) // the quote's time too: a refresh at an unchanged price still marks the row live
  const kept = cache.get(id)
  if (kept?.raw === raw) return kept.result
  const result = (async () => {
    const [parsed, projection] = await Promise.all([
      checked<Parsed>(fetcher, '/api/company', { company: doc.company, excluded_years: doc.excluded_years, filings: doc.filings, notes: doc.notes }),
      checked<Projection>(fetcher, '/api/project', doc),
    ])
    const lender = parsed.kind === 'lender' || doc.company.kind === 'lender'
    const value = projection.valuation
    const lv = value as unknown as LenderValuation
    const values = Object.fromEntries(SCENARIOS.map(s => [s, (value.scenarios[s].per_share ?? 0) > 0 ? value.scenarios[s].per_share : null])) as Record<typeof SCENARIOS[number], number | null>
    const paths = doc.scenarios.base.growth
    const growth = lender ? lv.scenarios.base.roe_t ?? 0 : paths ? (paths.start + (paths.end ?? paths.start)) / 2 : 0
    const q = projection.quarter
    const record = doc.track?.at(-1)
    const summary: Summary = {
      id, company: doc.company.name, active: doc.active, n: doc.n, saved_at: doc.saved_at,
      year: projection.years.at(-1) ?? parsed.years.at(-1) ?? '', revenue: projection.scenarios[doc.active].at(-1)?.[lender ? 'total_income' : 'revenue'] ?? null,
      price: value.price, values, implied: lender ? lv.implied_roe : value.scenarios.base.implied_growth,
      growth, flags: (parsed.forensic ?? []).filter(f => ['high', 'medium', 'low'].includes(f.severity)).length,
      reviewed_at: doc.reviewed_at, symbol: doc.company.source?.symbol || null, basis: doc.company.source?.basis ?? null,
      price_saved: saved.valuation?.price ?? doc.company.market?.price ?? null, price_at: live?.at ?? doc.company.source?.price_at ?? doc.saved_at,
      price_live: !!live, ticker, sector: null, results_to: doc.company.dates.at(-1)?.slice(0, 10),
      new_results: record && (!doc.reviewed_at || doc.reviewed_at < record.recorded_at) ? record.new_years : null,
      quarter: q ? { year: q.year, quarter: q.quarter, period: q.period, status: q.status, ...Object.fromEntries(q.lines.map(x => [x.key, x.gap])) } as ModelSummary['quarter'] : null,
      ...(lender ? { implied_kind: 'roe' as const } : {}), lender,
      multiples: lender ? { pe: lv.pe, pb: lv.pb, ev_ebitda: null } : value.scenarios.base.multiples?.price_last ?? { pe: null, pb: null, ev_ebitda: null },
      why: values.base != null ? null : value.error ?? value.scenarios.base.error ?? (!value.shares ? 'No share count' : 'No positive fair value under the current assumptions'),
      industry: doc.company.source?.industry ?? null, history: history(parsed), technicals: projection.technicals ?? null,
      // Compare companies, as server.screen_quality and _mcap send them locally
      mcap: value.price && value.shares ? value.price * value.shares : null,
      quality: projection.quality ? { piotroski: projection.quality.piotroski && { score: projection.quality.piotroski.score, tested: projection.quality.piotroski.tested },
        altman: projection.quality.altman && { z: projection.quality.altman.z, zone: projection.quality.altman.zone, model: projection.quality.altman.model } } : null,
    }
    return { parsed, projection, summary }
  })()
  cache.set(id, { raw, result })
  result.catch(() => { if (cache.get(id)?.result === result) cache.delete(id) })
  return result
}
/** The reported lines Screens and the sector scorecard read, as server.screen_history sends them locally. */
const SCREEN_LINES = ['revenue', 'ebitda', 'pat', 'cfo', 'roe', 'roce', 'nd_ebitda', 'borrowings', 'lease', 'cash', 'investments', 'share_cap', 'reserves',
  'pbt', 'interest', 'receivables', 'inventory', 'payables', 'dividend', 'nii', 'total_assets', 'gnpa_pct', 'cet1']
function history(parsed: Parsed): ScreenHistory {
  const hist = parsed.hist ?? parsed.company.hist, num = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? v : null
  const lines = Object.fromEntries(SCREEN_LINES.map(k => [k, hist.map(h => num(h[k]))]))
  lines.revenue = hist.map(h => num(h.revenue ?? h.total_income))
  // dividend per share: the export's adjusted share count, else share capital / today's face value (dividends.shares,
  // without NSE's bonus issues, which this site doesn't read)
  const m = parsed.company.market, fv = m?.face_value
  lines.shares = hist.map((h, i) => num(m?.shares_hist?.[i]) ?? (fv && fv > 0 && num(h.share_cap) != null ? (h.share_cap as number) / fv : null))
  return { years: parsed.years, lines }
}
/** Saved screens: a list of at most 100, each named, with groups of conditions (web/src/screens.ts). */
function normalizeScreens(input: unknown): unknown[] {
  const ok = (s: Record<string, unknown>) => typeof s?.id === 'string' && /^[a-z0-9-]{1,40}$/.test(s.id) && typeof s.name === 'string' && s.name.trim() && s.name.length <= 80
    && Array.isArray(s.groups) && s.groups.length <= 10 && s.groups.every((g: Record<string, unknown>) => Array.isArray(g?.conditions) && g.conditions.length <= 20
      && g.conditions.every((c: Record<string, unknown>) => typeof c?.metric === 'string' && ['>', '>=', '<', '<='].includes(c.op as string) && Number.isFinite(c.value)))
  if (!Array.isArray(input) || input.length > 100 || !input.every(ok)) throw new ApiError('Nothing saved: each screen needs a name and conditions with a metric, an operator and a number (up to 100 screens).')
  return copy(input)
}
async function summaries(fetcher: typeof fetch): Promise<Summary[]> {
  const store = read(), entries = Object.entries(store.models).sort(([, a], [, b]) => (b.saved_at ?? '').localeCompare(a.saved_at ?? ''))
  const rows: Summary[] = []
  // Avoid a large browser library creating a burst of hundreds of function calls.
  for (let i = 0; i < entries.length; i += 3) rows.push(...await Promise.all(entries.slice(i, i + 3).map(async ([id, doc]) => {
    try { return { ...(await detail(id, doc, fetcher, store.prices)).summary, holding: doc.holding ?? null } }
    catch (error) {
      // Keep a failed model visible and recoverable; never let one bad assumption hide the library.
      return { id, company: doc.company?.name ?? 'Saved company', active: doc.active ?? 'base', n: doc.n, saved_at: doc.saved_at,
        year: doc.company?.dates?.at(-1) ? fiscal(doc.company.dates.at(-1)!) : '', revenue: null,
        price: doc.valuation?.price ?? doc.company?.market?.price ?? null, values: { base: null, bear: null, bull: null },
        flags: 0, reviewed_at: doc.reviewed_at, symbol: doc.company?.source?.symbol || null, price_live: false, ticker: doc.company ? tickerOf(doc) : null,
        lender: doc.company?.kind === 'lender', multiples: { pe: null, ev_ebitda: null, pb: null },
        why: `Calculation unavailable: ${(error as Error).message}` } as Summary
    }
  })))
  return rows
}
function normalizeHoldings(input: unknown): Holding[] {
  if (!Array.isArray(input) || input.length > 500) throw new ApiError('A portfolio may contain up to 500 holdings.')
  const found = new Map<string, Holding>()
  for (const row of input) {
    const symbol = String(row?.symbol ?? '').trim().toUpperCase(), qty = Number(row?.qty), cost = Number(row?.cost)
    if (!SYMBOL.test(symbol) || !Number.isFinite(qty) || qty <= 0 || qty > 1e12 || !Number.isFinite(cost) || cost < 0 || cost > 1e9) throw new ApiError('Each holding needs a valid symbol or local company identifier, positive quantity, and nonnegative average cost.')
    const old = found.get(symbol)
    const total = qty + (old?.qty ?? 0)
    if (total > 1e12) throw new ApiError(`The combined quantity for ${symbol} is above 1e12 shares.`)
    found.set(symbol, { symbol, qty: total, cost: ((old?.qty ?? 0) * (old?.cost ?? 0) + qty * cost) / total })
  }
  return [...found.values()]
}
async function portfolio(fetcher: typeof fetch): Promise<PortfolioView> {
  const store = read(), all = new Map((await summaries(fetcher)).map(m => [m.id, m]))
  const catalog = latest(store).map(([id, doc]) => ({ id, doc, symbol: localSymbol(id, doc) }))
  const model = (symbol: string) => { const entry = catalog.find(c => c.symbol === symbol); return entry && all.get(entry.id) }
  // transactions: the server's ledger (backend/ledger.py) works out the holdings and returns; nothing is kept there
  const transactions = store.transactions ?? []
  const ledger = transactions.length ? await checked<Ledger>(fetcher, '/api/portfolio/ledger', { holdings: store.holdings, transactions,
    prices: Object.fromEntries([...new Set([...store.holdings, ...transactions].map(t => t.symbol))].map(s => [s, model(s)?.price ?? null])) }) : null
  const rows: HoldingRow[] = (ledger?.holdings ?? store.holdings).map(h => {
    const m = model(h.symbol)
    const price = m?.price ?? null, value = price && price > 0 ? price * h.qty : null
    const fv = m?.values?.base ?? null
    return { ...h, name: m?.company ?? null, id: m?.id ?? null, price, price_at: m?.price_at ?? null, value,
      invested: h.qty * h.cost, pnl: value == null ? null : value - h.qty * h.cost, weight: null,
      fv, bear: m?.values?.bear ?? null, bull: m?.values?.bull ?? null, upside: fv && price ? fv / price - 1 : null,
      why: m?.why ?? null, lender: m?.lender ?? false, multiples: m?.multiples ?? null, sector: null,
      flags: m?.flags ?? null, new_results: m?.new_results ?? null, quarter: m?.quarter ?? null }
  })
  const total = rows.reduce((sum, r) => sum + (r.value ?? 0), 0)
  for (const row of rows) row.weight = row.value != null && total > 0 ? row.value / total : null
  const priced = rows.filter(r => r.weight != null), valued = priced.filter(r => r.fv != null && r.fv > 0)
  const weights = priced.map(r => r.weight!).sort((a, b) => b - a), hhi = weights.reduce((sum, w) => sum + w * w, 0) * 10000
  const invested = priced.reduce((sum, r) => sum + r.invested, 0), fair = valued.reduce((sum, r) => sum + r.qty * r.fv!, 0)
  const multiples = {} as PortfolioView['multiples']
  for (const key of ['pe', 'ev_ebitda', 'pb'] as const) {
    const positive = priced.filter(r => (key === 'pe' || (key === 'pb' ? r.lender : !r.lender)) && (r.multiples?.[key] ?? 0) > 0)
    const cover = positive.reduce((sum, r) => sum + r.weight!, 0)
    multiples[key] = { value: cover ? cover / positive.reduce((sum, r) => sum + r.weight! / r.multiples![key]!, 0) : null, cover }
  }
  return { holdings: rows, damaged: false, opening: store.holdings, transactions, ledger,
    total: { value: priced.length ? total : null, invested, pnl: priced.length ? total - invested : null,
      unpriced: rows.filter(r => r.value == null).map(r => r.symbol), fv: valued.length ? fair : null,
      fv_cover: valued.reduce((sum, r) => sum + r.weight!, 0), upside: valued.length ? fair / valued.reduce((sum, r) => sum + r.value!, 0) - 1 : null },
    multiples, sectors: priced.length ? [['Not classified', 1, priced.map(r => r.symbol)]] : [],
    concentration: { top5: weights.length ? weights.slice(0, 5).reduce((a, b) => a + b, 0) : null, hhi: weights.length ? hhi : null, effective: hhi ? 10000 / hhi : null, n: weights.length },
    flags: rows.reduce((sum, r) => sum + (r.flags ?? 0), 0), new_results: rows.filter(r => r.new_results?.length).map(r => r.symbol) }
}
const jsonLines = (events: unknown[]) => new Response(events.map(e => JSON.stringify(e)).join('\n') + '\n', { headers: { 'Content-Type': 'application/x-ndjson', 'Cache-Control': 'no-store' } })

export function installDemoApi() {
  if (installed) return
  installed = true
  const original = window.fetch.bind(window)
  const calculate = async (path: string, body: unknown) => checked(original, path, body)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.href)
    const path = url.pathname
    if (url.origin !== location.origin || !path.startsWith('/api/')) return original(input, init)
    const req = new Request(input instanceof Request ? input : url, init)
    const method = req.method.toUpperCase()
    if (req.signal.aborted) throw new DOMException('The request was aborted.', 'AbortError')
    const body = async () => {
      try { return await req.clone().json() }
      catch { throw new ApiError('The request body is not valid JSON.') }
    }
    try {
      const documentInit: RequestInit = { ...init, method, headers: new Headers(req.headers), signal: req.signal }
      if (!['GET', 'HEAD'].includes(method) && documentInit.body == null) {
        const contentType = req.headers.get('Content-Type') ?? ''
        documentInit.body = contentType.includes('multipart/form-data') ? await req.clone().formData()
          : contentType.includes('application/json') ? await req.clone().text() : await req.clone().blob()
      }
      const documentResponse = await handleDemoDocumentRequest(url, documentInit, original)
      if (documentResponse) return documentResponse
      if (path === '/api/parse' && method === 'POST') {
        const result = await original(req)
        if (!result.ok) return result
        const parsed = await result.json() as Parsed
        const saved = latest().find(([, d]) => d.company.name === parsed.company.name)
        if (!saved) return response(parsed)
        const [id, doc] = saved
        const oldYears = new Map(doc.company.dates.map((date, i) => [date.slice(0, 10), doc.company.hist[i]]))
        const changes: { year: string; line: string; old: number; new: number }[] = []
        for (let i = 0; i < parsed.company.dates.length; i++) {
          const old = oldYears.get(parsed.company.dates[i].slice(0, 10)), next = parsed.company.hist[i]
          if (!old) continue
          for (const [key, line] of [['revenue', 'Revenue'], ['ebitda', 'EBITDA'], ['pat', 'Net profit'], ['total_assets', 'Total assets'], ['borrowings', 'Borrowings']]) {
            const a = old[key], b = next[key]
            if (a != null && b != null && Math.abs(b - a) > Math.max(.005 * Math.abs(a), .01)) changes.push({ year: parsed.years[i], line, old: a, new: b })
          }
        }
        const carry = { filings: doc.filings, proposals: doc.proposals, notes: doc.notes, reports: doc.reports }
        const enriched = await checked<Parsed>(original, '/api/company', { company: parsed.company, filings: doc.filings, notes: doc.notes })
        return response({ ...parsed, ...enriched, restated: { id, saved_at: doc.saved_at, changes, carry } })
      }
      if (path === '/api/models' && method === 'GET') return response(await summaries(original))
      if (path === '/api/market/quotes' && method === 'POST') {
        const result = await original(req)
        if (!result.ok) return result
        const quotes = await result.json() as { quotes: { symbol: string; price: number | null }[]; at: string }
        const data = read(), prices = { ...data.prices }
        for (const q of quotes.quotes) if (q.price != null && q.price > 0) prices[q.symbol] = { price: q.price, at: quotes.at }
        // ponytail: tickers of deleted models stay in prices; a few bytes each, prune if the library ever churns
        try { write({ ...data, prices }) }
        catch { throw new ApiError('Prices were fetched, but this browser could not store them (site storage is full or disabled).', 507) }
        return response(quotes)
      }
      if (path === '/api/models' && method === 'POST') {
        const doc = await body() as ModelDoc; validateDoc(doc)
        const data = read(), saved_at = new Date().toISOString(), day = saved_at.slice(0, 10)
        let name = slug(doc.company.name)
        if (Object.entries(data.models).some(([id, d]) => folder(id) === name && d.company.name !== doc.company.name)) name += `-${hash(doc.company.name).slice(0, 6)}`
        const id = `${name}/${day}`
        if (url.searchParams.get('keep') === '1' && data.models[id]) {
          const old = data.models[id], at = old.saved_at?.slice(11, 16).replace(':', '') ?? '0000'
          let slot = Number(at)
          while (data.models[`${id}-${String(slot).padStart(4, '0')}`]) {
            slot++
            if (slot > 9999) break
          }
          if (slot > 9999) throw new ApiError('Too many saved copies for this day. Export the model before replacing it.')
          data.models[`${id}-${String(slot).padStart(4, '0')}`] = copy(old)
        }
        // the shareholding read after this doc was opened is a fact about the company: carried into the save (server.save_model)
        const held = Object.entries(data.models).filter(([k]) => folder(k) === name).map(([, d]) => d.holding)
          .reduce((a, b) => heldKey(b) > heldKey(a) ? b : a, doc.holding)
        data.models[id] = { ...doc, ...(held ? { holding: held } : {}), saved_at }; write(data); cache.delete(id)
        return response({ id, saved_at })
      }
      if (path === '/api/models/holding' && method === 'POST') {
        // what the Shareholding page just read, kept in the company's newest version in this browser (server.keep_holding)
        const { slug: s, holding } = await body() as { slug: string; holding: ModelDoc['holding'] }
        if (!heldKey(holding)) throw new ApiError('That isn’t a shareholding snapshot.')
        const data = read(), found = latest(data).find(([id]) => folder(id) === s)
        if (!found) throw new ApiError('No saved model for that company in this browser.', 404)
        if (heldKey(holding) <= heldKey(found[1].holding)) return response({ kept: false })
        data.models[found[0]] = { ...found[1], holding }; write(data)
        return response({ kept: true })
      }
      if (path.startsWith('/api/models/')) {
        const id = decodeURIComponent(path.slice('/api/models/'.length))
        if (!MODEL_ID.test(id)) throw new ApiError('That is not a valid browser model identifier.')
        const data = read(), doc = data.models[id]
        if (!doc) throw new ApiError('No saved model with that id in this browser. It may be on another device or have been deleted.', 404)
        if (method === 'GET') {
          const kept = cache.get(id)
          const parsed = kept?.raw === JSON.stringify(doc) ? await kept.result.then(d => d.parsed).catch(() => checked<Parsed>(original, '/api/company', { company: doc.company, excluded_years: doc.excluded_years, filings: doc.filings, notes: doc.notes }))
            : await checked<Parsed>(original, '/api/company', { company: doc.company, excluded_years: doc.excluded_years, filings: doc.filings, notes: doc.notes })
          return response({ id, doc, parsed })
        }
        if (method === 'DELETE') {
          delete data.models[id]; write(data); cache.delete(id)
          const referenced = new Set(Object.values(data.models).flatMap(d => (d.reports ?? []).map(r => r.id)))
          const unused = (doc.reports ?? []).map(r => r.id).filter(rid => !referenced.has(rid))
          if (unused.length) await removeDemoReports(unused).catch(error => window.dispatchEvent(new CustomEvent('demo:error', { detail: `The model was deleted, but its unused documents could not be removed: ${(error as Error).message}` })))
          return response({ ok: true })
        }
      }
      if (path === '/api/ai' && method === 'GET') {
        // AI drafting (notes, drivers, theses) needs the local app; Ask the filings answers with the site's AI service when it has one.
        const ask = await original('/api/import/ai').then(r => r.ok ? r.json() : null).then(x => x?.available === true).catch(() => false)
        return response({ available: false, ask, message: 'AI drafting is not connected on this shared site. Financial models, document reading and calculations work without it.', pdf: true, pdf_message: null })
      }
      if (path === '/api/auto') {
        if (method === 'POST' && (await body()).enabled) throw new ApiError('Scheduled exchange checks require an always-running service. Upload newer statements to update this browser’s models.', 503)
        return response({ enabled: false, running: false, next_at: null, last: null })
      }
      // a watched ticker shows the last Yahoo quote Refresh prices kept for it (TCS: TCS.NS; a BSE scrip code: .BO)
      const priced = (data: Store) => ({ watch: data.watch.map(w => { const q = data.prices?.[yahooOf(w.symbol)]; return q ? { ...w, price: q.price, at: q.at } : w }), history: {} })
      if (path === '/api/watch') {
        const data = read()
        if (method === 'POST') {
          const b = await body(), symbol = String(b.symbol ?? '').trim().toUpperCase()
          if (!SYMBOL.test(symbol)) throw new ApiError('Enter a valid symbol or local company identifier.')
          const name = typeof b.name === 'string' && b.name.trim() ? b.name.trim().slice(0, 120) : symbol // the name the page showed, when it had one
          if (!data.watch.some(w => w.symbol === symbol)) data.watch.push({ symbol, name, added_at: new Date().toISOString(), price: null, at: null, industry: null })
          write(data)
        }
        return response(priced(data))
      }
      if (path.startsWith('/api/watch/') && method === 'DELETE') {
        const data = read(), symbol = decodeURIComponent(path.slice('/api/watch/'.length))
        data.watch = data.watch.filter(w => w.symbol !== symbol); write(data)
        return response(priced(data))
      }
      if (path === '/api/alerts' && method === 'GET') return response({ alerts: read().alerts ?? [], damaged: false })
      if (path === '/api/alerts' && method === 'POST') {
        // the rules run on the server (backend/alerts.py, /api/alerts/apply) on this browser's list; one change at a time,
        // so a Coverage check and a click never overwrite each other
        const op = await body()
        const run = alertsQueue.then(async () => {
          const list = read().alerts ?? []
          if (op.check && !list.length) return { alerts: [], fired: [], damaged: false }
          const r = await checked<{ alerts: unknown[]; fired: unknown[] }>(original, '/api/alerts/apply', { ...op, alerts: list })
          write({ ...read(), alerts: r.alerts })
          return { ...r, damaged: false }
        })
        alertsQueue = run.catch(() => undefined)
        return response(await run)
      }
      if (path === '/api/portfolio' && ['GET', 'POST'].includes(method)) {
        if (method === 'POST') {
          const value = await body(), data = read()
          data.holdings = normalizeHoldings(value.holdings)
          if (value.transactions !== undefined) {  // the server checks them (a 422 names what is wrong) before they are kept
            await checked(original, '/api/portfolio/ledger', { holdings: data.holdings, transactions: value.transactions })
            data.transactions = value.transactions as Txn[]
          }
          write(data)
        }
        return response(await portfolio(original))
      }
      if (path === '/api/screens' && ['GET', 'POST'].includes(method)) {
        const data = read()
        if (method === 'POST') { data.screens = normalizeScreens((await body()).screens); write(data) }
        return response({ screens: data.screens ?? [], damaged: false })
      }
      if (path === '/api/tags' && ['GET', 'POST'].includes(method)) { // your tags and lists (library.ts), kept with the library
        const data = read()
        if (method === 'POST') {
          const b = cleanBook(await body())
          if (!b) throw new ApiError('Nothing saved: a tag or list name needs 1 to 40 characters, up to 20 tags a company and 100 lists.')
          data.tags = b; write(data)
        }
        return response({ ...(data.tags ?? { tags: {}, lists: {} }), damaged: false })
      }
      if (path === '/api/portfolio/paste' && method === 'POST') {
        // read by the server's rules (holdings lines or a broker's tradebook); nothing is kept there
        const value = await body(), got = await checked<{ holdings: Holding[]; transactions: Txn[]; skipped: number }>(original, '/api/portfolio/parse', { text: String(value.text ?? '') })
        if (!Array.isArray(got.holdings) || !Array.isArray(got.transactions)) throw new ApiError('The pasted text could not be read.')
        const data = read()
        data.holdings = normalizeHoldings(value.replace ? got.holdings : [...data.holdings, ...got.holdings])
        data.transactions = value.replace ? got.transactions : [...data.transactions ?? [], ...got.transactions]
        if (data.transactions.length > 3000) throw new ApiError('A portfolio holds up to 3,000 transactions.')
        write(data)
        return response({ ...await portfolio(original), pasted: { holdings: got.holdings.length, transactions: got.transactions.length, skipped: got.skipped } })
      }
      if (path === '/api/portfolio.xlsx' && method === 'GET') return original('/api/portfolio/export', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ portfolio: await portfolio(original) }), signal: req.signal })
      if (path === '/api/peers/candidates' && method === 'POST') {
        const own = String((await body()).symbol ?? '').toUpperCase()
        const candidates = browserCompanies().filter(c => c.symbol !== own).map(c => ({ symbol: c.symbol, name: c.name, why: 'Uploaded in this browser; compare the business mix yourself.', hand: true }))
        return jsonLines([{ company: { symbol: own, sector: null, basic_industry: null } }, { note: 'Candidates are your browser’s uploaded companies, not an NSE industry screen.' }, { candidates }, { done: true }])
      }
      if (path === '/api/peers/fetch' && method === 'POST') {
        const symbols = (await body()).symbols
        if (!Array.isArray(symbols) || !symbols.length || symbols.length > 12) throw new ApiError('Choose between one and twelve uploaded peers.')
        const data = read(), catalog = latest(data)
        const events: unknown[] = []
        for (const symbol of symbols) {
          const match = catalog.find(([id, doc]) => localSymbol(id, doc) === symbol)
          if (!match) { events.push({ row: { symbol, name: symbol, error: 'Upload this company’s Excel financials to this browser before comparing it.' } }); continue }
          const [, doc] = match, payload = await calculate('/api/peers/metrics', { company: doc.company, price: doc.valuation.price, shares: doc.valuation.shares, scenarios: doc.scenarios }) as { metrics: Record<string, number | null> }
          events.push({ row: { symbol, name: doc.company.name, year: fiscal(doc.company.dates.at(-1)!), price: doc.valuation.price ?? doc.company.market?.price ?? null, at: doc.saved_at, source: 'Financial statements uploaded in this browser', metrics: payload.metrics } })
        }
        return jsonLines([...events, { done: true }])
      }
      // Search filings: every company's documents in this browser, ranked here (demo-documents.ts searchLibrary)
      if (path === '/api/search' && method === 'POST') return searchLibrary(await body(), latest().map(([id, doc]) => ({ slug: folder(id), company: doc.company.name,
        symbol: doc.company.source?.symbol ?? null, reports: doc.reports ?? [] })), original, req.signal)
      if (path === '/api/nse/search' && method === 'POST') {
        // the exchange's list from the server, with this browser's own companies first; only those when it can't answer
        const q = String((await body()).q ?? '').toLowerCase()
        const mine = browserCompanies().filter(c => c.name.toLowerCase().includes(q) || c.symbol.toLowerCase().includes(q)).map(({ symbol, name }) => ({ symbol, name }))
        const r = await original(req.clone()).catch(e => { if (e.name === 'AbortError') throw e; return null })
        const site: { results?: { symbol: string; name: string; exchange?: 'BSE' }[]; error?: string | null; detail?: string } | null = r && await r.json().catch(() => null)
        if (!r?.ok || !site?.results) return response({ results: mine, error: site?.detail ?? 'Couldn’t reach the exchange list just now, so only companies in this browser are shown. Try again in a minute.' })
        return response({ results: [...mine, ...site.results.filter(h => !mine.some(m => m.symbol === h.symbol))], error: site.error ?? null })
      }
      const pure = new Set(['/api/feeds/today', '/api/funds/holders', '/api/import/financials', '/api/import/ai', '/api/import/extract', '/api/ask/answer', '/api/health', '/api/sample', '/api/parse', '/api/project', '/api/export', '/api/company', '/api/defaults', '/api/restated', '/api/track/apply', '/api/guidance/check', '/api/guidance/evaluate', '/api/xbrl', '/api/portfolio/export', '/api/peers/metrics', '/api/merger/target', '/api/montecarlo', '/api/risk/parse', '/api/market/fetch', '/api/market/search', '/api/peers/yahoo', '/api/merger/target/yahoo', '/api/peers/similar', '/api/risk/portfolio', '/api/fund', '/api/assumptions/draft', '/api/assumptions/check', '/api/notes/plan', '/api/notes/approve', '/api/notes/asset_quality', '/api/market/bands', '/api/market/delivery', '/api/company/events', '/api/company/dividends', '/api/calendar', '/api/company/shareholding', '/api/company/shareholding/files', '/api/indices', '/api/indices/history', '/api/company/governance', '/api/company/governance/files', '/api/company/segments', '/api/company/segments/files', '/api/company/ratings', '/api/company/ratings/pdf', '/api/company/ratings/read', '/api/ipos', '/api/economy', '/api/market/today', '/api/market/eod', '/api/portfolio/history', '/api/portfolio/parse', '/api/portfolio/sheet', '/api/portfolio/ledger', '/api/insiders', '/api/report/part', '/api/results/latest', '/api/results/filing', '/api/derivatives/company', '/api/derivatives/library', '/api/derivatives/participants', '/api/indices/members', '/api/indices/constituents', '/api/look', '/api/nse/search', '/api/listed/fetch', '/api/us/fetch', '/api/us/price'])
      if (pure.has(path)) return original(req)
      if (path.startsWith('/api/nse/') || path === '/api/watch/prices' || path === '/api/track/check') throw new ApiError(OFFLINE, 503)
      if (path.startsWith('/api/notes/') || path.startsWith('/api/assumptions/') || path.startsWith('/api/flags/') || path.startsWith('/api/oneoffs/') || path.startsWith('/api/note/') || path === '/api/peers/pick' || path.startsWith('/api/mappings/')) throw new ApiError('This action needs an AI provider or persistent source service that is not configured on the shared site. You can edit assumptions manually and inspect uploaded evidence.', 503)
      throw new ApiError('This action is not available on the shared site. Your browser’s saved models have not changed.', 404)
    } catch (error) {
      if ((error as Error).name === 'AbortError') throw error
      return response({ detail: (error as Error).message || 'The browser could not complete that action.' }, error instanceof ApiError ? error.status : 500)
    }
  }
  // Native download anchors do not call fetch; intercept just the browser portfolio workbook.
  document.addEventListener('click', event => {
    const mouse = event as MouseEvent
    if (mouse.button !== 0 || mouse.metaKey || mouse.ctrlKey || mouse.shiftKey || mouse.altKey) return
    const anchor = (event.target as Element | null)?.closest<HTMLAnchorElement>('a[download]')
    if (!anchor) return
    const url = new URL(anchor.href)
    if (url.origin !== location.origin || url.pathname !== '/api/portfolio.xlsx') return
    event.preventDefault()
    window.fetch(url).then(async result => {
      if (!result.ok) { const body = await result.json(); throw new Error(body.detail ?? 'Could not export the portfolio.') }
      const object = URL.createObjectURL(await result.blob()), link = document.createElement('a')
      link.href = object; link.download = 'Portfolio.xlsx'; document.body.append(link); link.click(); link.remove()
      setTimeout(() => URL.revokeObjectURL(object), 60000)
    }).catch(error => window.dispatchEvent(new CustomEvent('demo:error', { detail: (error as Error).message })))
  }, true)
}
