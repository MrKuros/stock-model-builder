import { useEffect, useState } from 'react'
import { TickerSearch } from './ui/TickerSearch'
import { PeerComparisonTable } from './Peers'
import { dealsOf } from './Deals'
import { useHref } from './route'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { api, postJson, type ModelDoc, type ModelSummary, type Opened, type Parsed, type PeerRow, type Projection } from './lib'

// The same company under another basis or capitalisation ("JIO PLATFORMS LIMITED", "Jio Platforms Ltd (group import)") is not a peer.
const baseName = (name: string) => name.toLowerCase().replace(/\((?:group|standalone) import\)/, '').replace(/\b(?:limited|ltd)\b|[^a-z0-9]/g, '')

export default function BrowserPeers({ slug, parsed, doc, setDoc, projection }: { slug: string; parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; projection: Projection | null }) {
  const [companies, setCompanies] = useState<ModelSummary[]>([])
  const [selected, setSelected] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const href = useHref()
  const [tickers, setTickers] = useState('')
  const [similar, setSimilar] = useState<string[]>([])
  const lender = doc.company.kind === 'lender'
  const own = dealsOf(doc).market.symbol ?? (parsed.company.source && parsed.company.source.exchange === 'NSE' ? `${parsed.company.source.symbol}.NS` : null)
  useEffect(() => {
    if (!own || lender) return
    let live = true
    api<{ symbols: string[] }>('/api/peers/similar', postJson({ symbol: own })).then(r => { if (live) setSimilar(r.symbols.filter(x => x !== own)) }).catch(() => { /* none offered */ })
    return () => { live = false }
  }, [own, lender])
  // rows from the two sources live side by side: re-comparing one source keeps the other's
  const keep = (rows: PeerRow[], yahoo: boolean) => (doc.peers?.rows ?? []).filter(r => (r.source?.startsWith('Yahoo') ?? false) !== yahoo).concat(rows)
  const save = (all: PeerRow[]) => {
    const rows = all.slice(-12) // the server keeps twelve: the newest win
    if (all.length > 12) setError(`Twelve peers at most: ${all.length - 12} of the earlier ones were dropped.`)
    setDoc(d => ({ ...d, peers: { symbol: null, candidates: [], proposal: null, chosen: rows.map(r => r.symbol ?? r.name), approved_at: new Date().toISOString(), rows } }))
  }
  async function byTicker() {
    const list = [...new Set(tickers.split(/[\s,;]+/).map(t => t.trim().toUpperCase()).filter(Boolean))].slice(0, 12)
    if (!list.length) return
    setBusy(true); setError(null)
    try {
      const { rows } = await api<{ rows: PeerRow[] }>('/api/peers/yahoo', postJson({ symbols: list }))
      save(keep(rows.filter(r => !r.error), true)) // a ticker Yahoo couldn't read is reported, not kept
      const bad = rows.filter(r => r.error)
      if (bad.length) setError(bad.map(r => `${r.symbol}: ${r.error}`).join(' '))
      else setTickers('')
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  useEffect(() => {
    let live = true
    // "acme/2026-12-01" is that day's working version; "acme/2026-12-01-0930" is a copy kept on replace.
    const rank = (id: string) => { const v = id.slice(id.indexOf('/') + 1); return v.slice(0, 10) + (v.length === 10 ? '~' : v.slice(10)) }
    api<ModelSummary[]>('/api/models').then(all => {
      const latest = new Map<string, ModelSummary>()
      for (const model of all) {
        const slug = model.id.split('/')[0]
        if (!latest.has(slug) || rank(model.id) > rank(latest.get(slug)!.id)) latest.set(slug, model)
      }
      latest.delete(slug) // the open company itself, whatever it is named
      if (live) setCompanies([...latest.values()].filter(m => baseName(m.company) !== baseName(parsed.company.name)))
    }).catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [slug, parsed.company.name])
  async function compare() {
    setBusy(true); setError(null)
    try {
      const rows = await Promise.all(selected.map(async (id, i) => {
        const opened = await api<Opened>(`/api/models/${id}`)
        if (!opened.doc) throw new Error('A selected peer is missing. Reopen it from Coverage.')
        if ((opened.doc.company.kind === 'lender') !== (doc.company.kind === 'lender')) throw new Error('Compare industrial companies with industrial peers, and lenders with lenders. Choose a matching reporting template.')
        const row = await api<PeerRow>('/api/peers/metrics', postJson({ company: opened.doc.company, valuation: opened.doc.valuation, scenarios: opened.doc.scenarios }))
        return { ...row, symbol: `UPLOAD-${i + 1}` }
      }))
      save(keep(rows, false))
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  const has = !!(projection?.peers && doc.peers?.approved_at)
  return <section className="blk first" id="peers" aria-labelledby="peers-h">
    <h2 id="peers-h">Peer set{has && <span className="cnt">{doc.peers!.rows.length}</span>}</h2>
    {!has && <EmptyState title="Choose 3–12 peers to get trading multiples">Tickers come from Yahoo Finance; companies in your library can be picked too.</EmptyState>}
    <div className="peer-src">
      {lender ? <p className="small muted">Banks and NBFCs are compared from uploaded statements: Yahoo's figures don't carry deposits, advances or bad loans.</p>
        : <div className="card" role="group" aria-labelledby="peers-t-h">
        <h3 className="h3" id="peers-t-h">By ticker, from Yahoo Finance</h3>
        <div className="field"><label htmlFor="peer-tickers" className="field-l">Search companies or tickers</label>
          <span className="peer-row"><TickerSearch id="peer-tickers" value={tickers} placeholder="Type a company or ticker; add several" label="Peer companies or tickers"
            query={v => v.split(/[,;]/).at(-1) ?? ''} onChange={setTickers} onEnter={byTicker}
            onPick={h => setTickers(t => [...t.split(/[,;]/).slice(0, -1).map(x => x.trim()).filter(Boolean), h.symbol].join(', ') + ', ')} />
          <button type="button" className="primary" disabled={busy || !tickers.trim()} onClick={byTicker}>{busy ? 'Fetching…' : 'Add peers'}</button></span>
          <span className="field-hint">Each peer’s last four reported years and today’s price (free, delayed). EBITDA = operating income + depreciation, as on this company’s statements.</span></div>
        {similar.length > 0 && <p className="small muted">Yahoo also shows beside {own}: {similar.map((x, i) => <span key={x}>{i ? ', ' : ''}<button type="button" className="link" onClick={() => setTickers(t => t.split(/[\s,;]+/).includes(x) ? t : (t.trim() ? t.trim() + ', ' : '') + x)}>{x}</button></span>)}. Not all are real peers: pick businesses like this one.</p>}
        {!own && <p className="small muted">Set this company’s ticker on <a href={href('football', 'feed-sym')}>Football field</a> to see Yahoo’s suggestions.</p>}
      </div>}
      <div className="card" role="group" aria-labelledby="peers-l-h">
        <h3 className="h3" id="peers-l-h">From your browser library</h3>
        {companies.length ? <>
          <fieldset className="browser-peers"><legend className="small muted">Up to twelve, with the same reporting template</legend>{companies.map(c => <label key={c.id}><input type="checkbox" checked={selected.includes(c.id)} disabled={busy || (!selected.includes(c.id) && selected.length >= 12)} onChange={e => setSelected(xs => e.target.checked ? [...xs, c.id] : xs.filter(id => id !== c.id))} /> {c.company} <span className="small muted">{c.year}</span></label>)}</fieldset>
          <p><button className="primary" disabled={!selected.length || busy} onClick={compare}>{busy ? 'Comparing…' : 'Compare selected companies'}</button></p>
        </> : <p className="small muted">No other companies are saved in this browser yet. <a href="/add#upload">Upload another company’s statements</a>, then return here.</p>}
      </div>
    </div>
    {error && <Notice kind="error" alert>{error}</Notice>}
    {has && <PeerComparisonTable t={projection!.peers!} p={doc.peers!} short={parsed.company.name} reading={busy} retry={compare} uploaded />}
    {doc.peers?.approved_at && <p><button className="link small" onClick={() => setDoc(d => ({ ...d, peers: null }))}>Clear peer comparison</button></p>}
  </section>
}
