import type { KeyboardEvent } from 'react'

export type Row = Record<string, number | null>
export type Kind = 'pct' | 'days' | 'num'
export type Driver = [key: string, label: string, kind: Kind]
export type LineKind = Kind | 'x' // 'x' = multiple, e.g. 2.4x
export type LayoutLine = [label: string, key: string | null, kind: LineKind | 'chk' | 'head' | null]

/** One assumption over the projection: end null = flat, else a straight line from start (first year) to end (last). */
/** A driver over the forecast: start, fading to end (null = flat); a per-year path (the Analyst case copied into a
 * case) wins, start/end holding its first and last values. Any edit gives a plain start/end again. */
export interface Path { start: number; end: number | null; path?: number[] }
export type Paths = Record<string, Path>
export const flat = (start: number): Path => ({ start, end: null })
export const flatAll = (d: Record<string, number>): Paths =>
  Object.fromEntries(Object.entries(d).map(([k, v]) => [k, flat(v)]))
/** The rule defaults as paths: flat, except a fast grower's growth and capex, which fade to `ends` (model.default_ends). */
export const defaultPaths = (d: Record<string, number>, ends?: Record<string, number>): Paths =>
  Object.fromEntries(Object.entries(d).map(([k, v]) => [k, { start: v, end: ends?.[k] ?? null }]))

export const SCENARIOS = ['base', 'bull', 'bear'] as const
export type Scenario = typeof SCENARIOS[number]
export type Scenarios = Record<Scenario, Paths>

/** Bull and bear start from base: growth ± 3 pp, EBITDA margin ± 1.5 pp, everything else equal. A lender (lender.SHIFT):
 * loan growth ± 3 pp, NIM ± 15 bps, credit cost ∓ 25 bps. An insurer (insurer.SHIFT): premium growth ± 3 pp, loss ratio
 * ∓ 2 pp, VNB margin ± 2 pp. */
export const SHIFT: Record<string, number> = { growth: 0.03, ebitda_margin: 0.015, adv_growth: 0.03, nim: 0.0015, credit_cost: -0.0025,
  gwp_growth: 0.03, loss_ratio: -0.02, ape_growth: 0.03, vnb_margin: 0.02 }
export const BOUNDS: Record<string, [number, number]> = {
  growth: [-1, 3], ebitda_margin: [-1, 1], tax_rate: [0, 1], payout: [0, 1], adv_growth: [-1, 3], adv_assets: [0.01, 1],
  gwp_growth: [-1, 3], ape_growth: [-1, 3], retention: [0, 1],
  dso: [0, 1000], dpo: [0, 1000], dio: [0, 1000],
}
export const bound = (k: string, x: number) => (BOUNDS[k] ? Math.min(BOUNDS[k][1], Math.max(BOUNDS[k][0], x)) : x)
/** A driver path with both ends inside its bounds. */
export const boundPath = (k: string, p: Path): Path => ({ start: bound(k, p.start), end: p.end == null ? null : bound(k, p.end) })

export function seed(base: Paths): Scenarios {
  const move = (sign: number): Paths => Object.fromEntries(Object.entries(base).map(([k, p]) => {
    const d = (SHIFT[k] ?? 0) * sign
    return [k, d ? boundPath(k, { start: p.start + d, end: p.end == null ? null : p.end + d }) : p]
  }))
  return { base, bull: move(1), bear: move(-1) }
}

/** Bull and bear no longer sit at base ± the seed shifts (base was edited after them, or they were edited). */
export const drifted = (s: Scenarios) => {
  const next = seed(s.base)
  return (['bull', 'bear'] as const).some(k => JSON.stringify(s[k]) !== JSON.stringify(next[k]))
}
/** Bull and bear again from base (after a confirm when they hold edits); they take base's sources too. */
export function copyBase(setDoc: (f: (d: ModelDoc) => ModelDoc) => void, scenarios: Scenarios) {
  const b = scenarios.base
  if (drifted(scenarios) && !window.confirm('nim' in b ? 'Replace your bull and bear assumptions with base ± 3 pp loan growth, ± 15 bps NIM and ∓ 25 bps credit cost?'
    : 'loss_ratio' in b ? 'Replace your bull and bear assumptions with base ± 3 pp GWP growth and ∓ 2 pp loss ratio?'
    : 'vnb_margin' in b ? 'Replace your bull and bear assumptions with base ± 3 pp APE growth and ± 2 pp VNB margin?'
    : 'Replace your bull and bear assumptions with base ± 3 pp growth and ± 1.5 pp EBITDA margin?')) return
  setDoc(d => ({ ...d, scenarios: seed(d.scenarios.base),
    assumption_sources: { ...d.assumption_sources, bull: { ...d.assumption_sources.base }, bear: { ...d.assumption_sources.base } } }))
}
/** The scenario names, as on the Excel sheets. */
export const NAMES: Record<Scenario, string> = { base: 'Base', bull: 'Bull', bear: 'Bear' }

/** Share price (Rs) and count (crore) from the export; null when the export left them out. */
export interface Market { price: number | null; shares: number | null; price_hist: (number | null)[]; shares_hist: (number | null)[]; face_value?: number | null }
/** The export's Quarters block (model.QUARTERS keys: sales, op_profit, net_profit, ...), null where the export left a gap. */
export interface Quarters { dates: string[]; rows: Record<string, (number | null)[]> }
/** A document NSE lists for the company (5.1): a call transcript, presentation or annual report, linked, not kept. */
export interface SourceDoc { date: string | null; kind: DocKind; title: string; url: string }
/** Where a company added by ticker came from (server.fetch_company): words and dates only, no number reads it. */
export interface Source {
  symbol: string; exchange: 'NSE' | 'BSE' | 'Uploaded statements' | 'SEC'; bse_code?: string; basis: 'consolidated' | 'standalone'; industry?: string | null
  ticker?: string | null; cik?: number // a US company (exchange 'SEC', backend/sec.py): its ticker and SEC number; symbol is ''
  fetched_at: string; price_at: string | null
  years: Record<string, string> // FY2024 -> "NSE filing" | "Excel export" | "Excel export (restated)" (your one-click choice)
  missing: string[] // "FY2019 to FY2022: why"
  from: string | null // who filled the years filings lack: "your Excel export", "this model"...
  mismatches: { year: string; line: string; filing: number; export: number }[] // over 1%, on years both have
  notes: string[]; documents: SourceDoc[]
  // years a later filing restated (model.merge): both numbers, and whether you switched to the restated one
  import_evidence?: { file: string; report: string | null; fields: { key: string; label: string; method: 'edited' | 'calculated' | 'extracted'; sources: { page: number; quote: string }[] }[] }
  restated?: { year: string; line: string; filed: number; restated: number; used: boolean }[]
}
export interface Company { name: string; dates: string[]; hist: Row[]; market?: Market; quarters?: Quarters | null; source?: Source | null; pl_only?: PlYear[] | null
  kind?: 'lender' | null // 6.1: a bank or NBFC (lender.py's lines); missing for everyone else
  currency?: 'USD' | null // a US company: amounts in US$ million, shares in millions (units.ts); missing = Rs crore
  analyst?: { dates: string[]; lines: Record<string, number>[] } | null } // an imported workbook's own forecast years
/** An older year whose filing has a P&L but no balance sheet (model.pl_only): Statements and the revenue track record only. */
export type PlYear = Row & { year: string; end: string }
/** Trailing twelve months (model.ttm): the four quarters ending `end`, each row summed (null if one is missing). */
export interface Ttm { end: string; values: Row }
/** A reported figure that moved > 0.5% against the latest saved model of this company (server.restatements). */
export interface Restated {
  id: string; saved_at: string | null; changes: { year: string; line: string; old: number; new: number }[]
  // the saved model's filings (read again against this file), proposals, notes and reports, carried into the new one
  carry?: { filings: Filing[]; proposals: Proposal[]; notes: Record<string, unknown>; reports: Report[] }
}
/** DCF inputs (model.VALUATION). kd null = base scenario's interest rate; price/shares null = market data. */
export interface ValInputs {
  rf: number; erp: number; beta: number; kd: number | null; g: number; mid_year: boolean
  wacc_override: number | null; price: number | null; shares: number | null
}
/** One scenario's DCF (model.valuation). Nulls when WACC doesn't clear terminal growth, or no shares. */
export interface ScenarioValue {
  fcff: number[]; pv: number[] | null; pv_sum: number | null; tv: number | null; pv_tv: number | null
  ev: number | null; minority: number | null; equity: number | null; per_share: number | null; upside: number | null
  tv_share: number | null
  error: string | null // this scenario only: a negative final-year FCFF, or shares worth nothing; the WACC error is global
  /** Set when the last forecast year burns cash: the last-year capex (at most) or operating margin (at least) that
   * stops the burn, null where none would. */
  fix?: { capex_pct: number | null; ebitda_margin: number | null } | null
  grid: (number | null)[][] // value per share: WACC + steps.wacc (rows) x g + steps.g (columns)
  grid_gm: (number | null)[][] // revenue growth + steps.growth (rows) x EBITDA margin + steps.margin, every year
  implied_growth?: number | null // reverse DCF: flat revenue growth at which value per share = price; null = none in range
  /** At today's price and at this value per share, on the last reported (last) and first projected (next) year. */
  multiples?: Record<'price_last' | 'price_next' | 'value_last' | 'value_next', Multiples>
}
export type Multiple = 'pe' | 'ev_ebitda' | 'pb'
export type Multiples = Record<Multiple, number | null> // null: no market cap, a value <= 0, or a denominator <= 0
export interface Valuation {
  price: number | null; shares: number | null; ke: number; kd: number; tax: number; kd_after_tax: number
  e: number; d: number; we: number; wacc: number; wacc_build: number; g: number; error: string | null
  nci: number // minorities' share of profit deducted from equity (base scenario, first projected year)
  borrowings: number // incl. lease liabilities
  lease?: number; cash: number; investments: number; scenarios: Record<Scenario, ScenarioValue>
  /** Each reported year end's multiples (year-end price), with their median, low and high. Missing on an old server. */
  multiples?: { hist: Record<Multiple, (number | null)[]>; median: Multiples; min: Multiples; max: Multiples }
  /** At CMP on the last four quarters ending `end` (model._ttm_multiples), as reported; null without a TTM after the
   * last reported year. moved_out: the last year leaves a business out, the TTM still has it. Missing on an old server. */
  ttm?: { end: string; pe: number | null; ev_ebitda: number | null; ev_sales: number | null; moved_out: boolean } | null
  /** The research note's numbers for the base case (model.valuation note=True); null with a WACC error. */
  note?: NoteNumbers | null
  /** Missing on a server not yet restarted after an update; the panel then hides the grids. */
  steps?: { wacc: number[]; g: number[]; growth: number[]; margin: number[]; implied?: [number, number] }
  kind?: 'lender' // a bank or NBFC: residual income (lender.valuation), the fields below
  /** Dividend discount, residual income and the cross-checks on the multiples (model.intrinsic). Missing on an old server. */
  intrinsic?: Intrinsic
}
/** model.intrinsic: two more intrinsic values per scenario at the cost of equity, and (not for a lender) cross-checks. */
export interface Intrinsic {
  ke: number; g: number; fade_years: number; min_payout: number; book: number; bvps: number | null
  scenarios: Record<string, {
    ddm: { dps: number[] | null; payout: number; df: number[] | null; pv: number[] | null; pv_sum: number | null; tv: number | null; pv_tv: number | null
      per_share: number | null; upside: number | null; tv_share: number | null; error: string | null; warning: string | null }
    ri: { ri: number[] | null; pv: number[] | null; pv_sum: number | null; roe: number | null; tv: number | null; pv_tv: number | null; value: number | null
      books: number[]; per_share: number | null; upside: number | null; error: string | null }
    cross: { pe_next: number | null; eps_growth: number | null; peg: number | null; ev_sales_last: number | null; ev_sales_next: number | null
      pe_median: number | null; eps_next: number | null; at_median_pe: number | null; upside_median_pe: number | null } | null
  }>
}
/** lender.valuation: residual income from book, P/B and P/ABV at CMP, justified P/B, the market-implied RoE and Ke. */
export interface LenderValuation {
  kind: 'lender'; price: number | null; shares: number | null; ke: number; ke_build: number; g: number; error: string | null
  book: number; bvps: number | null; abvps: number | null; nnpa: number | null; pb: number | null; pabv: number | null; pe: number | null
  implied_roe: number | null; implied_ke: number | null; steps: { ke: number[]; roe: number[] }
  note: { impact: Impact[]; roe_scale: [number, number | null][] } | null
  scenarios: Record<Scenario, {
    per_share: number | null; equity: number | null; upside: number | null; error: string | null; roe_t: number | null
    ri: number[] | null; pv: number[] | null; pv_sum: number | null; tv: number | null; pv_tv: number | null; tv_share: number | null
    justified_pb: number | null; fv_jpb: number | null; pb_value: number | null; pe_price: number | null; pe_value: number | null
    grid: (number | null)[][]
  }>
  intrinsic?: Intrinsic // the dividend discount and a residual income whose excess return fades (model.intrinsic)
  // an insurer (insurer.valuation): a general one is valued as a lender; a life one by appraisal value, these fields
  insurer?: 'life' | 'general'
  ev0?: number | null; vnb0?: number | null; evps?: number | null; pev?: number | null; vnb_multiple_cmp?: number | null
  implied_vnb_g?: number | null
}
/** A life insurer's scenario (insurer.valuation): each year's VNB, its present value, and the multiples at fair value. */
export interface LifeScenario {
  vnb: number[] | null; df: number[] | null; pv: number[] | null; vnb_multiple: number | null; pev_value: number | null
}
/** One driver moved down / up one step, others at base (model.drivers_impact): value per share either way. */
export interface Impact { key: string; label: string; step: number; down: number | null; up: number | null; swing: number | null }
/** The flat level of a driver at which base value = price (model.breakevens); value null = none in range. */
export interface BreakEven { value: number | null; range: [number, number] | null }
export interface NoteNumbers {
  impact: Impact[]
  breakevens: Partial<Record<'growth' | 'ebitda_margin' | 'wacc' | 'g', BreakEven>> // empty without a price
  growth_scale: [number, number | null][] // flat revenue growth -> value per share, other inputs at base
}
/** A cell of the note's rule-check strip (model.rule_checks); severity as on the forensic radar. */
export interface RuleCheck { id: string; name: string; status: 'red' | 'amber' | 'clear' | 'filing'; severity?: Severity; fact: string; rule: string }
export type Severity = 'high' | 'medium' | 'low' | 'ok' | 'not_checked'
/** One forensic rule (model.forensic): rules only; `needs` = a filing that would let it run. */
export interface Forensic {
  key: string; title: string; severity: Severity; value: number | null; threshold: number | null; years: string[]
  fact: string; detail: string; rule: string; needs: string | null
  parts?: Record<string, number> // the M-score's eight ratios
  approx?: string[] // ... and how each one the export lacks is approximated
}
/** An approved explanation of a forensic flag, doc.flag_notes: words only, AI-written, cited or from the numbers. */
export interface FlagNote {
  key: string; year: string; proposal: string; summary: string; file: string | null; page: number | null
  quote: string | null; from_numbers: boolean; ai: true
}
/** A measure's last reported year against the median of the three years before (model.key_numbers). */
export interface KeyNumber { key: string; label: string; kind: 'pct' | 'x' | 'days'; year: string; last: number | null; typical: number | null }
export interface Cagr { from: string; to: string; value: number }
/** A rule check on a filing or proposal; pass null = a note (nothing to compare with). */
export interface Check { name: string; pass: boolean | null; detail: string }
/** An attached XBRL results filing (model.parse_xbrl via POST /api/xbrl), facts in Rs crore (EPS in Rs). */
export interface Filing {
  id: string; file: string; kind: 'quarter' | 'half' | 'annual' | 'other'; company: string | null
  period_start: string | null; period_end: string | null; consolidated: boolean | null
  facts: Record<string, number>; unmapped: { tag: string; value: number; unit?: string; context: string }[]; checks: Check[]
}
/** Something read by AI that could change a number: shown with its source and checks, used only once approved. */
export interface Proposal {
  id: string; kind: 'mapping' | 'oneoff_note' | 'ar_note' | 'flag_note' | 'assumption'; field: string; value: unknown; unit: string | null
  period: string | null; source: { file: string | null; page?: number | null; quote?: string | null; tag?: string | null }
  reasoning: string; checks: Check[]; status: 'proposed' | 'approved' | 'rejected'; ai: boolean
  filing?: string // a mapping: the id of the filing whose unmapped tag it maps
  report?: string | null // a one-off or annual-report note: the report it was read from (null: from the numbers only)
  from_numbers?: boolean
  pages?: number[] // an annual-report note: the PDF pages rules picked and sent
  reply?: unknown // an annual-report note or assumption: the model's reply as given, re-checked by rules on approval
  from_history?: boolean // an assumption the documents don't speak to: the rule default, no AI number
  outside?: string | null // an assumption outside the company's history: the reason given (checked against the quote)
  round?: string // an assumption: when its draft was made; the review table shows the latest round
}
/** proposal.value of a drafted assumption: a {start, end} path per scenario, in the engine's units. */
export type Drafted = Record<Scenario, Path>
/** Where each scenario's driver came from: an accepted proposal's id, "history" (the rule default) or "manual". */
export type AssumptionSources = Partial<Record<Scenario, Record<string, string>>>
/** One value of an annual-report note, in Rs crore (converted by rules), with where it was read. */
export interface ArRow { label: string; amount: number | null; raw: unknown; page: number; quote: string; unit?: string } // unit: operating numbers, as printed
/** An annual-report note's value (proposal.value for kind ar_note): rows, their sum, and what it's compared with. */
export interface ArValue {
  rows: ArRow[]; total: number; against: { label: string; value: number } | null
  // the auditor topic: words checked against the quotes (rows carry the quotes, amounts null)
  auditor?: string; opinion?: 'unmodified' | 'qualified' | 'adverse' | 'disclaimer'; changed?: boolean
  // a lender's asset quality and capital (topic asset_quality, read by rules): fractions, null where not printed
  figures?: Record<'gnpa_pct' | 'nnpa_pct' | 'pcr' | 'crar', number | null>
}
/** An approved annual-report note, notes[`ar:${topic}:${year}`]. AI-read, rule-checked, approved by you. */
export interface ArNote extends ArValue { proposal: string; topic: string; year: string; file: string | null; ai: boolean } // ai false: read by rules
/** POST /api/notes/plan: the pages rules pick per topic and the exact prompt size, before anything is sent. */
export interface NotesPlan { topics: Record<string, { title: string; pages: number[]; chars: number }>; chars: number }
/** An attached PDF (POST /api/report); its page text stays on the server. Notes, one-offs and flags read only annual
 * reports; transcripts and presentations are read to draft assumptions (4.2). Missing kind = annual (saved before 4.2). */
export type DocKind = 'annual' | 'transcript' | 'presentation'
/** A document Ask can cite: an attached one, or the model's own statements (backend statement_pages). */
export type SourceKind = DocKind | 'statements'
export interface Report { id: string; file: string; year: string; pages: number; kind?: DocKind; date?: string | null }
export const DOC_KINDS: Record<DocKind, string> = { annual: 'Annual report', transcript: 'Earnings-call transcript', presentation: 'Investor presentation' }
/** A document in words: "Q2 FY27 earnings-call transcript" for a call with its date (the quarter ended before it, as
 * sources.call_quarter), else "FY2026 annual report". */
export function docLabel(r: { year: string; kind?: SourceKind; date?: string | null }): string {
  if (r.kind === 'statements') return `${r.year} financial statements (model)`
  const what = DOC_KINDS[r.kind ?? 'annual'].toLowerCase()
  if (!r.date || !/^\d{4}-\d\d/.test(r.date)) return `${r.year} ${what}`
  const y = +r.date.slice(0, 4), m = +r.date.slice(5, 7)
  return `Q${[3, 3, 3, 4, 4, 4, 1, 1, 1, 2, 2, 2][m - 1]}\u00a0FY${String((m <= 6 ? y : y + 1) % 100).padStart(2, '0')} ${what}`
}
export const isAnnual = (r: Report) => (r.kind ?? 'annual') === 'annual'
/** An approved one-off explanation, notes[`oneoff:${year}`]: words only, AI-written, never a number. */
export interface OneOffNote {
  proposal: string; summary: string; file: string | null; page: number | null; quote: string | null
  from_numbers: boolean; ai: true
}
/** POST /api/mappings/approve | reject: the decided proposal and the filings re-read by rules with mappings.json. */
export interface Decided { proposal: Proposal; filings: Filing[]; missing: string[] }
/** A company rules found on NSE as a possible peer (server.peer_candidates): same sector, close in size; or one you added. */
export interface PeerCandidate {
  symbol: string; name: string; why: string; sector?: string; industry?: string | null; basic_industry?: string | null
  price?: number | null; shares?: number | null; mcap?: number | null; size?: number | null; hand?: boolean
}
/** One AI pick with the rule checks it passed or failed (ai.peer_checks). */
export interface PeerPick { symbol: string; name: string; reason: string; basis: string; checks: Check[]; pass: boolean }
/** POST /api/peers/pick: the AI's picks as a proposal; nothing is used until you approve the set. */
export interface PeerProposal { id: string; kind: 'peers'; picks: PeerPick[]; checks: Check[]; basis: 'segments' | 'classification'; made_at: string; ai: true }
/** One peer's measures (model.peer_metrics) as rules read them when you compared, or why they couldn't be read. */
export interface PeerRow {
  symbol: string | null; name: string; year?: string | null; price?: number | null; at?: string | null; source?: string | null
  metrics?: Record<string, number | null> | null; error?: string | null
}
/** doc.peers (5.2): candidates, the AI's proposal, the set you approved and each peer's numbers. */
export interface PeersDoc {
  symbol: string | null; candidates: PeerCandidate[]; proposal: PeerProposal | null; chosen: string[]
  approved_at: string | null; rows: PeerRow[]
}
/** /api/project's peers (model.peer_table): the company against its peers at this model's price; ranks 1 = best. */
export interface PeerTable {
  own: PeerRow; peers: PeerRow[]; median: Record<string, number | null>; rank: Record<string, number | null>
  of: Record<string, number>; columns: [key: string, label: string, kind: 'num' | 'pct' | 'x', way: 1 | -1][]
}
/** What the client holds and saves. The API takes it as is (it ignores excluded_years and saved_at). */
export interface ModelDoc {
  version: 6
  company: Company
  n: number
  active: Scenario
  scenarios: Scenarios
  excluded_years: string[]
  saved_at: string | null
  valuation: ValInputs
  // Phase 3 blocks (sources, AI proposals, approved notes); shapes in server.ModelDoc
  filings: Filing[]
  proposals: Proposal[]
  notes: Record<string, unknown>
  reports: Report[]
  deals?: DealsIn | null // deal inputs (docs/DEALS_PLAN.md); missing on older documents
  // Phase 4 blocks (version 6): written by 4.2-4.4
  note: ThesisNote | null // 4.4: the note's words, AI-written and checked by rules

  assumption_sources: AssumptionSources // 4.2
  flag_notes: FlagNote[] // 4.3: approved explanations of forensic flags
  reviewed_at: string | null // "Mark as reviewed"; cleared when the model changes
  peers?: PeersDoc | null // 5.2, optional: documents saved before it have none
  track?: TrackRecord[] // 5.3, optional: the base forecast as it stood each time new annual results came in
  holding?: HoldingSnapshot | null // the latest shareholding read, kept with the model (server.keep_holding)
}
/** server.track_record: what the base case said before new results replaced the company (rules only). */
export interface TrackRecord {
  last: string; dates: string[]; years: string[]; drivers: Record<string, number[]>; lines: Record<string, (number | null)[]>
  made_at: string | null; recorded_at: string; new_years: string[]; values: Record<Scenario, number | null>
  price: number | null; implied: number | null; growth: number; flags: { id: string; name: string }[]; note: boolean; kept: string[]
}
export interface TrackDriver { key: string; label: string; forecast: number; actual: number; diff: number; err: number | null; hit: boolean; tol: number }
export interface TrackLine { key: string; label: string; forecast: number; actual: number; err: number | null }
export interface TrackProposal { key: string; label: string; year: string; forecast: number; actual: number; current: number; proposed: number | null; unusual?: true } // proposed null: an unusual year, nothing proposed
/** /api/project's tracking: each saved forecast against the years now reported, the hit rate per input, the rules
 * proposals the latest results raise, and the value range etc. before (was) and now. */
export interface Tracking {
  records: { last: string; made_at: string | null; years: { year: string; drivers: TrackDriver[]; lines: TrackLine[] }[] }[]
  hit_rate: { key: string; label: string; hits: number; scored: number }[]
  proposals: TrackProposal[]
  was: Pick<TrackRecord, 'last' | 'made_at' | 'recorded_at' | 'new_years' | 'values' | 'price' | 'implied' | 'flags' | 'note'>
  now: { values: Record<Scenario, number | null>; price: number | null; implied: number | null; flags: { id: string; name: string }[] }
}
/** Cited management guidance; bounds stay in printed units (% means e.g. 12, not 0.12). */
export interface GuidanceEntry {
  id: string; metric: string; label: string; unit: string; year: string; target_end: string; issued_on: string
  basis: 'consolidated' | 'standalone'; criterion: 'at_least' | 'at_most' | 'range'; lower: number | null; upper: number | null
  report: string; file: string | null; page: number; quote: string; checked: boolean; source_date_verified: boolean
  checks: Check[]; recorded_at: string
}
export interface GuidanceResult extends GuidanceEntry { actual: number | null; status: 'achieved' | 'missed' | 'pending' | 'unavailable'; reason: string }
export interface GuidanceEvaluation { items: GuidanceResult[]; metrics: { key: string; label: string; unit: string }[] }
export interface GuidanceCheck { entry: GuidanceEntry | null; checks: Check[]; status: 'checked' | 'rejected' }

/** model.quarter_track: the quarters filed in the first forecast year against the base case's run-rate for it. */
export type QStatus = 'ahead' | 'in_line' | 'behind'
/** A lender's lines (lender.quarter_track): nii, ppop, provisions, pat; ratios nim, credit_cost, cost_income, gnpa_pct
 * (the latest quarter's; vs: the year end GNPA is set against, as the model doesn't forecast it). */
export type LenderQKey = 'nii' | 'ppop' | 'provisions' | 'nim' | 'credit_cost' | 'cost_income' | 'gnpa_pct'
export interface QuarterLine { key: 'revenue' | 'ebitda_margin' | 'pat' | LenderQKey; label: string; ytd: number | null; need: number | null; fy: number | null
  vs?: string
  gap: number | null; yoy: number | null; fy_growth: number | null; status: QStatus | null }
export interface QuarterTrack { year: string; through: string; quarter: string; period: string; quarters: number
  basis: 'seasonal' | 'straight'; lines: QuarterLine[]; status: QStatus | null }
/** What a sentence of the note rests on: a computed fact's key, a citation id ("C1"), or a quote the model gave. */
export type NoteRef = string | { file: string; page: number; quote: string }
/** An approved quote the note writer was given (server._thesis_facts): what it backs, where it is. */
export interface Cited { what: string; file: string; page: number; quote: string; report: string | null }
/** POST /api/note/write: the note's words with the facts and quotes they were written from. Words only: nothing reads
 * them back into a number. inputs_hash against /api/project's tells when the inputs have moved since (stale). */
export interface ThesisNote {
  headline: string; thesis: { head: string; text: string; refs: NoteRef[] }[]; priced_in: string
  risks: { text: string; refs: NoteRef[] }[]; bull_trigger: string; bear_trigger: string; what_to_watch: string[]
  facts: Record<string, string>; cites: Record<string, Cited>; checks: Check[]; rounds: number
  status: 'written' | 'rejected'; inputs_hash: string; written_at: string; ai: true
}
/** A reported year whose metric sits far from the company's own median (model.detect_oneoffs). */
export interface OneOff { year: string; metric: string; value: number; typical: number; note: string }
/** Where the upgraded drivers' history comes from (model.upgrade): attached annual filings, else the export. */
export interface Sources {
  basis: 'cogs' | 'revenue' // inventory and payable days run on this
  drivers: Record<string, string> // driver key (and 'lease') -> a short sentence, e.g. "Trade payables from XBRL FY2024, on COGS"
  notes: string[] // filings that weren't used, and why
  used: Record<'payables' | 'lease' | 'capex', string[]> & { capex_ar?: string[] } // year labels; capex_ar: approved annual-report capex
  // a business that left the group, taken out of the last reported year before growth (yours or an approved note)
  // assets_out / debt_out: its net block and borrowings, taken out of the opening balance sheet (net assets leave reserves)
  moved_out?: { revenue_out: number; ebitda_out: number; assets_out?: number; debt_out?: number; year: string; reason: string; from: 'you' | 'annual report' }
}
/** notes['adj:moved_out']: a business sold or moved to a JV, typed by you with a reason (wins over an approved note). */
export interface MovedOut { year: string; revenue: number; ebitda: number | null; assets?: number | null; debt?: number | null; reason: string }
export interface Parsed {
  kind?: 'lender' // a bank, NBFC or insurer: lender.py's (or insurer.py's) drivers, layout, ratios and forensic checks
  insurer?: 'life' | 'general' | null // an insurer (insurer.py): its own drivers, pages and terms
  company: Company
  hist?: Row[] // company.hist with the filings' payables, leases and cash-flow capex (missing on an old server)
  sources?: Sources
  years: string[]
  ratios: Row[]
  defaults: Record<string, number>
  default_ends?: Record<string, number> // a fast grower's fades (growth, capex end values); {} otherwise
  default_notes?: Record<string, string> // a lender default off its usual rule, in words (NIM held at a falling last year)
  checks: string[]
  share_gap?: { gap: number; now: number; then: number; text: string } | null // shares up since the last balance sheet
  oneoffs: OneOff[]
  ttm?: Ttm | null // null: no quarters, or the last four aren't consecutive
  ttm_prev?: Ttm | null // the four quarters a year earlier, for TTM growth
  q_ratios?: Record<'nim' | 'credit_cost' | 'cost_income', (number | null)[]> | null // a lender's quarters, annualised (lender.quarter_ratios)
  restated?: Restated | null // only on a fresh upload; null when no model of this company is saved
  import_map?: ImportMap | null // an analyst's own workbook read by rules: what came from where (null for an export)
  fetched?: { filings: Filing[] } // added by ticker: the annual results filings its years were read from
  rule_checks?: RuleCheck[] // red, amber, clear, then needs-a-filing (missing on an old server)
  forensic?: Forensic[] // the full radar, fixed order (missing on an old server)
  key_numbers?: KeyNumber[]
  cagrs?: Record<'3' | '5', Cagr[]> // every rolling 3- and 5-year revenue CAGR
  valuation: ValInputs // defaults for a new document
  drivers: Driver[]
  layout: LayoutLine[]
}
/** A row of an analyst's workbook: its label cell ("Balance Sheet!A14") and label. */
export interface WorkbookRef { ref: string; sheet: string; cell: string; label: string }
export type Statement = 'pl' | 'bs' | 'cf'
/** The user's fixes to how a workbook is read: a line pointed at rows ([] = the workbook has none), a statement's
 * unit (the factor to Rs crore). Saved per layout (fingerprint) in the browser. */
export interface WorkbookFixes { lines?: Record<string, { refs: { ref: string; label: string }[] }>; scale?: Partial<Record<Statement, number>> }
/** What /api/parse read from an analyst's workbook (backend/workbook.py _import_map). */
export interface ImportMap {
  fingerprint: string
  applied: boolean // fixes saved for this layout were applied
  fixes: WorkbookFixes // the fixes in effect
  stale: string[] // lines whose chosen row this workbook doesn't have: read by the rules instead
  years: { date: string; used: boolean; why: string | null }[]
  statements: Record<Statement, { sheet: string; scale: number; scale_from: 'title' | 'assumed' | 'you'; rows: (WorkbookRef & { values: Record<string, number> })[] } | null>
  lines: { key: string; label: string; statement: Statement; refs: WorkbookRef[]; how: 'rule' | 'close' | 'you' | 'worked' | 'none'; note: string | null; fixed: boolean }[]
}
/** One saved version in the local library (GET /api/models). */
export interface ModelSummary {
  id: string; company: string; active: Scenario; n: number; saved_at: string | null
  year: string; revenue: number | null // final projected year, active scenario
  // the coverage row (server._coverage); missing on an old server
  price?: number | null; values?: Record<Scenario, number | null>; implied?: number | null; growth?: number
  why?: string | null; flags?: number; reviewed_at?: string | null
  symbol?: string | null // NSE symbol when it was added by ticker
  basis?: 'consolidated' | 'standalone' | null // the figures the model uses (a results filing on this basis updates it)
  ticker?: string | null // hosted demo: the Yahoo ticker Refresh prices quotes (the market feed's, or the listing's); locally a US company's ticker
  new_results?: string[] | null // 5.3: years reported since you last marked it reviewed
  // 5.4: price is today's NSE price from the cache when there is one (values recomputed at it), price_saved the model's own
  price_saved?: number | null; price_at?: string | null; price_live?: boolean; results_to?: string
  // quarters filed this year against the base case's run-rate: gaps by line (revenue, PAT a share; margin in pp)
  quarter?: (Pick<QuarterTrack, 'year' | 'quarter' | 'period' | 'status'> & Partial<Record<QuarterLine['key'], number | null>>) | null
  implied_kind?: 'roe' // a lender: implied is the market-implied steady-state RoE, growth the base case's RoE
  sector?: string | null // NSE's sector, from the last cached quote (6.3)
  industry?: string | null // NSE's industry when it was added by ticker (company.source.industry)
  lender?: boolean
  multiples?: Record<'pe' | 'ev_ebitda' | 'pb', number | null> // at CMP on the last reported year (base case)
  history?: ScreenHistory | null // the reported lines Screens and the sector scorecard read (server.screen_history)
  technicals?: Technicals | null // the indicators Screens reads, from the prices saved with the model (server.screen_technicals)
  eod?: Eod | null // NSE's own figures on the last trading day (Market.tsx withEod, from one published file for the library)
  mcap?: number | null // market cap at CMP, Rs crore (Compare: dividend yield)
  // the Credit & scores page's Piotroski F and Altman Z (server.screen_quality); null for a lender
  quality?: { piotroski: { score: number; tested: number } | null; altman: { z: number; zone: 'safe' | 'grey' | 'distress'; model: string } | null } | null
  holding?: HoldingSnapshot | null // the shareholding kept with the model; null: not read yet (open its Shareholding page)
  insider?: InsiderBrief | null // NSE's insider-trade list as last kept (server.insider_brief); null: not read yet (local app only)
}
/** Net promoter buying (+) or selling (−) from NSE's insider-trade (SEBI PIT) list, as kept on this computer
 * (backend/insiders.py brief): Rs over 3, 6 and 12 months, and as % of all shares; the promoters' market buys of the last 90 days. */
export interface InsiderBrief {
  net_3m: number; net_6m: number; net_12m: number; pct_3m: number | null; pct_6m: number | null; pct_12m: number | null
  buys: { person: string; quantity: number | null; value: number | null; to: string | null; url: string | null }[]; at: string
}
/** One share on NSE's last trading day, from its full bhavcopy (backend/market.py). change_pct and delivery are
 * fractions; turnover in Rs crore; date ISO; source the file's link. */
export interface Eod {
  symbol: string; series: string; date: string; source: string; close: number | null; prev_close: number | null
  change_pct: number | null; turnover: number | null; delivery: number | null
}
/** Reported years of a few lines (server.SCREEN_LINES): revenue (a lender's total income), ebitda, pat, cfo, roe, roce,
 * nd_ebitda, borrowings, lease, cash, investments, share_cap, reserves; for Compare pbt, interest, receivables, inventory,
 * payables, dividend, and a lender's nii, total_assets, gnpa_pct, cet1. A line not reported is null in that year. */
export interface ScreenHistory { years: string[]; lines: Record<string, (number | null)[]> }
/** GET /api/auto: the scheduled checks (prices and new results, once a day while the app runs) and their last run. */
export interface AutoState {
  enabled: boolean; running: boolean; next_at: string | null
  last: { started_at: string; done_at: string; prices: { checked: number | null; missed: number | null; stopped: boolean | null }
    new: { id: string; company: string; saved_at: string; text: string }[]; failed: number; alerts?: number } | null
}
/** GET /api/watch: tickers watched without a model, and the daily [date, price, bear, base, bull] per company slug. */
export interface Watched { symbol: string; name: string; added_at: string; price: number | null; at: string | null; industry: string | null }
/** A watched symbol's Yahoo ticker: an NSE symbol on .NS, a BSE scrip code (digits) on .BO. */
export const yahooOf = (symbol: string) => `${symbol}.${/^\d+$/.test(symbol) ? 'BO' : 'NS'}`
export interface WatchList { watch: Watched[]; history: Record<string, [string, number, number | null, number, number | null][]> }
/** GET /api/portfolio (server.portfolio): holdings at CMP against their models, totals, look-through multiples,
 * sector exposure and concentration. Weights are of the market value that has a CMP. */
export interface Holding { symbol: string; qty: number; cost: number }
export interface HoldingRow extends Holding {
  name: string | null; id: string | null; price: number | null; price_at: string | null
  value: number | null; invested: number; pnl: number | null; weight: number | null
  fv: number | null; bear: number | null; bull: number | null; upside: number | null; why: string | null
  lender: boolean; multiples: Record<'pe' | 'ev_ebitda' | 'pb', number | null> | null; sector: string | null
  flags: number | null; new_results: string[] | null; quarter: ModelSummary['quarter']
}
export interface PortfolioView {
  holdings: HoldingRow[]; damaged: boolean
  total: { value: number | null; invested: number; pnl: number | null; unpriced: string[]; fv: number | null; fv_cover: number; upside: number | null }
  multiples: Record<'pe' | 'ev_ebitda' | 'pb', { value: number | null; cover: number }>
  sectors: [string, number, string[]][] // NSE sector, weight, its holdings (largest first)
  concentration: { top5: number | null; hhi: number | null; effective: number | null; n: number }
  flags: number; new_results: string[]
  // transactions (backend/ledger.py): opening = holdings typed with no date; holdings above are derived from both
  opening?: Holding[]; transactions?: Txn[]; ledger?: Ledger | null
  pasted?: { holdings: number; transactions: number; skipped: number }
}
export type TxnType = 'buy' | 'sell' | 'dividend' | 'bonus' | 'split'
/** One transaction: qty and price for a buy, sell or dividend (price = dividend a share); ratio [new, held] for a bonus or split. */
export interface Txn { date: string; symbol: string; type: TxnType; qty: number; price: number; charges: number; ratio: [number, number] | null }
export interface LedgerRow {
  symbol: string; qty: number; invested: number; value: number | null; unrealised: number | null; realised: number
  dividends: number; dividends_12m: number; yield_on_cost: number | null; put_in: number; taken_out: number
  absolute: number | null; xirr: number | null; why: string | null; bench_value: number | null; bench_xirr: number | null
}
/** A financial year's capital gains and the estimate (backend/ledger.py year): estimate before cess, total with it. */
export interface TaxYear {
  fy: string; short: number; long: number; unknown: number; sales: number; exempt: number; exempt_used: number
  taxable_short: number; taxable_long: number; estimate: number; cess: number; total: number; loss_left: number
}
export interface Ledger {
  holdings: Holding[]; rows: LedgerRow[]; total: Omit<LedgerRow, 'symbol' | 'qty'>
  realised: { symbol: string; bought: string | null; sold: string; qty: number; cost: number | null; proceeds: number; gain: number | null; fy: string; term: 'short' | 'long' | null }[]
  dividends: { symbol: string; date: string; amount: number; fy: string }[]
  tax: TaxYear[]
  // this financial year (ledger.tax_now): sales so far, and with every share held sold today; extra = the tax that adds
  tax_now?: { fy: string; realised: TaxYear; if_sold: TaxYear; extra: number; unpriced: string[]; old: string[] }
  rules: { as_of: string; stcg_rate: number; ltcg_rate: number; ltcg_exempt: number; cess: number; grandfather: string; before: { stcg_rate: number; ltcg_rate: number; ltcg_exempt: number } }
  problems: string[]; undated: string[]
  actions: { symbol: string; type: 'bonus' | 'split'; date: string; ratio: [number, number]; text: string }[]
}
/** POST /api/portfolio/history: the same money in the Nifty 50, and value over time (weekly). */
export interface PortfolioHistory {
  error: string | null; source?: string
  total?: { xirr: number | null; bench_xirr: number | null; bench_value: number | null; value: number | null }
  rows?: { symbol: string; xirr: number | null; bench_xirr: number | null; bench_value: number | null }[]
  series?: { dates: string[]; value: (number | null)[]; nifty: (number | null)[]; invested: number[] } | null
}
/** GET /api/models/{id}: the document plus what the dashboard derives from the company. */
export interface Opened { id?: string; doc?: ModelDoc; parsed: Parsed }
export interface Projection {
  years: string[]; scenarios: Record<Scenario, Row[]>; valuation: Valuation
  inputs_hash?: string // what the numbers come from (server.inputs_hash); a note with another hash is stale
  peers?: PeerTable | null // null until peers are compared
  tracking?: Tracking | null // null until new results have come in after a forecast
  quarter?: QuarterTrack | null // null until a quarter of the first forecast year is filed
  deal_input_error?: string | null // a saved deal input the server refused: the deal outputs leave it out
  deals?: DealsOut | null // deals.analyse: comps, precedents, exit-multiple cross-check, football field; null for a lender
  quality?: QualityOut | null // scores.analyse: credit statistics, Altman Z, Piotroski F, DuPont, ROIC; null for a lender
  risk?: RiskOut | null // risk.stock from the prices stored with the model; null without prices
  technicals?: Technicals | null // technicals.summary from the same prices; null without prices
  analyst?: AnalystCase | null // the imported workbook's forecast valued (server.analyst_case); null without one
}
/** The analyst's own forecast years (an imported workbook's E columns) as drivers, projected and valued like the
 * cases at the same WACC. source: where each driver's years came from. error: no longer ahead of the reported years. */
export interface AnalystCase {
  years: string[]; error: string | null; fix?: string | null
  drivers?: Record<string, number[]>; source?: Record<string, 'analyst' | 'base' | 'mixed'>
  dropped?: { key: string; label: string; year: string; value: number }[]
  rows?: { revenue: number; ebitda: number; pat: number; fcff: number; net_block: number; cash: number }[]
  theirs?: { revenue: number | null; pat: number | null }[]
  per_share?: number | null; upside?: number | null; ev?: number | null; equity?: number | null; tv_share?: number | null
}

/** Deal inputs saved with the model (server.Deals); amounts in Rs crore, stake and premium as fractions. */
export interface Precedent { name: string; date: string | null; ev: number | null; revenue: number | null; ebitda: number | null; stake: number | null; premium: number | null; source: string | null }
/** Daily closes from a CSV (risk.parse_csv), with the index's where given. */
export interface PriceSeries { dates: string[]; close: number[]; index: (number | null)[]; volume?: (number | null)[] | null }
/** technicals.summary: today's reading of each indicator from the prices stored with the model; null without enough days.
 * px_smaN, from_high/low and rs_* are fractions; adtv is Rs crore a day; golden_days / death_days count calendar days
 * since that cross while it still holds. */
export interface Technicals {
  as_of: string; price: number; days: number
  sma20: number | null; sma50: number | null; sma200: number | null; px_sma20: number | null; px_sma50: number | null; px_sma200: number | null
  rsi: number | null; macd: number | null; macd_signal: number | null; macd_hist: number | null
  cross: { kind: 'golden' | 'death'; on: string } | null; golden_days: number | null; death_days: number | null
  high: number; high_on: string; low: number; low_on: string; from_high: number; from_low: number
  adtv: number | null; rs_3m: number | null; rs_6m: number | null; rs_1y: number | null
}
/** One multiple's band (bands.py): weekly values, statistics over every day with a value, and constant-multiple levels.
 * steps: the per-share figure in force from each reported year's results (price at multiple m = m × a − b). */
export interface Band { name: string; per: string; values: (number | null)[]; steps: { year: string; from: string; a: number; b: number }[]
  days: number; years: string[]; current: number | null; median: number | null; mean: number | null; sd: number | null
  p5: number | null; p95: number | null; min: number | null; max: number | null; percentile: number | null; levels: number[] }
export interface ReturnRow { period: string; from: string | null; stock: number | null; nifty: number | null; relative: number | null; stock_cagr: number | null; nifty_cagr: number | null }
/** POST /api/market/bands: valuation bands, returns against the Nifty and the 52-week range on closing prices. */
export interface Bands { error: string | null; source?: string; symbol?: string | null; lag?: number; from?: string; to?: string; price?: number
  dates?: string[]; close?: number[]; multiples?: Partial<Record<Multiple, Band>>; returns?: ReturnRow[]
  high_low?: { high: number; high_on: string; low: number; low_on: string; price: number; on: string; from_high: number; from_low: number } }
/** POST /api/market/delivery: NSE's delivery position today (pct a fraction). */
export interface Delivery { error: string | null; symbol?: string; quantity?: number; traded?: number | null; pct?: number; as_of?: string | null
  source?: 'NSE quote' | 'NSE bhavcopy'; note?: string; link?: string } // note + link: the hosted site couldn't read it
export interface RiskOut { error: string | null; days: number; from: string; to: string; vol: number; cagr: number | null; sharpe: number | null; sortino: number | null
  max_drawdown: number; drawdown_from: string; drawdown_to: string; beta: number | null; correlation: number | null; beta_unlevered?: number; beta_relevered?: number | null
  var95: number | null; es95: number | null; var95_parametric: number; var99: number | null; es99: number | null; var99_parametric: number }
export type PortfolioRisk = { error: string | null; days: number; from: string; to: string; names: string[]; weights: number[]; vol: number; correlation: (number | null)[][]
  contribution: (number | null)[]; value: number; stress: { days: number; return: number; from: string; to: string; rs: number | null }[]
  es95_historical: number | null; es99_historical: number | null; es95_monte_carlo: number | null; es99_monte_carlo: number | null }
  & { [K in `var${95 | 99}_${'historical' | 'parametric' | 'monte_carlo'}${'' | '_rs'}`]: number | null }
type McStats = { n: number; mean: number; p5: number; p25: number; p50: number; p75: number; p95: number; above: number | null; hist: { lo: number; width: number; counts: number[] } }
export interface MonteCarloOut {
  dcf: { inputs: Record<string, number>; values: McStats | null; failed: number; price: number | null }
  lbo: { inputs: Record<string, number> & { hurdle: number }; irr: McStats | null; wipeouts: number; unbuilt: number; paths: number; base_irr: number | null } | null
  base_value: number | null
}
export interface FundOut { error: string | null; paid_in: number; distributed: number; nav: number; tvpi: number; dpi: number; rvpi: number; irr: number | null; pme: number | null }
export interface DealsIn { precedents: Precedent[]; exit_multiple: number | null; market: { low52: number | null; high52: number | null; target_de?: number | null; symbol?: string | null; as_of?: string | null }; lbo?: LboIn | null
  prices?: PriceSeries | null
  merger?: MergerIn | null; sotp?: SotpIn | null; qoe?: QoeIn | null }
/** Merger (merger.py): the target captured when chosen, and the terms (missing = default). */
export interface MergerTarget { name: string; pat: number[]; ebitda: number[]; shares: number | null; price: number | null; book: number; net_debt: number; ebitda_last: number | null; basis?: string | null }
export interface MergerIn { target?: MergerTarget | null; premium?: number | null; stake?: number | null; stock?: number | null; cash_used?: number | null; debt_rate?: number | null
  cash_yield?: number | null; synergies?: number | null; integration?: number | null; fees?: number | null; intangibles?: number | null; amort_years?: number | null; tax?: number | null }
export interface MergerOut {
  error: string | null
  terms: { premium: number; stake: number; stock: number; synergies: number; tax: number }
  years: { synergies: number; adjustments: number; pat_pf: number; eps_standalone: number; eps_pf: number; accretion: number | null; breakeven_synergies: number | null }[]
  deal: { offer_price: number; value: number; stock_value: number; cash_value: number; new_shares: number; from_cash: number; new_debt: number; fees: number
    goodwill: number; intangibles: number; amortisation: number; premium_over_book: number; implied_ev_ebitda: number | null }
  ownership: { acquirer: number; target_holders: number }
  leverage: { net_debt: number; ebitda: number | null; nd_ebitda: number | null }
  flags: string[]
  grid: { premium: number[]; stock: number[]; accretion: (number | null)[][] }
}
/** Sum of the parts (sotp.py). */
export interface SotpPart { name: string; kind: 'segment' | 'listed' | 'other'; ebitda: number | null; multiple: number | null; value: number | null; source: string | null }
export interface SotpIn { parts: SotpPart[]; holdco_discount: number }
export interface SotpOut { parts: (SotpPart & { ev: number | null; note: string })[]; ev: number | null; equity: number | null; per_share: number | null; segment_ebitda: number; group_ebitda: number | null; unallocated: number | null }
/** Quality of earnings (qoe.py). */
export interface QoeItem { label: string; amount: number | null; source: string | null }
export interface QoeIn { adjustments: QoeItem[]; debt_like: QoeItem[] }
export interface QoeOut {
  reported_ebitda: number; adjustments: QoeItem[]; normalised_ebitda: number; adjusted_margin: number | null
  conversion: { year: string; ebitda: number; cfo: number | null; cfo_ebitda: number | null; fcf_ebitda: number | null }[]
  nwc: { year: string; nwc: number; pct: number | null }[]; peg_pct: number | null; peg: number | null; nwc_now: number; nwc_vs_peg: number | null
  debt_like: QoeItem[]; debt_like_total: number; net_debt: number; adjusted_net_debt: number; year: string
}
/** Credit statistics and quality scores (scores.py). */
export interface QualityOut {
  credit: { year: string; debt: number; net_debt: number; debt_ebitda: number | null; nd_ebitda: number | null; ebitda_cover: number | null; ebit_cover: number | null; debt_equity: number | null; cfo_debt: number | null }[]
  dupont: { year: string; net_margin: number | null; asset_turnover: number | null; equity_multiplier: number | null; roe: number | null }[]
  roic: { year: string; invested_capital: number; nopat: number | null; roic: number | null; spread: number | null; economic_profit: number | null }[]
  altman: { z: number; model: string; zone: 'safe' | 'grey' | 'distress'; safe: number; distress: number; parts: Record<string, number> } | null
  altman_hist: ({ z: number } | null)[]
  piotroski: { score: number; tested: number; signals: { label: string; group: string; pass: number | null }[] } | null
  year: string; wacc: number
}
/** LBO inputs (lbo.DEFAULTS); a missing field uses the default. */
export interface Tranche { name: string; multiple: number; rate: number; amort: number; sweep: boolean; pik: boolean }
export interface LboIn { entry_multiple?: number | null; exit_multiple?: number | null; years?: number | null; fees?: number | null; financing_fees?: number | null
  min_cash?: number | null; sweep?: number | null; revolver_rate?: number | null; max_leverage?: number | null; min_cover?: number | null; tranches?: Tranche[] }
export interface LboYear { ebitda: number; dep: number; capex: number; dnwc: number; tax_rate: number; interest: number[]; cash_interest: number; pik: number; tax: number; cfads: number
  mandatory: number[]; sweep: number[]; revolver_draw: number; revolver_repay: number; revolver: number; balances: number[]; cash: number; debt: number; net_debt: number
  leverage: number | null; cover: number | null; fcf_debt: number | null }
export interface LboOut {
  error: string | null
  inputs: Required<Omit<LboIn, 'tranches'>> & { entry_multiple: number; exit_multiple: number; years: number; max_leverage: number; min_cover: number }
  ebitda0: number
  sources: { tranches: { name: string; amount: number }[]; debt: number; equity: number; total: number }
  uses: { ev: number; fees: number; cash: number; total: number }
  tranches: (Tranche & { amount: number })[]
  schedule: LboYear[]
  returns: { irr: number | null; moic: number | null; equity_in: number; equity_out: number; ev_out: number; years: number }
  bridge: { ebitda_growth: number; multiple: number; deleveraging: number; fees: number; total: number }
  breaches: { year: number; test: string; value: number | null; limit: number }[]
  leverage_at_entry: number
  grid_multiples: { entry: number[]; exit: number[]; irr: (number | null)[][] }
  grid_leverage: { scale: number[]; years: number[]; debt: number[]; irr: (number | null)[][] }
}
export interface Stat { n: number; min: number | null; q1: number | null; median: number | null; mean: number | null; q3: number | null; max: number | null }
type Range = { q1: number | null; median: number | null; q3: number | null }
export interface CompsRow extends Stat { key: string; label: string; basis: 'ev' | 'equity'; metric: string; period: 'ltm' | 'ntm'; target_metric: number | null; own: number | null; implied: Range }
export interface PrecedentRow extends Precedent { ev_100: number | null; ev_ebitda: number | null; ev_revenue: number | null }
export interface ExitCheck { implied_multiple: number; multiple: number | null; value: number | null; implied_g: number | null; tv?: number; ev?: number; tv_share?: number | null }
export interface FootballBar { group: string; label: string; low: number; mid: number | null; high: number; note: string }
export interface DealsOut {
  bridge: { net: number; nci: number; shares: number | null }
  target: { ltm: Record<'ebitda' | 'revenue' | 'pat' | 'book', number | null>; ntm: Record<'ebitda' | 'revenue' | 'pat', number | null> }
  comps: CompsRow[]
  precedents: { rows: PrecedentRow[]; multiples: (Stat & { key: string; label: string; metric: string; target_metric: number | null; implied: Range })[]; premium: Stat }
  exit: { multiple: number | null; source: string | null; scenarios: Partial<Record<Scenario, ExitCheck | null>> }
  football: { bars: FootballBar[]; price: number | null }
  lbo?: LboOut | null
  merger?: MergerOut | null
  sotp?: SotpOut | null
  qoe?: QoeOut | null
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch (e) { // no answer at all (offline, server down): the browser's own words ("Failed to fetch") mean little
    if ((e as Error).name === 'AbortError') throw e
    throw new Error('The server couldn’t be reached. Check your internet connection, then try again.')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : `Server error (${res.status}). Try again.`
    throw Object.assign(new Error(detail), { status: res.status }) // status: e.g. 404, nothing to try again
  }
  return res.json()
}

export const postJson = (body: unknown, signal?: AbortSignal): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
  signal,
})

/** saved_at (the machine's local time) as "15 Oct 2026". */
export const when = (iso: string) =>
  new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
/** "12:41" today, else "14 Oct 12:41". */
export function clock(iso: string): string {
  const d = new Date(iso)
  const t = d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false })
  return d.toDateString() === new Date().toDateString() ? t : `${d.getDate()} ${d.toLocaleDateString('en-IN', { month: 'short' })} ${t}`
}

const inr = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

const inr2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
/** A share price or share count to 2 decimals, Indian grouping. */
export const dec2 = (v: number) => inr2.format(v)

/** Rs per share: whole rupees from 100 up, paise below (a Rs 12 stock needs them). */
export const rs = (v: number) => (Math.abs(v) >= 100 ? money(v) : dec2(v))
/** An exchange price to the paisa, as NSE prints it: 1,349.10. */
export const px = (v: number) => v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
/** A share as a percentage, one decimal: 0.1663 -> "16.6%". */
export const pc = (v: number | null | undefined) => fmt(v, 'pct')

/** Rs crore, Indian digit grouping, accounting-style negatives. */
export function money(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '–'
  const r = Math.round(v)
  if (r === 0) return '0'
  const s = inr.format(Math.abs(r))
  return r < 0 ? `(${s})` : s
}

export function fmt(v: number | null | undefined, kind: LineKind): string {
  if (v == null || !Number.isFinite(v)) return '–'
  if (kind === 'x') return `${noNegZero(v.toFixed(1)).replace('-', '−')}x` // a typographic minus, as in the text
  if (kind === 'pct') return `${noNegZero((v * 100).toFixed(1)).replace('-', '−')}%`
  if (kind === 'days') return `${Math.round(v)}`
  return money(v)
}

/** Broker year notation, anywhere in a string: "FY2027E" -> "FY27E", "FY2018–23" -> "FY18–23". Display only: the engine's
 * labels stay long (Excel parity, document keys). */
export const fy = (y: string) => y.replace(/\bFY20(\d\d)/g, 'FY$1')
/** The open company's fiscal year end month (0 = January): March for Indian companies; a US company's own (Workspace
 * sets it). ponytail: one company is open at a time, so one value. */
export const fyEnd = { month: 2 }
/** A quarter-end date as a fiscal quarter: "2026-09-30" -> "Q2 FY27" (April–March year; a no-break space, as
 * the engine's "Q2 FY27" strings). A US company's year ends in its own month: Apple's Dec 2025 quarter is Q1 FY26. */
export const qfy = (iso: string) => {
  const d = new Date(iso), m = d.getMonth(), e = fyEnd.month
  return `Q${Math.floor((m - e - 1 + 12) % 12 / 3) + 1}\u00a0FY${String((m > e ? d.getFullYear() + 1 : d.getFullYear()) % 100).padStart(2, '0')}`
}

/** "-0.0" -> "0.0": tiny negatives shouldn't show a sign */
export const noNegZero = (s: string) => (/^-0(\.0+)?$/.test(s) ? s.slice(1) : s)

/** Arrow/Home/End keys for a role="tablist" or radio-like group with roving tabindex. */
export function groupKeys<T>(e: KeyboardEvent<HTMLElement>, ids: T[], cur: T, select: (t: T) => void) {
  const i = ids.indexOf(cur)
  const step: Record<string, number> = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: ids.length - 1 }
  if (!(e.key in step)) return
  e.preventDefault()
  const j = (step[e.key] + ids.length) % ids.length
  select(ids[j])
  ;(e.currentTarget.parentElement?.children[j] as HTMLElement | undefined)?.focus()
}

/** Fair value against CMP, one way everywhere: value / price - 1, "79% upside" or "22% downside". */
export function gap(price: number | null | undefined, value: number | null | undefined): string | null {
  if (price == null || value == null || !(price > 0) || !(value > 0)) return null // zero or below is no value
  const g = value / price - 1
  return `${noNegZero((Math.abs(g) * 100).toFixed(0))}% ${g >= 0 ? 'upside' : 'downside'}`
}

/** Market cap and EV at CMP, Rs cr (EV = market cap + borrowings incl. leases − cash − investments); null without CMP or shares. */
export function capOf(v: Valuation | null | undefined): { mcap: number; ev: number } | null {
  if (!v || v.price == null || v.shares == null) return null
  const mcap = v.price * v.shares
  return { mcap, ev: mcap + v.borrowings - v.cash - v.investments }
}

export type VerdictKind = 'cheap' | 'range' | 'dear' | 'fix' | 'none'
/** Where CMP sits against the bear and bull fair values. ponytail: thresholds are bear/bull only; add a
 * margin-of-safety setting if asked. */
export function verdict(price: number | null | undefined, v: Partial<Record<Scenario, number | null>> | null | undefined): { kind: VerdictKind; word: string } {
  if (v?.base == null || v.base <= 0) return { kind: 'fix', word: 'Valuation unavailable' } // zero or below is no value
  if (price == null) return { kind: 'none', word: 'CMP unavailable' }
  const bear = v.bear != null && v.bear > 0 ? v.bear : null, bull = v.bull != null && v.bull > 0 ? v.bull : null
  if (bear != null && price < bear) return { kind: 'cheap', word: 'Below bear FV' }
  if (bull != null && price > bull) return { kind: 'dear', word: 'Above bull FV' }
  // a range needs both ends: a bear or bull case without a value is a case to fix, never "within"
  if (bear == null || bull == null) return { kind: 'fix', word: 'Incomplete valuation' }
  return { kind: 'range', word: 'Within FV range' }
}

/** The one severity scale (engine level -> word). Unusual years and data notes are never part of it. */
export const SEV_WORD: Record<Severity, string> = { high: 'High', medium: 'Medium', low: 'Low', ok: 'Clear', not_checked: 'Not tested' }
/** Every red-flag count in the app comes from here. signs = high + medium + low. */
export function sevCounts(fs: Forensic[] | null | undefined) {
  const c: Record<Severity, number> = { high: 0, medium: 0, low: 0, ok: 0, not_checked: 0 }
  for (const f of fs ?? []) c[f.severity]++
  return { ...c, signs: c.high + c.medium + c.low }
}

const SMALL = new Set(['AND', 'OF', 'THE', 'FOR', 'IN'])
/** A name filed in capitals in title case ("TATA CONSUMER PRODUCTS LIMITED" -> "Tata Consumer Products Limited");
 * words of up to three letters stay as they are (JSW, TCS, ITC). Mixed-case names are left alone.
 * ponytail: on screen only, the saved name is unchanged; a four-letter acronym (NTPC) reads "Ntpc" until a list is needed */
export const properName = (n: string) => (/[a-z]/.test(n) ? n : n.replace(/[A-Z][A-Z&.'-]*/g, (w, i) =>
  SMALL.has(w) && i > 0 ? w.toLowerCase() : w === 'LTD' || w === 'LTD.' ? w[0] + w.slice(1).toLowerCase() : w.length <= 3 ? w : w[0] + w.slice(1).toLowerCase()))

/** Where a year's numbers came from, in the words the UI may show: anything not on this list reads "an Excel export", so
 * no data vendor's name can reach the screen. */
export function sourceLabel(s: string | null | undefined): string {
  const t = (s ?? '').toLowerCase()
  if (t.startsWith('sec 10-k')) return 'SEC 10-K filings' // a US company (backend/sec.py)
  if (t.startsWith('yahoo')) return 'Yahoo Finance’s annual statements' // added by name on the shared site (backend/listed.py)
  if (t.includes('nse')) return 'NSE filings'
  if (t.includes('bse')) return 'BSE filings'
  if (t === 'reviewed financial statement' || t === 'imported financial statement') return 'uploaded financial statements'
  if (t.includes('annual report')) return 'the company’s annual report'
  return 'an Excel export'
}

/** A signed change, rounded first so a tiny negative never prints "−0.0%": +2.1%, −2.1%, 0.0%. pct and pp take
 * fractions (0.021 -> "+2.1%" / "+2.1 pp"), bps a fraction too (0.0012 -> "+12 bps"), days and x plain numbers. */
export function signed(v: number | null | undefined, kind: 'pct' | 'pp' | 'bps' | 'days' | 'x'): string {
  if (v == null || !Number.isFinite(v)) return '–'
  const n = kind === 'pct' || kind === 'pp' ? +(v * 100).toFixed(1) : kind === 'bps' ? Math.round(v * 10000) : kind === 'days' ? Math.round(v) : +v.toFixed(1)
  const body = kind === 'bps' || kind === 'days' ? String(Math.abs(n)) : Math.abs(n).toFixed(1)
  const unit = { pct: '%', pp: ' pp', bps: ' bps', days: ' days', x: 'x' }[kind]
  return `${n > 0 ? '+' : n < 0 ? '−' : ''}${body}${unit}`
}

/** Events & disclosures (POST /api/company/events, backend/events.py): NSE's lists for one symbol, read by rules. Dates
 * are ISO; each list has its own error (NSE refused or didn't answer) and `at` (when NSE answered). */
export interface ActionItem {
  type: 'dividend' | 'bonus' | 'split' | 'rights' | 'buyback' | 'meeting'; label: string
  amount?: number | null; pct?: number | null; ratio?: string; from_fv?: number; to_fv?: number; price?: number | null; premium?: boolean
}
export interface CorporateAction { ex_date: string | null; record_date: string | null; book_closure: [string, string] | null; text: string; items: ActionItem[]; face_value: number | null; upcoming: boolean; source: 'NSE' | 'BSE'; url: string | null }
export interface BoardMeeting { date: string; purpose: string; detail: string; url: string | null; upcoming: boolean }
export interface Announcement { date: string; category: string; subject: string; url: string | null; new: boolean; source: 'NSE' | 'BSE' }
/** One holding change filed with NSE: shares moved, the holding before and after (shares, % of capital), trade dates. */
export interface HoldingChange {
  person: string; type: string | null; quantity: number | null; before: number | null; before_pct: number | null; after: number | null; after_pct: number | null
  from: string | null; to: string | null; reported: string | null; mode: string | null; url: string | null
}
export interface InsiderTrade extends HoldingChange { category: string | null; value: number | null; security: string | null }
export interface SastDisclosure extends HoldingChange { promoter: boolean; pct: number | null; regulation: string | null }
export interface PromoterSummary { bought: number; sold: number; net: number; shares_net: number; trades: number; since: string }
/** `note` and `links`: a list the shared site doesn't read in full (it reads only the exchanges' published feeds), with
 * where to read it on the exchange. */
export interface EventList<T> { rows: T[]; error: string | null; at: string | null; note?: string; links?: { label: string; url: string }[] }
export interface CompanyEvents {
  symbol: string; since: string | null; site_api: boolean; actions: EventList<CorporateAction>; meetings: EventList<BoardMeeting>
  announcements: EventList<Announcement>; insider: EventList<InsiderTrade> & { summary: PromoterSummary }; sast: EventList<SastDisclosure>
}
/** POST /api/company/shareholding (shareholding.py): NSE's quarterly shareholding filings, read by rules. Every % is
 * of all shares, in percent (71.77); changes in percentage points. */
export type HoldingKey = 'promoter' | 'fpi' | 'mf' | 'insurance' | 'banks' | 'other_dii' | 'retail' | 'corporate' | 'others'
export interface Pledge {
  combined: boolean // filed before 2025: pledged and otherwise encumbered as one number
  pledged_shares: number | null; encumbered_shares: number | null
  pledged_pct_promoter: number | null; pledged_pct_total: number | null
  encumbered_pct_promoter: number | null; encumbered_pct_total: number | null
  ndu_pct_promoter: number | null; other_pct_promoter: number | null
}
export interface HoldingQuarter {
  date: string; filed: string | null; promoter: number | null; public: number | null; xbrl: string | null; revised: boolean
  read: boolean; problem?: string; file?: string // an uploaded file, when not fetched from NSE
  shares?: Record<HoldingKey, number>; total_shares?: number; non_public?: number; pledge?: Pledge | null
}
export interface Holder { name: string; category: string; promoter: boolean; pct: number | null; shares?: number; previous: number | null; change: number | null }
export interface HoldingRule { key: string; title: string; rule: string; status: 'flagged' | 'clear' | 'not_tested'; detail: string; change?: number }
export interface Shareholding {
  symbol: string; source: string
  categories: { key: HoldingKey; label: string; hint: string }[]
  quarters: HoldingQuarter[] // newest first
  year_ago: string | null; change: Record<HoldingKey, number> | null
  holders: { date: string; previous: string | null; rows: Holder[] } | null
  rules: HoldingRule[]
  read: number; with_xbrl: number; missing: number; older: number
  error: string | null; cut: string | null
  links: { label: string; url: string }[] // the company's shareholding filings on NSE and BSE
  published: boolean; notice: string | null // false on the online app: it reads no exchange data interface, only files you add
  snapshot: HoldingSnapshot | null // what the library keeps of this read (POST /api/models/holding)
}
/** shareholding.snapshot: a quarter in brief. Stakes are % of all shares (71.77); pledge is % of the promoter holding. */
export type HeldKey = 'promoter' | 'fpi' | 'dii' | 'mf' | 'retail' | 'pledge'
export type HeldQuarter = { date: string } & Record<'promoter', number> & Partial<Record<Exclude<HeldKey, 'promoter'>, number | null>>
/** The shareholding a model keeps for Screens, Compare and the alerts: the latest filing, the one before, the one a
 * year earlier and the change over that year in percentage points; where and when it was read. */
export interface HoldingSnapshot {
  latest: HeldQuarter; previous: HeldQuarter | null; year_ago: HeldQuarter | null
  change: Record<HeldKey, number | null> | null; source: string | null; read_at: string
}
/** POST /api/company/segments and /files (segments.py): each business segment's revenue, result (profit before interest
 * and tax), assets and liabilities from the results XBRL filings, read by rules. Rs crore; share, margin, ROCE and
 * growth as fractions. A segment's `values` are keyed by period key ("annual:2026-03-31", "quarter:2026-09-30"). */
export interface SegmentValue {
  revenue: number | null; result: number | null; assets: number | null; liabilities: number | null
  margin: number | null; capital_employed: number | null; roce: number | null; share: number | null; growth: number | null
}
export interface SegmentPeriod {
  key: string; kind: 'annual' | 'quarter'; start: string; end: string; label: string // "FY2026", "Q2 FY2027"
  source: { url?: string; file?: string } // the filing on NSE's archive, or the file you added
  totals: Partial<Record<'revenue' | 'inter' | 'revenue_ops' | 'result' | 'finance' | 'unallocable' | 'pbt' | 'assets' | 'liabilities' | 'total_assets' | 'total_liabilities', number>>
}
export interface Segment {
  key: string; label: string; names: string[] // every name it was filed under, newest first
  reconciling: boolean // unallocated items or eliminations, not a business
  current: ('annual' | 'quarter')[] // reported in the latest year / quarter read
  values: Record<string, SegmentValue>
}
export interface Segments {
  symbol: string | null; company: string | null; basis: 'consolidated' | 'standalone' | null; bases: string[]
  periods: SegmentPeriod[] // newest first
  segments: Segment[]; latest: { annual: string | null; quarter: string | null }
  checks: string[]; problems: string[]; single: boolean; files: number
  published: boolean; notice: string | null; error: string | null; cut: string | null; links: { label: string; url: string }[]
}
