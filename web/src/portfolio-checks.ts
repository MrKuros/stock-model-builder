/** Concentration checks on the Portfolio page: general rules of thumb, not limits set by any law or regulator, and not
 * advice. Every threshold lives here. Runs on what the page already has (weights and NSE sectors), so it works the
 * same on your computer and on the shared site. */

export const RULES_OF_THUMB = { stock: 0.20, sector: 0.35, top3: 0.50, holdings: 10 } as const

/** The sector name the server and the shared site give a holding whose sector isn't known. */
export const UNKNOWN_SECTOR = 'Not classified'

export interface Check { key: 'stock' | 'sector' | 'top3' | 'holdings'; over: boolean | null; text: string }

const pc = (x: number) => `${(x * 100).toFixed(1)}%`
/** Above a limit as shown (one decimal of a percent): 20.03% reads 20.0%, so it isn't "above 20.0%". */
const above = (x: number, limit: number) => Math.round(x * 1000) > Math.round(limit * 1000)

/** rows: each holding's symbol and weight (share of value; null without a price). sectors: [sector, weight, symbols].
 * over: true when a rule of thumb is passed, false when not, null when it can't be checked. */
export function concentrationChecks(rows: { symbol: string; weight: number | null }[], sectors: [string, number, string[]][]): Check[] {
  const r = RULES_OF_THUMB
  const w = rows.filter(x => x.weight != null).sort((a, b) => b.weight! - a.weight!) as { symbol: string; weight: number }[]
  if (!w.length) return []
  const big = w.filter(x => above(x.weight, r.stock))
  const known = sectors.filter(([s]) => s !== UNKNOWN_SECTOR).sort((a, b) => b[1] - a[1])
  const unknown = sectors.find(([s]) => s === UNKNOWN_SECTOR)
  const heavy = known.filter(([, x]) => above(x, r.sector))
  const top3 = w.slice(0, 3).reduce((s, x) => s + x.weight, 0)
  const unk = unknown ? ` Sector unknown for ${unknown[2].join(', ')} (${pc(unknown[1])}).` : ''
  return [
    { key: 'stock', over: big.length > 0, text: big.length
      ? `${big.map(x => `${x.symbol} is ${pc(x.weight)}`).join(', ')} of value: above ${pc(r.stock)} in one stock.`
      : `No stock above ${pc(r.stock)} of value (largest: ${w[0].symbol} ${pc(w[0].weight)}).` },
    { key: 'sector', over: known.length ? heavy.length > 0 : null, text: !known.length
      ? `Sector not checked: no holding’s sector is known.${unk}`
      : (heavy.length ? `${heavy.map(([s, x]) => `${s} is ${pc(x)}`).join(', ')} of value: above ${pc(r.sector)} in one sector.`
        : `No sector above ${pc(r.sector)} (largest: ${known[0][0]} ${pc(known[0][1])}).`) + unk },
    { key: 'top3', over: above(top3, r.top3), text: `The ${w.length === 1 ? 'only holding is' : `${Math.min(3, w.length)} largest holdings are`} ${pc(top3)} of value${above(top3, r.top3) ? `: above ${pc(r.top3)}` : ` (rule of thumb: up to ${pc(r.top3)})`}.` },
    { key: 'holdings', over: w.length < r.holdings, text: `${w.length} holding${w.length > 1 ? 's' : ''} with a price${w.length < r.holdings ? `: fewer than ${r.holdings}` : ` (rule of thumb: ${r.holdings} or more)`}.` },
  ]
}
