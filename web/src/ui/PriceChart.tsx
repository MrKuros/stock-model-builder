import { useState } from 'react'
import { useWidth } from '../Ruler'
import { niceTicks } from '../Chart'
import { rs, type PriceSeries } from '../lib'

export interface FairMark { name: string; at: number | null; base?: boolean }
const SPANS = [['1Y', 252], ['3Y', 756], ['5Y', 1260], ['All', Infinity]] as const
const H = 270, L = 8, R = 8, T = 24, B = 22
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const when = (d: string) => `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`

/** n-day simple moving average beside each close (null until n closes are in); technicals.sma on the server. */
const sma = (xs: number[], n: number) => { let s = 0; return xs.map((x, i) => { s += x - (i >= n ? xs[i - n] : 0); return i >= n - 1 ? s / n : null }) }
const AVGS = [50, 200] as const

/** Daily closes over 1, 3 or 5 years, the Nifty rebased to the stock's first close in view, the 50- and 200-day
 * averages when switched on (`averages`), and the model's fair values as horizontal lines. A fair value outside the price range is pinned to the edge with an arrow, so the
 * line chart never flattens to fit it. */
export function PriceChart({ prices, marks, averages, line = 'Share price', bench = 'Nifty', point = 'a day’s close' }: {
  prices: PriceSeries; marks: FairMark[]; averages?: boolean; line?: string; bench?: string; point?: string // the words for another series (a fund's NAV)
}) {
  const [box, w] = useWidth<HTMLDivElement>(640)
  const total = prices.close.length
  const [span, setSpan] = useState<number>(() => (total > 252 ? 252 : Infinity))
  const [hover, setHover] = useState<number | null>(null)
  const from = Math.max(0, total - span)
  const dates = prices.dates.slice(from), close = prices.close.slice(from), idx = prices.index.slice(from)
  const n = close.length
  const [shown, setShown] = useState<number[]>([])
  const avg = AVGS.filter(k => averages && shown.includes(k)).map(k => ({ k, v: sma(prices.close, k).slice(from) }))
  const i0 = idx.findIndex(v => v != null)
  const nifty = i0 >= 0 ? idx.map(v => (v == null ? null : (v / idx[i0]!) * close[i0])) : null
  const seen = [...close, ...[...(nifty ?? []), ...avg.flatMap(a => a.v)].filter((v): v is number => v != null)]
  const ticks = niceTicks(Math.min(...seen), Math.max(...seen))
  const lo = ticks[0], hi = ticks[ticks.length - 1]
  const x = (i: number) => L + (i / Math.max(1, n - 1)) * (w - L - R)
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B)
  const path = (vs: (number | null)[]) => vs.map((v, i) => (v == null ? '' : `${i && vs[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join('')
  // a year label at each year's first day in view (a month label when the view is a year or less)
  const short = n <= 260
  const labels = dates.map((d, i) => (i && (short ? d.slice(5, 7) !== dates[i - 1].slice(5, 7) : d.slice(0, 4) !== dates[i - 1].slice(0, 4))
    ? [i, short ? MON[+d.slice(5, 7) - 1] : d.slice(0, 4)] as const : null)).filter(v => v != null)
  const every = Math.ceil(labels.length / Math.max(1, Math.floor((w - L - R) / 44)))
  const spans = SPANS.filter(([, d]) => d === Infinity || d < total + 20) // one span only (a short series): no buttons
  const first = close[0], last = close[n - 1], move = last / first - 1
  const nMove = nifty && nifty[n - 1] != null ? nifty[n - 1]! / close[0] - 1 : null
  const pct = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
  const name = `${line} ${when(dates[0])} to ${when(dates[n - 1])}: Rs ${rs(first)} to Rs ${rs(last)} (${pct(move)})`
    + `${nMove != null ? `, ${bench} ${pct(nMove)}` : ''}, high Rs ${rs(Math.max(...close))}, low Rs ${rs(Math.min(...close))}`
    + marks.filter(m => m.at != null).map(m => `; ${m.name} Rs ${rs(m.at!)}`).join('')
  return <div className="pchart">
    <div className="pchart-top">
      <div className="chips" role="group" aria-label="Period">
        {spans.length > 1 && spans.map(([k, d]) =>
          <button key={k} type="button" className="chip-b" aria-pressed={span === d || (d === Infinity && span >= total)} onClick={() => setSpan(d)}>{k}</button>)}
      </div>
      <p className="key2 small" aria-hidden="true"><span><i className="k-px" />{line} {pct(move)}</span>
        {nMove != null && <span><i className="k-nifty" />{bench}, rebased {pct(nMove)}</span>}
        {avg.map(a => <span key={a.k}><i className={`k-ma${a.k}`} />{a.k}-day average</span>)}
        {marks.some(m => m.at != null) && <span><i className="k-fv" />Fair value</span>}</p>
    </div>
    {averages && <div className="chips pchart-avg" role="group" aria-label="Moving averages">
      {AVGS.map(k => <button key={k} type="button" className="chip-b" aria-pressed={shown.includes(k)} disabled={total < k}
        title={total < k ? `Needs ${k} days of prices` : undefined}
        onClick={() => setShown(s => s.includes(k) ? s.filter(x => x !== k) : [...s, k])}>{k}-day average</button>)}
    </div>}
    <div ref={box} className="pchart-box">
      <svg width={w} height={H} role="img" aria-label={name}
        onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); const i = Math.round(((e.clientX - r.left - L) / (w - L - R)) * (n - 1)); setHover(i >= 0 && i < n ? i : null) }}
        onPointerLeave={() => setHover(null)}>
        {ticks.map(t => <g key={t}><line className="grid" x1={L} x2={w - R} y1={y(t)} y2={y(t)} />
          <text className="tx" x={L} y={y(t) - 3}>{rs(t)}</text></g>)}
        {labels.map(([i, s], k) => (k % every ? null : <text key={i} className="tx" x={x(i)} y={H - 6} textAnchor="middle">{s}</text>))}
        {nifty && <path className="nifty" d={path(nifty)} />}
        {avg.map(a => <path key={a.k} className={`ma${a.k}`} d={path(a.v)} />)}
        <path className="px" d={path(close)} />
        {marks.filter(m => m.at != null && m.at >= lo && m.at <= hi).map(m => <g key={m.name} className={`fv${m.base ? ' base' : ''}`}>
          <line x1={L} x2={w - R} y1={y(m.at!)} y2={y(m.at!)} />
          <text className="fv-t" x={w - R} y={y(m.at!) - 4} textAnchor="end">{m.name} Rs {rs(m.at!)}</text></g>)}
        {/* fair values off the price range: one line of text pinned to that edge, so the chart never flattens to fit them */}
        {([['↑', 12, (v: number) => v > hi], ['↓', H - B - 4, (v: number) => v < lo]] as const).map(([arrow, yy, out]) => {
          const off = marks.filter(m => m.at != null && out(m.at))
          return off.length ? <text key={arrow} className="fv-t" x={w - R} y={yy} textAnchor="end">{arrow} {off.map(m => `${m.name} Rs ${rs(m.at!)}`).join(' · ')}</text> : null
        })}
        {hover != null && <g className="hov">
          <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
          <circle cx={x(hover)} cy={y(close[hover])} r="3.5" />
        </g>}
      </svg>
    </div>
    <p className="small muted pchart-read" aria-hidden="true">{hover != null
      ? <>{when(dates[hover])}: <b className="num">Rs {rs(close[hover])}</b>{nifty?.[hover] != null && <> · {bench} rebased Rs {rs(nifty[hover]!)}</>}
        {avg.filter(a => a.v[hover] != null).map(a => <span key={a.k}> · {a.k}-day Rs {rs(a.v[hover]!)}</span>)}</>
      : <>{when(dates[0])} to {when(dates[n - 1])}. Hover for {point}.</>}</p>
  </div>
}
