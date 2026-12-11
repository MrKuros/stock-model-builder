import { useEffect, useState, type ReactNode } from 'react'
import { AddAlert } from './Alerts'
import { latestOf, slugOf } from './Shell'
import { T } from './Term'
import { pathOf } from './route'
import { api, money, pc, postJson, px, signed, type ModelSummary, type WatchList } from './lib'
import { Notice } from './ui/Notice'
import { PageHead } from './ui/PageHead'
import { TableWrap } from './ui/Table'

type Link = { label: string; url: string }
type Part = { error?: string | null; note?: string; links?: Link[] }
type Multiple = { now: number | null; year: string | null; median: number | null; low: number | null; high: number | null; percentile: number | null }
/** POST /api/look (backend/look.py): each part has its own error or note, so one source failing leaves the rest. */
export interface Look {
  symbol: string; ticker: string; nse: string | null; bse: string | null; site_api: boolean; name: string; at: string; nse_page: string | null
  price: Part & { price?: number; as_of?: string; prev_close?: number | null; change?: number | null; change_pct?: number | null; low52?: number; high52?: number; in_range?: number | null }
  dividend: Part & { last?: { date: string; amount: number } | null; ttm?: number; count?: number; yield?: number | null; since?: string }
  valuation: Part & { from?: string; pe?: Multiple; pb?: Multiple }
  figures: Part & { years?: { year: string; end: string; revenue: number | null; pat: number }[] }
  holding: Part & { date?: string; promoter?: number; pledge?: number | null; source?: string }
  filings: Part & { rows: { date: string; category: string; subject: string; url: string | null; source: string }[] }
  index: Part & { index?: string | null; what?: string | null }
  profile: { sector: string | null; industry: string | null; listed: string | null; error?: string | null }
  market_cap: number | null
}

const day = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
const month = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00`).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
const out = { target: '_blank', rel: 'noopener noreferrer' } as const
const Links = ({ links }: { links?: Link[] }) => links?.length ? <>{links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} {...out}>{l.label}</a></span>)}</> : null
/** A part that couldn't be read: why, in place (never a made-up number). */
const Gap = ({ p }: { p: Part }) => <p className="small muted">{p.error ?? p.note} <Links links={p.links} /></p>

/** Where a multiple sits against its own usual range (the 5th to 95th percentile of its daily values): words only, no call. */
function place(m: Multiple) {
  if (m.now == null) return 'not meaningful (a loss or negative book value)'
  if (m.low == null || m.high == null) return 'too little history to compare'
  return m.now < m.low ? 'below its usual range' : m.now > m.high ? 'above its usual range' : 'within its usual range'
}

/** A track from lo to hi with today's mark; band: the shaded usual range, tick: the median. Text beside it says the same. */
function Bar({ lo, hi, now, band, tick, label }: { lo: number; hi: number; now: number; band?: [number, number]; tick?: number | null; label: string }) {
  const at = (v: number) => `${Math.max(0, Math.min(100, ((v - lo) / (hi - lo || 1)) * 100))}%`
  return <div className="lk-bar" role="img" aria-label={label}>
    {band && <span className="lk-band" style={{ left: at(band[0]), right: `calc(100% - ${at(band[1])})` }} />}
    {tick != null && <span className="lk-tick" style={{ left: at(tick) }} />}
    <span className="lk-now" style={{ left: at(now) }} />
  </div>
}

function MultipleRow({ k, m, from }: { k: 'pe' | 'pb'; m: Multiple; from: string }) {
  const ok = m.now != null && m.low != null && m.high != null
  const lo = ok ? Math.min(m.low!, m.now!) : 0, hi = ok ? Math.max(m.high!, m.now!) : 0, pad = (hi - lo) * 0.08
  return <div className="lk-mult">
    <p><b><T k={k} /> {m.now == null ? 'NM' : m.now.toFixed(1)}</b>{m.year && <span className="small muted"> on {m.year}’s figures</span>}: {place(m)}.</p>
    {ok && <><Bar lo={lo - pad} hi={hi + pad} now={m.now!} band={[m.low!, m.high!]} tick={m.median}
      label={`${k === 'pe' ? 'P/E' : 'P/B'} ${m.now!.toFixed(1)} against its usual range ${m.low!.toFixed(1)} to ${m.high!.toFixed(1)}`} />
      <p className="small muted">Usual range since {month(from)}: {m.low!.toFixed(1)} to {m.high!.toFixed(1)}, median {m.median!.toFixed(1)}.
        {m.percentile != null && <> It was at or below today’s level on {Math.round(m.percentile * 100)}% of trading days.</>}</p></>}
  </div>
}

/** /look/<SYMBOL>: a listed company at a glance, before (or without) a model. Facts from free public data, in plain
 * words; the actions build the full model, watch the price or set an alert. */
export default function LookPage({ symbol, models, watch, onWatch, watchMsg }: {
  symbol: string; models: ModelSummary[] | null; watch: WatchList | null; onWatch: (s: string, name?: string) => void; watchMsg: ReactNode
}) {
  const [d, setD] = useState<Look | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tries, setTries] = useState(0)
  useEffect(() => {
    const ctl = new AbortController()
    setD(null); setError(null)
    api<Look>('/api/look', postJson({ symbol }, ctl.signal)).then(setD).catch(e => { if (!ctl.signal.aborted) setError((e as Error).message) })
    return () => ctl.abort()
  }, [symbol, tries])
  useEffect(() => { document.title = `${d?.name ?? symbol} · Quick look · Stock Model Lab` }, [d, symbol])
  const mine = latestOf(models).find(m => m.symbol === symbol)
  const watched = !!watch?.watch.some(w => w.symbol === symbol)
  const p = d?.price, v = d?.valuation, dv = d?.dividend, h = d?.holding, ix = d?.index
  const where = d && [d.nse ? `NSE: ${d.nse}` : d.bse ? `BSE: ${d.bse}` : d.ticker, d.profile.sector, d.profile.industry].filter(Boolean).join(' · ')
  // no source knows it: one message, not the same error in every box
  const unknown = !!d && !!p?.error && !!d.figures.error && !ix?.index && h?.promoter == null
  const actions = <>
    {mine ? <a className="primary" href={pathOf(slugOf(mine.id), 'summary')}>Open your model</a>
      : <a className="primary" href={`/add?symbol=${encodeURIComponent(symbol)}`}>Build full model</a>}
    {watched ? <span className="small muted">On your <a href="/#watching">watchlist</a></span>
      : <button type="button" className="btn" onClick={() => onWatch(symbol, d?.name)}>Watch price</button>}
    {/* alerts check the prices of watched and modelled companies, so setting one here also watches it */}
    <span onClickCapture={() => { if (!watched && !mine) onWatch(symbol, d?.name) }}>
      <AddAlert target={{ key: symbol, name: d?.name ?? symbol, price: p?.price ?? null, model: false }} /></span>
  </>
  return (
    <main id="main" className="page look-page" tabIndex={-1} aria-busy={!d && !error}>
      <PageHead label="Quick look" title={d?.name ?? symbol} purpose={(!unknown && where) || 'A listed company at a glance, from free public data.'} loading={!d && !error}
        answer={p?.price != null && <>Rs {px(p.price)}{p.change_pct != null && <>, {signed(p.change_pct, 'pct')} on the day</>}
          {p.in_range != null && <>, {Math.round(p.in_range * 100)}% of the way from its 52-week low to its high</>}
          {v?.pe && <>. <T k="pe" /> {v.pe.now == null ? 'NM' : v.pe.now.toFixed(1)}, {place(v.pe)}</>}.</>}
        actions={!unknown && actions} />
      {watchMsg && <p className="small" role="status">{watchMsg}</p>}
      {error && <Notice kind="error" title="This company couldn’t be looked up." action={<button type="button" className="btn" onClick={() => setTries(t => t + 1)}>Try again</button>}>{error}</Notice>}
      {unknown && <Notice kind="warn" title={`No listed company found for ${symbol}.`} action={<a className="btn" href="/add">Search by name</a>}>
        {p?.error} Check the NSE symbol or BSE scrip code, or search by the company’s name.</Notice>}
      {d && !unknown && <>
        <section className="lk-top" aria-label="Price and valuation">
          <div className="pane lk-card">
            <h2>Price</h2>
            {p?.price == null ? <Gap p={p ?? {}} /> : <>
              <p className="lk-px"><b className="num">Rs {px(p.price)}</b> <span className={p.change != null && p.change < 0 ? 'bad' : undefined}>
                {p.change != null && <>{p.change > 0 ? '+' : p.change < 0 ? '−' : ''}{px(Math.abs(p.change))} ({signed(p.change_pct, 'pct')})</>}</span></p>
              <p className="small muted">Close of {day(p.as_of!)}{p.prev_close != null && <>, against {px(p.prev_close)} the day before</>}.</p>
              <Bar lo={p.low52!} hi={p.high52!} now={p.price} label={`Price ${px(p.price)} in its 52-week range ${px(p.low52!)} to ${px(p.high52!)}`} />
              <p className="lk-ends small"><span><T k="range52" /> low {px(p.low52!)}</span><span>high {px(p.high52!)}</span></p>
            </>}
          </div>
          <div className="pane lk-card">
            <h2>Valuation against its own past</h2>
            {v?.pe && v.pb && v.from ? <><MultipleRow k="pe" m={v.pe} from={v.from} /><MultipleRow k="pb" m={v.pb} from={v.from} /></> : <Gap p={v ?? {}} />}
          </div>
        </section>

        <dl className="lk-facts" aria-label="Key facts">
          <div><dt><T k="mcap" /></dt><dd>{d.market_cap != null ? <span className="num">Rs {money(d.market_cap)} cr</span> : '–'}</dd></div>
          <div><dt><T k="div_yield" /></dt><dd>{dv?.yield != null ? <><span className="num">{pc(dv.yield)}</span>
            <span className="small muted"> · {dv.count ? `Rs ${px(dv.ttm!)} a share in 12 months` : 'none in the last 12 months'}</span></> : <span className="small muted">{dv?.error ?? '–'}</span>}</dd></div>
          <div><dt>Last dividend</dt><dd>{dv?.last ? <><span className="num">Rs {px(dv.last.amount)}</span><span className="small muted"> a share, ex-date {day(dv.last.date)}</span></>
            : <span className="small muted">{dv?.error ?? `None paid since ${month(dv?.since ?? d.at)}`}</span>}</dd></div>
          <div><dt><T k="promoter" /></dt><dd>{h?.promoter != null ? <><span className="num">{pc(h.promoter / 100)}</span>
            <span className="small muted"> · <T k="pledge">pledged</T>: {h.pledge == null ? 'not given' : `${pc(h.pledge / 100)} of their shares`} · {month(h.date!)} quarter</span></>
            : <Gap p={h ?? {}} />}</dd></div>
          <div><dt>Size group</dt><dd>{ix?.index ? <><b>{ix.index}</b><span className="small muted"> · {ix.what}</span></>
            : ix && !ix.error && !ix.note ? <span className="small muted">Not in the Nifty Total Market (NSE’s 750 largest)</span> : <Gap p={ix ?? {}} />}</dd></div>
          {d.profile.listed && <div><dt>Listed on NSE</dt><dd>{day(d.profile.listed)}</dd></div>}
        </dl>

        <section aria-labelledby="lk-fig-h">
          <h2 id="lk-fig-h">Revenue and profit</h2>
          {d.figures.years?.length ? <TableWrap label="Revenue and net profit by year" units="Rs crore"><table className="deal-table lk-table">
            <thead><tr><th scope="col" className="txt">Year</th>{d.figures.years.map(y => <th key={y.end} scope="col">{y.year}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row" className="txt">Revenue</th>{d.figures.years.map(y => <td key={y.end}>{money(y.revenue)}</td>)}</tr>
              <tr><th scope="row" className="txt">Net profit (<T k="pat" />)</th>{d.figures.years.map(y => <td key={y.end} className={y.pat < 0 ? 'bad' : undefined}>{money(y.pat)}</td>)}</tr>
            </tbody></table></TableWrap> : <Gap p={d.figures} />}
        </section>

        <section aria-labelledby="lk-news-h">
          <h2 id="lk-news-h">Latest filings</h2>
          {d.filings.rows.length > 0 && <ul className="lk-news">{d.filings.rows.map(r => <li key={`${r.date}-${r.url ?? r.subject}`}>
            <span className="small muted">{day(r.date)} · {r.category}</span>
            {r.url ? <a href={r.url} {...out}>{r.subject || r.category}</a> : <span>{r.subject}</span>}</li>)}</ul>}
          {(d.filings.error || d.filings.note || !d.filings.rows.length) && <p className="small muted">{d.filings.error ?? d.filings.note ?? 'No announcements in the last two years.'}</p>}
          <p className="small"><Links links={d.filings.links} /></p>
        </section>

        <details className="fold">
          <summary>How these numbers are worked out</summary>
          <div className="para small">
            <p>Price, the 52-week range, dividends and the yearly figures come from Yahoo Finance. <T k="pe" /> is today’s price over net profit per share of the last reported year; <T k="pb" /> the same over book value per share. Their usual range is the middle 90% of their daily values since that history starts, each year’s figures counted from 60 days after its year end.</p>
            <p>The size group comes from NSE’s published index lists{d.site_api ? '; sector, industry, promoter holding and filings from NSE’s own pages' : '. This online app doesn’t read NSE’s own pages, so promoter holding and full filing lists are on the exchange; the app on your computer shows them here'}.{d.nse_page && <> <a href={d.nse_page} {...out}>{d.nse} on NSE</a>.</>}</p>
            <p>These are facts and estimates from free public data, not a recommendation to buy or sell. Looked up {new Date(d.at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}.</p>
          </div>
        </details>
      </>}
    </main>
  )
}
