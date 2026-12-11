import { useState, type ReactNode } from 'react'
import { baseCagr, grow, last3Of, subjectOf, useWrite, verdictWords } from './Note'
import { flagTitle, riskWords } from './Risks'
import { peerWords } from './Peers'
import { yearSources } from './Documents'
import { ago } from './Fetch'
import { qfy } from './lib'
import { growth } from './Statements'
import { latestScored, quarterWords, unreviewed } from './Tracking'
import { useAi } from './Sources'
import { ImpliedCard, LenderKeyFinancials, isLender, lenderOf } from './Lender'
import { InsurerKeyFinancials, LifeImpliedCard, insurerOf } from './Insurer'
import { More, Next, NotAdvice, PageHead, Stepper } from './Shell'
import { PriceAxis } from './ui/PriceAxis'
import { Notice } from './ui/Notice'
import { PageIndex } from './ui/PageIndex'
import { BOUNDS, markVisit, seen, visitKey } from './Model'
import { readRoute, useHref } from './route'
import { T } from './Term'
import { Chip } from './ui/Chip'
import { RULES, changeAnswer, companyHealth, insurerHealth, lenderHealth, priceAnswer, riskAnswer, type Answer, type Mark } from './fourq'
import { isSimple, word } from './view'
import { SEV_WORD, capOf, fmt, fy, money, properName, rs, sevCounts, when, type Cagr, type ModelDoc, type Parsed, type Projection, type Severity } from './lib'

const pc = (v: number) => fmt(v, 'pct')

interface Props {
  parsed: Parsed; doc: ModelDoc; setDoc: (f: (d: ModelDoc) => ModelDoc) => void; projection: Projection | null
  check: ReactNode; checkMsg: ReactNode // Check for new results, and what it last said
  onReview: () => void
  alert?: ReactNode // Add alert: price, fair value, results, filings, ratings, ownership
}

/** Summary: the answer line, then five cards, each opening the page with its evidence; the note's thesis points,
 * data sources, and Mark as reviewed. */
export default function Summary({ parsed, doc, setDoc, projection, check, checkMsg, onReview, alert }: Props) {
  const href = useHref()
  const ai = useAi()
  const { company, years } = parsed
  const name = subjectOf(company)
  const restatedOpen = [...new Set((company.source?.restated ?? []).filter(r => !r.used).map(r => r.year))]
  const v = projection?.valuation ?? null
  const sv = v?.scenarios.base
  const price = v?.price ?? null
  const values = { bear: v?.scenarios.bear.per_share ?? null, base: sv?.per_share ?? null, bull: v?.scenarios.bull.per_share ?? null }
  const { answer, fix } = verdictWords(parsed, projection, false) // the implied line sits beside the fair value
  const noValue = !!v && (values.base == null || values.base <= 0)
  const implied = sv?.implied_growth ?? null
  const l3 = last3Of(parsed)
  const best = (cs: Cagr[] = []) => (cs.length ? cs.reduce((a, b) => (b.value > a.value ? b : a)) : null)
  const best5 = best(parsed.cagrs?.['5'])
  const t = projection?.tracking
  const s = latestScored(t)
  const fresh = !!s && unreviewed(doc, t)
  const rev = s?.year.lines.find(l => l.key === (company.kind === 'lender' ? 'advances' : 'revenue'))
  const vs = (e: number | null | undefined) => (e == null ? '' : `${company.kind === 'lender' ? 'Advances' : 'Revenue'} ${pc(Math.abs(e))} ${e >= 0 ? 'ahead of' : 'behind'} forecast.`)
  const since = company.source?.fetched_at ?? doc.saved_at
  const lastQ = company.quarters?.dates.at(-1)
  const qt = projection?.quarter
  const qline = qt && quarterWords({ ...qt, rev: qt.lines.find(l => l.key === 'revenue')?.gap ?? null, pat: qt.lines.find(l => l.key === 'pat')?.gap ?? null, lines: qt.lines })
  const c = sevCounts(parsed.forensic)
  const tn = doc.note
  const noteStale = !!tn && projection?.inputs_hash != null && tn.inputs_hash !== projection.inputs_hash
  const w = useWrite(doc, setDoc)
  const peers = doc.peers
  const read = peers?.approved_at ? projection?.peers?.peers.filter(r => r.metrics && peers.chosen.includes(r.symbol ?? '')).length ?? 0 : 0
  const fixLink = fix && <a className="primary" href={href(fix.page, fix.anchor)}>{fix.label}</a>
  const lender = isLender(parsed), ins = insurerOf(parsed)
  const hist = parsed.hist ?? company.hist, lastH = hist[hist.length - 1] ?? {}, lastR = parsed.ratios[parsed.ratios.length - 1] ?? {}
  const year = years[years.length - 1]

  const warnings = (v as { warnings?: string[] } | null)?.warnings ?? []
  const route = readRoute()

  return (
    <>
      <PageHead page="summary" purpose={isSimple() ? `${properName(company.name).replace(/\s+(ltd\.?|limited)$/i, '').trim()}: what one share may be worth, from its figures through ${fy(years[years.length - 1])} and a ${doc.n}-year forecast.` : `${properName(company.name).replace(/\s+(ltd\.?|limited)$/i, '').trim()}: ${ins === 'life' ? 'appraisal value (embedded value + new business)' : lender ? 'residual-income valuation' : 'three-statement forecast and DCF'}, financials through ${fy(years[years.length - 1])}, ${doc.n}-year forecast.`}
        loading={!v && !answer} answer={answer} />
      {fixLink && <p className="fix-line">{fixLink}</p>}
      {v && <FourQ items={[
        ['Is the price below the estimate?', priceAnswer(price, values, word('base').toLowerCase()), href('valuation'), lender ? 'Valuation and range' : 'DCF valuation and range'],
        ['Is the business healthy?', ins ? insurerHealth({ solvency: lastH.solvency ?? lastR.solvency, combined: lastR.combined ?? lastH.combined, roe: lastR.roe ?? lastH.roe, life: ins === 'life', year })
          : lender ? lenderHealth({ gnpa: lastH.gnpa_pct, cet1: lastH.cet1, crar: lastH.crar, roa: lastR.roa, year })
          : companyHealth({ ndEbitda: lastH.nd_ebitda, fcf: hist.map(h => h.fcf), roce: lastH.roce ?? lastR.roce, year }),
          href(lender ? 'financials' : 'quality'), lender ? 'Historical trends' : 'Credit & scores'],
        ['What could go wrong?', riskAnswer(parsed.forensic, flagTitle), href('risks'), 'Red flags'],
        ['What changed?', changeAnswer({
          annual: fresh ? { year: s!.year.year, label: company.kind === 'lender' ? 'Advances' : 'Revenue', err: rev?.err ?? null } : null,
          quarter: qt ? { name: `${qt.period} ${fy(qt.year)}`, status: qt.status,
            gaps: qt.lines.filter(l => ['revenue', 'nii', 'pat'].includes(l.key)).map(l => [l.key === 'pat' ? 'profit (PAT)' : l.label.toLowerCase().replace(/^nii$/, 'NII'), l.gap]) } : null,
          latest: lastQ ? qfy(lastQ) : fy(years[years.length - 1]), saved: since ? when(since).replace(/ \d{4}$/, '') : null }),
          href('tracking'), 'Results tracking'],
      ]} />}
      {warnings.length > 0 && <Notice kind="warn" title="Check the valuation inputs" action={<a href={href('valuation', 'how')}>DCF assumptions</a>}>
        {warnings.map((w, i) => <p key={i}>{w}</p>)}</Notice>}
      {doc.active !== 'base' && <p className="small-note">This page shows the {word('base').toLowerCase()} case. {word(doc.active)}-case fair value:
        {v && (v.scenarios[doc.active].per_share ?? 0) > 0 ? <> <span className="num ours">Rs {rs(v.scenarios[doc.active].per_share!)}</span>/share</> : ' n/a'}.{' '}
        <a href={href('valuation')}>All scenarios on DCF valuation</a></p>}
      {fresh && <div className="banner new" role="status"><p><b>New results: {fy(s!.year.year)}.</b> {vs(rev?.err)}</p>
        <div className="banner-act"><a className="btn" href={href('tracking')}>Results tracking</a></div></div>}

      {/* the verdict is the answer line above; the card shows the four values and where CMP sits */}
      <article className="summary-valuation" aria-labelledby="q1">
        <h2 id="q1" className="summary-valuation-h">{word('cmp')} and {word('fair_value').toLowerCase()} <span className="cnt">Rs per share</span></h2>
        <dl className="summary-values" aria-label="CMP and scenario fair values, rupees per share">
          <div className="market-value"><dt><T k="cmp" /></dt><dd className="num mkt">{price == null ? <a href={href('valuation', 'v-price')}>Enter {word('cmp')}</a> : `Rs ${rs(price)}`}</dd></div>
          {(['bear', 'base', 'bull'] as const).map(scenario => <div key={scenario} className={scenario === 'base' ? 'base-value' : undefined}>
            <dt>{isSimple() ? word(scenario) : `${word(scenario)} ${word('fair_value').toLowerCase()}`}</dt><dd className={`num${scenario === 'base' ? ' ours' : ''}`}>
              {(values[scenario] ?? 0) > 0 ? `Rs ${rs(values[scenario]!)}` : 'n/a'}</dd>
          </div>)}
        </dl>
        {noValue ? <p className="small">The current assumptions do not produce a positive fair value. Review the forecast and valuation checks.</p>
          : v ? <PriceAxis size="full" price={price} bear={values.bear} base={values.base} bull={values.bull} cmpHref={href('valuation', 'v-price')} />
          : <p className="answer skel-line" aria-busy="true"><span className="sr">Calculating</span></p>}
        {!noValue && <Assumes parsed={parsed} doc={doc} projection={projection} />}
        <a className="go" href={href('valuation')}>{ins === 'life' ? 'Appraisal value and sensitivity' : lender ? 'Residual income and sensitivity' : 'DCF valuation and sensitivity'}</a>
      </article>
      {!doc.reviewed_at && <Ready price={price} doc={doc} onReview={onReview} />}

      <div className="summary-workbench">
      <div className="cards summary-analysis">

        {ins === 'life' ? <LifeImpliedCard projection={projection} /> : lender ? <ImpliedCard parsed={parsed} projection={projection} /> : <article className="acard" aria-labelledby="q2">
          <h2 id="q2">Reverse DCF</h2>
          {noValue || price == null ? <p className="serif">{noValue ? 'No positive fair value' : `No ${word('cmp')}`}, so nothing to solve for.</p>
            : implied == null ? <p className="serif">No flat revenue growth between −30% and +80% reconciles base-case FV to CMP.</p>
            : <>
              <p className="serif">What {isSimple() ? 'the price' : 'CMP'} implies for revenue <T k="cagr" /> over {doc.n} years, against the record
                {best5 && <> (best 5 years: {fy(best5.from)}–{best5.to.slice(-2)})</>}.</p>
              <Bars rows={[['Implied', implied, 'mkt'], ...(best5 ? [['Best 5-yr', best5.value, 'ink'] as const] : []), ...(l3 != null ? [['Last 3-yr', l3, 'ink'] as const] : [])]} />
            </>}
          <a className="go" href={href('reverse-dcf')}>Implied expectations</a>
        </article>}

        <article className="acard" aria-labelledby="q3">
          <h2 id="q3">Risks & forensics</h2>
          <p className="serif">{riskWords(parsed.forensic)}</p>
          <Meter c={c} />
          <a className="go" href={href('risks')}>Red flags</a>
        </article>

        <article className="acard" aria-labelledby="q4">
          <h2 id="q4">Results tracking</h2>
          {fresh ? <p className="serif">New results: {fy(s!.year.year)}. {vs(rev?.err)}</p>
            : <p className="serif">No new results since the model was built{since ? ` (${when(since).replace(/ \d{4}$/, '')})` : ''}.
              {' '}Latest filed: {lastQ ? qfy(lastQ) : fy(years[years.length - 1])}.</p>}
          {qline && <p className="small"><a href={href('tracking', 'quarter')}>{qline}</a>.</p>}
          <div className="acard-act">{!fresh && check}{alert}</div>
          {checkMsg && <p className="small" role="status">{checkMsg}</p>}
          <a className="go" href={href('tracking')}>Results vs forecast</a>
        </article>

        <article className="acard" aria-labelledby="q5">
          <h2 id="q5">Peers & trading comps</h2>
          <p className="serif">{!peers?.approved_at ? 'No peer set yet.' : !read || !projection?.peers ? 'Peer set chosen; financials not read yet.'
            : peerWords(projection.peers, read, name)}</p>
          <a className="go" href={href('peers')}>{peers?.approved_at ? 'Relative valuation' : 'Choose peers'}</a>
        </article>
      </div>
      {ins ? <InsurerKeyFinancials parsed={parsed} projection={projection} /> : lender ? <LenderKeyFinancials parsed={parsed} projection={projection} /> : <KeyFinancials parsed={parsed} projection={projection} />}
      </div>
      <TryIt doc={doc} setDoc={setDoc} projection={projection} lender={lender} />

      <section className="note-x" aria-labelledby="nx-h">
        <h2 id="nx-h">Research note {tn && <span className="ai-tag">AI-drafted · numbers rule-checked</span>}</h2>
        {tn ? <>
          <p className="small dim">Written {when(tn.written_at)} from this model’s outputs.</p>
          {noteStale && <p className="stale-note">Written for earlier inputs. <a href={href('note')}>Review and rewrite the note</a>.</p>}
          <ol className="nx-points">{tn.thesis.map((p, i) => <li key={i} className="serif"><b>{p.head}</b></li>)}</ol>
          <a className="btn" href={href('note')}>Read the full note</a>
        </> : ai && !ai.available ? <p className="small muted">{HOSTED
          ? 'AI drafting isn’t available on this shared site; everything on this page is computed by rules.'
          : <>AI drafting is off; everything on this page is computed by rules. <a href={href('documents', 'ai')}>Set up AI (LLM_CMD)</a></>}</p>
        : <>
          <p className="serif">Not written yet. AI drafts a three-point thesis from this model’s outputs{lender ? ', including residual-income value, implied RoE and capital and asset-quality checks' : ''}; every number is checked before saving.</p>
          <p><button type="button" className="btn" onClick={w.write} disabled={w.busy || !ai}>{w.busy ? 'Writing the note · about a minute…' : 'Write the note (about a minute)'}</button></p>
          {w.fail && <Notice kind="error" alert action={<button type="button" className="link" onClick={w.write}>Try again</button>}>{w.fail.text}{w.fail.checks?.length ? ` ${w.fail.checks.map(x => x.detail).join(' ')}` : ''} Nothing was saved.</Notice>}
        </>}
      </section>

      <p className="src-line-s small">Source: {yearSources(company, years).map(([l, y]) => `${l} ${y}`).join(' and ')}
        {company.source?.symbol ? ` · CMP ${ago(company.source.price_at)}` : ''} · <a href={href('documents', 'sources')}>Details</a>
        {restatedOpen.length > 0 && <> · {restatedOpen.join(', ')} restated later, not like-for-like:{' '}
          <a href={href('documents', 'restated')}>choose filed or restated</a></>}</p>
      <NotAdvice />

      {/* the rail lists every page already: here, with what each one does, one click away */}
      {route.slug && <More id="all-pages" title={`All pages for ${properName(company.name).replace(/\s+(ltd\.?|limited)$/i, '').trim()}: what each one does`}>
        <PageIndex slug={route.slug} version={route.version} lender={lender} current="summary" /></More>}

      <Next lead={doc.reviewed_at ? <>Reviewed {when(doc.reviewed_at).replace(/ \d{4}$/, '')}.</> : <>The {lender || ins ? 'valuation' : 'DCF'} behind these numbers: inputs beside the results.</>}>
        {doc.reviewed_at ? <button type="button" className="btn" onClick={onReview}>Mark as draft</button> : <a className="btn" href={href('valuation')}>{lender || ins ? 'Valuation' : 'DCF valuation'}</a>}
      </Next>
    </>
  )
}

const HOSTED = import.meta.env.VITE_DEMO === '1'

const SEV_OF: Record<Mark, Severity> = { green: 'ok', amber: 'medium', red: 'high', none: 'not_checked' }
const cut = ([a, b]: readonly [number, number], f: (x: number) => string, lower = false) =>
  lower ? `green up to ${f(a)}, red over ${f(b)}` : `green from ${f(a)}, red under ${f(b)}`
const pct0 = (x: number) => `${+(x * 100).toFixed(1)}%`

/** Four questions, answered first: a mark (its word says what the colour says), one plain sentence, and the page with
 * the evidence. The marks are rules of thumb from fourq.ts, listed in the fold. Same card in every view. */
function FourQ({ items }: { items: [q: string, a: Answer, to: string, link: string][] }) {
  const [how, setHow] = useState(false)
  return (
    <section className="fourq" aria-labelledby="fq-h">
      <div className="fq-head">
        <h2 id="fq-h">At a glance</h2>
        <button type="button" className="link small" aria-expanded={how} aria-controls="fq-how" onClick={() => setHow(h => !h)}>
          {how ? 'Hide how these are judged' : 'How these are judged'}</button>
      </div>
      <ul className="fq-list">{items.map(([q, a, to, link]) => <li key={q} className={`fq-${a.mark}`}>
        <h3>{q}</h3>
        <Chip sev={SEV_OF[a.mark]}>{a.word}</Chip>
        <p>{a.text}</p>
        <a className="go" href={to}>{link}</a>
      </li>)}</ul>
      {how && <div id="fq-how" className="fq-how small">
        <p>Rules of thumb on the model’s own numbers. They are estimates, not advice.</p>
        <ul>
          <li>Price: green at or below the base estimate, amber above it but inside the bear–bull range, red above the range.</li>
          <li>Health, company: net debt in years of operating profit (net debt ÷ EBITDA) {cut(RULES.netDebtEbitda, String, true)};
            share of the last 5 years with positive free cash flow {cut(RULES.fcfPositive, pct0)}; <T k="roce" /> {cut(RULES.returns, pct0)}.</li>
          <li>Health, bank or NBFC: <T k="gnpa" /> {cut(RULES.gnpa, pct0, true)}; CET1 {cut(RULES.cet1, pct0)} (NBFC CRAR {cut(RULES.crar, pct0)});{' '}
            <T k="roa" /> {cut(RULES.roa, pct0)}.</li>
          <li>Health, insurer: solvency {cut(RULES.solvency, x => `${x}x`)}; combined ratio {cut(RULES.combined, pct0, true)}; RoE {cut(RULES.returns, pct0)}.</li>
          <li>Health overall: green when every measure is green, red when two or more are red, else amber.</li>
          <li>Red flags: red with any high flag, amber with any medium one, else green.</li>
          <li>Results: green when ahead of or in line with the forecast, amber when behind, red when more than {pct0(RULES.results[1])} behind.</li>
        </ul>
      </div>}
    </section>
  )
}

/** What the base estimate assumes, against what today's price implies: the reverse DCF's revenue growth, a lender's
 * implied RoE, a life insurer's implied VNB growth. Said once on Summary, here beside the fair value. */
function Assumes({ parsed, doc, projection }: { parsed: Parsed; doc: ModelDoc; projection: Projection | null }) {
  const v = projection?.valuation, l = lenderOf(projection)
  if (!v) return null
  let says: ReactNode = null
  if (l && insurerOf(parsed) === 'life') says = <>This estimate assumes new-business value (<T k="vnb" />) grows {pc(l.g)} a year after the forecast
    {l.price != null && l.implied_vnb_g != null ? <>; today’s price implies {pc(l.implied_vnb_g)}</> : null}.</>
  else if (l) {
    const roe = l.scenarios.base.roe_t
    says = roe == null ? null : <>This estimate assumes a long-run return on equity (<T k="roe_ss">RoE</T>) of {pc(roe)}
      {l.price != null && l.implied_roe != null ? <>; today’s price implies {pc(l.implied_roe)}</> : null}.</>
  } else {
    const ours = baseCagr(parsed, projection), implied = v.scenarios.base.implied_growth ?? null
    says = ours == null ? null : <>This estimate assumes revenue will {grow(ours)} a year for {doc.n} years
      {v.price == null ? null : implied == null ? <>; no growth rate between −30% and +80% a year matches today’s price</>
        : <>; today’s price implies it would {grow(implied)} a year</>}.</>
  }
  return says && <p className="assumes">{says}</p>
}

/** First run: what to do before relying on the model, each step ticked from the model's state; gone once reviewed. */
function Ready({ price, doc, onReview }: { price: number | null; doc: ModelDoc; onReview: () => void }) {
  const href = useHref()
  const [hidden, setHidden] = useState(() => seen(visitKey('ready-hidden')))
  if (hidden) return null
  const edits = Object.values(doc.assumption_sources).some(src => Object.values(src ?? {}).some(x => x !== 'history'))
  const steps: [string, boolean, string, string | null][] = [
    ['Check the import', true, href('statements'), null],
    [`Enter ${word('cmp')}`, price != null, href('valuation', 'v-price'), null],
    ['Review the forecast drivers', edits || seen(visitKey('forecast')), href('forecast'), 'forecast'],
    ['Read the red flags', seen(visitKey('risks')), href('risks'), 'risks'],
  ]
  return (
    <section className="card ready" aria-labelledby="ready-h">
      <div className="ready-h"><h2 id="ready-h">Get this model ready</h2>
        <button type="button" className="link small" onClick={() => { markVisit('ready-hidden'); setHidden(true) }}>Dismiss</button></div>
      <ol>{steps.map(([text, done, to, key]) => <li key={text} className={done ? 'done' : undefined}>
        <span className="tick" aria-hidden="true">{done ? '✓' : ''}</span>
        <a href={to} onClick={() => key && markVisit(key)}>{text}</a>{done && <span className="sr"> (done)</span>}</li>)}
        <li><span className="tick" aria-hidden="true" /><button type="button" className="primary" onClick={onReview}>Mark reviewed</button></li>
      </ol>
    </section>
  )
}

/** Page 1 of a broker note: the last reported year and the first two base-case forecast years, with Mcap and EV at CMP. */
function KeyFinancials({ parsed, projection }: { parsed: Parsed; projection: Projection | null }) {
  const v = projection?.valuation
  const p = projection?.scenarios.base
  if (!v || !p?.length) return null
  const hist = parsed.hist ?? parsed.company.hist, n = hist.length
  const now = v.shares ?? null, lastShares = parsed.company.market?.shares_hist?.[n - 1] ?? now
  const cols = [
    { y: `${fy(parsed.years[n - 1])}A`, r: hist[n - 1], prev: n > 1 ? hist[n - 2] : null, sh: lastShares, e: false },
    ...p.slice(0, 2).map((r, i) => ({ y: fy(projection!.years[i]).replace(/E?$/, 'E'), r, prev: i ? p[i - 1] : hist[n - 1], sh: now, e: true })),
  ]
  const cap = capOf(v)
  const div = (a: number | null | undefined, b: number | null | undefined) => (a != null && b != null && b > 0 ? a / b : null)
  const eps = (c: typeof cols[number]) => div(c.r.pat, c.sh)
  const epsPrev = (i: number) => (i ? eps(cols[i - 1]) : div(cols[0].prev?.pat, cols[0].sh))
  const lines: [ReactNode, (c: typeof cols[number], i: number) => string][] = [
    ['Revenue', c => money(c.r.revenue)],
    [<>Revenue <T k="yoy" /></>, c => fmt(growth(c.r.revenue, c.prev?.revenue), 'pct')],
    [<T k="ebitda" />, c => money(c.r.ebitda)],
    [<T k="ebitda_margin" />, c => fmt(div(c.r.ebitda, c.r.revenue), 'pct')],
    [<T k="pat" />, c => money(c.r.pat)],
    [<><T k="eps" /> (Rs)</>, c => { const e = eps(c); return e == null ? '–' : e.toFixed(2) }],
    [<>EPS <T k="yoy" /></>, (c, i) => { const a = eps(c), b = epsPrev(i); return fmt(a != null && b != null && b > 0 ? a / b - 1 : null, 'pct') }],
    [<T k="pe" />, c => { const e = eps(c); return fmt(v.price != null && e != null && e > 0 ? v.price / e : null, 'x') }],
    [<T k="ev_ebitda" />, c => fmt(cap && (c.r.ebitda ?? 0) > 0 ? cap.ev / c.r.ebitda! : null, 'x')],
    [<T k="roe" />, c => fmt(c.r.roe, 'pct')],
    [<T k="roce" />, c => fmt(c.r.roce, 'pct')],
  ]
  return (
    <section className="keyfin" aria-labelledby="kf-h">
      <h2 id="kf-h">Key financials <span className="cnt">Rs cr · {word('base').toLowerCase()} case · multiples at {isSimple() ? 'the price' : 'CMP'}</span></h2>
      <div className="table-wrap" tabIndex={0} role="region" aria-labelledby="kf-h">
        <table className="kf-table">
          <thead><tr><th scope="col"><span className="sr">Metric</span></th>{cols.map(c => <th scope="col" key={c.y} className={c.e ? 'proj' : undefined}>{c.y}</th>)}</tr></thead>
          <tbody>{lines.map(([label, f], k) => <tr key={k}><th scope="row">{label}</th>
            {cols.map((c, i) => <td key={c.y} className={c.e ? 'proj' : undefined}>{f(c, i)}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {cap && <p className="small muted kf-foot">{word('cmp')} Rs {rs(v.price!)} · <T k="mcap" /> Rs {money(cap.mcap)} cr · <T k="ev" /> Rs {money(cap.ev)} cr ·{' '}
        <T k="net_debt" /> Rs {money(cap.ev - cap.mcap)} cr</p>}
    </section>
  )
}

/** Horizontal bars on one scale, the figure written beside each (a negative one says so in its sign and its words). */
export function Bars({ rows }: { rows: readonly (readonly [string, number, 'mkt' | 'ink'])[] }) {
  const max = Math.max(...rows.map(r => Math.abs(r[1])), 1e-9)
  return (
    <dl className="hbars">{rows.map(([k, x, tone]) => <div key={k}>
      <dt>{k}</dt>
      <dd><span className={`hb ${tone}${x < 0 ? ' neg' : ''}`} style={{ width: `${(Math.abs(x) / max) * 100}%` }} /><span className="num">{pc(x)}</span></dd>
    </div>)}</dl>
  )
}

/** Five boxes: how many checks at each severity; the colour only repeats the word. */
export function Meter({ c }: { c: Record<Severity, number> }) {
  return (
    <ul className="meter" aria-label="Forensic checks by severity">
      {(['high', 'medium', 'low', 'ok', 'not_checked'] as Severity[]).map(s => (
        <li key={s} className={`m-${s}${c[s] && s !== 'ok' && s !== 'not_checked' ? ' on' : ''}`}><b className="num">{c[s]}</b><span>{SEV_WORD[s].toLowerCase()}</span></li>))}
    </ul>
  )
}

/** Quick sensitivity: the two drivers that move fair value most, as one live line on the active scenario. The same
 * setter as the Forecast rows, so both always agree. A faded path is edited in the forecast instead. */
function TryIt({ doc, setDoc, projection, lender }: { doc: ModelDoc; setDoc: Props['setDoc']; projection: Projection | null; lender: boolean }) {
  const href = useHref()
  const a = doc.scenarios[doc.active], src = doc.assumption_sources[doc.active] ?? {}
  const value = projection?.scenarios[doc.active].length === doc.n ? projection.valuation.scenarios[doc.active].per_share : null
  const set = (k: string) => (x: number) => setDoc(d => ({ ...d, scenarios: { ...d.scenarios, [d.active]: { ...d.scenarios[d.active], [k]: { start: x, end: null } } } }))
  const fv = <b className="num ours">{value != null && value > 0 ? `Rs ${rs(value)}/share` : 'n/a'}</b>
  // a year-by-year input can't sit in one box: say what it does and send it to the forecast
  const keys: [string, string][] = 'vnb_margin' in a ? [['ape_growth', 'APE growth'], ['vnb_margin', 'VNB margin']] // an insurer's drivers
    : 'loss_ratio' in a ? [['gwp_growth', 'GWP growth'], ['loss_ratio', 'Loss ratio']]
    : lender ? [['adv_growth', 'Loan growth'], ['credit_cost', 'Credit cost']] : [['growth', 'Revenue growth'], ['ebitda_margin', 'EBITDA margin']]
  return (
    <section className="try" aria-labelledby="try-h">
      <h2 id="try-h">Quick sensitivity <span className="cnt">{word(doc.active)} case</span></h2>
      <div className="try-row">
        {keys.map(([k, label]) => <div key={k} className="field">
          <label className="field-l" htmlFor={`try-${k}`}>{label}</label>
          {a[k]?.end != null
            ? <span className="small">Fades {pc(a[k].start)} → {pc(a[k].end!)}: <a href={href('forecast', k)}>edit in Forecast</a></span>
            : <Stepper id={`try-${k}`} label={label} kind="pct" value={a[k]?.start ?? 0} onChange={set(k)} you={!!src[k] && src[k] !== 'history'}
                min={BOUNDS[k]?.[0]} max={BOUNDS[k]?.[1]} />}
        </div>)}
        <div className="try-fv"><span className="field-l">{word(doc.active)} fair value</span>{fv}</div>
      </div>
      <p className="small muted">Edits update the {word(doc.active).toLowerCase()} forecast and autosave. <a href={href('forecast')}>All forecast drivers</a>.</p>
    </section>
  )
}
