import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { OnAdd } from './Add'
import { api, money, postJson, type ModelDoc, type ModelSummary, type Opened, type Parsed, type Report } from './lib'
import { PageHead } from './Shell'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'
import { draftFinancials, mergeAIDraft, statementPages, type FinancialDraft, type FinancialUnit, type ReportingBasis } from './pdf-financials'
import { importFinancialPDF } from './demo-documents'
import { keepFixes, parseWorkbook, WorkbookReview } from './WorkbookReview'
import type { WorkbookFixes } from './lib'
import { offerFacts, onlyPages, type OfferFacts } from './offer-document'
import type { IpoTarget } from './Ipos'

const HOSTED = import.meta.env.VITE_DEMO === '1'

type InputFile = { id: string; name: string; type: 'pdf' | 'excel'; file?: File; parsed?: Parsed; report?: Report; draft?: FinancialDraft; pages?: string[]; aiDone?: boolean; referenceOnly?: boolean; scanWarning?: string; error?: string; offer?: OfferFacts }
const FIELDS: [string, string, string, boolean][] = [
  ['revenue', 'Revenue from operations', 'Income', true], ['other_income', 'Other income', 'Income', true],
  ['dep', 'Depreciation and amortisation', 'Income', true], ['interest', 'Finance costs', 'Income', true],
  ['pbt', 'Profit before tax', 'Income', true], ['tax', 'Tax expense', 'Income', true], ['pat', 'Profit after tax', 'Income', true],
  ['dividend', 'Dividends paid', 'Income', true], ['share_cap', 'Equity share capital', 'Balance sheet', true],
  ['reserves', 'Other equity / reserves', 'Balance sheet', true], ['borrowings', 'Borrowings and financing liabilities', 'Balance sheet', true],
  ['net_block', 'Net fixed and intangible assets', 'Balance sheet', true], ['cwip', 'Assets under development / CWIP', 'Balance sheet', true],
  ['investments', 'Investments', 'Balance sheet', true], ['receivables', 'Trade receivables', 'Balance sheet', true],
  ['inventory', 'Inventories', 'Balance sheet', true], ['cash', 'Cash and bank balances', 'Balance sheet', true],
  ['total_liab', 'Total equity and liabilities', 'Balance sheet', true], ['total_assets', 'Total assets', 'Balance sheet', true],
  ['cfo', 'Net operating cash flow', 'Cash flow', false], ['cfi', 'Net investing cash flow', 'Cash flow', false],
  ['cff', 'Net financing cash flow', 'Cash flow', false],
]
const FACTORS: Record<FinancialUnit, number> = { crore: 1, million: .1, lakh: .01, rupees: .0000001, thousand: .0001, billion: 100 }
const fileId = (file: File) => `${file.name}:${file.size}:${file.lastModified}`
type Company = Parsed['company']
type Typed = { price: number | null; shares: number | null; face_value: number | null }
const RAW = ['revenue', 'other_income', 'dep', 'interest', 'pbt', 'tax', 'pat', 'dividend', 'share_cap', 'reserves', 'borrowings', 'other_liab', 'total_liab',
  'net_block', 'cwip', 'investments', 'other_assets', 'total_assets', 'receivables', 'inventory', 'cash', 'cfo', 'cfi', 'cff', 'cogs']
const month = (d: string | Date) => String(typeof d === 'string' ? d : d.toISOString()).slice(0, 7)
/** Saved years before the first newly imported year: an update adds years, it never drops the older history. */
const olderYears = (old: Company, first: string) => old.dates.map((_, i) => i).filter(i => month(old.dates[i]) < month(first))
/** The updated company: the rebuilt history (older saved years + the new statement, derived together), the saved name,
 * and the market inputs nobody re-entered (a typed price or share count wins; an estimate only fills a gap). */
function keepHistory(old: Company, now: Company, older: number[], newYears: string[], typed: Typed, estimate: number | null): Company {
  const fresh = now.dates.length - older.length
  const series = (o: (number | null)[] | undefined) => o?.length === old.dates.length ? [...older.map(i => o[i]), ...Array(fresh).fill(null)] : []
  const oldYears = Object.entries(old.source?.years ?? {}).filter(([y]) => !newYears.includes(y))
  return { ...now, name: old.name, kind: now.kind ?? old.kind, pl_only: old.pl_only,
    market: { ...old.market, ...now.market, price: typed.price ?? old.market?.price ?? null, shares: typed.shares ?? old.market?.shares ?? estimate,
      face_value: typed.face_value ?? old.market?.face_value ?? null, price_hist: series(old.market?.price_hist), shares_hist: series(old.market?.shares_hist) },
    source: now.source ? { ...now.source, years: { ...(now.source.years ?? {}), ...Object.fromEntries(oldYears) } } : now.source }
}
const numeric = (raw: string) => { const t = raw.trim(); return t === '' ? null : Number(t.replace(/,/g, '').replace(/^[−–]/, '-').replace(/^\((.*)\)$/, '-$1').trim()) }
/** A PDF's page text read into a draft. An offer document (DRHP, RHP, prospectus) is read from its restated
 * statements only; its other pages are left out (blank), so page numbers stay the PDF's. */
function readPages(entry: InputFile, pages: string[], name: string): FinancialDraft {
  const offer = offerFacts(pages)
  entry.offer = offer.pages.length ? offer : undefined
  entry.pages = entry.offer ? onlyPages(pages, offer.pages) : pages
  entry.draft = draftFinancials(entry.pages, name)
  entry.referenceOnly = !!entry.draft.unsupportedReason || Object.values(entry.draft.evidence).filter(evidence => evidence.length > 0).length < 3
  return entry.draft
}
const crore = (n: number) => String(Number((n / 1e7).toFixed(6)))
const sameName = (a: string, b: string) => a.toLowerCase().replace(/\b(?:limited|ltd)\b|[^a-z0-9]/g, '') === b.toLowerCase().replace(/\b(?:limited|ltd)\b|[^a-z0-9]/g, '')

/** Add company from statements: PDFs or Excel exports, read and checked before the company is created. With `ipo`
 * (from the IPOs page), the IPO's offer document: the local app reads it from SEBI; the hosted site asks for the PDF. */
const NSE = 'https://www.nseindia.in/companies-listing'
/** A listed company on the hosted site (Add to library from Market today): this site can't download from NSE's website,
 * so it says which of the company's own files to download there or on BSE, and where each goes. Links only. */
function ListedGuide({ symbol }: { symbol: string }) {
  const q = encodeURIComponent(symbol)
  const out = (href: string, text: string) => <a href={href} target="_blank" rel="noopener noreferrer">{text}</a>
  return <Notice title={`Adding ${symbol}`}>
    <p>This online version can’t download from NSE’s website for you. Download {symbol}’s own files there (or on BSE), then add them here:</p>
    <ul>
      <li><b>Annual report PDF</b>, best for a full model: each one has the last two years. NSE: {out(`${NSE}/corporate-filings-annual-reports?symbol=${q}`, 'annual reports')}.
        BSE: {out('https://www.bseindia.com/corporates/HistoricalAnnualreport.aspx', 'annual reports')} (search for the company).</li>
      <li><b>Full-year results PDF</b>, the audited results filed in April or May: NSE: {out(`${NSE}/corporate-filings-financial-results?symbol=${q}`, 'financial results')}.
        BSE: {out('https://www.bseindia.com/corporates/Comp_Resultsnew.aspx', 'results')}.</li>
      <li><b>An Excel export</b> of ten years of financials, if you have one.</li>
    </ul>
    <p>After the company opens: the same NSE results page has an XBRL file for each filing (the machine-readable copy of the results).
      Add those on its Documents page to fill in more lines, and its {out(`${NSE}/corporate-filings-shareholding-pattern?symbol=${q}`, 'shareholding XBRL files')} on Ownership.
      The app on your own computer builds {symbol} straight from NSE’s filings in about a minute.</p>
  </Notice>
}

/** lead: what comes first on the page, under its heading (the shared site's search by name, Add.tsx). */
export default function CompanyImport({ onAdd, models, first, ipo, symbol, lead }: { onAdd: OnAdd; models: ModelSummary[] | null; first?: boolean; ipo?: IpoTarget; symbol?: string; lead?: ReactNode }) {
  const [files, setFiles] = useState<InputFile[]>([])
  const [sourceId, setSourceId] = useState('')
  const [name, setName] = useState('')
  const [basis, setBasis] = useState<ReportingBasis>('consolidated')
  const [unit, setUnit] = useState<FinancialUnit | ''>('')
  const [dates, setDates] = useState<string[]>([])
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [rows, setRows] = useState<Record<string, number | null>[]>([])
  const [market, setMarket] = useState({ price: '', shares: '', face: '' })
  const [basisConfirmed, setBasisConfirmed] = useState(false)
  const [attentionFields, setAttentionFields] = useState<string[]>([])
  const [busy, setBusy] = useState('')
  const [reading, setReading] = useState(false)
  const [notice, setNotice] = useState('')
  const readingController = useRef<AbortController | null>(null)
  useEffect(() => () => readingController.current?.abort(), [])
  const [aiOn, setAiOn] = useState(false)
  useEffect(() => { api<{ available: boolean }>('/api/import/ai').then(r => setAiOn(r.available)).catch(() => setAiOn(false)) }, [])
  // The local app reads the IPO's offer document from SEBI itself (downloaded, read, not kept)
  useEffect(() => {
    if (!ipo || HOSTED) return
    const controller = new AbortController()
    readingController.current = controller; setReading(true); setBusy(`Downloading ${ipo.name || 'the offer document'}’s offer document from SEBI and reading it…`)
    api<{ file: string; pages: string[] }>('/api/ipos/document', postJson({ url: ipo.url }, controller.signal)).then(r => {
      const entry: InputFile = { id: `sebi:${ipo.url}`, name: r.file, type: 'pdf' }
      readPages(entry, r.pages, r.file)
      if (!entry.offer) entry.referenceOnly = true
      setFiles([entry])
      if (!entry.referenceOnly) chooseSource(entry)
    }).catch(e => { if (!controller.signal.aborted) setError((e as Error).message) })
      .finally(() => { readingController.current = null; setReading(false); setBusy('') })
    return () => controller.abort()
  }, [ipo?.url]) // eslint-disable-line react-hooks/exhaustive-deps
  const [error, setError] = useState<string | null>(null)
  // an analyst's workbook read again with the user's fixes; the name typed and the choices made here stay
  const [fixing, setFixing] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null })
  const [over, setOver] = useState(false)
  const [duplicateMode, setDuplicateMode] = useState<'update' | 'separate'>('update')
  const input = useRef<HTMLInputElement>(null)
  const source = files.find(f => f.id === sourceId)
  const isPDF = source?.type === 'pdf'
  const readyFiles = files.filter(f => !f.error)
  const financialFiles = readyFiles.filter(f => !f.referenceOnly)
  const missing = isPDF ? rows.reduce((n, row) => n + FIELDS.filter(([key, , , required]) => required && row[key] == null).length, 0) : 0
  const detectedBasis = source?.draft?.basis ?? source?.parsed?.company.source?.basis ?? null
  const differentBasis = !!detectedBasis && detectedBasis !== basis
  const duplicate = models?.find(m => sameName(m.company, name))
  // A saved company on the other reporting basis can never be updated from this file: figures would be mixed.
  const [savedBasis, setSavedBasis] = useState<{ id: string; basis: string | null } | null>(null)
  useEffect(() => {
    if (!duplicate || savedBasis?.id === duplicate.id) return
    let live = true
    api<Opened>(`/api/models/${duplicate.id}`).then(o => { if (live) setSavedBasis({ id: duplicate.id, basis: o.doc?.company.source?.basis ?? null }) }).catch(() => {})
    return () => { live = false }
  }, [duplicate?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const otherBasis = !!duplicate && savedBasis?.id === duplicate.id && !!savedBasis.basis && basisConfirmed && savedBasis.basis !== basis
  const mode = otherBasis ? 'separate' : duplicateMode

  async function readWithAI(file: InputFile) {
    if (!file.pages || !file.draft || busy) return
    setBusy('Reading the statements with AI…'); setError(null); setNotice('')
    try {
      const chosen = statementPages(file.pages)
      if (!chosen.length) throw new Error('No statement pages with financial figures were found to read.')
      const ai = await api<FinancialDraft>('/api/import/extract', postJson({ pages: chosen.map(n => ({ page: n, text: file.pages![n - 1].slice(0, 20000) })) }))
      const draft = mergeAIDraft(file.draft, ai)
      const updated: InputFile = { ...file, draft, aiDone: true, referenceOnly: !!draft.unsupportedReason || Object.values(draft.evidence).filter(e => e.length > 0).length < 3 }
      setFiles(fs => fs.map(f => f.id === file.id ? updated : f))
      // Already under review: add only what the AI read into blanks, and keep everything the user typed or chose.
      const reviewing = sourceId === file.id && rows.length >= 2 && !file.referenceOnly
      const sameYears = dates.every(d => !d) || draft.dates.join() === dates.join()
      if (!updated.referenceOnly && reviewing && sameYears) {
        const ai = draft.aiFields ?? []
        setRows(rs => rs.map((r, i) => ({ ...r, ...Object.fromEntries(ai.filter(k => r[k] == null && edits[`${i}:${k}`] === undefined).map(k => [k, draft.rows[i]?.[k] ?? null])) })))
        setDates(ds => ds.map((d, i) => d || draft.dates[i] || ''))
        if (!unit && draft.unit) setUnit(draft.unit)
        setSourceId(updated.id)
      } else if (!updated.referenceOnly) chooseSource(updated)
      setNotice(draft.aiFields?.length ? `AI read ${draft.aiFields.length} more figure${draft.aiFields.length === 1 ? '' : 's'} from pages ${chosen.join(', ')}. Each is marked “AI-read”; check them against the source.` : 'The AI could not verify any further figures on the statement pages. Fill the remaining values from the statement.')
    } catch (e) { setError((e as Error).message) } finally { setBusy('') }
  }
  const aiPanel = (file: InputFile) => aiOn && file.type === 'pdf' && file.pages && !file.aiDone && !/foreign currency/.test(file.draft?.unsupportedReason ?? '')
    && <div className="import-ai"><div><b>Fill what the reader missed with AI</b><span className="small muted">Sends the text of up to five statement pages (not the PDF) to the AI service. A figure is kept only when the row it quotes is on that page and prints the number; you review everything before the company is created.</span></div><button type="button" className="btn" disabled={!!busy} onClick={() => readWithAI(file)}>Read with AI</button></div>

  function chooseSource(file: InputFile) {
    setSourceId(file.id); setError(null); setEdits({}); setFixing({ busy: false, error: null })
    setBasisConfirmed(!!(file.draft?.basis ?? file.parsed?.company.source?.basis))
    setAttentionFields(file.draft ? FIELDS.filter(([key, , , required]) => required && (file.draft!.rows.length >= 2 ? file.draft!.rows : [{}, {}] as Record<string, number | null>[]).some(row => row[key] == null)).map(([key]) => key) : [])
    if (file.parsed) {
      setName(file.parsed.company.name); setDates(file.parsed.company.dates.map(d => d.slice(0, 10)))
      setUnit('crore'); setRows([])
      if (file.parsed.company.source?.basis) setBasis(file.parsed.company.source.basis)
      const m = file.parsed.company.market
      setMarket({ price: m?.price == null ? '' : String(m.price), shares: m?.shares == null ? '' : String(m.shares), face: m?.face_value == null ? '' : String(m.face_value) })
    } else if (file.draft) {
      const d = file.draft
      setName(file.offer && ipo?.name ? ipo.name : d.name); setDates(d.dates.length >= 2 ? [...d.dates] : ['', ''])
      setRows(d.rows.length >= 2 ? d.rows.map(r => ({ ...r })) : [{}, {}]); setUnit(d.unit ?? '')
      if (d.basis) setBasis(d.basis)
      // An IPO: the issue price (or the top of the price band) stands in for the market price; shares after the issue
      const o = file.offer, price = o?.price ?? o?.band?.[1] ?? (o ? ipo?.band?.[1] : null) ?? null, face = o?.faceValue ?? d.faceValue
      setMarket({ price: price == null ? '' : String(price), shares: o?.sharesAfter ? crore(o.sharesAfter) : '', face: face == null ? '' : String(face) })
    }
  }

  async function readFiles(selected: File[]) {
    if (busy || !selected.length) return
    const controller = new AbortController()
    readingController.current = controller; setReading(true)
    setBusy('Reading files…'); setError(null); setNotice('')
    const next = [...files]
    try {
      for (const [index, file] of selected.entries()) {
        if (controller.signal.aborted) break
        const id = fileId(file)
        if (next.some(f => f.id === id && !f.error)) continue
        // Choosing a failed file again retries it.
        const failed = next.findIndex(f => f.id === id)
        if (failed >= 0) next.splice(failed, 1)
        const type = file.name.toLowerCase().endsWith('.pdf') ? 'pdf' : 'excel'
        const entry: InputFile = { id, name: file.name, type, file }
        setBusy(`Reading ${file.name}…`)
        try {
          if (!/\.(xlsx|xlsm|pdf)$/i.test(file.name)) throw new Error('Choose an Excel workbook (.xlsx or .xlsm) or a PDF statement.')
          if (type === 'excel') {
            if (file.size > 4 * 1024 * 1024) throw new Error('This Excel file is over 4 MB. Choose a smaller export.')
            entry.parsed = await parseWorkbook(file, undefined, controller.signal)
          } else {
            const { report, pages, ocrPages: allOCR, lowConfidencePages: allLow, unreadablePages, skippedScanPages } = await importFinancialPDF(file, progress => setBusy(`File ${index + 1} of ${selected.length} · ${file.name} · ${progress}`), controller.signal)
            entry.report = report; const draft = readPages(entry, pages, file.name)
            // Warn about scan quality only on pages the figures came from; photo pages elsewhere are irrelevant.
            const used = new Set(Object.values(draft.evidence).flat().map(e => e.page))
            const ocrPages = allOCR.filter(n => used.has(n)), lowConfidencePages = allLow.filter(n => used.has(n))
            const pageList = (list: number[]) => list.length > 12 ? `${list.slice(0, 12).join(', ')} and ${list.length - 12} more` : list.join(', ')
            if (ocrPages.length) entry.scanWarning = lowConfidencePages.length ? `Lower-quality scan recognition on pages ${lowConfidencePages.join(', ')}. Check the extracted digits against the original before using the model.` : 'This statement was read using scan recognition. Check the extracted amounts against the original before using the model.'
            if (ocrPages.length) draft.warnings.unshift(`Scan recognition used on ${ocrPages.length} page${ocrPages.length === 1 ? '' : 's'}. Compare extracted amounts with the original statement before relying on them.`)
            if (lowConfidencePages.length) draft.warnings.unshift(`Lower-quality scan recognition on pages ${lowConfidencePages.join(', ')}. Some letters or digits may have been misread; check the source carefully.`)
            if (unreadablePages.length) {
              draft.warnings.unshift(`Page${unreadablePages.length === 1 ? '' : 's'} ${pageList(unreadablePages)} could not be read. Figures on ${unreadablePages.length === 1 ? 'that page' : 'those pages'} are left blank, not zero.`)
              entry.scanWarning = [entry.scanWarning, `Some pages could not be read (${pageList(unreadablePages)}). Check that the financial statement pages are included and legible.`].filter(Boolean).join(' ')
            }
            if (skippedScanPages.length) {
              draft.warnings.unshift(`The scan reader could not start, so ${skippedScanPages.length} page${skippedScanPages.length === 1 ? '' : 's'} without searchable text (${pageList(skippedScanPages)}) were not read. Figures on them are left blank, not zero.`)
              entry.scanWarning = [entry.scanWarning, 'The scan reader could not start in this browser, so scanned pages were skipped. Reload and add the file again, or use a current browser.'].filter(Boolean).join(' ')
            }
          }
        } catch (e) { if (controller.signal.aborted) break; const message = (e as Error).message; entry.error = /invalid pdf|pdf structure|missing pdf/i.test(message) ? 'This PDF could not be read. Choose a different PDF or use an Excel financials export.' : /password/i.test(message) ? 'This PDF is password protected. Save an unlocked copy and upload it again.' : message }
        if (controller.signal.aborted) break
        next.push(entry); setFiles([...next])
      }
      if (controller.signal.aborted) setNotice('Reading stopped. Files already read are kept below. You can choose more files when ready.')
      const valid = next.filter(f => !f.error && !f.referenceOnly)
      const chosen = valid.find(f => f.id === sourceId) ?? valid.find(f => f.parsed) ?? valid.find(f => f.draft?.basis === 'consolidated') ?? valid[0]
      if (chosen && !sourceId) chooseSource(chosen)
    } finally { readingController.current = null; setReading(false); setBusy('') }
  }

  async function refix(fixes: WorkbookFixes) {
    if (!source?.file || !source.parsed) return
    setFixing({ busy: true, error: null })
    try {
      const parsed = await parseWorkbook(source.file, fixes)
      setFiles(fs => fs.map(f => f.id === source.id ? { ...f, parsed } : f))
      setDates(parsed.company.dates.map(d => d.slice(0, 10)))
      setFixing({ busy: false, error: null })
    } catch (e) { setFixing({ busy: false, error: (e as Error).message }) }
  }

  async function create() {
    setError(null)
    if (!source || !name.trim()) { setError('Choose a financial statement and enter the company name.'); return }
    if (differentBasis) { setError(`This source contains ${detectedBasis} figures. Use that reporting basis, or choose a matching source.`); return }
    if (isPDF && (missing || !unit || dates.length < 2 || dates.some(d => !d))) {
      const typo = Object.entries(edits).filter(([, raw]) => raw.trim() !== '' && !Number.isFinite(numeric(raw) ?? NaN)).length
      setError(typo ? `${typo} value${typo === 1 ? ' is' : 's are'} not a number. Use digits, with brackets or a minus sign for negatives (for example (1,234) or -1234).`
        : missing ? `Complete the ${missing} highlighted financial values before creating the company. Blanks are not treated as zero.` : 'Check the statement units and at least two annual reporting dates.')
      setAttentionFields(keys => [...new Set([...keys, ...FIELDS.filter(([key, , , required]) => required && rows.some(row => row[key] == null)).map(([key]) => key)])])
      window.setTimeout(() => document.querySelector<HTMLInputElement>('input[data-review="attention"][data-missing="true"]')?.focus(), 0); return
    }
    if (Object.values(edits).some(value => value.trim() !== '' && !Number.isFinite(numeric(value)))) { setError('Correct the financial values that are not valid numbers. Use a minus sign or parentheses for a negative amount.'); return }
    if (!basisConfirmed) { setError('Choose the reporting basis shown on this statement: consolidated or standalone.'); document.querySelector<HTMLInputElement>('[name=reporting-basis]')?.focus(); return }
    setBusy('Creating company…')
    try {
      let parsed: Parsed
      const m = { price: numeric(market.price), shares: numeric(market.shares), face_value: numeric(market.face) }
      // Without a share count there is no per-share value: estimate it from the printed capital unless one was entered.
      const capital = rows.at(-1)?.share_cap
      const estimated = m.shares == null && isPDF && !!unit && (m.face_value ?? 0) > 0 && (capital ?? 0) > 0
      if (estimated) m.shares = Number(((capital! * FACTORS[unit]) / m.face_value!).toFixed(6))
      if (Object.values(m).some(v => typeof v === 'number' && (!Number.isFinite(v) || v <= 0))) throw new Error('Price, shares and face value must be positive numbers, or left blank.')
      if (isPDF) parsed = await api<Parsed>('/api/import/financials', postJson({ name: name.trim(), basis, unit, dates, rows, market: { ...m, price_hist: [], shares_hist: [] } }))
      else {
        const p = source.parsed!, now = new Date().toISOString()
        if (p.import_map) keepFixes(p.import_map.fingerprint, p.import_map.fixes ?? {})
        const company = { ...p.company, name: name.trim(), market: { ...p.company.market, ...m }, source: { ...p.company.source,
          symbol: p.company.source?.symbol ?? '', exchange: p.company.source?.exchange ?? 'Uploaded statements' as const, basis,
          fetched_at: p.company.source?.fetched_at ?? now, price_at: null, years: p.company.source?.years ?? Object.fromEntries(p.years.map(y => [y, 'Excel export'])),
          missing: p.company.source?.missing ?? [], from: p.company.source?.from ?? 'Excel upload', mismatches: p.company.source?.mismatches ?? [], notes: p.company.source?.notes ?? [], documents: p.company.source?.documents ?? [] } }
        parsed = await api<Parsed>('/api/company', postJson({ company }))
      }
      if (source.draft && parsed.company.source) {
        const fields = FIELDS.filter(([key]) => source.draft!.evidence[key]?.length).map(([key, label]) => ({ key, label,
          method: Object.keys(edits).some(k => k.endsWith(`:${key}`)) ? 'edited' as const : source.draft!.inferred?.[key] || source.draft!.notPrinted?.includes(key) ? 'calculated' as const : 'extracted' as const,
          sources: source.draft!.evidence[key] }))
        parsed.company.source.notes = [...(parsed.company.source.notes ?? []), ...source.draft.warnings]
        if (estimated) parsed.company.source.notes.push('Shares outstanding estimated as share capital ÷ face value from the statement. Check against the reported share count before relying on per-share values.')
        parsed.company.source.import_evidence = { file: source.name, report: source.report?.id ?? null, fields }
      }
      const year = `FY${new Date(dates[dates.length - 1]).getUTCFullYear()}`
      // the browser's copy of an uploaded PDF belongs to the hosted site's browser library; the local app keeps its own
      const reports = readyFiles.filter(f => HOSTED && f.report).map(f => ({ ...f.report!, year: f.draft?.dates.length ? `FY${new Date(f.draft.dates[f.draft.dates.length - 1]).getUTCFullYear()}` : year }))
      if (duplicate && mode === 'update') {
        const old = await api<Opened>(`/api/models/${duplicate.id}`)
        if (!old.doc) throw new Error('The saved company could not be reopened. Return to Coverage and try again.')
        if (old.doc.company.source?.basis && old.doc.company.source.basis !== basis) throw new Error('The saved company uses a different reporting basis. Keep this as a separate company so the figures are not mixed.')
        // Older saved years go back through the same import so capex, cash flow and ratios are derived across the join.
        const saved = old.doc.company, lenderSaved = saved.kind === 'lender'
        if (lenderSaved !== (parsed.company.kind === 'lender')) throw new Error(`The saved company uses the ${lenderSaved ? 'bank / NBFC' : 'industrial'} model but this statement reads as ${lenderSaved ? 'an industrial company' : 'a bank / NBFC'}. Keep this as a separate company so the figures are not mixed.`)
        const older = olderYears(saved, dates[0])
        const gap = older.length ? (Date.parse(dates[0]) - Date.parse(saved.dates[older[older.length - 1]])) / 864e5 : 365
        if (gap < 330 || gap > 400) throw new Error('The saved years and the new statement must be consecutive annual years. Add the missing year first, or keep this as a separate company.')
        // A lender's year is derived on its own (lender.derive), so its saved years are kept as they are.
        const now = !older.length ? parsed.company : lenderSaved ? { ...parsed.company, dates: [...older.map(i => saved.dates[i]), ...parsed.company.dates], hist: [...older.map(i => saved.hist[i]), ...parsed.company.hist] }
          : (await api<Parsed>('/api/import/financials', postJson({ name: name.trim(), basis, unit, dates, rows,
            history_dates: older.map(i => saved.dates[i].slice(0, 10)),
            history: older.map(i => Object.fromEntries(RAW.filter(k => k in saved.hist[i]).map(k => [k, saved.hist[i][k] ?? null]))),
            market: { ...m, price_hist: [], shares_hist: [] } }))).company
        const company = keepHistory(old.doc.company, now, older, Object.keys(parsed.company.source?.years ?? {}), { ...m, shares: estimated ? null : m.shares }, estimated ? m.shares : null)
        const applied = await api<{ doc: ModelDoc | null }>('/api/track/apply', postJson({ doc: old.doc, company, filings: old.doc.filings }))
        const preserved = applied.doc ?? { ...old.doc, company, reviewed_at: null }
        parsed = { ...parsed, company, restated: { id: duplicate.id, saved_at: old.doc.saved_at, changes: [], carry: preserved } }
        await onAdd(parsed, reports, { keep: true, name: duplicate.company })
      } else if (duplicate) await onAdd({ ...parsed, company: { ...parsed.company, name: `${name.trim()} (${basis === 'consolidated' ? 'group' : 'standalone'} import)` } }, reports)
      else await onAdd(parsed, reports)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy('') }
  }

  const setFigure = (row: number, key: string, raw: string) => {
    const value = numeric(raw)
    setEdits(values => ({ ...values, [`${row}:${key}`]: raw }))
    if (value == null || !Number.isFinite(value)) setAttentionFields(keys => keys.includes(key) ? keys : [...keys, key])
    setRows(rs => rs.map((r, i) => i === row ? { ...r, [key]: value != null && Number.isFinite(value) ? value : null } : r)); setError(null)
  }
  const financialTable = (fields: typeof FIELDS, attention = false) => (<div className="import-table" role="region" tabIndex={0} aria-label={attention ? "Financial values needing attention" : "All extracted financial figures"}><table><thead><tr><th>Financial line</th>{dates.map((date, i) => <th key={i}><label>Year end<input type="date" aria-label={`Year ${i + 1} end`} value={date} onChange={e => { setDates(ds => ds.map((d, j) => j === i ? e.target.value : d)); setError(null) }} /></label></th>)}</tr></thead><tbody>{fields.map(([key, label, group, required], index) => <tr key={key} className={index === 0 || fields[index - 1][2] !== group ? 'import-group' : ''}><th scope="row"><span>{label}{source?.draft?.inferred?.[key] && <small className="import-calculated"> calculated</small>}{source?.draft?.notPrinted?.includes(key) && <small className="import-calculated"> not printed · 0</small>}{source?.draft?.aiFields?.includes(key) && <small className="import-calculated"> AI-read</small>}{!required && <small> optional</small>}</span>{source?.draft?.evidence[key]?.length ? <details><summary>Source · p. {source!.draft!.evidence[key].map(e => e.page).filter((v, i, a) => a.indexOf(v) === i).join(', ')}</summary>{source!.draft!.evidence[key].map((e, i) => <p className="small" key={i}>p. {e.page}: {e.quote}</p>)}</details> : <small>{key === 'dividend' ? 'Enter dividends paid; use 0 only if none.' : required ? 'Not found — check the statement.' : 'Unknown is allowed.'}</small>}{attention && required && rows.some(row => row?.[key] == null) && <button type="button" className="link small import-none" onClick={() => dates.forEach((_, row) => { if (rows[row]?.[key] == null) setFigure(row, key, '0') })}>Not reported in the statement — use 0</button>}</th>{dates.map((date, row) => <td key={row}><input type="text" inputMode="decimal" data-review={attention ? "attention" : "all"} data-field={key} data-year={date} data-missing={required && rows[row]?.[key] == null ? 'true' : undefined} aria-label={`${label} ${date || `year ${row + 1}`}`} value={edits[`${row}:${key}`] ?? rows[row]?.[key] ?? ''} onChange={e => setFigure(row, key, e.target.value)} /></td>)}</tr>)}</tbody></table></div>)
  const UNIT_WORD: Record<FinancialUnit, string> = { crore: 'Rs crore', million: 'Rs million', billion: 'Rs billion', thousand: 'Rs thousand', lakh: 'Rs lakh', rupees: 'Rupees' }
  // "What we read": the key lines by year, from the figures as they stand now (your edits included)
  const read: { year: string; v: Record<string, number | null | undefined> }[] = isPDF
    ? dates.map((d, i) => ({ year: d ? `FY${new Date(d).getUTCFullYear()}` : `Year ${i + 1}`, v: rows[i] ?? {} }))
    : source?.parsed ? source.parsed.years.map((y, i) => ({ year: y, v: source.parsed!.company.hist[i] ?? {} })) : []
  const ebitda = (r: Record<string, number | null | undefined>) => r.ebitda ?? (r.pbt != null && r.interest != null && r.dep != null && r.other_income != null ? r.pbt + r.interest + r.dep - r.other_income : null)
  const LINES: [string, (r: Record<string, number | null | undefined>) => number | null | undefined][] = [
    ['Revenue', r => r.revenue], ['EBITDA', ebitda], ['Profit after tax', r => r.pat], ['Total assets', r => r.total_assets], ['Operating cash flow', r => r.cfo]]
  const todo = isPDF && missing ? `${missing} figure${missing === 1 ? ' needs' : 's need'} a value` : !basisConfirmed ? 'Choose the reporting basis'
    : isPDF && dates.some(d => !d) ? 'Enter the year-end dates' : isPDF && !unit ? 'Choose the printed unit' : null
  const status = todo ?? (market.price.trim() ? 'Ready' : 'Ready · no CMP yet: upside and multiples stay empty until you add one')
  const reviewHead = useRef<HTMLHeadingElement>(null)
  // once the files are read, the review takes focus and scrolls into view
  useEffect(() => { if (sourceId) { reviewHead.current?.focus({ preventScroll: true }); reviewHead.current?.scrollIntoView({ block: 'start' }) } }, [!!sourceId]) // eslint-disable-line react-hooks/exhaustive-deps
  const openSample = async () => { setBusy('Opening the sample…'); try { await onAdd(await api<Parsed>('/api/sample')) } catch (e) { setError((e as Error).message) } finally { setBusy('') } }
  const cards = first && !files.length
  const errorNote = error && <Notice kind="error" alert>{error}</Notice>
  return <div className="company-import">
    {!first && <PageHead label="Library" title="Add company" purpose={lead ? 'Find a listed company by name or NSE symbol, a US one by ticker, or upload its annual statements or an Excel export.'
      : 'Upload a company’s annual statements or a financials Excel export: you check the figures we read, then it opens.'} />}
    {lead}
    <div className={cards ? 'first-cards' : 'import-start'}>
    <section id="upload" className="import-upload" aria-labelledby="import-h">
      <h2 id="import-h">Upload statements</h2>
      <ol className="import-progress" aria-label="Import progress"><li className={!source ? 'current' : 'complete'}>Add files</li><li className={source ? 'current' : ''}>Check import</li><li>Open company</li></ol>
      {symbol && !ipo && <ListedGuide symbol={symbol} />}
      {ipo && <Notice title={`Modelling an IPO${ipo.name ? `: ${ipo.name}` : ''}`}>{HOSTED
        ? <>Open <a href={ipo.url} target="_blank" rel="noopener noreferrer">SEBI’s page for its offer document</a> (a new window), download the PDF, and add it here. We find the restated financial statements in it and read them; nothing is sent anywhere.</>
        : <>The offer document is read straight from <a href={ipo.url} target="_blank" rel="noopener noreferrer">SEBI’s page</a>: we find its restated financial statements and read them. You can also add the PDF yourself.</>}</Notice>}
      <label className={`drop ${files.length ? 'compact' : ''}${over ? ' is-over' : ''}`} aria-busy={!!busy} onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={e => { e.preventDefault(); setOver(false); void readFiles([...e.dataTransfer.files]) }}>
        <input ref={input} type="file" multiple accept=".pdf,.xlsx,.xlsm,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr" disabled={!!busy} onChange={e => { void readFiles([...e.target.files ?? []]); e.target.value = '' }} />
        <strong>{reading ? 'Reading your files…' : busy || (files.length ? 'Add more PDF or Excel files' : 'Drop PDF or Excel files here')}</strong>{!busy && <span>or <u className="btn">Choose files</u></span>}
      </label>
      <p className="small muted">Annual statement PDFs (scans too, up to 60 MB) or an Excel workbook, a financials export or your own model with the statements laid out by year (up to 4 MB). Add both if you have them; we read the figures and ask only about what needs attention.</p>
      {reading && <div className="import-reading"><div role="status" aria-live="polite"><b>Reading your statements</b><p>{busy}</p><span className="small muted">Scanned pages take longer. Keep this tab open while the text is recognised.</span></div><button type="button" onClick={() => { readingController.current?.abort(); setBusy('Stopping…') }} disabled={readingController.current?.signal.aborted}>Cancel reading</button></div>}
      {notice && <p className="small muted" role="status">{notice}</p>}
      {files.length > 0 && <ul className="import-files">{files.map(f => <li key={f.id} className={f.error ? 'failed' : ''} role={f.error ? 'alert' : undefined}><div><b>{f.name}</b><span className="small">{f.error ?? (f.parsed ? `${f.parsed.years.length} years of financials loaded` : `${f.report?.pages ?? f.pages?.length ?? 0} pages read · ${f.referenceOnly ? 'reference document — no supported model extracted' : 'financial figures identified'}`)}</span></div><button className="link small" disabled={!!busy} onClick={() => { const next = files.filter(x => x.id !== f.id); setFiles(next); if (sourceId === f.id) { const alternative = next.find(x => !x.error && !x.referenceOnly); if (alternative) chooseSource(alternative); else { setSourceId(''); setError(null) } } }}>Remove</button></li>)}</ul>}
    </section>
    {cards && <section className="import-upload sample-card" aria-labelledby="sample-h">
      <h2 id="sample-h">Explore the sample company</h2>
      <p className="small">Ten years of fictional financials, with every page filled in: valuation, forecast, risks, deals and the research tools.</p>
      <p><button type="button" className="btn" disabled={!!busy} onClick={openSample}>{busy === 'Opening the sample…' ? busy : 'Open the sample'}</button></p>
    </section>}
    </div>
    {!source && readyFiles.some(f => f.referenceOnly) && <section className="import-reference" aria-labelledby="reference-h"><h2 id="reference-h">Document read; no financial model extracted</h2>{readyFiles.filter(f => f.draft?.unsupportedReason).map(f => <Notice kind="warn" key={f.id}>{f.name}: {f.draft!.unsupportedReason}</Notice>)}<p>To build a company model, add a complete annual financial statement with a balance sheet, profit and loss statement, and two comparable years. You can also use a supported Excel financials export.</p><p className="small muted">The PDF is kept as a reference and will be attached when you add financials. A presentation, transcript or other document can provide context, but may not contain the figures needed for a model.</p>{readyFiles.filter(f => f.referenceOnly).map(f => <div key={f.id}>{aiPanel(f)}</div>)}</section>}
    {source && <section className="import-review" aria-labelledby="review-h">
      <div className="import-review-head"><div><p className="label">Step 2 · Check import</p><h2 id="review-h" ref={reviewHead} tabIndex={-1}>{isPDF && (!source.draft?.dates.length || rows.every(row => row.revenue == null)) ? 'Financial tables need attention' : 'Check what we read'}</h2></div><span className="chip">{isPDF ? `${dates.length} years · ${missing ? `${missing} values to complete` : 'all figures read'}` : `${source.parsed!.years.length} years loaded`}</span></div>
      <div className="import-metadata"><label htmlFor="company-name">Company name<input id="company-name" value={name} maxLength={200} onChange={e => { setName(e.target.value); setError(null) }} /></label>
        {financialFiles.length > 1 && <label htmlFor="financial-source">Use financial figures from<select id="financial-source" disabled={!!busy} value={sourceId} onChange={e => { const file = files.find(f => f.id === e.target.value); if (file) chooseSource(file) }}>{financialFiles.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}</select><span className="small muted">Other PDFs remain attached as references. Financial figures are not combined across files.</span></label>}
      </div>
      <section className="import-read" aria-labelledby="read-h">
        <h3 id="read-h">What we read</h3>
        <TableWrap units={`${isPDF ? (unit ? UNIT_WORD[unit] : 'unit not chosen yet') : 'Rs crore'} · from ${source.name}`} label="What we read: key lines by year">
          <table className="deal-table"><thead><tr><th scope="col">Line</th>{read.map((r, i) => <th scope="col" key={i}>{r.year}</th>)}</tr></thead>
            <tbody>{LINES.map(([label, f]) => <tr key={label}><th scope="row">{label}</th>{read.map((r, i) => <td key={i} className="num">{f(r.v) == null ? '–' : money(f(r.v))}</td>)}</tr>)}</tbody></table>
        </TableWrap>
        {isPDF ? <p className="small muted">Every figure and its source page is under “View all extracted figures and sources” below; anything we couldn’t read is listed first. Scanned pages can be misread, so compare with the statement.</p>
          : <p className="small muted">Any PDFs added above will be attached to the company automatically.</p>}
      </section>
      {source.parsed?.import_map && <WorkbookReview parsed={source.parsed} busy={fixing.busy} error={fixing.error} onFix={refix} />}
      <fieldset className="import-basis" disabled={!!busy}><legend>Reporting basis</legend>{(['consolidated', 'standalone'] as ReportingBasis[]).map(b => <label key={b} className={basisConfirmed && basis === b ? 'selected' : ''}><input type="radio" name="reporting-basis" value={b} checked={basisConfirmed && basis === b} onChange={() => { const matching = financialFiles.find(f => (f.draft?.basis ?? f.parsed?.company.source?.basis) === b); if (isPDF && matching && matching.id !== sourceId) chooseSource(matching); setBasis(b); setBasisConfirmed(true); setError(null) }} /><span><b>{b === 'consolidated' ? 'Consolidated' : 'Standalone'}</b><span>{b === 'consolidated' ? 'Group, including subsidiaries. Usual choice for group analysis.' : 'The company on its own. Use for the current bank / NBFC template.'}</span></span></label>)}</fieldset>
      {!basisConfirmed && <Notice title="Which basis is this statement?">The statement title says consolidated or standalone; we couldn’t tell from the file. Choose it above.</Notice>}
      {differentBasis && <Notice kind="error" alert>This source contains {detectedBasis} figures. Select {detectedBasis}, or choose a source with {basis} figures.</Notice>}
      {source.offer && <OfferNote offer={source.offer} years={dates.length} price={numeric(market.price)} onShares={shares => { setMarket(m => ({ ...m, shares })); setError(null) }} />}
      <fieldset className="import-market" disabled={!!busy}>
        <legend>Market inputs</legend>
        <div className="import-market-f">{([['price', source.offer ? 'Issue price (stands in for CMP)' : 'Market price (CMP), recommended', 'Rs', source.offer ? 'The issue price, or the top of the price band, so upside and multiples compare with what you would pay in the IPO.' : 'Needed for upside, reverse DCF and multiples. You can add it later.'],
          ['shares', source.offer ? 'Shares after the issue' : 'Shares outstanding', 'crore', source.offer ? 'From the Capital Structure chapter when printed; see above when it is not.' : isPDF ? 'Blank: estimated from share capital ÷ face value; check it against the reported count.' : 'From the export; correct it if needed.'],
          ['face', 'Face value per share', 'Rs', 'Printed in the share capital note.']] as const).map(([key, label, u, hint]) => <div className="field" key={key}>
            <label className="field-l" htmlFor={`im-${key}`}>{label}</label>
            <span className="field-box">{u === 'Rs' && <span className="field-u pre" aria-hidden="true">Rs</span>}
              <input id={`im-${key}`} className="field-in" inputMode="decimal" autoComplete="off" value={market[key]} aria-describedby={`im-${key}-h`}
                onChange={e => { setMarket(m => ({ ...m, [key]: e.target.value })); setError(null) }} />
              {u === 'crore' && <span className="field-u" aria-hidden="true">cr</span>}</span>
            <span className="field-hint" id={`im-${key}-h`}>{hint}</span></div>)}</div>
        {isPDF && !source.offer && unit && Number(market.face) > 0 && (rows.at(-1)?.share_cap ?? 0) > 0 && <button type="button" className="link small" onClick={() => { setMarket(m => ({ ...m, shares: String(Number(((rows.at(-1)!.share_cap! * FACTORS[unit]) / Number(m.face)).toFixed(6))) })); setError(null) }}>Calculate shares from share capital ÷ face value</button>}
      </fieldset>
      {isPDF ? <>
        {source.scanWarning && <Notice kind="warn">{source.scanWarning}</Notice>}
        {!!source.draft?.notPrinted?.length && <section className="import-zeroed" role="status" aria-labelledby="zeroed-h"><h3 id="zeroed-h">{source.draft.notPrinted.length === 1 ? '1 figure was' : `${source.draft.notPrinted.length} figures were`} set to 0 — please confirm</h3><p className="small">These lines do not appear anywhere in the statement, so the company most likely has none. If the annual report shows an amount elsewhere (for example in the notes), enter it instead.</p><ul>{source.draft.notPrinted.map(k => <li key={k}><b>{FIELDS.find(f => f[0] === k)?.[1] ?? k}</b> <span>{source.draft!.evidence[k]?.[0]?.quote}</span></li>)}</ul><button type="button" className="link small" onClick={() => { const all = document.getElementById('all-financials') as HTMLDetailsElement | null; if (all) { all.open = true; all.scrollIntoView({ behavior: 'smooth', block: 'start' }) } }}>Review or change these figures</button></section>}
        {(missing > 0 || dates.some(date => !date)) && aiPanel(source)}
        {!!source.draft?.warnings.length && <details className="fold"><summary>Import notes and calculations ({source.draft.warnings.length})</summary><ul>{source.draft.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></details>}
        {dates.some(date => !date) && <section className="import-attention"><h3>Annual reporting dates need attention</h3><p className="small muted">We could not identify two annual periods. Choose a complete annual statement, or enter the year-end dates shown in the source.</p><div className="import-metadata">{dates.map((date, i) => <label key={i}>Year {i + 1} end<input type="date" value={date} onChange={e => { setDates(ds => ds.map((d, index) => index === i ? e.target.value : d)); setError(null) }} /></label>)}</div></section>}
        <div className="import-metadata"><label htmlFor="financial-unit">Amounts in the source statement<select id="financial-unit" value={unit} onChange={e => { setUnit(e.target.value as FinancialUnit); setError(null) }}><option value="">Choose the printed unit</option><option value="crore">Rs crore</option><option value="million">Rs million</option><option value="billion">Rs billion</option><option value="thousand">Rs thousand</option><option value="lakh">Rs lakh</option><option value="rupees">Rupees</option></select></label><p className="small muted">The model converts source amounts to Rs crore. Cash-flow figures may remain blank if unavailable.</p></div>
        {attentionFields.length > 0 ? <section className="import-attention" aria-labelledby="attention-h"><h3 id="attention-h">{missing ? `${missing} values need attention` : 'Previously unresolved values are complete'}</h3><p className="small muted">These values could not be established from the source. Fill them from the statement, or use 0 only when you can confirm none was paid or held.</p>{financialTable(FIELDS.filter(([key]) => attentionFields.includes(key)), true)}</section> : null}
        <details className="fold import-all" id="all-financials"><summary>View all extracted figures and sources</summary>{financialTable(FIELDS)}</details>
        <p className="small muted">Other assets and other liabilities are calculated from the imported balance-sheet totals and classifications, and recorded in the model’s data lineage.</p>
      </> : null}
      {duplicate && <fieldset className="import-existing"><legend>{duplicate.company} is already in your browser library</legend>{otherBasis && <p className="small">It was saved with {savedBasis!.basis} figures and this file is {basis}, so it will be kept as a separate company.</p>}<label><input type="radio" name="duplicate-mode" checked={mode === 'update'} disabled={otherBasis} onChange={() => setDuplicateMode('update')} /> Update financials and keep assumptions, notes and the previous version</label><label><input type="radio" name="duplicate-mode" checked={mode === 'separate'} onChange={() => setDuplicateMode('separate')} /> Keep this as a separate company</label></fieldset>}
      <div className={`import-confirm${todo ? '' : ' is-ready'}`}><button type="button" className="primary" disabled={!!busy || differentBasis || fixing.busy} onClick={create}>{busy || (duplicate && mode === 'update' ? 'Update company' : 'Create company')}</button>
        <p className={`small import-status${todo ? ' todo' : ''}`} role="status">{status}</p>
        {errorNote}</div>
    </section>}
    {!source && errorNote}
    {!source && !cards && <p className="import-sample">Just exploring? <button type="button" className="link" disabled={!!busy} onClick={openSample}>Open the sample</button>: ten years of fictional financials.</p>}
  </div>
}

const KIND = { DRHP: 'draft red herring prospectus (DRHP)', RHP: 'red herring prospectus (RHP)', Prospectus: 'prospectus' } as const
const count = (n: number) => Math.round(n).toLocaleString('en-IN')

/** What an offer document gave the import: where the restated statements are, the issue price and the share count
 * after the issue (or how to estimate it while the RHP leaves it blank). */
function OfferNote({ offer, years, price, onShares }: { offer: OfferFacts; years: number; price: number | null; onShares: (crore: string) => void }) {
  const doc = offer.kind ? KIND[offer.kind] : 'offer document'
  const newShares = offer.freshIssue != null && price && price > 0 ? offer.freshIssue / price : null
  return <section className="import-offer" aria-labelledby="offer-h">
    <h3 id="offer-h">Read from the {doc}</h3>
    <p className="small">Its restated financial statements (pages {offer.pages[0]}–{offer.pages[offer.pages.length - 1]}) give {years} financial years.
      The part-year (stub) period printed beside them is left out: the model works in full years.</p>
    <dl>
      <dt>Issue price</dt>
      <dd>{offer.price ? `Rs ${offer.price} a share, fixed in the prospectus.` : offer.band ? `Price band Rs ${offer.band[0]} to Rs ${offer.band[1]}: the top of the band is used.`
        : 'Not printed yet: an RHP leaves it blank until the price band is announced. Enter the top of the price band below.'}</dd>
      <dt>Shares after the issue</dt>
      <dd>{offer.sharesAfter ? `${count(offer.sharesAfter)} (Capital Structure chapter).` : <>
        Not printed yet{offer.sharesBefore ? `; ${count(offer.sharesBefore)} before the issue` : ''}.{' '}
        {offer.sharesBefore && newShares ? <button type="button" className="link" onClick={() => onShares(crore(offer.sharesBefore! + newShares))}>
          Estimate: {count(offer.sharesBefore)} + new shares (fresh issue of up to Rs {count(offer.freshIssue! / 1e7)} crore ÷ the price) = {count(offer.sharesBefore + newShares)}</button>
          : offer.sharesBefore && offer.freshIssue != null ? 'Enter the issue price to estimate the new shares from the fresh issue.'
          : offer.sharesBefore ? <button type="button" className="link" onClick={() => onShares(crore(offer.sharesBefore!))}>Use {count(offer.sharesBefore)}: right when the issue only sells existing shares (an offer for sale)</button>
          : 'Enter it from the Capital Structure chapter.'}</>}</dd>
    </dl>
  </section>
}
