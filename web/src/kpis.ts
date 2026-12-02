/** Approved operating observations, kept in their printed units. No aliases, conversions or model inputs. */
export interface KpiObservation {
  id: string
  year: string
  label: string
  unit: string
  amount: number | null
  file: string | null
  page: number | null
  quote: string
  previous: number | null
  change: number | null
  growth: number | null
  comparison: string
}

const record = (x: unknown): x is Record<string, unknown> => x != null && typeof x === 'object' && !Array.isArray(x)
const text = (x: unknown) => typeof x === 'string' ? x.trim() : ''
const finite = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x)
const annual = (year: string) => /^FY\d{4}$/.test(year) ? Number(year.slice(2)) : null
const metric = (r: KpiObservation, year: string) => JSON.stringify([year, r.label, r.unit])

export function kpiHistory(notes: Record<string, unknown>): KpiObservation[] {
  const rows: KpiObservation[] = []
  const mismatched = new Set<string>()
  for (const [key, note] of Object.entries(notes)) {
    if (!key.startsWith('ar:kpis:') || !record(note) || !Array.isArray(note.rows)) continue
    const year = text(note.year) || key.slice('ar:kpis:'.length)
    // A mismatched saved period remains visible, but cannot establish an annual comparison.
    const periodMatches = key.slice('ar:kpis:'.length) === year
    for (const [i, row] of note.rows.entries()) {
      if (!record(row)) continue
      const id = `${key}:${i}`
      if (!periodMatches) mismatched.add(id)
      rows.push({
        id, year, label: text(row.label), unit: text(row.unit),
        amount: finite(row.amount) ? row.amount : null,
        file: text(note.file) || null,
        page: finite(row.page) && Number.isInteger(row.page) && row.page > 0 ? row.page : null,
        quote: text(row.quote), previous: null, change: null, growth: null,
        comparison: periodMatches ? '' : 'Saved period does not match the note year.',
      })
    }
  }
  const byPeriod = new Map<string, KpiObservation[]>()
  for (const row of rows) {
    const key = metric(row, row.year)
    const group = byPeriod.get(key) ?? []
    group.push(row)
    byPeriod.set(key, group)
  }
  for (const row of rows) {
    if (row.comparison) continue
    const year = annual(row.year)
    const previous = year == null ? [] : byPeriod.get(metric(row, `FY${year - 1}`)) ?? []
    if (year == null) row.comparison = 'Annual period is not comparable.'
    else if (!row.label || !row.unit) row.comparison = 'Metric label or printed unit is missing.'
    else if (byPeriod.get(metric(row, row.year))!.length !== 1 || previous.length > 1) row.comparison = 'Duplicate observations; comparison withheld.'
    else if (row.amount == null) row.comparison = 'Reported value is missing or invalid.'
    else if (!previous.length) row.comparison = 'No observation with the same label and unit in the previous year.'
    else if (mismatched.has(previous[0].id) || previous[0].amount == null) row.comparison = 'Previous-year observation is not comparable.'
    else {
      row.previous = previous[0].amount
      const change = row.amount - row.previous
      if (!Number.isFinite(change)) {
        row.comparison = 'Change is too large to calculate.'
        continue
      }
      row.change = change
      const growth = row.previous > 0 ? change / row.previous : null
      row.growth = growth != null && Number.isFinite(growth * 100) ? growth : null
      row.comparison = `Against FY${year - 1}, same label and printed unit.`
    }
  }
  return rows.sort((a, b) => b.year.localeCompare(a.year) || a.label.localeCompare(b.label) || a.unit.localeCompare(b.unit) || a.id.localeCompare(b.id))
}
