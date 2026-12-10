// Exercise browser isolation/persistence against a deterministic calculation transport.
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'
const root = new URL('..', import.meta.url)
const out = mkdtempSync(join(tmpdir(), 'stock-browser-api-'))
try {
  const source = readFileSync(new URL('src/demo-api.ts', root), 'utf8')
  writeFileSync(join(out, 'demo-api.js'), ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText)
  for (const f of ['library', 'csv']) // the tags and lists rules the browser library keeps them by
    writeFileSync(join(out, `${f}.js`), ts.transpileModule(readFileSync(new URL(`src/${f}.ts`, root), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText)
  writeFileSync(join(out, 'demo-documents.js'), 'exports.handleDemoDocumentRequest = async () => null; exports.removeDemoReports = async () => {}\n')
  const records = new Map(), calls = [], ledgerBodies = []
  let quota = false, quoteDown = false, searchDown = false
  globalThis.localStorage = { getItem: k => records.get(k) ?? null, setItem: (k, v) => { if (quota) throw new DOMException('Full', 'QuotaExceededError'); records.set(k, v) } }
  globalThis.location = { origin: 'https://analysis.example', href: 'https://analysis.example/' }
  globalThis.document = { addEventListener() {} }
  const company = { name: 'Test Industries Ltd', dates: ['2024-03-31'], hist: [{ revenue: 100 }], market: { price: 10, shares: 5 } }
  const parsed = { company, years: ['FY2024'], forensic: [{ severity: 'low' }] }
  const scenario = { per_share: 15, error: null, multiples: { price_last: { pe: 20, pb: 3, ev_ebitda: 10 } } }
  const projection = { years: ['FY2025'], scenarios: { base: [{ revenue: 110 }], bear: [{ revenue: 105 }], bull: [{ revenue: 120 }] }, valuation: { price: 10, shares: 5, error: null, scenarios: { base: { ...scenario, implied_growth: .12 }, bear: scenario, bull: scenario } } }
  globalThis.window = { fetch: async (input, init) => {
    const path = input instanceof Request ? new URL(input.url).pathname : new URL(String(input), location.href).pathname
    calls.push(path)
    if (path === '/api/project') {
      const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body)
      if (body.company.name === 'Broken assumptions') return Response.json({ detail: 'Extreme inputs' }, { status: 422 })
      return Response.json({ ...projection, valuation: { ...projection.valuation, price: body.valuation?.price ?? 10 } })
    }
    if (path === '/api/market/quotes') {
      if (quoteDown) return Response.json({ detail: 'Too many price refreshes' }, { status: 429 })
      const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body)
      return Response.json({ quotes: body.symbols.map(s => s === 'TICK.NS' ? { symbol: s, price: 12.5, as_of: '2026-12-01', error: null } : { symbol: s, price: null, as_of: null, error: 'Yahoo doesn’t know that ticker.' }), at: '2026-12-02T10:00:00+05:30' })
    }
    if (path === '/api/company') { const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body); return Response.json({ ...parsed, company: body.company }) }
    if (path === '/api/parse') return Response.json(parsed)
    if (path === '/api/nse/search') return searchDown ? Response.json({ detail: 'Too many searches' }, { status: 429 })
      : Response.json({ results: [{ symbol: 'TESTIND', name: 'Test Industries Limited' }, { symbol: 'TEST-INDUSTRIES-LTD', name: 'Test Industries Ltd' }], error: null })
    if (path === '/api/peers/metrics') return Response.json({ metrics: { pe: 20 } })
    if (path === '/api/alerts/apply') { // the server's rules, stood in for: it gets the browser's list and one change
      const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body)
      if (body.add) return Response.json({ alerts: [...body.alerts, { id: `a${body.alerts.length}`, ...body.add }], fired: [] })
      if (body.check) return Response.json({ alerts: body.alerts.map(a => ({ ...a, fired_at: 'now' })), fired: body.alerts })
      return Response.json({ detail: 'No alert with that id' }, { status: 404 })
    }
    if (path === '/api/portfolio/parse') {
      const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body)
      if (body.text.includes('BAD')) return Response.json({ detail: 'Nothing saved. Line 3: quantity and average cost must be numbers.' }, { status: 422 })
      return Response.json({ holdings: [], transactions: [{ date: '2026-01-02', symbol: 'TEST-INDUSTRIES-LTD', type: 'buy', qty: 1, price: 8, charges: 0, ratio: null }], skipped: 1, kind: 'transactions' })
    }
    if (path === '/api/portfolio/ledger') {
      const body = input instanceof Request ? await input.clone().json() : JSON.parse(init.body)
      ledgerBodies.push(body)
      return Response.json({ holdings: [{ symbol: 'TEST-INDUSTRIES-LTD', qty: 4, cost: 5.75 }], rows: [], total: { xirr: null }, realised: [], dividends: [], tax: [], problems: [], undated: ['TEST-INDUSTRIES-LTD'], actions: [] })
    }
    if (path === '/api/portfolio/export') return new Response('workbook', { headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' } })
    return Response.json({ fallback: true, method: init?.method ?? 'GET' })
  } }
  const { installDemoApi, browserCompanies } = createRequire(import.meta.url)(join(out, 'demo-api.js'))
  installDemoApi()
  const fetch = window.fetch
  const json = body => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const doc = { version: 6, company, n: 5, active: 'base', scenarios: Object.fromEntries(['base', 'bear', 'bull'].map(s => [s, { growth: { start: .1, end: .2 } }])), valuation: {}, saved_at: null, notes: { thesis: 'keep me' }, reports: [{ id: 'local-pdf' }], flag_notes: [], filings: [], proposals: [], assumption_sources: {}, reviewed_at: null, excluded_years: [] }
  assert.deepEqual(await (await fetch('/api/models')).json(), [])
  const first = await (await fetch('/api/models', json(doc))).json()
  assert.match(first.id, /^test-industries-ltd\/\d{4}-\d{2}-\d{2}$/)
  const opened = await (await fetch(new Request(`https://analysis.example/api/models/${first.id}`))).json()
  assert.deepEqual(opened.doc.notes, doc.notes)
  assert.deepEqual(opened.doc.reports, doc.reports)
  assert.equal(opened.parsed.company.name, company.name)
  const list = await (await fetch('/api/models')).json()
  assert.equal(list[0].values.base, 15)
  assert.equal(list[0].flags, 1)
  assert.equal(list[0].symbol, null, 'Do not invent an exchange symbol for an upload')
  await fetch('/api/models')
  assert.equal(calls.filter(p => p === '/api/project').length, 1, 'Unchanged coverage reuses its derived result')
  assert.equal(browserCompanies()[0].symbol, 'TEST-INDUSTRIES-LTD')
  // Add's suggestions: the exchange's list from the server, this browser's companies first and never twice
  const found = await (await fetch('/api/nse/search', json({ q: 'test' }))).json()
  assert.deepEqual(found.results.map(r => r.symbol), ['TEST-INDUSTRIES-LTD', 'TESTIND']); assert.equal(found.error, null)
  searchDown = true
  const local = await (await fetch('/api/nse/search', json({ q: 'test' }))).json()
  assert.deepEqual(local.results.map(r => r.symbol), ['TEST-INDUSTRIES-LTD'], 'server down: this browser’s companies still suggested')
  assert.equal(local.error, 'Too many searches'); searchDown = false
  assert.equal(list[0].holding, null, 'shareholding not read yet')
  // shareholding read on the Ownership page: kept in the browser's newest version, no new version, no recalculation
  const held = { latest: { date: '2026-09-30', promoter: 60, fpi: 10, dii: 12, mf: 5, retail: 8, pledge: 2 }, previous: null, year_ago: null, change: null, source: null, read_at: '2026-11-01T10:00:00' }
  assert.deepEqual(await (await fetch('/api/models/holding', json({ slug: 'test-industries-ltd', holding: held }))).json(), { kept: true })
  assert.deepEqual(await (await fetch('/api/models/holding', json({ slug: 'test-industries-ltd', holding: { ...held, latest: { ...held.latest, date: '2026-06-30' } } }))).json(), { kept: false }, 'an older quarter never replaces it')
  assert.equal((await fetch('/api/models/holding', json({ slug: 'nobody', holding: held }))).status, 404)
  const withHolding = await (await fetch('/api/models')).json()
  assert.equal(withHolding.length, 1)
  assert.equal(withHolding[0].holding.latest.promoter, 60)
  assert.equal(calls.filter(p => p === '/api/project').length, 1, 'keeping shareholding does not recalculate the model')
  await fetch('/api/models', json(doc)) // the page's open doc never had it: the save carries it
  assert.equal((await (await fetch('/api/models')).json())[0].holding.latest.date, '2026-09-30')
  await fetch('/api/models?keep=1', json({ ...doc, notes: { thesis: 'new' } }))
  const versions = await (await fetch('/api/models')).json()
  assert.equal(versions.length, 2)
  const kept = versions.find(v => v.id !== first.id)
  assert.deepEqual((await (await fetch(`/api/models/${kept.id}`)).json()).doc.notes, doc.notes)
  assert.equal((await fetch(`/api/models/${kept.id}`, { method: 'DELETE' })).status, 200)
  assert.equal((await fetch(`/api/models/${kept.id}`)).status, 404)
  const rawBefore = [...records.values()][0]
  quota = true
  assert.equal((await fetch('/api/models', json({ ...doc, notes: { thesis: 'cannot save' } }))).status, 507)
  quota = false
  assert.equal([...records.values()][0], rawBefore, 'Quota failure must preserve prior saved library')
  assert.equal((await fetch('/api/models', json({ ...doc, n: 0 }))).status, 422)
  assert.equal((await fetch('/api/models/bad-path')).status, 422)
  assert.deepEqual(await (await fetch('/api/auto')).json(), { enabled: false, running: false, next_at: null, last: null })
  assert.equal((await fetch('/api/auto', json({ enabled: true }))).status, 503)
  const ai = await (await fetch('/api/ai')).json()
  assert.equal(ai.available, false); assert.equal(ai.pdf, true); assert.equal(ai.ask, false, 'no AI service answered')
  await fetch('/api/watch', json({ symbol: 'TEST' }))
  assert.equal((await (await fetch('/api/watch')).json()).watch.length, 1)
  await fetch('/api/watch/TEST', { method: 'DELETE' })
  assert.equal((await (await fetch('/api/watch')).json()).watch.length, 0)
  const portfolio = await (await fetch('/api/portfolio', json({ holdings: [{ symbol: 'TEST-INDUSTRIES-LTD', qty: 2, cost: 3 }, { symbol: 'TEST-INDUSTRIES-LTD', qty: 1, cost: 9 }] }))).json()
  assert.equal(portfolio.holdings.length, 1)
  assert.equal(portfolio.holdings[0].cost, 5)
  assert.equal(portfolio.total.value, 30)
  assert.equal(portfolio.total.pnl, 15)
  assert.equal(portfolio.multiples.pe.value, 20)
  assert.equal(portfolio.total.upside, .5)
  const beforePaste = [...records.values()][0]
  assert.equal((await fetch('/api/portfolio/paste', json({ text: 'symbol,qty,cost\nTEST,2,10\nBAD,no,10', replace: true }))).status, 422)
  assert.equal([...records.values()][0], beforePaste, 'Invalid pasted batch cannot save partial holdings')
  // a tradebook: its transactions kept in the browser; the holdings come from the server's ledger, with the prices sent
  const traded = await (await fetch('/api/portfolio/paste', json({ text: 'date,symbol,type,qty,price\n2026-01-02,TEST-INDUSTRIES-LTD,buy,1,8' }))).json()
  assert.deepEqual(traded.pasted, { holdings: 0, transactions: 1, skipped: 1 })
  assert.equal(traded.transactions.length, 1)
  assert.equal(traded.holdings[0].qty, 4)
  assert.equal(traded.ledger.undated[0], 'TEST-INDUSTRIES-LTD')
  assert.equal(ledgerBodies.at(-1).prices['TEST-INDUSTRIES-LTD'], 10)
  assert.equal((await (await fetch('/api/portfolio', json({ holdings: traded.opening, transactions: [] }))).json()).ledger, null)
  assert.equal((await fetch('/api/portfolio.xlsx')).status, 200)
  assert.equal(calls.at(-1), '/api/portfolio/export')
  const request = new Request('https://analysis.example/api/models', json(doc))
  assert.equal((await fetch(request)).status, 200, 'Request body must work without a separate init')
  assert.equal((await fetch('/api/nse/fetch', json({}))).status, 503)
  // Screens: the coverage row carries the reported lines; saved screens live in the browser library
  assert.deepEqual(list[0].history, { years: ['FY2024'], lines: { ...Object.fromEntries(['revenue', 'ebitda', 'pat', 'cfo', 'roe', 'roce', 'nd_ebitda', 'borrowings', 'lease', 'cash', 'investments', 'share_cap', 'reserves',
    'pbt', 'interest', 'receivables', 'inventory', 'payables', 'dividend', 'nii', 'total_assets', 'gnpa_pct', 'cet1', 'shares'].map(k => [k, [null]])), revenue: [100] } })
  assert.equal(list[0].industry, null)
  assert.deepEqual(await (await fetch('/api/screens')).json(), { screens: [], damaged: false })
  const mine = { id: 'mine', name: 'Mine', join: 'and', year: null, groups: [{ join: 'or', conditions: [{ metric: 'roce', op: '>', value: 15 }] }] }
  assert.deepEqual((await (await fetch('/api/screens', json({ screens: [mine] }))).json()).screens, [mine])
  assert.deepEqual(JSON.parse([...records.values()][0]).screens, [mine])
  assert.equal((await fetch('/api/screens', json({ screens: [{ ...mine, groups: [{ conditions: [{ metric: 'roce', op: '!=', value: 1 }] }] }] }))).status, 422)
  assert.deepEqual((await (await fetch('/api/screens')).json()).screens, [mine], 'A refused save keeps the saved screens')
  // Tags and lists: kept in the browser library, cleaned as the server would; a refused save keeps what was there
  assert.deepEqual(await (await fetch('/api/tags')).json(), { tags: {}, lists: {}, damaged: false })
  const book = await (await fetch('/api/tags', json({ tags: { tcs: [' Core', 'Core', 'IT'], infy: [] }, lists: { 'Q3 review': ['tcs', 'tcs'] } }))).json()
  assert.deepEqual(book, { tags: { tcs: ['Core', 'IT'] }, lists: { 'Q3 review': ['tcs'] }, damaged: false })
  assert.equal((await fetch('/api/tags', json({ tags: { 'Bad Slug': ['x'] } }))).status, 422)
  assert.equal((await fetch('/api/tags', json({ tags: { tcs: ['x'.repeat(41)] } }))).status, 422)
  assert.deepEqual((await (await fetch('/api/tags')).json()).tags, { tcs: ['Core', 'IT'] }, 'A refused save keeps the tags')
  assert.equal((await fetch('/api/nse/sector', json({ sector: 'Banks' }))).status, 503, 'No NSE list on the shared site')
  assert.equal((await (await fetch('https://other.example/api/models')).json()).fallback, true, 'Do not intercept other origins')
  const ctl = new AbortController(); ctl.abort()
  await assert.rejects(() => fetch('/api/models', { signal: ctl.signal }), { name: 'AbortError' })
  const failedDoc = { ...doc, company: { ...company, name: 'Broken assumptions' } }
  const failedSaved = await (await fetch('/api/models', json(failedDoc))).json()
  const recoverable = await (await fetch('/api/models')).json()
  assert.equal(recoverable.length, 2, 'One failed model must not hide other saved companies')
  assert.match(recoverable.find(m => m.company === 'Broken assumptions').why, /Extreme inputs/)
  assert.equal((await fetch(`/api/models/${failedSaved.id}`)).status, 200, 'Invalid forecast must still open for assumption repair')
  const repeatUpload = await (await fetch('/api/parse', { method: 'POST', body: new FormData() })).json()
  assert.deepEqual(repeatUpload.restated.carry.notes, doc.notes, 'Re-import must carry saved evidence')
  // Refresh prices: a ticker model's coverage row reprices at the stored quote; the saved model and its versions don't change.
  const tick = await (await fetch('/api/models', json({ ...doc, company: { ...company, name: 'Ticker Ltd' }, valuation: { price: 10 }, deals: { market: { symbol: 'TICK.NS' } } }))).json()
  const row = async () => (await (await fetch('/api/models')).json()).find(m => m.id === tick.id)
  const before = await row()
  assert.equal(before.ticker, 'TICK.NS'); assert.equal(before.price_live, false); assert.equal(before.price, 10)
  assert.equal((await row()).ticker, 'TICK.NS')
  assert.equal(list[0].ticker, null, 'An upload has no ticker to quote')
  const saved = JSON.stringify(JSON.parse([...records.values()][0]).models)
  quoteDown = true
  assert.equal((await fetch('/api/market/quotes', json({ symbols: ['TICK.NS'] }))).status, 429, 'A refused refresh passes through')
  quoteDown = false
  assert.equal((await row()).price_live, false, 'and stores nothing')
  quota = true
  assert.equal((await fetch('/api/market/quotes', json({ symbols: ['TICK.NS'] }))).status, 507, 'Unstorable prices say so')
  quota = false
  const quotes = await (await fetch('/api/market/quotes', json({ symbols: ['TICK.NS', 'GONE.NS'] }))).json()
  assert.deepEqual(quotes.quotes.map(q => q.price), [12.5, null])
  const live = await row()
  assert.equal(live.price, 12.5, 'Coverage values the company at the refreshed price')
  assert.equal(live.price_live, true); assert.equal(live.price_saved, 10); assert.equal(live.price_at, '2026-12-02T10:00:00+05:30')
  assert.equal(JSON.stringify(JSON.parse([...records.values()][0]).models), saved, 'No model is saved or versioned for a price')
  assert.equal((await (await fetch(`/api/models/${tick.id}`)).json()).doc.valuation.price, 10, 'Opening the model reads its saved CMP')
  assert.equal(JSON.parse([...records.values()][0]).prices['GONE.NS'], undefined, 'A failed ticker stores nothing')
  // alerts: kept in this browser, checked by the server's rules on the list sent with each change, one change at a time
  assert.deepEqual(await (await fetch('/api/alerts')).json(), { alerts: [], damaged: false })
  const applied = () => calls.filter(p => p === '/api/alerts/apply').length
  assert.deepEqual((await (await fetch('/api/alerts', json({ check: { rows: [] } }))).json()).fired, [])
  assert.equal(applied(), 0, 'No alerts: a Coverage check asks nothing of the server')
  await Promise.all([fetch('/api/alerts', json({ add: { key: 'TICK', name: 'Tick', kind: 'price_above', level: 1 } })),
    fetch('/api/alerts', json({ add: { key: 'TICK', name: 'Tick', kind: 'results' } }))])
  assert.deepEqual((await (await fetch('/api/alerts')).json()).alerts.map(a => a.kind), ['price_above', 'results'], 'Two clicks at once both land')
  const checkedAlerts = await (await fetch('/api/alerts', json({ check: { rows: [] } }))).json()
  assert.equal(checkedAlerts.fired.length, 2)
  assert.equal(JSON.parse([...records.values()][0]).alerts[0].fired_at, 'now', 'what fired is kept in the browser')
  assert.equal((await fetch('/api/alerts', json({ dismiss: 'nope' }))).status, 404)
  const key = [...records.keys()][0]; records.set(key, '{broken')
  assert.equal((await fetch('/api/models')).status, 409)
  assert.equal(records.get(key), '{broken', 'Never silently reset corrupt browser data')
  console.log('OK: isolated browser library, versions, cached coverage, Request bodies, quota safety, portfolio mathematics, atomic CSV, unavailable-service errors and refreshed coverage prices')
} finally { rmSync(out, { recursive: true, force: true }) }
