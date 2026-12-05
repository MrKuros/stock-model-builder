/** A US company's amounts are in US$ million (backend/sec.py), an Indian company's in Rs crore. Pages and the engine's
 * own sentences label amounts "Rs … cr" with Indian digit grouping; while a US company is open, the text on screen is
 * read in dollars instead: "Rs 1,64,177 cr" -> "$164,177 m". Mirrors sec.usd_text. */
import { useEffect } from 'react'

const WORDS: [RegExp, string | ((m: string) => string)][] = [
  [/\bRs\.?\s?(?=[\d(−-])/g, '$'], [/\bRs\.?\s$/g, '$'], [/₹\s?/g, '$'], [/\bRs\b\.?/g, '$'], [/\bINR\b/g, 'USD'],
  [/\bcrores?\b/g, 'million'], [/\bCrores?\b/g, 'Million'], [/\bcr\b/g, 'm'],
  [/\b\d{1,2}(?:,\d\d)+,\d{3}\b/g, m => Number(m.replace(/,/g, '')).toLocaleString('en-US')],
]

export function usdText(s: string): string {
  for (const [rx, to] of WORDS) s = s.replace(rx, to as string)
  return s
}

const ATTRS = ['aria-label', 'title', 'placeholder']
const SKIP = 'textarea, [contenteditable], script, style'

function attr(el: Element, a: string) {
  const v = el.getAttribute(a)
  if (v) { const t = usdText(v); if (t !== v) el.setAttribute(a, t) }
}

function fix(node: Node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const v = node.nodeValue ?? ''
    if (!node.parentElement?.closest(SKIP)) { const t = usdText(v); if (t !== v) node.nodeValue = t }
    return
  }
  if (!(node instanceof Element) || node.closest(SKIP)) return
  for (const el of [node, ...node.querySelectorAll('*')]) for (const a of ATTRS) attr(el, a)
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) fix(n)
}

/** While `on` (a US company is open), every text on the page reads in US$ million, including what React renders later.
 * ponytail: rewrites rendered words, not each label's source; a label that must say rupees for a US company (none
 * today) would need its own words. Fixed points only (no "Rs" or "cr" left), so it never loops. */
export function useUsdLabels(on: boolean) {
  useEffect(() => {
    if (!on) return
    fix(document.body)
    const ob = new MutationObserver(ms => {
      for (const m of ms) {
        if (m.type === 'characterData') fix(m.target)
        else if (m.type === 'attributes') attr(m.target as Element, m.attributeName!)
        else m.addedNodes.forEach(fix)
      }
    })
    ob.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS })
    return () => ob.disconnect()
  }, [on])
}
