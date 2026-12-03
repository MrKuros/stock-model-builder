/** An offer document: the draft red herring prospectus (DRHP), red herring prospectus (RHP) or prospectus a company
 * files with SEBI to sell shares to the public. Read by rules, never guessed:
 * - where its "Restated Financial Information" is: the profit and loss, balance sheet and cash flow, usually three
 *   financial years and a part-year (stub) period, restated to today's accounting policies;
 * - the issue price (or the price band, the lowest and highest price bids may be made at) and the share count
 *   after the issue, from the cover page and the "Capital Structure" chapter. An RHP leaves these as [●] until the
 *   price is fixed; then they stay null and the user enters them. */

export interface OfferFacts {
  kind: 'DRHP' | 'RHP' | 'Prospectus' | null
  price: number | null // the issue price, once fixed (a prospectus)
  band: [number, number] | null // the price band, when printed
  faceValue: number | null
  sharesBefore: number | null // shares in issue before the offer
  sharesAfter: number | null // shares in issue after it (null while the RHP leaves it blank)
  freshIssue: number | null // new money raised by the company, in rupees ("up to"); an offer for sale adds no shares
  pages: number[] // 1-based pages holding the restated statements
}

// The restated statements' own headings: "Restated Consolidated Statement of Assets and Liabilities", "ANNEXURE II -
// RESTATED STATEMENT OF PROFIT AND LOSS", "Annexure III : Restated Consolidated Statement of Cash Flows".
const HEADING = String.raw`^\s*(?:annexure\s+[ivxl\d]+\s*[-–:.]?\s*)?(?:statement of\s+)?restated\s+(?:(?:consolidated|standalone|combined|summary)\s+)*(?:statements?\s+of\s+(?:assets\s*(?:and|&)\s*liabilities|profit\s*(?:and|&)\s*loss|cash\s*flows?)|balance\s+sheet)`
const FULL = new RegExp(HEADING, 'im')
// The "Summary Financial Information" chapter near the front repeats them in short: used only when the full ones are missing.
const SUMMARY = new RegExp(HEADING.replace(String.raw`^\s*`, String.raw`^\s*summary\s+of\s+`), 'im')

// A statement's heading sits under the company's name in its first lines; a note quoting a statement's name
// ("Notes to the Restated ... Statements", then "Restated Consolidated Statement of Profit and Loss:") is not one.
const top = (page: string) => {
  const lines = page.split('\n').filter(l => l.trim()).slice(0, 6)
  return lines.some(l => /^\s*(?:annexure\s+[ivxl\d]+\s*[-–:.]?\s*)?notes to\b/i.test(l)) ? '' : lines.join('\n')
}
const amount = (s: string) => Number(s.replace(/[,^*]/g, ''))

/** 1-based pages of the restated statements: each headed page and the one after it (a statement running over).
 * Empty for a document that isn't an offer document. */
export function restatedPages(pages: string[]): number[] {
  for (const re of [FULL, SUMMARY]) {
    const hit = pages.flatMap((p, i) => re.test(top(p)) ? [i + 1] : [])
    if (hit.length) return [...new Set(hit.flatMap(n => n < pages.length ? [n, n + 1] : [n]))]
  }
  return []
}

/** The document with only its restated statement pages kept (others blank, so page numbers stay the PDF's). */
export const onlyPages = (pages: string[], keep: number[]) => pages.map((p, i) => keep.includes(i + 1) ? p : '')

export function offerFacts(pages: string[]): OfferFacts {
  const cover = pages.slice(0, 5).join('\n').replace(/[ \t]+/g, ' ')
  // The cover names the document on a line of its own; the text below mentions the others ("filed the DRHP").
  const name = cover.match(/^\s*-?\s*((?:draft )?red herring prospectus|prospectus)\s*$/im)?.[1].toLowerCase()
  const kind = name === 'draft red herring prospectus' ? 'DRHP' : name === 'red herring prospectus' ? 'RHP' : name ? 'Prospectus' : null
  // "AT A PRICE OF ₹ 150^ PER EQUITY SHARE (INCLUDING A SHARE PREMIUM ...) (“ISSUE PRICE”)": the price the label names,
  // not a pre-IPO placement's; a placeholder ([●]) is no price.
  const price = cover.match(/\bAT\s+A\s+PRICE\s+OF\s*(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\^?\*?\s*PER\s+EQUITY\s+SHARE[^“”"]{0,160}[“"](?:ISSUE|OFFER)\s+PRICE/i)
  const band = cover.match(/PRICE BAND[^₹\n]{0,60}(?:₹|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(?:TO|-|–)\s*(?:₹|Rs\.?)\s*([\d,]+(?:\.\d+)?)/i)
  const cap = pages.find(p => /^\s*CAPITAL STRUCTURE\s*$/m.test(p))?.replace(/[ \t]+/g, ' ') ?? ''
  // "B ISSUED, SUBSCRIBED AND PAID-UP SHARE CAPITAL BEFORE THE OFFER\n 150,116,700 Equity Shares of face value of ₹10 each"
  const shares = (when: string) => {
    const m = cap.match(new RegExp(String.raw`PAID[- ]UP (?:EQUITY )?(?:SHARE )?CAPITAL ${when} THE (?:OFFER|ISSUE)[^\n]*\n(?:[^\n\d]*\n)?\s*([\d,]+)\^?\*?\s+Equity Shares`, 'i')) // "Equity Shares comprising:" may come first
    return m ? amount(m[1]) : null
  }
  const face = cap.match(/Equity Shares of face value (?:of\s*)?(?:₹|Rs\.?|INR)\s*(\d+(?:\.\d+)?)/i)
  const fresh = cap.match(/Fresh Issue of[\s\S]{0,240}?aggregating (?:up )?to\s*(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\^?\s*(million|crores?|lakhs?|lacs?)/i)
  const scale = (u: string) => /^m/i.test(u) ? 1e6 : /^c/i.test(u) ? 1e7 : 1e5
  const p = price ? amount(price[1]) : null
  return {
    kind, price: p && p > 0 ? p : null, band: band ? [amount(band[1]), amount(band[2])] : null,
    faceValue: face ? +face[1] : null, sharesBefore: shares('BEFORE'), sharesAfter: shares('AFTER'),
    freshIssue: fresh ? amount(fresh[1]) * scale(fresh[2]) : null, pages: restatedPages(pages),
  }
}
