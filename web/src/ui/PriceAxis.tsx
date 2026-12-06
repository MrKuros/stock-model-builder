import type { ReactNode } from 'react'
import { gap, money, rs } from '../lib'
import { step, useWidth } from '../Ruler'
import { word } from '../view'

export interface AxisRow {
  label: ReactNode // the method: "DCF", "Trading comps", "52-week"
  lo?: number | null // the range, Rs per share
  hi?: number | null
  mid?: number | null // the central value (base FV, median)
  tone?: 'ours' | 'clear' | 'watch' | 'ink' | 'ai' // ours = the model (blue); others for other methods
  empty?: ReactNode // shown on the row when it has no range: a link such as <a href=…>Add peers →</a>
}

const LO = -2, HI = 2 // mini and row: log2(value / CMP), a quarter of CMP to four times it
const pc = (v: number) => `${Math.min(100, Math.max(0, v))}%`
const ps = (v: number) => `Rs ${rs(v)}`

/** CMP against fair value, drawn the same way everywhere: CMP is the amber line, the bear–bull range a blue band, the
 * base value a blue mark.
 * - size "mini" (the company tape, about 120px, no labels) and "row" (Coverage rows): log scale from ¼× to 4× CMP,
 *   CMP always the middle line; a value off the scale shows as a ‹ or › cap. Same props as the old Scale.
 * - size "full": a linear Rs axis padded to include CMP and every range, labelled ticks, a label at each mark
 *   (staggered onto a second line where two would touch), and one row per method when `rows` is given (football
 *   field, tear sheet). With no CMP the ranges still draw, and `cmpHref` puts a dashed "CMP?" link at the left end.
 *   `domain` fixes the axis; values outside it get an arrow cap with the value. Drawn at the measured width, so text
 *   stays 11px or more on a phone. */
export function PriceAxis({ size = 'row', price, bear, base, bull, ghost, rows, domain, cmpHref }: {
  size?: 'mini' | 'row' | 'full'; price: number | null | undefined; bear?: number | null; base?: number | null; bull?: number | null
  ghost?: number | null; rows?: AxisRow[]; domain?: [number, number]; cmpHref?: string
}) {
  if (size === 'full') return <FullAxis price={price ?? null} rows={rows ?? [{ label: word('fair_value'), lo: bear, hi: bull, mid: base }]}
    single={!rows} domain={domain} cmpHref={cmpHref} />
  if (base == null || price == null || !(price > 0)) return <span className={`scale ${size} none`} aria-hidden="true" />
  const at = (v: number) => Math.min(100, Math.max(0, ((Math.log2(Math.max(v, 1e-9) / price) - LO) / (HI - LO)) * 100))
  const off = base <= 0 || at(base) <= 0 ? 'lo' : at(base) >= 100 ? 'hi' : ''
  const label = `${word('base')} ${word('fv')} Rs ${rs(base)}${bear != null && bull != null ? ` (${word('bear').toLowerCase()} Rs ${rs(bear)}, ${word('bull').toLowerCase()} Rs ${rs(bull)})` : ''}`
    + ` vs ${word('cmp')} Rs ${rs(price)}: ${gap(price, base)}`
  return (
    <span className={`scale ${size}`} role="img" aria-label={label} title={label}>
      <i className="ax" />
      {bear != null && bull != null && <i className="bd" style={{ left: `${at(bear)}%`, width: `${Math.max(at(bull) - at(bear), 0.8)}%` }} />}
      {ghost != null && ghost > 0 && <i className="gh" style={{ left: `${at(ghost)}%` }} />}
      <i className={`bs${off ? ` off ${off}` : ''}`} style={{ left: `${at(base)}%` }} />
      <i className="px" />
    </span>
  )
}

interface Tag { x: number; text: string; cls: string; line?: number; anchor?: 'l' | 'c' | 'r' }
/** Labels along one line: each centred on its value unless that would run past an edge (then it starts or ends at its
 * value), moved to the next line down where it would touch a label already there. */
function stagger(tags: Tag[], w: number) {
  const ends: number[] = [] // where the last tag on each line ends, in px
  for (const t of [...tags].sort((a, b) => a.x - b.x)) {
    // ponytail: widths estimated per character (bold, up to 14px on a phone), generous so labels never touch;
    // measure with canvas measureText if the estimate ever proves too wide
    const width = t.text.length * 8.2 + 14, px = (t.x / 100) * w
    t.anchor = px - width / 2 < 0 ? 'l' : px + width / 2 > w ? 'r' : 'c'
    const start = t.anchor === 'l' ? px : t.anchor === 'r' ? px - width : px - width / 2
    const line = ends.findIndex(e => start >= e)
    t.line = line < 0 ? ends.length : line // a new line when no line has room: labels never overlap
    ends[t.line] = start + width
  }
  return tags
}

function FullAxis({ price, rows, single, domain, cmpHref }: { price: number | null; rows: AxisRow[]; single: boolean; domain?: [number, number]; cmpHref?: string }) {
  const [box, fw] = useWidth<HTMLElement>()
  const w = single ? fw : fw - 136 // the track: the figure less the 8.5rem method column
  const vals = [price, ...rows.flatMap(r => [r.lo, r.hi, r.mid])].filter((v): v is number => v != null && Number.isFinite(v))
  let [lo, hi] = domain ?? (vals.length ? [Math.min(...vals), Math.max(...vals)] : [0, 1])
  if (!domain) { const pad = (hi - lo || Math.abs(hi) || 1) * (single ? 0.1 : 0.18); lo -= pad; hi += pad } // room for the end labels
  const narrow = !single && w < 420 // a phone: each row's range goes under its name instead of at the band's ends
  const x = (v: number) => ((v - lo) / (hi - lo)) * 100
  const st = step(hi - lo, Math.max(2, Math.floor(w / 90)))
  const ticks: number[] = []
  for (let t = Math.ceil(lo / st) * st; t <= hi; t += st) ticks.push(+t.toFixed(6))
  const cap = (v: number) => (v < lo ? `‹ ${ps(v)}` : v > hi ? `${ps(v)} ›` : null)
  const tag = (v: number, text: string, cls: string): Tag => ({ x: Math.min(100, Math.max(0, x(v))), text: cap(v) ?? text, cls })
  const r0 = rows[0]
  const top = stagger([
    ...(single ? ([['lo', 'bear'], ['mid', 'base'], ['hi', 'bull']] as const).flatMap(([k, s]) => r0[k] != null ? [tag(r0[k]!, `${word(s)} ${ps(r0[k]!)}`, k === 'mid' ? 'ours b' : 'ours')] : []) : []),
    ...(price != null ? [tag(price, `${word('cmp')} ${ps(price)}`, 'mkt b')] : []),
  ], w)
  const summary = [price != null ? `${word('cmp')} Rs ${rs(price)}` : `No ${word('cmp')}`,
    ...rows.map(r => r.lo != null && r.hi != null ? `${typeof r.label === 'string' ? r.label : 'range'} Rs ${rs(r.lo)}–${rs(r.hi)}${r.mid != null ? `, mid Rs ${rs(r.mid)}` : ''}` : '')].filter(Boolean).join('; ')
  const lines = Math.max(1, ...top.map(t => (t.line ?? 0) + 1))
  return (
    <figure className={`pa full${single ? ' single' : ''}`} ref={box}>
      <figcaption className="sr">{summary}</figcaption>
      <div className="pa-grid">
        <span />
        <div className="pa-top" style={{ height: `${lines * 18}px` }} aria-hidden="true">
          {top.map((t, i) => <span key={i} className={`pa-tag ${t.cls}`} style={{ left: pc(t.x), top: `${(t.line ?? 0) * 18}px`,
            transform: t.anchor === 'l' ? 'none' : t.anchor === 'r' ? 'translateX(-100%)' : 'translateX(-50%)' }}>{t.text}</span>)}
          {price == null && cmpHref && <a className="pa-ghost" href={cmpHref}>{word('cmp')}?</a>}
        </div>
        {rows.map((r, i) => {
          const has = r.lo != null && r.hi != null
          return [
            <span key={`l${i}`} className="pa-rl">{single ? <span className="sr">{r.label}</span> : r.label}
              {narrow && has && <span className="pa-range">Rs {rs(r.lo!)}–{rs(r.hi!)}</span>}</span>,
            <div key={`t${i}`} className={`pa-row${has ? '' : ' ghost'} t-${r.tone ?? 'ours'}`}>
              {price != null && <i className="pa-cmp" aria-hidden="true" style={{ left: pc(x(price)) }} />}
              {has ? <>
                <i className="pa-band" aria-hidden="true" style={{ left: pc(x(r.lo!)), width: pc(Math.max(x(r.hi!) - x(r.lo!), 0.6)) }} />
                {r.mid != null && <i className="pa-mid" aria-hidden="true" style={{ left: pc(x(r.mid)) }} />}
                {!single && !narrow && <>
                  <span className="pa-v lo" aria-hidden="true" style={{ right: `calc(${100 - Math.max(0, x(r.lo!))}% + 6px)` }}>{cap(r.lo!) ?? ps(r.lo!)}</span>
                  <span className="pa-v hi" aria-hidden="true" style={{ left: `calc(${Math.min(100, x(r.hi!))}% + 6px)` }}>{cap(r.hi!) ?? ps(r.hi!)}</span>
                </>}
              </> : <span className="pa-empty">{r.empty ?? 'No data'}</span>}
            </div>]
        })}
        <span />
        <div className="pa-ticks" aria-hidden="true">
          {vals.length > 0 && ticks.map(t => <span key={t} style={{ left: pc(x(t)) }}>{money(t)}</span>)}
        </div>
      </div>
    </figure>
  )
}
