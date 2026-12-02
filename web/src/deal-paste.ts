/** Precedent deals pasted from a spreadsheet (pure, so it is tested in Node: test_deal_paste.mjs). */
import type { Precedent } from './lib'

export const BLANK: Precedent = { name: '', date: null, ev: null, revenue: null, ebitda: null, stake: null, premium: null, source: null }
export const COLS = ['name', 'date', 'ev', 'stake', 'revenue', 'ebitda', 'premium', 'source'] as const

/** Paste from a spreadsheet: one deal per line, tab- or comma-separated, in the table's column order; a header line is skipped. */
export function parsePasted(text: string): Precedent[] {
  return text.split(/\r?\n/).map(l => l.trim()).filter(Boolean).map(l => l.split(l.includes('\t') ? '\t' : /,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(c => c.trim().replace(/^"|"$/g, '')))
    .filter(c => !/^(deal|name)\b/i.test(c[0] ?? '')).map(c => {
      const num = (s?: string) => { const t = (s ?? '').replace(/[,%₹]|rs\.?/gi, '').trim(); const n = t ? Number(t) : NaN; return Number.isFinite(n) ? n : null }
      // a share typed as 51 or 51% is a percentage; 0.51 without a % sign is already a fraction
      const share = (s?: string) => { const n = num(s); return n == null ? null : (s ?? '').includes('%') || Math.abs(n) > 1 ? n / 100 : n }
      const positive = (n: number | null) => (n != null && n > 0 ? n : null)
      const stake = share(c[3]), premium = share(c[6])
      // the same limits as the server (server.Precedent), so a pasted row can never stop the model calculating
      return { ...BLANK, name: (c[0] ?? '').slice(0, 200), date: c[1]?.slice(0, 20) || null, ev: positive(num(c[2])), stake: stake != null && stake > 0 && stake <= 1 ? stake : null,
        revenue: positive(num(c[4])), ebitda: num(c[5]), premium: premium != null && premium > -1 && premium <= 10 ? premium : null, source: c[7]?.slice(0, 300) || null }
    })
}

