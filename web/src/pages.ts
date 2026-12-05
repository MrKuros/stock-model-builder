/** Page metadata, one source of truth: the rail label (= the page's h1), its group (the eyebrow), a short purpose
 * (PageHead's default, the rail tooltip), the full description (the page index), finder keywords, and what a lender
 * model does with it.
 * URLs live in route.ts; nothing here changes a route. */
import type { Page } from './route'

export const GROUPS = ['Overview', 'Valuation', 'Model', 'Diligence', 'Transactions', 'Monitor & publish', 'Sources'] as const
export type Group = typeof GROUPS[number]

export interface PageMeta {
  label: string // rail label = h1
  group: Group
  purpose: string // one short sentence (about 15 words): under the h1 and in the rail's tooltip
  about: string // the full description: the page index (Summary's All pages fold, the phone's All pages sheet)
  keywords: string // finder synonyms, space separated
  /** Banks and NBFCs: 'na' = these pages use EV multiples or EBITDA; the rail dims them ("n/a · lender") and the URL
   * still opens the page that explains why. 'hide' = leave it out. (Reverse DCF reads "Implied RoE" for lenders.) */
  lender?: 'hide' | 'na'
}

export const PAGE_META: Record<Page, PageMeta> = {
  summary: { label: 'Summary', group: 'Overview', purpose: 'The answer first: CMP against fair value, what drives it and what could go wrong.',
    about: 'The answer first: CMP against bear, base and bull fair value, then what drives it, what could go wrong and what changed.',
    keywords: 'overview home answer verdict upside downside key financials' },
  valuation: { label: 'DCF valuation', group: 'Valuation', purpose: 'Fair value per share from discounted free cash flow, by scenario, with sensitivity and implied multiples.',
    about: 'Free cash flow to the firm discounted at WACC, with a Gordon-growth terminal value: fair value per share by scenario, sensitivity and the multiples it implies; beside it the dividend discount and residual income values.',
    keywords: 'dcf wacc fcff terminal growth tv fair value sensitivity multiples pe ratio p/e ev/ebitda ttm exit multiple bridge cost of capital ddm dividend discount residual income peg ev/sales' },
  'reverse-dcf': { label: 'Reverse DCF', group: 'Valuation', purpose: 'What the market price assumes: the growth and margins at which fair value equals CMP.',
    about: 'What the market price assumes: the growth, margin and other driver levels at which base-case fair value equals CMP.',
    keywords: 'implied expectations priced in market implied growth breakeven' },
  peers: { label: 'Peers & trading comps', group: 'Valuation', purpose: 'Trading multiples of listed peers and the value per share each one implies.',
    about: 'Relative valuation against listed peers: trading multiples and the value per share each multiple implies.',
    keywords: 'comps trading comparables compare relative valuation multiples pe p/e pb ev/ebitda peer group competitors' },
  scorecard: { label: 'Sector scorecard', group: 'Valuation', purpose: 'How the company ranks against others in your library from its NSE industry.',
    about: 'The company against the other companies in your library from its NSE industry: the median and its rank on growth, margin, returns, leverage and multiples.',
    keywords: 'sector industry rank median percentile league table scorecard relative library' },
  precedents: { label: 'Precedent transactions', group: 'Valuation', purpose: 'What buyers paid for similar businesses, applied to this company.',
    about: 'What acquirers paid for comparable businesses, as EV/revenue and EV/EBITDA, applied to this company.',
    keywords: 'deals transactions m&a multiples control premium acquisitions', lender: 'na' },
  sotp: { label: 'Sum of the parts', group: 'Valuation', purpose: 'Each business valued on its own, then added up to a value per share.',
    about: 'Value business by business: each segment at its own multiple, listed holdings at market less a holding-company discount.',
    keywords: 'sum of the parts sotp segments holdco discount conglomerate', lender: 'na' },
  football: { label: 'Football field', group: 'Valuation', purpose: 'Every valuation method’s range per share on one axis, against CMP.',
    about: 'Every valuation method’s range per share on one axis against CMP and the 52-week range.',
    keywords: 'valuation range summary methods 52-week football ddm dividend discount residual income', lender: 'na' },
  montecarlo: { label: 'Monte Carlo', group: 'Valuation', purpose: 'Thousands of random draws instead of three scenarios: the spread of fair value.',
    about: 'Thousands of draws of growth, margin, WACC and terminal growth instead of three scenarios: the distribution of fair value.',
    keywords: 'simulation distribution probability risk draws percentiles p50', lender: 'na' },
  forecast: { label: 'Forecast', group: 'Model', purpose: 'The drivers behind the three-statement forecast: rule defaults from history and your edits, by scenario.',
    about: 'The drivers behind the three-statement forecast, with rule defaults from history and your edits, by scenario.',
    keywords: 'drivers assumptions growth margin capex working capital scenarios inputs model' },
  statements: { label: 'Statements', group: 'Model', purpose: 'Reported and forecast P&L, balance sheet, cash flow, ratios and quarters, line by line.',
    about: 'Reported and forecast P&L, balance sheet, cash flow, ratios and quarterly results, line by line.',
    keywords: 'p&l income statement profit and loss balance sheet cash flow ratios quarterly results' },
  financials: { label: 'Historical trends', group: 'Model', purpose: 'Reported history before any forecast: growth, margins, returns and cash conversion.',
    about: 'Reported history before any forecast: growth, margins, returns and cash conversion, with CAGRs and charts.',
    keywords: 'history trends cagr charts 10-year ratios fundamentals business growth' },
  segments: { label: 'Segments', group: 'Model', purpose: 'Each business line from the results filings: revenue mix, margin and growth.',
    about: 'Each business line as reported in the results filings: revenue mix, segment margin, return on capital employed and growth, by year and quarter.',
    keywords: 'segments segment results business lines divisions revenue mix segment margin ebit segment roce capital employed conglomerate sotp' },
  risks: { label: 'Risks & forensics', group: 'Diligence', purpose: 'Red flags from fixed forensic rules on the reported numbers, by severity.',
    about: 'Fixed forensic rules on the reported numbers: red flags by severity, the rule and threshold behind each, and what was not tested.',
    keywords: 'forensic red flags beneish m-score cfo/pat contingent related party pledge auditor checks' },
  qoe: { label: 'Quality of earnings', group: 'Diligence', purpose: 'What a buyer’s diligence does to reported profit, cash and debt.',
    about: 'What a buyer’s diligence does to reported numbers: normalised EBITDA, cash conversion, the working-capital peg and debt-like items.',
    keywords: 'quality of earnings qoe normalised ebitda adjustments nwc peg working capital debt-like', lender: 'na' },
  quality: { label: 'Credit & scores', group: 'Diligence', purpose: 'How much debt the company can carry and service, with the Altman Z and Piotroski F scores.',
    about: 'How much debt the company carries and can service, how its returns are made, and the Altman Z and Piotroski F screens.',
    keywords: 'credit altman z piotroski f-score dupont roic leverage coverage interest cover', lender: 'na' },
  market: { label: 'Price & market risk', group: 'Diligence', purpose: 'How the share price has moved and is valued against its own history and the Nifty.',
    about: 'How the share price has behaved and is valued against its own history: returns against the Nifty, the 52-week range, delivery, P/E, P/B and EV/EBITDA bands, volatility, beta, drawdowns and one-day value at risk.',
    keywords: 'beta volatility drawdown var value at risk prices returns band chart p/e band pe band p/b band ev/ebitda band historical multiples delivery 52-week high low nifty relative performance futures options f&o derivatives open interest oi put-call ratio pcr max pain basis rollover ban' },
  ownership: { label: 'Shareholding', group: 'Diligence', purpose: 'Who owns the company, quarter by quarter: promoters, funds, retail and pledges.',
    about: 'Who owns the company, quarter by quarter from its NSE filings: promoter, FPI, DII and retail stakes, holders above 1%, promoter pledge and three rules.',
    keywords: 'shareholding promoter fii fpi dii mutual fund insurance retail pledge encumbered holders ownership pattern' },
  board: { label: 'Board & management', group: 'Diligence', purpose: 'Who runs and oversees the company: directors, key managers, the auditor and recent changes.',
    about: 'Who runs and oversees the company, from its NSE filings: directors and their committees, the CEO, CFO, company secretary and auditor, three years of appointments and exits, and four rules.',
    keywords: 'board directors independent director din kmp key managerial personnel management ceo md cfo company secretary auditor resignation appointment governance committees chairman profile registrar' },
  lbo: { label: 'LBO', group: 'Transactions', purpose: 'A leveraged buyout on the base case: the debt it can carry and the sponsor’s returns.',
    about: 'A leveraged buyout on the base-case forecast: sources and uses, a yearly debt schedule, covenants, and the sponsor’s IRR and MOIC.',
    keywords: 'leveraged buyout irr moic sponsor debt schedule covenant sources uses private equity pe', lender: 'na' },
  merger: { label: 'Merger model', group: 'Transactions', purpose: 'Buying another company: the offer, how it is paid for, and the effect on EPS.',
    about: 'An acquisition of another company: the offer, how it is paid for, purchase price allocation, and EPS accretion or dilution.',
    keywords: 'm&a accretion dilution acquisition eps synergies ppa open offer merger', lender: 'na' },
  tracking: { label: 'Results tracking', group: 'Monitor & publish', purpose: 'Reported results against this model’s forecast, line by line and driver by driver.',
    about: 'Reported results against this model’s forecast: variance by line and driver, guidance against actuals.',
    keywords: 'results quarterly guidance variance actuals run-rate changes tracking' },
  events: { label: 'Events & disclosures', group: 'Monitor & publish', purpose: 'What the company has filed with NSE: corporate actions, meetings, ratings and insider trades.',
    about: 'What the company has filed with NSE: dividends, bonuses, splits and buybacks, board meetings, announcements, credit ratings, and insider and promoter trades.',
    keywords: 'corporate actions dividend bonus split rights buyback ex-date record date board meeting announcements filings insider trading pit sast promoter buying selling pledge disclosures calendar credit rating crisil icra care india ratings acuite upgrade downgrade outlook watch' },
  dividends: { label: 'Dividends', group: 'Monitor & publish', purpose: 'What the company pays shareholders: dividend history, payout, yield, cover and forecast.',
    about: 'What the company pays its shareholders: dividend per share by year in today’s shares, payout, yield, growth, whether free cash flow covers it, each dividend declared with its ex-date, and the forecast.',
    keywords: 'dividend dividends dps dividend per share payout ratio yield dividend yield ex-date ex date record date bonus split adjusted dividend history cagr cover free cash flow income' },
  note: { label: 'Research note', group: 'Monitor & publish', purpose: 'An investment thesis, metrics and risks drafted from the model’s facts; it changes no input.',
    about: 'An investment thesis, key metrics and risks drafted from computed facts and cited quotations; it changes no model input.',
    keywords: 'research note notes thesis report memo write-up analyst notes' },
  tearsheet: { label: 'Tear sheet', group: 'Monitor & publish', purpose: 'The company on one printable A4 page.',
    about: 'The company on one printable A4 page: valuation, ten years of figures, the top risks, the football field, credit, the LBO and comps.',
    keywords: 'one pager print pdf summary tear sheet report card a4', lender: 'na' },
  versions: { label: 'Versions', group: 'Monitor & publish', purpose: 'One saved version of the model per day it changed: open or restore one.',
    about: 'One saved version of the model per day it changed: open one read-only, or restore it.',
    keywords: 'history restore saved versions' },
  documents: { label: 'Documents', group: 'Sources', purpose: 'The filings read for this model, where each number came from, and what is missing.',
    about: 'Filings and documents read for this model, data lineage for every number, and what each missing document would unlock.',
    keywords: 'annual report filings sources lineage pdf audit trail documents' },
  ask: { label: 'Ask the filings', group: 'Sources', purpose: 'Questions answered from this model’s documents and figures, with page citations.',
    about: 'Questions answered only from the documents attached to this model, with page citations.',
    keywords: 'ask question search filings citations' },
  'what-changed': { label: 'What changed', group: 'Sources', purpose: 'Two documents of one kind side by side: what was added, dropped or changed.',
    about: 'Two documents of one kind side by side, such as this year’s and last year’s annual report: new and dropped sentences, changed figures and risk words, each with its pages.',
    keywords: 'what changed compare documents year over year annual report transcript diff new risks dropped guidance changed numbers md&a redline' },
}

/** Pages in rail order, grouped (Ask the filings is listed: the rail may still leave it to the floating button). */
export const PAGE_GROUPS: [Group, Page[]][] = GROUPS.map(g => [g, (Object.keys(PAGE_META) as Page[]).filter(p => PAGE_META[p].group === g)])

/** Go-to targets below page level: statement tabs and key anchors. `sub` is a statement URL part, `anchor` an element id. */
export const FINDER_EXTRAS: { label: string; page: Page; sub?: string; anchor?: string; keywords: string }[] = [
  { label: 'P&L', page: 'statements', sub: 'profit-and-loss', keywords: 'profit and loss income statement p&l revenue sales ebitda pat net profit eps earnings' },
  { label: 'Balance sheet', page: 'statements', sub: 'balance-sheet', keywords: 'balance sheet assets liabilities equity debt' },
  { label: 'Cash flow', page: 'statements', sub: 'cash-flow', keywords: 'cash flow cfo capex fcf' },
  { label: 'Ratios', page: 'statements', sub: 'ratios', keywords: 'ratios roe roce margins' },
  { label: 'Quarterly results', page: 'statements', sub: 'quarters', keywords: 'quarterly results quarters' },
  { label: 'WACC and DCF inputs', page: 'valuation', anchor: 'how', keywords: 'wacc cost of capital beta rf erp terminal growth dcf inputs' },
  { label: 'Sensitivity', page: 'valuation', anchor: 'sens-wacc', keywords: 'sensitivity grid wacc tg' },
  { label: 'Dividend discount & residual income', page: 'valuation', anchor: 'other-methods', keywords: 'ddm dividend discount residual income excess return cost of equity ke peg ev/sales median pe intrinsic' },
  { label: 'Debt schedule', page: 'lbo', anchor: 'lbo-sch-h', keywords: 'debt schedule lbo tranches' },
  { label: 'Accretion / dilution', page: 'merger', anchor: 'mg-eps-h', keywords: 'accretion dilution eps merger' },
]
