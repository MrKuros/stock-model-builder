import { useEffect, useState } from 'react'
import { api, clock } from './lib'
import { Notice } from './ui/Notice'
import { PageHead } from './ui/PageHead'
import { EmptyState } from './ui/EmptyState'

type Stage = 'drhp' | 'rhp' | 'prospectus'
interface IpoDoc { company: string; document: string; stage: Stage; date: string | null; link: string; band: [number, number] | null }
interface IpoCompany { company: string; stage: Stage; latest: string | null; band: [number, number] | null; documents: IpoDoc[]; model: string | null }
interface Pipeline { companies: IpoCompany[]; problems: string[]; links: Record<Stage, string>; fetched: string }

const HOSTED = import.meta.env.VITE_DEMO === '1'
const STAGE: Record<Stage, [string, string]> = { // filter label, the stage in words
  drhp: ['Draft filed', 'Draft (DRHP) filed with SEBI'], rhp: ['RHP filed', 'Red herring prospectus filed'], prospectus: ['Prospectus', 'Final prospectus: price fixed'],
}
const day = (iso: string | null) => iso ? new Date(`${iso}T00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '–'
const SEBI_LISTS = 'https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10' // SEBI's list of draft offer documents
const SEBI = { target: '_blank', rel: 'noopener noreferrer' } as const // SEBI asks that its pages open in a new window, never in a frame

/** Where "Model this IPO" goes: the Add company import, told which SEBI document to read. */
export const modelHref = (c: IpoCompany) => `/add?${new URLSearchParams({ ipo: c.model!, name: c.company, ...(c.band ? { band: c.band.join('-') } : {}) })}`
export interface IpoTarget { url: string; name: string; band: [number, number] | null }
/** The IPO an /add address asks to model; null unless it names a SEBI public-issue document page. */
export function ipoTarget(): IpoTarget | null {
  const q = new URLSearchParams(location.search), url = q.get('ipo') ?? ''
  if (!/^https:\/\/www\.sebi\.gov\.in\/filings\/public-issues\/[\w/.-]+\.html$/.test(url)) return null
  const band = (q.get('band') ?? '').split('-').map(Number)
  return { url, name: (q.get('name') ?? '').slice(0, 200), band: band.length === 2 && band.every(n => n > 0) ? [band[0], band[1]] : null }
}

/** IPOs: companies on their way to listing, from SEBI's own lists of offer documents (GET /api/ipos, backend/ipo.py),
 * grouped by company with the furthest stage reached; each document links to SEBI's page. "Model this IPO" opens the
 * statement import on the company's offer document. */
export default function Ipos() {
  const [data, setData] = useState<Pipeline | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tries, setTries] = useState(0)
  const [stage, setStage] = useState<Stage | ''>('')
  const [q, setQ] = useState('')
  useEffect(() => {
    const ctl = new AbortController()
    setError(null)
    api<Pipeline>('/api/ipos', { signal: ctl.signal }).then(setData).catch(e => { if (!ctl.signal.aborted) setError((e as Error).message) })
    return () => ctl.abort()
  }, [tries])
  const all = data?.companies ?? []
  const count = (s: Stage | '') => all.filter(c => !s || c.stage === s).length
  const words = q.trim().toLowerCase()
  const shown = all.filter(c => (!stage || c.stage === stage) && (!words || c.company.toLowerCase().includes(words)))
  return (
    <main id="main" className="page ipo-page" tabIndex={-1} aria-busy={!data && !error}>
      <PageHead label="Library" title="IPOs" purpose={<>Companies on their way to listing, from the offer documents they file with SEBI. Model one from its offer document.</>}
        loading={!data && !error} answer={data && all.length > 0 && <>{all.length} companies in SEBI’s lists: {count('prospectus')} with a final prospectus,
          {' '}{count('rhp')} with a red herring prospectus and {count('drhp')} with a draft.</>} />

      {error && <Notice kind="error" title="SEBI’s lists couldn’t be read." action={<button type="button" className="btn" onClick={() => setTries(t => t + 1)}>Try again</button>}>
        {error} The lists are also on <a href={SEBI_LISTS} {...SEBI}>SEBI’s site</a>.</Notice>}
      {data && data.problems.length > 0 && <Notice kind="warn" title="Part of the pipeline is missing.">{data.problems.join(' ')}</Notice>}

      <section aria-labelledby="ipo-list-h">
        <h2 id="ipo-list-h">The pipeline</h2>
        <p className="small muted">Newest first. Model this IPO {HOSTED ? 'asks you to download the PDF from SEBI, then add it' : 'reads the offer document from SEBI'}.</p>
        {!(error && !data) && <div className="ipo-filter">
          <div className="field ipo-stages"><span className="field-l" id="ipo-stage-l">Stage</span>
            <div className="seg" role="group" aria-labelledby="ipo-stage-l">
              {(['', 'drhp', 'rhp', 'prospectus'] as const).map(s => <button key={s} type="button" aria-pressed={stage === s} onClick={() => setStage(s)}>
                {s ? STAGE[s][0] : 'All'}{data && <span className="cnt">{count(s)}</span>}</button>)}
            </div></div>
          <div className="field ipo-q"><label htmlFor="ipo-q" className="field-l">Find a company</label>
            <span className="field-box"><input id="ipo-q" className="field-in text" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" /></span></div>
        </div>}
        {!data && !error && <div className="skel-block" aria-hidden="true" />}
        {data && !shown.length && <EmptyState title={all.length ? 'No company matches.' : 'SEBI’s lists had no offer documents just now.'}
          action={all.length ? <button type="button" className="btn" onClick={() => { setQ(''); setStage('') }}>Show every company</button> : undefined}>
          {all.length ? 'Clear the search or pick another stage.' : 'Try again later, or open the lists on SEBI’s site below.'}</EmptyState>}
        {shown.length > 0 && <ul className="ipo-list">{shown.map(c => <li key={c.company + c.latest} className="ipo-card">
          <div className="ipo-head">
            <h3>{c.company}</h3>
            <span className={`ipo-stage ${c.stage}`}>{STAGE[c.stage][1]}</span>
          </div>
          <ul className="ipo-docs" aria-label={`${c.company}: documents on SEBI`}>{c.documents.map(d => <li key={d.link}>
            <a href={d.link} {...SEBI}>{d.document}</a> <span className="small muted">{day(d.date)}</span></li>)}</ul>
          {c.band && <p className="small">Price band Rs {c.band[0]} to Rs {c.band[1]}</p>}
          {c.model ? <p className="ipo-act"><a className="btn" href={modelHref(c)}>Model this IPO</a></p>
            : <p className="small muted">Only an addendum or notice is listed: open SEBI’s page for the main document.</p>}
        </li>)}</ul>}
        {data && <p className="small muted">Source: SEBI’s lists of draft offer documents, red herring prospectuses and prospectuses (the newest 25
          of each), read {clock(data.fetched)} and kept for an hour. Open the full lists on SEBI’s site:{' '}
          <a href={data.links.drhp} {...SEBI}>drafts</a>, <a href={data.links.rhp} {...SEBI}>red herring prospectuses</a>,{' '}
          <a href={data.links.prospectus} {...SEBI}>prospectuses</a>.</p>}
      </section>

      <details className="fold ipo-terms" id="ipo-terms">
        <summary>What DRHP, RHP and price band mean</summary>
        <dl>
          <div><dt>DRHP</dt><dd>Draft red herring prospectus: the first draft of the offer document, filed with SEBI (the market regulator) for its
            comments. An “UDRHP” is an updated draft.</dd></div>
          <div><dt>RHP</dt><dd>Red herring prospectus: the near-final document, filed a few days before bidding opens. The price and the number of new
            shares are still blank in it.</dd></div>
          <div><dt>Prospectus</dt><dd>The final document, filed after bidding closes, with the issue price fixed.</dd></div>
          <div><dt>Price band</dt><dd>The lowest and highest price investors may bid at, announced just before bidding opens (often in an addendum).</dd></div>
          <div><dt>Restated financials</dt><dd>The company’s profit and loss, balance sheet and cash flow, usually for three financial years and a
            part-year, all restated to today’s accounting policies so the years compare. “Model this IPO” reads these.</dd></div>
        </dl>
      </details>
    </main>
  )
}
