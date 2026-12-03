/** Conservative table candidates for a human review, never an approved financial model.
 * Only primary statements are considered; missing rows remain null. Values retain
 * the report's stated units until the import API converts the reviewed figures. */
export type ReportingBasis = 'consolidated' | 'standalone'
export type FinancialUnit = 'crore' | 'million' | 'lakh' | 'rupees' | 'thousand' | 'billion'
export interface FinancialEvidence { page: number; quote: string }
export interface FinancialDraft {
  name: string
  basis: ReportingBasis | null
  unit: FinancialUnit | null
  dates: string[]
  faceValue: number | null
  rows: Record<string, number | null>[]
  evidence: Record<string, FinancialEvidence[]>
  inferred?: Record<string, { method: string; pages: number[]; dates: string[] }>
  /** Omittable line items the statement never mentions, recorded as 0. */
  notPrinted?: string[]
  warnings: string[]
  unsupportedReason?: string
  aiFields?: string[]
}
const COMMON_WORDS = new Set(['the', 'and', 'of', 'to', 'in', 'for', 'on', 'at', 'as', 'by', 'from', 'with', 'is', 'are', 'total', 'year', 'ended',
  'march', 'note', 'notes', 'crore', 'lakh', 'limited', 'company', 'profit', 'loss', 'tax', 'income', 'revenue', 'assets', 'liabilities', 'equity',
  'cash', 'share', 'capital', 'other', 'financial', 'statement', 'statements', 'balance', 'sheet', 'expenses', 'before', 'current', 'net', 'rs'])
/** True when a PDF page's text layer is missing or unusable: scans, header-only
 * pages and fonts without a Unicode map (glyph codes extracted as junk). */
export function needsScanRecognition(text: string) {
  const chars = text.replace(/\s/g, '')
  if (chars.length < 80) return true
  // eslint-disable-next-line no-control-regex
  if ((chars.match(/[\uE000-\uF8FF\uFFFD\u0000-\u001F]/g) ?? []).length / chars.length > .05) return true
  if ((chars.match(/[\p{L}\p{N}]/gu) ?? []).length / chars.length < .4) return true
  // Fonts whose glyphs map to shifted code points: "ƵĚŝƚĞĚ" for "Audited", "ϯϭ" for "31".
  const letters = (chars.match(/\p{L}/gu) ?? []).length
  if (letters >= 40 && (chars.match(/[\u0100-\u03FF]/g) ?? []).length / letters > .3) return true
  // OCR of sideways text or a photo: mostly one- and two-character fragments.
  const tokens = text.split(/\s+/).filter(Boolean)
  if (tokens.length >= 30 && chars.length / tokens.length < 2.2) return true
  // Latin-script text with almost no common English words is a broken font mapping.
  const words = text.toLowerCase().match(/[a-z]{2,}/g) ?? []
  return words.length >= 30 && words.filter(w => COMMON_WORDS.has(w)).length / words.length < .02
}
const VOCABULARY = new Set(`the and of to in for on at as by from with is are was were be been has have had this that these which other its or not no all any per under over into total net gross less add
year years ended ending period quarter months month three six nine twelve half audited unaudited reviewed particulars notes note refer schedule
january february march april may june july august september october november december
company limited bank group subsidiaries subsidiary associates associate joint ventures venture standalone consolidated financial statement statements
results result balance sheet profit loss account accounts cash flow flows comprehensive changes equity revenue revenues operations operating income
sales sale products services service excise duty expenses expense expenditure cost costs materials consumed purchases stock trade inventories inventory
finished goods work progress employee benefits finance depreciation amortisation amortization impairment provisions provision contingencies exceptional
items item before after tax taxes current deferred earlier credit attributable owners controlling interests interest earned expended paid received
dividend dividends share shares capital reserves surplus securities premium retained earnings face value each basic diluted rupees crore crores lakh
lakhs million thousand amount amounts assets asset liabilities liability property plant equipment right use intangible goodwill development
investments investment loans loan advances receivables payables payable borrowings deposits debt debts subordinated lease leases deferred equivalents
balances money call short notice reserve india fixed activities investing financing increase decrease proceeds repayment payment payments purchase
adjustments working movement opening closing segment segments information ratio percentage board directors meeting approved auditors statutory report
opinion place date regulation regulations listing obligations disclosure requirements`.split(/\s+/))
/** Readability of a page for statement extraction: ordinary vocabulary plus cleanly printed amounts.
 * Compares a scanner's embedded OCR with ours ("t.349.378", "l -s66^505" score low). */
export function readingQuality(text: string) {
  const numeric = text.split(/\s+/).filter(t => /\d/.test(t))
  const clean = numeric.filter(t => /^\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\)?[,;]?$/.test(t)).length
  return textQuality(text) + (numeric.length ? clean / numeric.length : 0)
}
/** Share of alphabetic words that are ordinary financial-report vocabulary: higher for cleaner text. */
export function textQuality(text: string) {
  const words = text.toLowerCase().match(/[a-z]{3,}/g) ?? []
  return words.length ? words.filter(w => VOCABULARY.has(w)).length / words.length : 0
}
export const FINANCIAL_FIELDS = ['revenue', 'other_income', 'dep', 'interest', 'pbt', 'tax', 'pat', 'dividend',
  'share_cap', 'reserves', 'borrowings', 'net_block', 'cwip', 'investments', 'receivables', 'inventory', 'cash',
  'total_liab', 'total_assets', 'cfo', 'cfi', 'cff'] as const

type Section = 'bs' | 'pl' | 'cf'
type Candidate = { section: Section; page: number; text: string; lines: string[]; dates: string[]; header: string; basis: ReportingBasis | null; quarterOnly?: boolean; extra?: number }
const MONTHS: Record<string, number> = { january: 1, february: 2, march: 3, april: 4, may: 5, june: 6, july: 7, august: 8, september: 9, october: 10, november: 11, december: 12 }
const normalize = (s: string) => s.toLowerCase().replace(/[’']/g, '').replace(/[^a-z0-9]+/g, ' ').trim()
const number = (s: string) => /^[-–—]$/.test(s) ? 0 : Number(s.replace(/,/g, '').replace(/^([(]?)[−–]/, '$1-').replace(/^\((.*?)\)?$/, '-$1'))
const AMOUNT = String.raw`(?:\(?[+\-−–]?\d[\d,]*(?:\.\d+)?\)?|[-–—])`

/** A row label without its enumerator, note references or subtotal formula:
 * "(VII) Profit/(loss) before tax (V - VI)", "Revenue from operations 22A, 22B". */
export function cleanLabel(raw: string) {
  let s = raw.replace(/[ \t]+/g, ' ').trim()
  s = s.replace(/^(?:less|add)\s*:\s*/i, '').replace(/^restated\s+/i, '') // an offer document's "Restated Profit before Tax"
  for (let k = 0; k < 4; k++) {
    // Scan noise before a row's number: "V__ Profit", "I1_Other income" (II read as I1), "C= Cash", "_VIL Profit".
    s = s.replace(/^(?:[_=~—–"“”'*•]+|[ivxl1]{1,4}_+|[a-z]{1,2}[=_]+)\s*/i, '')
    s = s.replace(/^(?:\(?\s*(?:[ivx]{1,4}|[a-h]|\d{1,2})\s*\)|(?:[ivx]{1,4}|[a-h]|\d{1,2})[.)]|[ivxl]{1,4}(?=\s)|[A-H](?=\s+[A-Z(])|\d{1,2}(?=\s+[A-Za-z(]))\s*/i, '')
    s = s.replace(/\s*\(\s*refer note[^)]*\)?\s*$/i, '')
    s = s.replace(/\s+[A-Z]{1,2}-?\d{1,4}$/, '') // a page reference after the note ("24   F94")
    s = s.replace(/\s*[[({][\s()[\]{}ivxlcdmIVXLCDM0-9a-hA-H+\-–&,.=]*[\])}]?\s*$/, '')
    s = s.replace(/\s+(?:notes?\s+)?\d{1,3}[a-z]{0,2}(?:\s*\(\s*[a-z0-9]{1,4}\s*\))?(?:\s*(?:,|&|and)\s*\d{1,3}[a-z]{0,2}(?:\s*\(\s*[a-z0-9]{1,4}\s*\))?)*\s*[,&]?\s*$/i, '')
  }
  return s
}

function statement(text: string): Section | null {
  // Only actual headings qualify: audit prose and notes mentioning statements
  // must never become a financial table. A date or unit may share the heading's line.
  const header = text.slice(0, 1400).replace(/[ \t]+/g, ' ')
  // An offer document's restated statements: "Annexure II : Restated Consolidated Statement of Profit and Loss".
  const prefix = String.raw`^\s*(?:annexure\s+[ivxl\d]+\s*[-–:.]?\s*)?(?:summary of\s+)?(?:(?:consolidated|standalone|combined|separate|audited|unaudited|summari[sz]ed|summary|restated)\s+)*`
  const suffix = String.raw`(?:\s*\((?:continued|cont[’']?d)\.?\))?(?:\s+(?:(?:as (?:at|on|of)|for the|at|ended)\b|inr\b|rs\b|₹|\(|amounts? in\b|in (?:rs|inr|crores?|lakhs?|lacs|millions?|thousands?)\b|in ₹)[^\n]*|\s*\(.*|\s+[^\n]{0,12}\b(?:standalone|cons\w{2,6}dated)\b[^\n]*)?\s*$`
  const qualifiers = String.raw`(?:(?:standalone|consolidated|audited|unaudited)\s+)*`
  if (new RegExp(prefix + String.raw`(?:balance sheets?|statements? of financial position|statements? of ${qualifiers}assets\s*(?:and|&)\s*liabilities)` + suffix, 'im').test(header)) return 'bs'
  if (new RegExp(prefix + '(?:statements? of (?:profit (?:and|&) loss|income|operations|earnings)|income statements?|profit (?:and|&) loss (?:statements?|accounts?))' + suffix, 'im').test(header)) return 'pl'
  // Exchange results filings: "Statement of Audited Standalone Financial Results for the quarter and year ended ..."
  // "Unaudited / Audited" qualifiers; OCR splits words ("R esults").
  const results = String.raw`(?:(?:standalone|consolidated|audited|unaudited|the|reviewed)(?:\s*[/&,]\s*|\s+))*`
  if (new RegExp(String.raw`^\s*${results}(?:statement of\s+)?${results}financial\s+r\s?esults\b[^\n]*$`, 'im').test(header)) return 'pl'
  if (new RegExp(prefix + '(?:statements? of cash flows?|cash flows? statements?)' + suffix, 'im').test(header)
      && /net cash (?:flows?\s*)?(?:from|generated|provided|used|\(used)[^\n]*(?:\n[^\n]{0,40})?\b(?:operating|investing|financing) activities/i.test(text)) return 'cf'
  return null
}

const MONTH_PATTERN = 'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Sept(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?'
/** Every explicit date in reading order, duplicates kept (one per printed column). */
function dateTokens(text: string) {
  const found: { index: number; date: string }[] = []
  const monthNumber = (name: string) => Object.entries(MONTHS).find(([key]) => key.startsWith(name.toLowerCase().slice(0, 3)))?.[1] ?? 0
  const record = (index: number, day: number, month: number, year: number) => {
    const candidate = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
    const d = new Date(candidate + 'T00:00:00Z')
    if (d.getUTCDate() === day && d.getUTCMonth() + 1 === month && d.getUTCFullYear() === year) found.push({ index, date: candidate })
  }
  for (const m of text.matchAll(new RegExp(String.raw`\b([0-3]?\d)(?:st|nd|rd|th)?[\s-]+(${MONTH_PATTERN})\.?[\s,-]+(20\d{2})\b`, 'gi'))) record(m.index!, +m[1], monthNumber(m[2]), +m[3])
  for (const m of text.matchAll(new RegExp(String.raw`\b(${MONTH_PATTERN})\.?\s+([0-3]?\d)(?:st|nd|rd|th)?[\s,]+(20\d{2})\b`, 'gi'))) record(m.index!, +m[2], monthNumber(m[1]), +m[3])
  for (const m of text.matchAll(/\b(20\d{2})-(\d{2})-(\d{2})\b/g)) record(m.index!, +m[3], +m[2], +m[1])
  // "31.03.2024"; scans may read the second dot as a comma ("31.03,2024").
  for (const m of text.matchAll(/\b([0-3]?\d)[./-]([01]?\d)[./,-](20\d{2})\b/g)) record(m.index!, +m[1], +m[2], +m[3])
  return found.sort((a, b) => a.index - b.index).map(f => f.date)
}

/** Column dates printed on two lines, day and month over the year: "30th September   31st March   31st March"
 * then "2026   2026   2025" (a Notes line may sit between). Each column's date in printed order; [] when none. */
function stackedDates(text: string): string[] {
  const lines = text.split('\n')
  const dayMonth = new RegExp(String.raw`\b([0-3]?\d)(?:st|nd|rd|th)?\s+(${MONTH_PATTERN})\b|\b(${MONTH_PATTERN})\s+([0-3]?\d)(?:st|nd|rd|th)?\b`, 'gi')
  for (const [i, line] of lines.entries()) {
    const heads = [...line.matchAll(dayMonth)]
    if (heads.length < 2 || /\b20\d{2}\b/.test(line)) continue
    const years = lines.slice(i + 1, i + 3).map(l => [...l.matchAll(/\b20\d{2}\b/g)].map(m => m[0])).find(y => y.length === heads.length)
    if (!years) continue
    const dates = heads.map((h, k) => {
      const day = +(h[1] ?? h[4]), month = Object.keys(MONTHS).findIndex(m => m.startsWith((h[2] ?? h[3]).toLowerCase().slice(0, 3))) + 1
      const iso = `${years[k]}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
      return new Date(iso + 'T00:00:00Z').getUTCDate() === day ? iso : ''
    })
    if (dates.every(Boolean)) return dates
  }
  return []
}

/** An offer document's restated statements print a part-year (stub) column and then three or more financial years:
 * the longest run of three or more dates in printed order, each a year before the one before it (same day and month).
 * Null when there is none (an annual report's two years, a results filing's quarters). */
function annualRun(tokens: string[]): { dates: string[]; end: number } | null {
  let best: { dates: string[]; end: number } | null = null
  for (let i = 0; i < tokens.length; i++) {
    let j = i + 1
    while (j < tokens.length && tokens[j].slice(4) === tokens[i].slice(4) && +tokens[j - 1].slice(0, 4) - +tokens[j].slice(0, 4) === 1) j++
    if (j - i >= 3 && (!best || j - i > best.dates.length)) best = { dates: tokens.slice(i, j), end: j }
  }
  return best
}

/** Annual column dates in printed order. Results filings put the two full-year
 * columns last; a quarter/nine-month filing without them is reported, not guessed. */
function datesOf(header: string, text: string, fallback: string[], section?: Section): { dates: string[]; quarterOnly?: boolean; extra?: number } {
  // A balance sheet is as at two dates even under a results filing's "quarter and year ended" title.
  if (section !== 'bs' && /\b(?:quarter|three months|3 months|nine months|six months|half[- ]year)\b/i.test(header)) {
    const tokens = dateTokens(header)
    const run = annualRun(tokens)
    if (run) return { dates: run.dates }
    const [a, b] = tokens.slice(-2)
    // Indian companies report April-March years; another year end must be printed as "year ended <month>",
    // so nine-month (December) columns can't pass for a full year.
    const monthName = (iso: string) => Object.keys(MONTHS)[+iso.slice(5, 7) - 1].slice(0, 3)
    const fullYear = (iso: string) => iso.slice(5) === '03-31' || new RegExp(String.raw`(?:year|twelve months)\s+ended\s+(?:on\s+)?(?:\d{1,2}(?:st|nd|rd|th)?\s+)?${monthName(iso)}`, 'i').test(text)
    // Filings print the newest year first: older-then-newer means a header date was misread, so nothing is assumed.
    if (a && b && a.slice(4) === b.slice(4) && +a.slice(0, 4) - +b.slice(0, 4) === 1 && fullYear(a)
        && /\b(?:year|twelve|12 months)\b/i.test(header)) return { dates: [a, b] }
    // Header dates partly unreadable (scans): full-year columns end on the balance sheet's two dates.
    const [c, d] = fallback
    if (c && d && c.slice(4) === d.slice(4) && Math.abs(+c.slice(0, 4) - +d.slice(0, 4)) === 1 && fullYear(c) && /\b(?:year|twelve)\b/i.test(header)) return { dates: [...fallback] }
    if (tokens.length) return { dates: [], quarterOnly: true }
  }
  for (const source of [header, text.slice(0, 2200)]) {
    const exact = [...new Set(dateTokens(source))]
    // Fiscal labels supply column order; their dates use an explicit statement end
    // date, or the balance sheet's explicit dates, never a guessed fiscal calendar.
    const labels = [...source.matchAll(/\b(20\d{2})\s*[-–/]\s*(\d{2}|20\d{2})\b/g)].map(m => {
      const suffix = m[2].length === 2 ? Math.floor(+m[1] / 100) * 100 + +m[2] : +m[2]
      return suffix === +m[1] + 1 ? suffix : null
    }).filter((v): v is number => v != null)
    const uniqueLabels = [...new Set(labels)]
    const exemplar = exact[0] ?? fallback[0]
    if (uniqueLabels.length >= 2 && exemplar) return { dates: uniqueLabels.map(year => `${year}${exemplar.slice(4)}`).slice(0, 2) }
    // A restated balance sheet adds an opening-balance column ("April 1, 2023") after the two years.
    // It must be printed as a column heading, on a line with another date, not in a sentence ("appointed date 1 April 2023").
    const headed = (d: string) => source.split('\n').some(line => { const t = dateTokens(line); return t.includes(d) && t.some(o => o !== d) })
    const run = annualRun(exact)
    if (run) return { dates: run.dates, extra: exact.slice(run.end).filter(d => d < run.dates[run.dates.length - 1] && headed(d)).length }
    const split = annualRun(stackedDates(source))
    if (split) return { dates: split.dates, extra: split.end < stackedDates(source).length ? stackedDates(source).length - split.end : 0 }
    if (exact.length >= 2) return { dates: exact.slice(0, 2), extra: exact.slice(2).filter(d => d < exact[0] && d < exact[1] && headed(d)).length }
    // "As at 31 March" above a "2025   2024" column row.
    const dayMonth = new RegExp(String.raw`\b(?:([0-3]?\d)(?:st|nd|rd|th)?\s+(${MONTH_PATTERN})|(${MONTH_PATTERN})\s+([0-3]?\d)(?:st|nd|rd|th)?)\b(?![\s,.-]*20\d{2})`, 'i').exec(source)
    const columnYears = [...new Set([...source.matchAll(/\b20\d{2}\b/g)].map(m => m[0]))]
    if (source === header && !exact.length && dayMonth && columnYears.length === 2) {
      const day = +(dayMonth[1] ?? dayMonth[4]), month = Object.entries(MONTHS).find(([key]) => key.startsWith((dayMonth[2] ?? dayMonth[3]).toLowerCase().slice(0, 3)))?.[1] ?? 0
      const dates = columnYears.map(year => `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`)
      if (dates.every(d => !Number.isNaN(Date.parse(d)) && new Date(d + 'T00:00:00Z').getUTCDate() === day)) return { dates }
    }
    // "December 31, 2025 and 2024" / a two-column year header use an explicit
    // month/day only. Preserve printed column order and never infer March 31.
    if (exemplar) {
      const years = [...new Set([...source.matchAll(/\b20\d{2}\b/g)].map(m => m[0]))]
      if (years.length === 2) return { dates: years.map(year => `${year}${exemplar.slice(4)}`) }
    }
  }
  return { dates: fallback.length >= 2 ? fallback.slice(0, 2) : [] }
}

/** OCR of some scans prints thousands separators as dots ("140.124" beside "151,670"). A page whose amounts are
 * mostly comma-grouped integers and three-decimal figures, with few one- or two-decimal ones (EPS), means dots. */
function dotThousands(text: string) {
  const count = (re: RegExp) => (text.match(re) ?? []).length
  const three = /(?<![\d.,])(\d{1,3})\.(\d{3})(?![\d.])/g
  const two = count(/(?<![\d.,])\d[\d,]*\.\d{1,2}(?!\d)/g), dots = count(three), commas = count(/(?<![\d.,])\d{1,3}(?:,\d{2,3})+(?![\d.])/g)
  return dots >= 5 && commas >= 3 && dots > 3 * two ? text.replace(three, '$1,$2') : text
}

function tableLines(text: string): string[] {
  const lines = dotThousands(text).split(/\n/).map(s => s.trim()).filter(Boolean)
  const result: string[] = []
  for (let i = 0; i < lines.length; i++) {
    // PDF renderers frequently wrap a label before its two amount columns.
    // Join only a short, nonnumeric label with a values-only following line.
    if (!/\d/.test(lines[i]) && i + 1 < lines.length && new RegExp(`^\\s*${AMOUNT}(?:\\s+${AMOUNT})+\\s*$`).test(lines[i + 1])) result.push(`${lines[i]}   ${lines[++i]}`)
    else result.push(lines[i])
  }
  return result
}

function values(line: string, n: number): { label: string; values: number[]; count: number; raw: string[] } | null {
  // OCR of ruled tables leaves "|", "[" and "]" beside amounts; "1.519.001" uses dots as thousands separators.
  // "11.180," / "1,023,680." in scans: a separator left after the last digit.
  // A row's formula reference ("(1 - 2)", "(6+7)", "(I-II)", "(A+B+C)") is not an amount.
  line = line.replace(/(\d)[,.](?=\s|$)/g, '$1').replace(/\s*\(notes?\s+[\d., -]+\)/gi, '').replace(/\(\s*[A-Za-z0-9]{1,4}(?:\s*[-+]\s*[A-Za-z0-9]{1,4})+\s*\)/g, ' ').replace(/[“”"|[\]{}]/g, ' ').replace(/(?<![\d.])(\d{1,3}(?:\.\d{3}){2,})(?![\d.])/g, m => m.replace(/\./g, ','))
  // An amount never starts inside a word: "F94" is a page reference, not 94.
  const trailing = new RegExp(`(?<![A-Za-z0-9.,])${AMOUNT}(?:\\s+${AMOUNT})*\\s*$`).exec(line)
  if (!trailing || trailing.index === 0) return null
  // A scan may lose the opening bracket of a negative amount: "41,486)   (40,619)" is two negatives. On a row
  // with no bracketed amount, a lone ")" is a table rule read as text ("689,459)   646,015" is positive).
  const raw = trailing[0].trim().split(/\s+/), bracketed = raw.some(t => /^\(.*\)$/.test(t))
  const tokens = raw.map(t => /^\d[\d,]*(?:\.\d+)?\)$/.test(t) ? bracketed ? `(${t}` : t.slice(0, -1) : t)
  if (tokens.length < n) return null
  const nums = tokens.slice(-n).map(number)
  if (nums.some(v => !Number.isFinite(v))) return null
  return { label: normalize(cleanLabel(line.slice(0, trailing.index))), values: nums, count: tokens.length, raw: tokens.slice(-n) }
}

function companyName(pages: string[], filename: string) {
  // The auditor's report is addressed to the company: "To the Members of X Limited" (statements) or "To the Board of
  // Directors of X Limited" (results filings). The addressee printed most often is the company.
  const addressees = new Map<string, number>()
  for (const m of pages.join('\n').replace(/[ \t]+/g, ' ').matchAll(/(?:^|\n)\s*to (?:the )?(?:members|board of directors|shareholders) of\s+(?:the )?([A-Z][^\n,;:“”"]{1,80}?\b(?:Limited|LIMITED|Ltd\.?|LTD\.?))/gi))
    if (!/\s(?:by|of the|for|and the)\s/i.test(m[1])) addressees.set(m[1].trim(), (addressees.get(m[1].trim()) ?? 0) + 1)
  const addressed = [...addressees].sort((a, b) => b[1] - a[1])[0]?.[0]
  if (addressed) return addressed
  // The company's name heads its statement pages, so it is the "... Limited" line printed most often at the top
  // of pages (the whole of the first pages). Audit firms (LLP, "& Co", chartered accountants), exchanges and
  // registrars are excluded by their form, not by name; the first one seen wins a tie.
  const seen = new Map<string, { name: string; n: number; first: number }>()
  pages.forEach((page, i) => page.split(/\n/).slice(0, i < 4 ? undefined : 8).forEach(raw => {
    // "Sun Pharmaceutical Industries Limited | Annual Report 2024-25" keeps only the name.
    const line = raw.replace(/[ \t]+/g, ' ').trim().replace(/^\d+\s+/, '').replace(/^(?:to the members of|for(?: and on behalf of)?)\s+/i, '')
      .replace(/^(.{3,100}?\b(?:limited|ltd\.?))\s*[|·–,]\s.*$/i, '$1')
    if (line.length <= 4 || line.length >= 100 || line.split(' ').length > 8 || !/^[A-Z(]/.test(line) || line.includes(',') || (line.match(/\blimited\b/gi) ?? []).length > 1 || !/\b(?:limited|ltd\.?|inc\.?|corporation|plc)\s*$/i.test(line)
        || /^\d+[.)]|[“”"’:;]|\bllp\b|&\s*co\b|chartered|subsidiar|associate|stock exchange|bse limited|exchange plaza|depository|registrar|on behalf of|\b(?:of|on|our|the) (?:report|standalone|consolidated)\b/i.test(line)) return
    const key = line.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(), entry = seen.get(key)
    if (entry) entry.n++
    else seen.set(key, { name: line, n: 1, first: seen.size })
  }))
  const best = [...seen.values()].sort((a, b) => b.n - a.n || a.first - b.first)[0]
  // "THE FEDERAL BANK LIMITED" reads as "The Federal Bank Limited".
  if (best) return best.name
  return filename.replace(/\.pdf$/i, '').replace(/[-_]+/g, ' ').replace(/\b(?:consolidated|standalone|financial statements?|annual report|FY\s*20\d{2}\s*\d{2})\b/gi, '').replace(/\s+/g, ' ').trim()
}

/** Resolve an omitted paid-dividend row only when the complete, identified
 * financing section is independently itemised and reconciles exactly. This is
 * a calculated cash-flow classification, not a direct dividend disclosure. */
function reconcileDividends(draft: FinancialDraft, p: Candidate) {
  if (p.dates.length !== draft.dates.length || p.dates.some(d => !draft.dates.includes(d))) return
  if (p.lines.some(line => /\bdividends?\b.*\b(?:paid|payment)\b|\bpayment\b.*\bdividends?\b/i.test(line))) return
  const start = p.lines.findIndex(line => /^(?:c )?cash flows? (?:from |used in )?financing activities$/.test(normalize(line)))
  if (start < 0) return
  const parts: { line: string; amounts: number[] }[] = []
  let net: { line: string; amounts: number[] } | null = null
  // A strict allowlist intentionally leaves unfamiliar/netted payment categories
  // unresolved. In particular, "Other payments" could conceal a dividend.
  const known = /^(?:payments? of lease liabilities|payments? of deferred payment liabilities|(?:proceeds from|repayments? of) borrowings(?: non current(?: including current maturities)?)?|borrowings current net|finance costs paid|interest paid)$/
  for (const line of p.lines.slice(start + 1)) {
    const found = values(line, p.dates.length)
    if (!found) return // incomplete/wrapped or unrecognised row: do not infer
    if (/^net cash.*financing activities(?: c)?$/.test(found.label)) { net = { line, amounts: found.values }; break }
    if (!known.test(found.label)) return
    parts.push({ line, amounts: found.values })
  }
  // "Net cash flow from financing activities  -  -" with no rows at all: nothing was paid.
  if (!net || (parts.length < 2 && !(parts.length === 0 && net.amounts.every(a => a === 0)))) return
  const resolved: string[] = []
  p.dates.forEach((date, column) => {
    const row = draft.rows[draft.dates.indexOf(date)]
    if (row.dividend != null || row.cfo == null || row.cfi == null || row.cff == null) return
    const total = parts.reduce((sum, part) => sum + part.amounts[column], 0)
    if (Math.abs(total - net.amounts[column]) > 1e-6 || Math.abs(row.cff - net.amounts[column]) > 1e-6) return
    row.dividend = 0
    resolved.push(date)
    ;(draft.evidence.dividend ??= []).push({ page: p.page,
      quote: `Calculated for ${date}: no separate cash dividend payment in the fully itemised financing section. Components (${parts.map(part => `${part.line}`).join('; ')}) sum exactly to the reported total: ${net.line}.` })
  })
  if (resolved.length) {
    draft.inferred ??= {}
    draft.inferred.dividend = { method: 'Calculated from fully itemised, exactly reconciled financing cash flows; not a direct dividend disclosure.', pages: [p.page], dates: resolved.sort() }
  }
}

/** Line items a statement may legitimately omit, and the words that show it printed them.
 * If the statement never mentions one, it has none: record 0 and say so. */
const OMITTABLE = [
  ['other_income', 'pl', /\bother income\b/, 'other income'],
  ['dep', 'pl', /depreciation|amorti[sz]/, 'depreciation or amortisation'],
  ['interest', 'pl', /\bfinance (?:costs?|charges?|expenses?)\b|\binterest\b|\bborrowing costs?\b/, 'finance cost or interest'],
  ['borrowings', 'bs', /borrow|loan|debt|debenture|lease liabilit|deferred payment|deposits/, 'borrowings, loans, debt or lease liabilities'],
  ['cwip', 'bs', /capital work|work in progress/, 'capital work-in-progress'],
  ['investments', 'bs', /\binvestments?\b/, 'investments'],
  ['receivables', 'bs', /receivable|debtors/, 'trade receivables'],
  ['inventory', 'bs', /inventor/, 'inventories'],
  ['cash', 'bs', /\bcash\b|bank balances?/, 'cash or bank balances'],
  ['dividend', 'cf', /\bdividends?\b/, 'dividend payment'],
] as const

function notPrinted(draft: FinancialDraft, primary: Candidate[]) {
  for (const [field, section, mention, what] of OMITTABLE) {
    const pages = primary.filter(p => p.section === section)
    if (!pages.length || draft.evidence[field] || pages.some(p => mention.test(normalize(p.text)))) continue
    // Only a statement that was actually read: its core lines were found on these pages.
    const core = { pl: ['revenue', 'pat'], bs: ['total_assets', 'share_cap'], cf: ['cff'] }[section]
    if (!core.every(k => draft.rows.every(r => r[k] != null) && draft.evidence[k]?.some(e => pages.some(p => p.page === e.page)))) continue
    // A cash flow summary with only the three net totals says nothing about what it left out.
    if (section === 'cf' && !pages.some(p => p.lines.some(l => /^(?:[a-c] )?cash flows? (?:from |used in )?financing activities$/.test(normalize(l))))) continue
    draft.rows.forEach(r => { r[field] ??= 0 })
    draft.evidence[field] = [{ page: pages[0].page, quote: `No ${what} line anywhere in the ${{ pl: 'profit and loss statement', bs: 'balance sheet', cf: 'cash flow statement' }[section]} (p. ${[...new Set(pages.map(p => p.page))].join(', ')}), so recorded as 0.` }]
    ;(draft.notPrinted ??= []).push(field)
  }
}

// Doubtful and credit-impaired parts are offset by an allowance line, so they are never added.
const SPLIT = /^(?:(?:un)?billed|(?:un)?secured(?: considered good)?|(?:un)?quoted|considered good)$/
const HEADED: Record<string, string> = { 'trade receivables': 'receivables', 'receivables': 'receivables', 'borrowings': 'borrowings', 'investments': 'investments' }

/** Candidate figures, in report units, with a source quotation for every filled field. */
export function draftFinancials(pages: string[], filename: string): FinancialDraft {
  const pageBasisOf = (text: string): ReportingBasis | null => {
    const top = text.slice(0, 1400).replace(/[ \t]+/g, ' ')
    // "Balance Sheet   CONSOLIDATED" (results filings print the basis beside the title; OCR may misspell it)
    return /\bconsolidated\s+(?:(?:audited|unaudited)\s+)?(?:balance|statements?|income|cash|profit|financial|assets|summari)|^\s*balance sheet\s+[^\n]{0,12}\bcons\w{2,6}dated\b/im.test(top) ? 'consolidated'
      : /\b(?:standalone|separate)\s+(?:(?:audited|unaudited)\s+)?(?:balance|statements?|income|cash|profit|financial|assets|summari)|^\s*balance sheet\s+[^\n]{0,12}\bstandalone\b/im.test(top) ? 'standalone' : null
  }
  const draft: FinancialDraft = { name: companyName(pages, filename), basis: null, unit: null, dates: [], faceValue: null, rows: [], evidence: {}, warnings: [] }
  const all = pages.join('\n')
  const face = all.match(/face value(?: of)?\s*(?:of\s*)?(?:Rs\.?|INR|₹|`|[KHCf])?\s*(\d+(?:\.\d+)?)\s*(?:each|per|\/|-)/i)
    ?? all.match(/equity shares? of\s*(?:Rs\.?|INR|₹|`|[KHCf])\s*(\d+(?:\.\d+)?)\s*each/i)
  if (face && +face[1] > 0 && +face[1] <= 1000) draft.faceValue = +face[1]

  // Every page with a primary-statement heading and its rows, before choosing one reporting basis.
  const found: { section: Section; index: number; text: string; basis: ReportingBasis | null; continued: boolean; rows: number }[] = []
  // A form feed splits a sheet printed as two pages side by side (demo-documents spreadGutter): each half has its own heading.
  for (const [i, text] of pages.flatMap((page, i) => page.split('\f').map(text => [i, text] as const))) {
    let section = statement(text)
    if (!section) continue
    const normalized = normalize(text)
    // A results filing heads every page "Financial Results"; the page holding the balance sheet is one.
    if (section === 'pl' && /total assets/.test(normalized) && /equity and liabilities|liabilities and equity/.test(normalized)
        && !/revenue from operations|total income|profit before tax/.test(normalized)) section = 'bs'
    // A heading alone is insufficient: primary rows must be present (a cover letter or audit report names the statements too).
    const rows = tableLines(text).filter(line => values(line, 2)).length
    if (!rows) continue
    // (Financial-company sheets close each side with a bare "Total" under an "ASSETS" or "LIABILITIES AND EQUITY" heading.)
    if (section === 'bs' && !(/^\s*(?:assets|(?:equity and )?liabilities(?: and equity)?)\s*$/im.test(text) && /^\s*total\s+[(\d]/im.test(text)) && !/total assets|total (?:equity (?:and )?liabilities|liabilities and (?:equity|shareholders))|capital and liabilities|total equity liabilities/.test(normalized)) continue
    if (section === 'pl' && !/revenue from operations|net sales|interest earned|income from operations|total income|(?:profit|loss|income).*tax/.test(normalized)) continue
    found.push({ section, index: i, text, basis: pageBasisOf(text), continued: /\b(?:continued|cont[’']?d)\b/i.test(text.slice(0, 500)), rows })
  }
  // Banks and NBFCs are modelled standalone; otherwise prefer the group (consolidated) view.
  const lender = found.some(f => /interest earned|interest expended/i.test(f.text) || (f.section === 'bs' && /\bdeposits\b/i.test(f.text) && /\badvances\b/i.test(f.text))
    || (f.section === 'bs' && /\bdebt securities\b/i.test(f.text) && /\bloans\b/i.test(f.text)))
  const title = pages.slice(0, 2).join('\n').match(/^\s*(consolidated|standalone)\s+financial\s+statements\s*$/im)?.[1]?.toLowerCase() as ReportingBasis | undefined
  // Statement pages without a basis word: the basis the document names most often ("Notes to the Standalone Financial Statements").
  const count = (word: string) => (all.match(new RegExp(String.raw`\b${word}\s+(?:financial|balance|statement)`, 'gi')) ?? []).length
  const mentioned: ReportingBasis | null = count('consolidated') > count('standalone') ? 'consolidated' : count('standalone') > count('consolidated') ? 'standalone' : null
  // Standalone statements come first and often carry no basis word; consolidated ones are always labelled.
  // So when only "consolidated" is printed, unlabelled statement pages before the first of them are standalone.
  const firstConsolidated = found.find(f => f.basis === 'consolidated')
  if (firstConsolidated && !found.some(f => f.basis === 'standalone'))
    for (const f of found) if (!f.basis && f.index < firstConsolidated.index) f.basis = 'standalone'
  const withPL = new Set(found.filter(f => f.section === 'pl' && f.basis).map(f => f.basis!))
  // Both bases printed: the one with more of the three statements (a results filing may omit one basis's
  // balance sheet); when equal, consolidated, or standalone for a bank or NBFC.
  const statementsOf = (basis: ReportingBasis) => new Set(found.filter(f => f.basis === basis).map(f => f.section)).size
  const preferred: ReportingBasis = lender ? 'standalone' : 'consolidated', other: ReportingBasis = lender ? 'consolidated' : 'standalone'
  draft.basis = title && found.some(f => f.basis === title) ? title
    : withPL.size > 1 ? (!lender && statementsOf(other) > statementsOf(preferred) ? other : preferred) : withPL.size ? [...withPL][0]
    : found.find(f => f.basis)?.basis ?? mentioned
  if (withPL.size > 1) draft.warnings.push(`This PDF contains both standalone and consolidated statements; the ${draft.basis} figures are used${draft.basis !== preferred ? ' because only they include all three statements' : lender ? ' because banks and NBFCs are modelled standalone' : ''}. Upload a separate copy to model the other basis.`)
  const primary: Candidate[] = []
  const eligible = found.filter(f => !(draft.basis && f.basis && f.basis !== draft.basis))
  // Runs of one statement: a page continues the run before it when marked "(continued)" or next to it
  // (its heading repeated, or the other half of a two-page sheet).
  const runs: (typeof found)[] = []
  for (const f of eligible) {
    const run = runs[runs.length - 1], last = run?.[run.length - 1]
    if (last?.section === f.section && (f.continued || f.index - last.index <= 1)) run.push(f)
    else runs.push([f])
  }
  // Each statement is its strongest run (a results filing also heads segment and note pages "Financial
  // Results"): a fresh heading, on this basis, with the most amount rows; the first wins a tie.
  const score = (run: typeof found) => (run[0].continued ? 0 : 2e6) + (run.some(f => f.basis === draft.basis) ? 1e6 : 0) + run.reduce((n, f) => n + f.rows, 0)
  const lead = new Map<Section, typeof found>()
  for (const run of runs) if (run.reduce((n, f) => n + f.rows, 0) >= 3 && (!lead.has(run[0].section) || score(run) > score(lead.get(run[0].section)!))) lead.set(run[0].section, run)
  for (const f of runs.filter(run => lead.get(run[0].section) === run).flat()) {
    const lines = tableLines(f.text)
    // Currency, scale and column dates belong to the statement header, above the first amount row.
    const firstAmount = lines.findIndex(line => {
      const parsed = values(line, 2)
      return parsed && /^(?:property|capital|investments?|trade|accounts|inventor|cash|total|equity|share|other equity|reserves|borrowings|revenue|sales|net sales|gross revenue|income|interest|other income|finance|depreciation|profit|loss|net cash|deposits|advances|loans)\b/.test(parsed.label)
    })
    const header = lines.slice(0, firstAmount < 0 ? 20 : firstAmount).join('\n').slice(0, 1800)
    primary.push({ section: f.section, page: f.index + 1, text: f.text, lines, dates: [], header, basis: f.basis })
  }
  const bs = primary.find(p => p.section === 'bs')
  const fallback = bs ? datesOf(bs.header, bs.text, [], 'bs').dates : []
  for (const p of primary) Object.assign(p, datesOf(p.header, p.text, fallback, p.section))
  const basisDates = fallback.length >= 2 ? fallback : primary.find(p => p.dates.length >= 2)?.dates ?? []
  draft.dates = [...basisDates].sort()
  // The model takes full financial years: two dates a year apart on the same day (a half-year balance sheet
  // "as at 30 September / 31 March" is not two years).
  if (draft.dates.length >= 2 && draft.dates.slice(1).some((d, i) => !(draft.dates[i].slice(5, 7) === d.slice(5, 7) && +d.slice(0, 4) - +draft.dates[i].slice(0, 4) === 1)))
    draft.unsupportedReason ??= 'These statements do not cover two full financial years (the columns are not a year apart). Upload the annual report or the year-end results to build a model.'
  draft.rows = draft.dates.map(() => Object.fromEntries(FINANCIAL_FIELDS.map(k => [k, null])))
  // Stop at the first financial amount row so narrative notes mentioning USD
  // or a 'billion customers' do not misclassify an otherwise INR statement.
  const headers = primary.map(p => p.header)
  // A currency word, or a symbol beside a unit ("$ in millions"); a lone symbol is often scan noise.
  const foreign = headers.some(header => /\b(?:USD|EUR|GBP|euros?|pounds? sterling|sterling|(?:U\.?S\.?|US) dollars?)\b|[$€£]\s*(?:in\s+)?(?:mn|millions?|thousands?|billions?|'000)\b|\bin\s+[$€£]/i.test(header))
  if (foreign) draft.unsupportedReason = 'These statements use a foreign currency. The financial model currently uses Indian rupees. Keep this PDF as a reference, or upload an export converted to INR with its units clearly stated.'
  if (!draft.unsupportedReason && !draft.dates.length && primary.some(p => p.quarterOnly) && !primary.some(p => p.dates.length >= 2))
    draft.unsupportedReason = 'This results filing covers a quarter or part of the year, without two full-year columns. Upload the year-end (fourth quarter) results or the annual report to build a model.'
  if (draft.unsupportedReason) draft.warnings.push(draft.unsupportedReason)
  const units = headers.map(first => {
    // Abbreviations only beside a currency ("Rs mn", "in cr"): a bare "mn" in a scan is often noise.
    return /\bcrore|(?:rs\.?|₹|inr|\bin)\s*cr\b/i.test(first) ? 'crore' : /\bbillions?\b/i.test(first) ? 'billion'
      : /\b(?:thousands?|000s)\b|['’]000\b/i.test(first) ? 'thousand' : /\bmill?ions?\b|(?:rs\.?|₹|inr|\bin)\s*mn\b/i.test(first) ? 'million'
      : /\blakh|\blacs?\b/i.test(first) ? 'lakh' : /\b(?:in rupees|amounts? in rs|amounts? in ₹)\b/i.test(first) ? 'rupees' : null
  }).filter((u): u is FinancialUnit => u != null)
  draft.unit = !draft.unsupportedReason && new Set(units).size === 1 ? units[0] : null
  if (new Set(units).size > 1) draft.warnings.push('The primary statements use different units. Review and normalise the values before creating the model.')
  if (draft.dates.length < 2) { if (!draft.unsupportedReason) draft.warnings.push('Two annual reporting dates could not be identified. Enter them before reviewing the figures.'); return draft }
  if (!draft.unit) draft.warnings.push('The amount unit could not be identified. Choose the unit printed on the statements.')
  const add = (key: string, p: Candidate, line: string, amounts: number[], sum = false) => {
    if (p.dates.length !== amounts.length || p.dates.some(d => !draft.dates.includes(d))) return
    if (!sum && draft.evidence[key]?.length) return
    p.dates.forEach((date, i) => {
      const row = draft.rows[draft.dates.indexOf(date)]
      // A company's profit before tax, profit or balance sheet total is never exactly nil: a dash there is an unread cell.
      row[key] = sum ? Math.round(((row[key] ?? 0) + amounts[i]) * 1e6) / 1e6 : amounts[i] === 0 && /^(?:pbt|pat|total_assets|total_liab)$/.test(key) ? null : amounts[i]
    })
    ;(draft.evidence[key] ??= []).push({ page: p.page, quote: line.replace(/[ \t]+/g, ' ').trim() })
  }
  // Ranked profit-and-loss matches: the most specific reported line wins, whatever its order.
  const ranked: Record<string, { rank: number; p: Candidate; line: string; values: number[] }> = {}
  const offer = (key: string, rank: number, p: Candidate, line: string, amounts: number[]) => {
    if (!ranked[key] || rank < ranked[key].rank) ranked[key] = { rank, p, line, values: amounts }
  }
  const revenueParts: { p: Candidate; line: string; values: number[] }[] = []
  let cashFlowPBT: { p: Candidate; line: string; values: number[] } | undefined
  const unreadable = new Set<string>() // labels of rows whose amounts could not be placed
  let convertible: { p: Candidate; line: string; values: number[] } | undefined
  const bareTotals: Partial<Record<'total_assets' | 'total_liab', { p: Candidate; line: string; values: number[] }>> = {}
  const TAX = /^(?:total )?(?:income )?tax(?:es)? expenses?(?: credit| benefit| income)?(?: net)?$|^provision for (?:income )?tax(?:ation)?$/
  for (const p of primary) {
    let inTax = false, beforeOtherComprehensive = true, bankTotals = 0, heading = ''
    let side: 'total_assets' | 'total_liab' | null = null // which half of a balance sheet a bare "Total" closes
    // Columns per row on this page (results filings print quarters before the years). On such a page a row with
    // fewer amounts lost cells in the scan, and one with more (beyond an item number) had an amount split by a gap, so which amount is which year is unknown: it stays blank.
    const counts = p.lines.map(line => values(line, 1)?.count).filter((c): c is number => c != null && c >= 2)
    const columns = counts.length ? +Object.entries(counts.reduce<Record<number, number>>((m, c) => ({ ...m, [c]: (m[c] ?? 0) + 1 }), {})).sort((a, b) => b[1] - a[1])[0][0] : 0
    // Extra (opening-balance) columns are dropped only when the rows really carry them.
    const extra = p.extra && columns >= draft.dates.length + p.extra ? p.extra : 0
    // (An offer document's stub period isn't a results filing's quarter: its rows print every column.)
    const periodic = draft.dates.length === 2 && /\b(?:quarter|three months|3 months|nine months|six months|half[- ]year)\b/i.test(p.header)
    const amounts = p.lines.flatMap(line => values(line, 1)?.raw ? values(line, values(line, 1)!.count)!.raw : []).filter(t => /\d/.test(t) && !/^\d{1,2}$/.test(t)) // note numbers aside
    const decimals = amounts.length >= 10 && amounts.filter(t => /\.\d{2}\)?$/.test(t)).length >= amounts.length * .8
    for (const line of p.lines) {
      const label = normalize(cleanLabel(line))
      if (p.section === 'pl' && TAX.test(label)) inTax = true
      if (p.section === 'pl' && /^(?:net )?(?:profit|loss)|^other comprehensive/.test(label)) inTax = false
      if (p.section === 'pl' && /^other comprehensive|^net profit.*attributable|^total comprehensive|^profit.*attributable to/.test(label)) beforeOtherComprehensive = false
      const v = values(line, draft.dates.length + extra)
      if (!v) {
        heading = label
        if (/^assets$/.test(label)) side = 'total_assets'
        else if (/^(?:equity and liabilities|liabilities and equity|capital and liabilities)$/.test(label)) side = 'total_liab'
        continue
      }
      v.values = v.values.slice(0, draft.dates.length)
      const skip = () => { unreadable.add(v.label); return true }
      if (periodic && columns >= 4 && (v.count < columns || (v.count > columns && !values(line, v.count)!.raw.slice(0, v.count - columns).every(t => /^\d{1,2}$/.test(t)))) && skip()) continue
      // On a page printed to two decimals, a long bare integer ("562485" for 5,624.85) lost its decimal point in the scan.
      if (decimals && v.raw.some(t => /^\(?\d{4,}\)?$/.test(t)) && skip()) continue
      // With a Note column, a row whose only amount sits beside its note number ("Capital work-in-progress   4   120")
      // left one year blank: on a page of decimal amounts the bare 1-2 digit figure is the note, not a year.
      if (decimals && v.count === draft.dates.length + extra && /^\d{1,2}$/.test(v.raw[0]) && /\bnotes?\b|\bschedule\b/i.test(p.header) && skip()) continue
      const l = v.label
      if (p.section === 'pl' && beforeOtherComprehensive) {
        if (/^(?:total )?revenue from operations(?: net)?$|^net revenue from operations$/.test(l)) offer('revenue', 1, p, line, v.values)
        else if (/^(?:income from operations|net sales(?: income from operations)?|sales|revenue|revenue from contracts with customers|total revenue|interest earned)$/.test(l)) offer('revenue', 2, p, line, v.values)
        else if (/^(?:gross )?(?:revenue from )?(?:sale of (?:products|goods|services)(?: and services)?|other operating (?:revenues?|income))$/.test(l)) revenueParts.push({ p, line, values: v.values })
        else if (/^other income$/.test(l)) add('other_income', p, line, v.values)
        else if (/^depreciation(?: (?:and )?(?:depletion|amorti[sz]ation)(?: and impairment)?)?(?: expenses?)?$/.test(l)) add('dep', p, line, v.values)
        else if (/^(?:finance costs?|financial costs?|interest expenses?|interest and finance charges|interest expended|borrowing costs)$/.test(l)) add('interest', p, line, v.values)
        else if (/^(?:net )?(?:profit|loss|income)(?: loss| profit)?(?: from (?:ordinary activities|continuing operations))? before (?:tax(?:es| expense)?|income tax)(?: from continuing operations)?$/.test(l)) offer('pbt', 1, p, line, v.values)
        else if (/^(?:profit|loss)(?: loss| profit)? before .*tax$/.test(l) && !/exceptional/.test(l)) offer('pbt', 2, p, line, v.values)
        else if (/^(?:profit|loss)(?: loss| profit)? before exceptional.*tax$/.test(l)) offer('pbt', 3, p, line, v.values)
        else if (TAX.test(l)) offer('tax', /^total/.test(l) ? 1 : 2, p, line, v.values)
        else if (inTax && /^(?:current tax(?:es)?|deferred tax(?:es)?(?: charge| credit)?(?: credit)?|tax (?:relating to|for|in respect of) (?:earlier|prior) years?|tax adjustments? (?:for|of|relating to) (?:earlier|prior) years?|(?:excess )?(?:short )?tax provision for earlier years)(?: net)?$/.test(l)) add('tax_parts', p, line, v.values, true)
        else if (/^(?:net )?(?:profit|loss)(?: loss| profit)? for the (?:year|period)(?: (?:year|period))?(?: before (?:non controlling|minority) interests?)?$/.test(l)) offer('pat', 1, p, line, v.values)
        else if (/^(?:net )?(?:profit|loss)(?: loss| profit)? (?:after tax(?:es)?|from ordinary activities after tax)$/.test(l)) offer('pat', 2, p, line, v.values)
        else if (/^(?:net )?(?:profit|loss)(?: loss| profit)? for the (?:year|period)(?: (?:year|period))? from continuing operations$/.test(l)) offer('pat', 3, p, line, v.values)
        else if (/^(?:net )?(?:profit|loss)(?: loss| profit)? for the (?:year|period)(?: (?:year|period))? from discontinued operations$/.test(l)) offer('pat_discontinued', 1, p, line, v.values)
      } else if (p.section === 'bs') {
        if (/^(?:equity share capital|share capital|paid up equity share capital|capital)$/.test(l)) add('share_cap', p, line, v.values)
        else if (/^other equity$|^reserves(?: (?:and )?surplus)?$/.test(l)) add('reserves', p, line, v.values)
        // Before listing, preference shares that must convert into equity shares sit in equity on their own line.
        else if (/^instruments entirely equity in nature$/.test(l)) convertible ??= { p, line, values: v.values }
        else if (/^(?:borrowings(?: other than debt securities)?|debt securities|deposits|subordinated (?:liabilities|debts?)|lease liabilit(?:y|ies)|deferred payment liabilities)(?: non current| current)?$/.test(l) && (lender || side !== 'total_assets' || !/^deposits/.test(l))) add('borrowings', p, line, v.values, true)
        else if (/^(?:property plant and equipment|right of use assets?|spectrum|other intangible assets|intangible assets|goodwill|fixed assets)$/.test(l)) add('net_block', p, line, v.values, true)
        else if (/^(?:capital work in progress|spectrum under development|other intangible assets under development|intangible assets under development)$/.test(l)) add('cwip', p, line, v.values, true)
        else if (/^(?:other )?investments?(?: in (?:subsidiaries|associates|joint ventures).*| accounted for using the equity method)?$/.test(l)) add('investments', p, line, v.values, true)
        else if (/^(?:trade receivables|accounts receivable)$/.test(l)) add('receivables', p, line, v.values, true)
        // A line printed as a heading over its standard sub-splits ("Trade receivables" / "Billed", "Unbilled";
        // "Borrowings" / "Secured", "Unsecured"; "Investments" / "Quoted", "Unquoted"): the parts add up to it.
        else if (SPLIT.test(l) && HEADED[heading]) add(HEADED[heading], p, line, v.values, true)
        else if (/^inventor(?:y|ies)$/.test(l)) add('inventory', p, line, v.values)
        else if (/^(?:cash and cash equivalents|cash bank balances|cash and bank balances|other bank balances|other balances with banks|bank balances other than cash and cash equivalents(?: above)?|cash and balances with (?:the )?reserve bank of india|balances with banks and money at call and short notice)$/.test(l)) add('cash', p, line, v.values, true)
        else if (/^total assets$/.test(l)) add('total_assets', p, line, v.values)
        else if (/^total (?:equity (?:and )?liabilities|liabilities and (?:equity|shareholders equity|stockholders equity))$/.test(l)) add('total_liab', p, line, v.values)
        // A bare "Total" closes the side under its heading; banks print capital and liabilities first, then assets.
        else if (l === 'total' && side) bareTotals[side] = { p, line, values: v.values } // the last one closes the side; earlier ones are subtotals
        else if (l === 'total' && lender) add(bankTotals++ === 0 ? 'total_liab' : 'total_assets', p, line, v.values)
      } else if (p.section === 'cf') {
        if (/^(?:net )?profit before (?:tax(?:es|ation)?|income tax)$/.test(l)) cashFlowPBT ??= { p, line, values: v.values }
        else if (/^net cash.*operating activities(?: a)?$/.test(l)) add('cfo', p, line, v.values)
        else if (/^net cash.*investing activities(?: b)?$/.test(l)) add('cfi', p, line, v.values)
        else if (/^net cash.*financing activities(?: c)?$/.test(l)) add('cff', p, line, v.values)
        else if (/^(?:(?:equity |interim |final )?dividends? paid(?: (?:to|on|including|for|during) .*)?|payments? of dividends?(?: .*)?)$/.test(l)) add('dividend', p, line, v.values.map(Math.abs), true)
      }
    }
  }
  // A total made of parts ("Investments" non-current + current) is incomplete when one part was unreadable.
  for (const key of ['borrowings', 'net_block', 'cwip', 'investments', 'receivables', 'cash', 'dividend']) {
    if (!draft.evidence[key] || !draft.evidence[key].some(e => unreadable.has(values(e.quote, 1)?.label ?? ''))) continue
    draft.rows.forEach(r => { r[key] = null })
    delete draft.evidence[key]
  }
  if (convertible && draft.evidence.reserves) {
    add('reserves', convertible.p, convertible.line, convertible.values, true)
    draft.warnings.push('Other equity includes instruments entirely equity in nature (preference shares that convert into equity shares at listing). Review the source rows.')
  }
  // A bare "Total" stands in for a side's grand total only when no labelled one was printed.
  for (const [key, total] of Object.entries(bareTotals)) if (total && !draft.evidence[key]) add(key, total.p, total.line, total.values)
  // Without a single total, profit for the year is continuing plus discontinued operations.
  const discontinued = ranked.pat_discontinued
  delete ranked.pat_discontinued
  for (const [key, best] of Object.entries(ranked)) add(key, best.p, best.line, best.values)
  if (ranked.pat?.rank === 3 && discontinued) add('pat', discontinued.p, discontinued.line, discontinued.values, true)
  // Revenue reported only as its components (sale of products, services, other operating revenue).
  // Other operating revenue alone is not revenue: the sales line itself was not read.
  const lostRevenue = [...unreadable].some(l => /revenue|sales?\b|income from operations|operating (?:revenue|income)/.test(l))
  if (!draft.evidence.revenue && !lostRevenue && revenueParts.some(part => /\bsale/i.test(part.line))) for (const part of revenueParts) add('revenue', part.p, part.line, part.values, true)
  if (!draft.evidence.tax && draft.evidence.tax_parts && ![...unreadable].some(l => /\btax/.test(l))) { draft.evidence.tax = draft.evidence.tax_parts; draft.rows.forEach(r => { r.tax = r.tax_parts ?? null }) }
  // A profit and loss account without a profit-before-tax line (banks' Form B keeps tax inside provisions): the
  // indirect cash flow statement opens with it, and tax is then profit before tax less profit for the year.
  if (!draft.evidence.pbt && cashFlowPBT && draft.evidence.pat) {
    add('pbt', cashFlowPBT.p, cashFlowPBT.line, cashFlowPBT.values)
    ;(draft.inferred ??= {}).pbt = { method: 'Profit before tax from the first line of the cash flow statement; the profit and loss account does not print it.', pages: [cashFlowPBT.p.page], dates: [...draft.dates] }
    if (!draft.evidence.tax && draft.rows.every(r => r.pbt != null && r.pat != null)) {
      draft.rows.forEach(r => { r.tax = Math.round((r.pbt! - r.pat!) * 1e6) / 1e6 })
      draft.evidence.tax = [{ page: cashFlowPBT.p.page, quote: `Calculated: profit before tax (${cashFlowPBT.line.replace(/[ \t]+/g, ' ').trim()}) less profit for the year (${draft.evidence.pat[0].quote}).` }]
      draft.inferred.tax = { method: 'Profit before tax less profit for the year.', pages: [cashFlowPBT.p.page, draft.evidence.pat[0].page], dates: [...draft.dates] }
    }
  }
  delete draft.evidence.tax_parts; draft.rows.forEach(r => { delete r.tax_parts })
  // A balance sheet balances: when OCR lost one grand total, the other one is the same amount.
  for (const [have, want] of [['total_liab', 'total_assets'], ['total_assets', 'total_liab']] as const) {
    if (draft.evidence[want] || !draft.evidence[have]) continue
    draft.rows.forEach(r => { r[want] = r[have] })
    draft.evidence[want] = [{ page: draft.evidence[have][0].page, quote: `Calculated: equal to the reported ${have === 'total_assets' ? 'total assets' : 'total equity and liabilities'} (${draft.evidence[have][0].quote}).` }]
    ;(draft.inferred ??= {})[want] = { method: 'Balance sheet identity: total assets equal total equity and liabilities.', pages: [draft.evidence[have][0].page], dates: [...draft.dates] }
  }
  const cashFlows = primary.find(p => p.section === 'cf')
  if (cashFlows) reconcileDividends(draft, cashFlows)
  notPrinted(draft, primary)
  const missing = FINANCIAL_FIELDS.filter(key => draft.rows.some(r => r[key] == null))
  if (missing.length) draft.warnings.push('Some figures were not found. Blank cells need your review; they have not been treated as zero.')
  if (primary.some(p => p.section === 'pl' && /discontinued operations/i.test(p.text)) && draft.evidence.pat)
    draft.warnings.push('Profit for the year includes discontinued operations, while profit before tax and tax may cover continuing operations only. Review the profit lines.')
  if ((draft.evidence.revenue?.length ?? 0) > 1) draft.warnings.push('Revenue adds the reported components (sale of products, services and other operating revenue). Review the source rows.')
  if ((draft.evidence.borrowings?.length ?? 0) > 1) draft.warnings.push('Borrowings combines the identified borrowings, deposits, debt securities, lease and deferred-payment obligations. Review the source rows.')
  if ((draft.evidence.net_block?.length ?? 0) > 1) draft.warnings.push('Fixed assets combines the identified property, spectrum, intangibles, goodwill and right-of-use assets. Review the source rows.')
  if (new Set(primary.map(p => p.section)).size < 3) draft.warnings.push('Not all three primary statements were identified. Enter any missing financial figures from the report.')
  draft.warnings.push(...consistencyWarnings(draft))
  return draft
}

/** Accounting checks on candidate figures: a mismatch means a misread or misclassified row. */
export function consistencyWarnings(draft: FinancialDraft): string[] {
  const out: string[] = []
  draft.rows.forEach((r, i) => {
    const year = draft.dates[i]
    if (r.total_assets != null && r.total_liab != null && Math.abs(r.total_assets - r.total_liab) > Math.max(1, Math.abs(r.total_assets) * .005))
      out.push(`${year}: total assets (${r.total_assets}) and total equity and liabilities (${r.total_liab}) differ. Check both rows.`)
    if (r.pbt != null && r.tax != null && r.pat != null && Math.abs(r.pbt - r.tax - r.pat) > Math.max(1, Math.abs(r.pat) * .03))
      out.push(`${year}: profit before tax minus tax (${Math.round((r.pbt - r.tax) * 100) / 100}) does not equal profit for the year (${r.pat}). Check for discontinued operations, associates or a misread row.`)
  })
  return out
}

/** Page numbers (most important first) likely to hold the profit and loss, balance sheet and cash flow
 * statements, for AI extraction within a small request. */
export function statementPages(pages: string[], limit = 5): number[] {
  const groups = [
    /revenue from operations|profit before tax|tax expense|profit for the (?:year|period)|finance costs|depreciation|interest earned|interest expended|other income|total income/gi,
    /total assets|equity and liabilities|share capital|other equity|reserves|borrowings|trade receivables|inventories|deposits|advances|capital work/gi,
    /operating activities|investing activities|financing activities|cash and cash equivalents at the end/gi,
  ]
  const score = (text: string, group: RegExp) => new Set((text.match(group) ?? []).map(m => m.toLowerCase())).size * 3
    + Math.min(8, (text.match(/\d[\d,]*\.?\d*/g) ?? []).length / 25)
  // One reporting basis for all pages: consolidated unless a bank/NBFC, pages without a basis word fit either.
  const basisOf = (text: string) => /cons\w{0,4}lidat/i.test(text.slice(0, 700)) ? 'consolidated' : /stand[- ]?alone/i.test(text.slice(0, 700)) ? 'standalone' : null
  const pick = (basis: string | null) => {
    const chosen: number[] = [], next: number[] = []
    let found = 0
    for (const group of groups) {
      const ranked = pages.map((text, i) => ({ i, s: chosen.includes(i + 1) || (basis && basisOf(text) && basisOf(text) !== basis) ? 0 : score(text, group) })).sort((a, b) => b.s - a.s)
      const best = ranked[0]
      if (!best || best.s < 9) continue
      found++
      if (!chosen.includes(best.i + 1)) chosen.push(best.i + 1)
      // a statement continued on the following page
      if (best.i + 1 < pages.length && score(pages[best.i + 1], group) >= 9 && (!basis || basisOf(pages[best.i + 1]) !== (basis === 'consolidated' ? 'standalone' : 'consolidated'))) next.push(best.i + 2)
    }
    return { found, pages: [...chosen, ...next.filter(n => !chosen.includes(n))].slice(0, limit) }
  }
  const lender = pages.some(text => /interest earned|interest expended/i.test(text))
  const order = lender ? ['standalone', 'consolidated'] : ['consolidated', 'standalone']
  for (const basis of order) { const p = pick(basis); if (p.found >= 2 && pages.some(t => basisOf(t) === basis)) return p.pages }
  return pick(null).pages
}

/** Rule figures plus verified AI figures for the blanks only; the rules' values always win. */
export function mergeAIDraft(rule: FinancialDraft, ai: FinancialDraft): FinancialDraft {
  const draft: FinancialDraft = JSON.parse(JSON.stringify(rule))
  const blank = () => Object.fromEntries(FINANCIAL_FIELDS.map(k => [k, null])) as Record<string, number | null>
  // A foreign-currency document stays a reference; a quarter-only judgement from a scan may be the reader's
  // mistake, and the AI's years must be printed full-year dates (checked on the server).
  if (rule.unsupportedReason && !/quarter or part of the year/.test(rule.unsupportedReason)) return draft
  // Years from the AI only together with enough verified figures to be worth reviewing.
  if (draft.dates.length < 2 && ai.dates.length >= 2 && Object.values(ai.evidence).filter(e => e.length).length >= 3) {
    draft.dates = [...ai.dates]; draft.rows = ai.dates.map(blank)
    draft.warnings = draft.warnings.filter(w => !/two annual reporting dates/i.test(w))
  }
  if (draft.dates.join() !== ai.dates.join()) {
    draft.warnings.unshift(ai.dates.length ? `The AI read different years (${ai.dates.join(', ')}); its figures were not used.` : 'The AI could not read two printed full-year dates; no figures were added.')
    return draft
  }
  if (ai.unit && draft.unit && ai.unit !== draft.unit) {
    draft.warnings.unshift(`The AI read the amounts in ${ai.unit}, the statement reader in ${draft.unit}; its figures were not used. Check the printed unit.`)
    return draft
  }
  draft.unit ??= ai.unit
  draft.basis ??= ai.basis
  if (ai.name && !/\b(?:limited|ltd\.?|inc\.?|corporation|plc)$/i.test(draft.name)) draft.name = ai.name
  const filled: string[] = []
  for (const key of FINANCIAL_FIELDS) {
    if (!ai.evidence[key]?.length || !draft.rows.some(r => r[key] == null) || ai.rows.some(r => r[key] == null)) continue
    // Only the blank years: a year the rules already read (or calculated) keeps its value and its source.
    const partial = draft.rows.some(r => r[key] != null)
    draft.rows.forEach((r, i) => { r[key] ??= ai.rows[i][key] })
    draft.evidence[key] = partial ? [...(draft.evidence[key] ?? []), ...ai.evidence[key]] : ai.evidence[key]
    filled.push(key)
  }
  draft.aiFields = filled
  if (filled.length >= 3 && /quarter or part of the year/.test(draft.unsupportedReason ?? '')) { draft.warnings = draft.warnings.filter(w => w !== draft.unsupportedReason); delete draft.unsupportedReason }
  draft.warnings = [
    ...(filled.length ? [`${filled.length} figure${filled.length === 1 ? ' was' : 's were'} read by AI and kept only where the quoted line is on the page and prints the number. Check them against the source.`] : ['The AI did not find any further figures that could be verified on the pages.']),
    ...ai.warnings, ...draft.warnings.filter(w => !/differ\. Check both rows|does not equal profit for the year/.test(w)),
    ...consistencyWarnings(draft),
  ]
  return draft
}
