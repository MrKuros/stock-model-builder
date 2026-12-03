import { useEffect, useState } from 'react'
import { TickerSearch } from './ui/TickerSearch'
import { dealsOf } from './Deals'
import { Notice } from './ui/Notice'
import { api, money, postJson, type ModelDoc, type Parsed, type PriceSeries } from './lib'

type SetDoc = (f: (d: ModelDoc) => ModelDoc) => void
type Fetched = PriceSeries & { symbol: string; name: string | null; price: number | null; low52: number | null; high52: number | null; as_of: string; source: string; error: string | null }
type Hit = { symbol: string; name: string; exchange: string; industry: string | null }

/** The ticker this company most likely trades under: the saved one, the exchange it was added from, else none. */
function known(parsed: Parsed, doc: ModelDoc): string {
  const s = dealsOf(doc).market.symbol ?? parsed.company.source
  if (typeof s === 'string') return s
  if (!s || s.exchange === 'Uploaded statements') return ''
  return s.exchange === 'BSE' ? `${s.bse_code ?? s.symbol}.BO` : `${s.symbol}.NS`
}

/** Fetch daily prices (with the Nifty), CMP and the 52-week range from Yahoo Finance into the model. */
export function MarketFeed({ parsed, doc, setDoc }: { parsed: Parsed; doc: ModelDoc; setDoc: SetDoc }) {
  const m = dealsOf(doc).market
  const [sym, setSym] = useState(() => known(parsed, doc))
  const [hits, setHits] = useState<Hit[]>([])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  // no ticker yet (uploaded statements): look the company's name up once and offer what Yahoo finds
  useEffect(() => {
    if (sym) return
    let live = true
    api<{ results: Hit[] }>('/api/market/search', postJson({ q: parsed.company.name.replace(/\b(ltd|limited)\.?$/i, '').trim().slice(0, 60) }))
      .then(r => { if (live) { setHits(r.results.slice(0, 4)); if (r.results[0]) setSym(r.results[0].symbol) } }).catch(() => { /* typed instead */ })
    return () => { live = false }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  async function fetchIt() {
    setBusy(true); setMsg(null)
    try {
      const r = await api<Fetched>('/api/market/fetch', postJson({ symbol: sym }))
      if (r.error) throw new Error(r.error)
      if (r.close.length < 21) throw new Error(`Yahoo has only ${r.close.length} days for ${r.symbol}.`)
      setDoc(x => ({
        ...x,
        valuation: r.price != null ? { ...x.valuation, price: +r.price.toFixed(2) } : x.valuation,
        deals: { ...dealsOf(x), prices: { dates: r.dates, close: r.close, index: r.index, volume: r.volume ?? null },
          market: { ...dealsOf(x).market, symbol: r.symbol, as_of: r.as_of, low52: r.low52, high52: r.high52 } },
      }))
      setSym(r.symbol); setHits([])
      setMsg({ ok: true, text: `${r.name ?? r.symbol}: ${r.close.length} trading days to ${r.as_of}${r.index.some(v => v != null) ? ' with the Nifty' : ' (no Nifty, so no beta)'}. CMP set to Rs ${money(r.price)}, 52-week range Rs ${money(r.low52)} to Rs ${money(r.high52)}.` })
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  return <div className="feed" role="group" aria-label="Market data from Yahoo Finance">
    <div className="feed-row">
      <label htmlFor="feed-sym" className="field-l">Ticker</label>
      <TickerSearch id="feed-sym" value={sym} placeholder="Company or ticker, e.g. TCS" describedBy="feed-hint"
        onChange={setSym} onPick={h => { setSym(h.symbol); setHits([]) }} onEnter={() => { if (sym.trim()) fetchIt() }} />
      <button type="button" className="primary" disabled={busy || !sym.trim()} onClick={fetchIt}>{busy ? 'Fetching…' : m.symbol ? 'Refresh prices' : 'Fetch prices'}</button>
    </div>
    <p className="field-hint" id="feed-hint">{m.symbol ? <>Last fetched for <b>{m.symbol}</b>{m.as_of ? <>, prices to {m.as_of}</> : ''}. </> : null}
      Daily prices, CMP and the 52-week range from Yahoo Finance (free, delayed). Replaces the CMP you typed.</p>
    {hits.length > 1 && <p className="small muted">Yahoo matched: {hits.map((h, i) => <span key={h.symbol}>{i ? ', ' : ''}<button type="button" className="link" onClick={() => setSym(h.symbol)}>{h.symbol}</button> ({h.name})</span>)}. Check it’s this company.</p>}
    {msg && (msg.ok ? <p className="small" role="status">{msg.text}</p> : <Notice kind="error" alert>{msg.text}</Notice>)}
  </div>
}
