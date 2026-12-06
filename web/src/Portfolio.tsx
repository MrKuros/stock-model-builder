import { FundReturnsSection, PortfolioRiskSection } from './PortfolioRisk'
import { ReturnsSection, TaxSection, TransactionsSection } from './PortfolioLedger'
import { RULES_OF_THUMB, concentrationChecks } from './portfolio-checks'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { DL, Menu, PageHead, Verdict, slugOf } from './Shell'
import { pathOf, placed } from './route'
import { api, dec2, fmt, money, pc, postJson, properName, qfy, rs, signed, type Holding, type HoldingRow, type ModelSummary, type PortfolioView, type Txn } from './lib'
import { Prices } from './Watch'
import { Q_WORD } from './Tracking'
import { T } from './Term'
import { EmptyState } from './ui/EmptyState'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'

const SORTS = { weight: 'Weight', upside: 'Upside to base FV', pnl: 'P&L %', name: 'A–Z' } as const
type Sort = keyof typeof SORTS
/** "1,250" or "Rs 1,250.50" as a number; NaN for anything else. */
const num = (s: string) => Number(s.replace(/^\s*(rs\.?|₹)/i, '').replace(/[,\s]/g, '') || 'x')
const name = (r: HoldingRow) => properName(r.name ?? r.symbol).replace(/\s+(ltd\.?|limited)$/i, '')
/** +2.1% (rounded before the sign, lib.signed) or +Rs 1,250 (no sign when it rounds to 0). */
const sgn = (v: number | null | undefined, kind: 'pct' | 'rs') => v == null ? '–' : kind === 'pct' ? signed(v, 'pct')
  : `${money(v) !== '0' && v > 0 ? '+' : ''}Rs ${money(v)}`

/** Portfolio: your holdings (symbol, quantity, average cost; stored in models/portfolio.json) at CMP against each
 * company's base-case fair value, with look-through multiples, NSE sector exposure, concentration, red flags and new
 * results. Rules only, from the cached prices; nothing here calls the AI or changes a model. */
export default function Portfolio({ models }: { models: ModelSummary[] | null }) {
  const [p, setP] = useState<PortfolioView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<ReactNode>(null)
  const [sort, setSort] = useState<Sort>('weight')
  const [edit, setEdit] = useState<Holding | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const load = () => api<PortfolioView>('/api/portfolio').then(x => { setP(x); setError(null) }).catch(e => setError((e as Error).message))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (!p) return
    if (placed.once) document.getElementById('page-h')?.focus({ preventScroll: true })
    placed.once = true
  }, [p == null]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (holdings: Holding[], done: ReactNode) => {
    try { setP(await api<PortfolioView>('/api/portfolio', postJson({ holdings }))); setMsg(done); return true }
    catch (e) { setMsg(<span className="bad">Not saved: {(e as Error).message}</span>); return false }
  }
  const saveAll = async (opening: Holding[], transactions: Txn[], done: ReactNode) => {
    try { setP(await api<PortfolioView>('/api/portfolio', postJson({ holdings: opening, transactions }))); setMsg(done); return true }
    catch (e) { setMsg(<span className="bad">Not saved: {(e as Error).message}</span>); return false }
  }
  // the holdings typed without a date (the rest come from transactions)
  const list = (): Holding[] => (p?.opening ?? p?.holdings ?? []).map(({ symbol, qty, cost }) => ({ symbol, qty, cost }))
  const remove = (r: HoldingRow) => {
    const before = list()
    save(before.filter(h => h.symbol !== r.symbol), <>Removed {r.symbol}. <button type="button" className="link" onClick={() => save(before, `Restored ${r.symbol}.`)}>Undo</button></>)
  }

  if (!p) return (
    <main id="main" className="page" tabIndex={-1}>
      <h1 id="page-h" tabIndex={-1} className="h1">Portfolio</h1>
      {error ? <p className="notice-bar inline bad" role="alert">Couldn’t load the portfolio: {error.replace(/\.?$/, '.')} <button type="button" className="link" onClick={load}>Try again</button></p>
        : <div className="skel-block" aria-busy="true" />}
    </main>
  )

  const rows = [...p.holdings]
  const key = (f: (r: HoldingRow) => number | null) => (a: HoldingRow, b: HoldingRow) => (f(b) ?? -Infinity) - (f(a) ?? -Infinity)
  rows.sort(sort === 'weight' ? key(r => r.weight) : sort === 'upside' ? key(r => r.upside)
    : sort === 'pnl' ? key(r => r.pnl != null && r.invested ? r.pnl / r.invested : null) : (a, b) => name(a).localeCompare(name(b)))
  const t = p.total, m = p.multiples, c = p.concentration
  // a name = a model or a kept NSE/BSE quote: the symbol resolves, so Build model can find it
  const unmodelled = p.holdings.filter(r => !r.id && r.name)
  const fresh = p.holdings.filter(r => r.new_results?.length)
  const withFv = p.holdings.filter(r => r.fv != null && r.value != null).length
  const answer = !p.holdings.length ? null // the empty state below says it, with an example
    : t.value == null ? `${p.holdings.length} holding${p.holdings.length > 1 ? 's' : ''}, none with a CMP yet: ${import.meta.env.VITE_DEMO === '1' ? 'enter one on each company’s Valuation page' : 'refresh prices'}.`
    : <>Market value <b className="num mkt">Rs {money(t.value)}</b> across {p.holdings.length} holding{p.holdings.length > 1 ? 's' : ''}{t.unpriced.length ? ` (${t.unpriced.length} without a CMP)` : ''}
      {t.upside != null ? <>; base-case FV of the {withFv} modelled implies <b className="num ours">{pc(Math.abs(t.upside))} {t.upside >= 0 ? 'upside' : 'downside'}</b> to CMP.</> : '.'}</>
  const next = unmodelled.length
    ? <a className="primary" href={`/add?symbol=${encodeURIComponent(unmodelled[0].symbol)}`}>Build model: {unmodelled[0].symbol}</a>
    : fresh.length ? <a className="primary" href={pathOf(slugOf(fresh[0].id!), 'tracking')}>New results: {name(fresh[0])}</a>
    : null

  return (
    <main id="main" className="page portfolio" tabIndex={-1}>
      <PageHead label="Library" title="Portfolio"
        purpose={<>Your holdings at <T k="cmp" /> against each company’s base-case <T k="fv" />, with your returns, risk and gains by tax year.</>}
        answer={answer} next={next} />
      {import.meta.env.VITE_DEMO === '1' && <BrowserHoldingNames />}
      {p.damaged && <p className="notice-bar inline bad" role="alert"><code>portfolio.json</code> in the models folder is damaged, so no holdings
        are shown and nothing will be saved over it. Move the file away (or fix it) and reload.</p>}

      <div className="pf-bench">
      <div className="pf-main">
      {!p.holdings.length && <EmptyState title="No holdings yet"
        example={<pre className="pf-ex">{'symbol,qty,cost\nTCS,100,3200\nHDFCBANK,250,1610.50'}</pre>}>
        Add each holding as symbol, quantity and average cost, add dated transactions, or paste your holdings or a broker’s tradebook as CSV. Each one is valued at CMP against its company’s
        base-case fair value, with look-through multiples and concentration.</EmptyState>}
      {p.holdings.length > 0 && <>
        <Health rows={p.holdings} />
        <dl className="pf-kpis">
          <Kpi k={<T k="mv" />} v={t.value == null ? '–' : `Rs ${money(t.value)}`} sub={`Invested Rs ${money(t.invested)}`} />
          <Kpi k={<T k="upnl" />} v={sgn(t.pnl, 'rs')} sub={sgn(t.pnl != null && t.invested ? t.pnl / t.invested : null, 'pct')} />
          <Kpi k={<>To base <T k="fv" /></>} v={sgn(t.upside, 'pct')} sub={t.upside == null ? 'No holding has a model' : `${pc(t.fv_cover)} of value modelled`} tone="ours" />
          <Kpi k={<><T k="lookthrough">Look-through</T> <T k="pe" /></>} v={fmt(m.pe.value, 'x')} sub={`${pc(m.pe.cover)} of value`} />
          <Kpi k={<><T k="ev_ebitda" /> ex-lenders</>} v={fmt(m.ev_ebitda.value, 'x')} sub={`${pc(m.ev_ebitda.cover)} of value`} />
          <Kpi k={<><T k="pb" /> lenders</>} v={fmt(m.pb.value, 'x')} sub={m.pb.cover ? `${pc(m.pb.cover)} of value` : 'No lender held'} />
        </dl>

        <section className="blk" aria-labelledby="hold-h">
          <div className="strip-head">
            <h2 id="hold-h">Holdings <span className="cnt">{p.holdings.length}</span></h2>
            <div className="pf-tools">
              <Prices models={[]} watch={p.holdings.map(r => ({ at: r.price_at }))} onDone={load} />
              <label className="sort">Sort <select className="sel" value={sort} onChange={e => setSort(e.target.value as Sort)}>
                {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <a className="btn" href="/api/portfolio.xlsx" download>{DL}Excel</a>
            </div>
          </div>
          <TableWrap label="Holdings">
            <table className="pf-table">
              <thead><tr>
                {/* valuation first, so a phone shows CMP, upside, FV and P&L beside the sticky name */}
                <th scope="col">Company</th><th scope="col"><T k="cmp" /></th><th scope="col"><T k="updown">Up/(down)</T></th>
                <th scope="col">Base <T k="fv" /></th><th scope="col"><T k="upnl" /></th><th scope="col"><T k="weight" /></th>
                <th scope="col">Qty</th><th scope="col">Avg cost</th><th scope="col"><T k="mv">Mkt value</T></th><th scope="col"><T k="pe" /></th>
                <th scope="col"><T k="ev_ebitda" /> · <T k="pb" /></th><th scope="col">Flags · results</th><th scope="col"><span className="sr">Actions</span></th>
              </tr></thead>
              <tbody>{rows.map(r => { const o = list().find(h => h.symbol === r.symbol)
                return <Row key={r.symbol} r={r} onRemove={o ? () => remove(r) : undefined}
                  onEdit={() => { if (!o) return document.getElementById('txn-h')?.scrollIntoView({ block: 'start' }); setEdit(o); formRef.current?.scrollIntoView({ block: 'center' }) }} /> })}</tbody>
              <tfoot><tr className="total">
                <th scope="row">Total</th><td /><td className="ours">{fmt(t.upside, 'pct')}</td><td>{t.fv != null ? money(t.fv) : '–'}</td>
                <td>{money(t.pnl)}</td><td>{t.value != null ? '100.0%' : '–'}</td><td /><td /><td>{money(t.value)}</td>
                <td>{fmt(m.pe.value, 'x')}</td><td /><td>{p.flags} flag{p.flags === 1 ? '' : 's'}</td><td />
              </tr></tfoot>
            </table>
          </TableWrap>
          {t.unpriced.length > 0 && <p className="small">No CMP yet for {t.unpriced.join(', ')}: they carry no weight until a price is fetched (check the symbol if NSE has none).</p>}
          <details className="fold"><summary>How these figures are worked out</summary>
            <p className="small">CMP: NSE last price kept by this app (Refresh prices); a typed price in a model stays. Mkt value and totals in Rs.
            Base FV: the base case of each company’s saved model; total = Σ quantity × base FV over modelled holdings. P/E, EV/EBITDA
            and P/B at CMP on the last reported year (consolidated; lenders standalone); portfolio figures are <T k="lookthrough">look-through</T>.</p></details>
        </section>

        <div className="pf-two">
          <section className="blk" aria-labelledby="sec-h">
            <h2 id="sec-h"><T k="sector">Sector</T> exposure</h2>
            <ul className="pf-bars">{p.sectors.map(([s, w, syms]) => (
              <li key={s}><span className="pf-bl">{s}<span className="pf-sym">{syms.join(', ')}</span></span><span className="pf-bar" aria-hidden="true"><i style={{ width: `${Math.max(1, w * 100)}%` }} /></span>
                <b className="num">{pc(w)}</b></li>))}</ul>
          </section>
          <section className="blk" aria-labelledby="conc-h">
            <h2 id="conc-h">Concentration</h2>
            <ul className="pf-checks">{concentrationChecks(p.holdings, p.sectors).map(x => <li key={x.key}>
              <span className={`tag${x.over ? ' amber' : ''}`}>{x.over == null ? 'Not checked' : x.over ? 'Above' : 'Within'}</span> {x.text}</li>)}</ul>
            <dl className="pf-conc">
              <div><dt><T k="top5" /></dt><dd className="num">{pc(c.top5)}</dd></div>
              <div><dt><T k="hhi" /></dt><dd className="num">{c.hhi == null ? '–' : money(c.hhi)}</dd></div>
              <div><dt><T k="eff_n" /></dt><dd className="num">{c.effective == null ? '–' : c.effective.toFixed(1)} <span className="small muted">of {c.n}</span></dd></div>
            </dl>
            <p className="small-note">Largest: {[...p.holdings].filter(r => r.weight != null).sort((a, b) => b.weight! - a.weight!).slice(0, 3).map(r => `${r.symbol} ${pc(r.weight)}`).join(', ') || '–'}.</p>
            <details className="fold"><summary>About these checks</summary>
              <p className="small">Rules of thumb, not limits set by any law or regulator, and not advice: one stock above {pc(RULES_OF_THUMB.stock)} of value,
              one sector above {pc(RULES_OF_THUMB.sector)}, the three largest above {pc(RULES_OF_THUMB.top3)}, or fewer than {RULES_OF_THUMB.holdings} holdings.
              Value means holdings with a price. Sectors are NSE’s, where this app has read them; the shared site doesn’t read them, so there they show as unknown.</p></details>
          </section>
        </div>

        {fresh.length > 0 && <section className="blk" aria-labelledby="look-h">
          <h2 id="look-h">New results</h2>
          <ul className="kpi-list">
            {fresh.map(r => <li key={`n-${r.symbol}`}><span><b>{name(r)}</b>: new results ({r.new_results!.map(x => /^\d{4}-/.test(x) ? qfy(x) : x).join(', ')})</span>
              <a href={pathOf(slugOf(r.id!), 'tracking')}>Results tracking</a></li>)}
          </ul>
        </section>}
      </>}
      {(p.ledger || p.transactions?.length) ? <ReturnsSection p={p} /> : null}
      {p.ledger && <TaxSection l={p.ledger} />}
      <TransactionsSection p={p} onSave={saveAll} symbols={[...new Set([...p.holdings.map(r => r.symbol), ...(models ?? []).map(m => m.symbol).filter((s): s is string => !!s)])]} />
      </div>
      <aside className="pf-panel" aria-labelledby="add-h">
        <h2 id="add-h">{edit && p.holdings.some(h => h.symbol === edit.symbol) ? `Edit ${edit.symbol}` : 'Add a holding'}</h2>
        <HoldingForm key={edit ? `${edit.symbol}-${edit.qty}-${edit.cost}` : 'new'} formRef={formRef} edit={edit} models={models}
          onCancel={() => setEdit(null)}
          onSave={async h => {
            const editing = edit && p.holdings.some(x => x.symbol === edit.symbol)
            const held = list().find(x => x.symbol === h.symbol)
            const next = editing ? list().map(x => x.symbol === h.symbol ? h : x) : [...list(), h]
            const ok = await save(next, editing ? `Saved ${h.symbol}.` : held ? `Added to ${h.symbol} at the weighted average cost.` : `Added ${h.symbol}.`)
            if (ok) setEdit(null)
            return ok
          }} />
        <Paste onDone={x => { setP(x); setMsg(x.pasted?.transactions ? `Added ${x.pasted.transactions} transaction${x.pasted.transactions > 1 ? 's' : ''}${x.pasted.skipped ? ` (${x.pasted.skipped} rows skipped: orders not executed, or futures and options)` : ''}.` : 'Holdings saved from the pasted lines.') }} />
        {msg && <p className="small" role="status">{msg}</p>}
      </aside>
      </div>

      {p.holdings.length > 0 && <PortfolioRiskSection p={p} />}
      <FundReturnsSection />
      <footer className="foot">
        <p>{import.meta.env.VITE_DEMO === '1' ? 'Saved in this browser. Match holdings to the uploaded-company identifiers listed above.' : <>Stored on this computer in <code>models/portfolio.json</code>.</>}{' '}
          Rules only: {import.meta.env.VITE_DEMO === '1' ? 'CMPs come from your uploaded statements' : 'CMPs are the last NSE prices kept'}, fair values come from each saved model, and nothing here calls the AI or
          changes a model. The Excel export holds these figures as values. Analysis, not a recommendation.</p>
      </footer>
    </main>
  )
}

function Kpi({ k, v, sub, tone: t = '' }: { k: ReactNode; v: string; sub?: string; tone?: string }) {
  return <div className="pf-kpi"><dt>{k}</dt><dd className={`num ${t}`}>{v}</dd>{sub && <dd className="small muted">{sub}</dd>}</div>
}

interface Coming { symbol: string | null; date: string; days: number; kind: 'ex' | 'meeting'; what: string }
const dayOf = (iso: string) => new Date(`${iso}T00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })

/** Holding health: one line a holding, largest first: price against the fair value estimate (or links to look the
 * company up), red flags, and the next ex-date when the Coming up calendar (POST /api/calendar) knows one. Facts only. */
function Health({ rows }: { rows: HoldingRow[] }) {
  const [coming, setComing] = useState<Coming[] | null>(null)
  const key = rows.map(r => r.symbol).sort().join('|')
  useEffect(() => {
    const ctl = new AbortController()
    const companies = rows.map(r => ({ symbol: r.symbol, name: r.name ?? '' }))
    api<{ items: Coming[] }>('/api/calendar', postJson({ companies }, ctl.signal)).then(x => setComing(x.items))
      .catch(e => { if ((e as Error).name !== 'AbortError') setComing([]) }) // the dates are extra: the rest stands without them
    return () => ctl.abort()
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const sorted = [...rows].sort((a, b) => (b.weight ?? -1) - (a.weight ?? -1))
  const side = (r: HoldingRow) => r.fv == null || r.price == null ? null : Math.abs(r.price / r.fv - 1) < 0.005 ? 'at' : r.price < r.fv ? 'below' : 'above'
  const n = (k: string) => rows.filter(r => r.id && side(r) === k).length
  const unmodelled = rows.filter(r => !r.id).length, flags = rows.reduce((s, r) => s + (r.flags ?? 0), 0)
  const summary = [n('below') && `${n('below')} below`, n('above') && `${n('above')} above`, n('at') && `${n('at')} at`].filter(Boolean).join(', ')
  return (
    <section className="blk pf-health" aria-labelledby="health-h">
      <h2 id="health-h">Holding health</h2>
      <p className="small">{summary ? `${summary} their fair value estimate` : 'No fair value estimate yet'}{unmodelled ? `; ${unmodelled} not in your library` : ''}; {flags} red flag{flags === 1 ? '' : 's'}.
        {' '}Estimates come from each model’s assumptions.</p>
      <ul className="kpi-list">{sorted.map(r => {
        const slug = r.id ? slugOf(r.id) : null, s = side(r)
        const ex = coming?.find(c => c.symbol === r.symbol && c.kind === 'ex')
        return <li key={r.symbol}>
          <span><b>{slug ? <a href={pathOf(slug, 'summary')}>{name(r)}</a> : r.name ? name(r) : r.symbol}</b>{' '}
            {!slug ? <>· not in your library: <a href={`/look/${encodeURIComponent(r.symbol)}`}>Quick look</a> or <a href={`/add?symbol=${encodeURIComponent(r.symbol)}`}>Add company</a></>
              : s && r.fv != null ? <>· price Rs {rs(r.price!)} is {s === 'at' ? 'at' : `${pc(Math.abs(r.price! / r.fv - 1))} ${s}`} the fair value estimate (Rs {rs(r.fv)})</>
              : r.price == null ? '· no price yet' : <>· no fair value estimate{r.why ? `: ${r.why}` : ''}</>}
            {slug && <> · <a href={pathOf(slug, 'risks')} className={r.flags ? 'warn' : undefined}>{r.flags ? `${r.flags} red flag${r.flags > 1 ? 's' : ''}` : 'no red flags'}</a></>}
            {ex && <> · ex-date {dayOf(ex.date)}: {ex.what}</>}</span>
        </li>
      })}</ul>
    </section>
  )
}

/** One holding: the company (or "no model yet"), position, value against base FV, multiples, flags, results. */
function Row({ r, onEdit, onRemove }: { r: HoldingRow; onEdit: () => void; onRemove?: () => void }) {
  const slug = r.id ? slugOf(r.id) : null
  const m = r.multiples
  return (
    <tr>
      <th scope="row">{slug ? <a href={pathOf(slug, 'summary')}>{name(r)}</a> : <span>{r.name ? name(r) : r.symbol}</span>}
        <span className="pf-sym">{r.symbol}{r.lender ? ' · lender' : ''}</span></th>
      <td className="mkt">{r.price != null ? rs(r.price) : '–'}</td>
      {!slug ? <td colSpan={2} className="pf-none">{r.name ? <>No model yet · <a href={`/add?symbol=${encodeURIComponent(r.symbol)}`}>Build model</a></>
          : import.meta.env.VITE_DEMO === '1' ? <>No saved company with identifier {r.symbol}. Check it against the list below.</> : <>No price yet for {r.symbol}: refresh prices. If none comes, check the symbol.</>}</td>
        : r.fv == null ? <td colSpan={2} className="pf-none">No FV: {r.why ?? 'see Valuation'} · <a href={pathOf(slug, 'valuation')}>Valuation</a></td>
        : <><td className="ours">{fmt(r.upside, 'pct')}<span className="pf-sub"><Verdict price={r.price} values={{ bear: r.bear, base: r.fv, bull: r.bull }} words={false} /></span></td><td className="ours">{rs(r.fv)}</td></>}
      <td>{money(r.pnl)}<span className="pf-sub">{r.pnl != null && r.invested ? fmt(r.pnl / r.invested, 'pct') : ''}</span></td>
      <td>{fmt(r.weight, 'pct')}</td>
      <td>{r.qty % 1 ? dec2(r.qty) : money(r.qty)}</td>
      <td>{rs(r.cost)}</td>
      <td>{money(r.value)}</td>
      <td>{fmt(m?.pe, 'x')}</td>
      <td>{r.lender ? <>{fmt(m?.pb, 'x')} <span className="pf-sub">P/B</span></> : fmt(m?.ev_ebitda, 'x')}</td>
      <td className="pf-look">{slug ? <>
        <a href={pathOf(slug, 'risks')} className={r.flags ? 'warn' : undefined}>{r.flags ? `${r.flags} flag${r.flags > 1 ? 's' : ''}` : 'No flags'}</a>
        {r.new_results?.length ? <a href={pathOf(slug, 'tracking')}><b>new results</b></a>
          : r.quarter?.status ? <a href={pathOf(slug, 'tracking', '', null, 'quarter')} className={r.quarter.status === 'behind' ? 'warn' : undefined}>{r.quarter.period}: {Q_WORD[r.quarter.status].toLowerCase()}</a> : null}
      </> : '–'}</td>
      <td><Menu label={`More for ${r.symbol}`} items={onRemove ? [{ label: 'Edit quantity or cost', onClick: onEdit }, { label: `Remove ${r.symbol}`, onClick: onRemove, danger: true }]
        : [{ label: 'From transactions: see them', onClick: onEdit }]} /></td>
    </tr>
  )
}

/** Symbol, quantity and average cost; the symbol list suggests the companies already modelled. */
function HoldingForm({ edit, models, onSave, onCancel, formRef }: {
  edit: Holding | null; models: ModelSummary[] | null; onSave: (h: Holding) => Promise<boolean>; onCancel: () => void
  formRef: React.RefObject<HTMLFormElement>
}) {
  const [sym, setSym] = useState(edit?.symbol ?? '')
  const [qty, setQty] = useState(edit ? String(edit.qty) : '')
  const [cost, setCost] = useState(edit ? String(edit.cost) : '')
  const [bad, setBad] = useState<string | null>(null)
  const symRef = useRef<HTMLInputElement>(null)
  useEffect(() => { if (edit) symRef.current?.focus() }, [edit])
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const q = num(qty), c = num(cost), s = sym.trim().toUpperCase()
    if (!s) return setBad('Enter an NSE symbol (or a BSE scrip code).')
    if (!(q > 0)) return setBad('Quantity must be a number above 0.')
    if (!(c >= 0)) return setBad('Average cost must be a number, Rs per share.')
    setBad(null)
    if (await onSave({ symbol: s, qty: q, cost: c }) && !edit) { setSym(''); setQty(''); setCost(''); symRef.current?.focus() }
  }
  const syms = [...new Set((models ?? []).map(m => m.symbol).filter((s): s is string => !!s))]
  return (
    <form ref={formRef} className="pf-form" onSubmit={submit} noValidate>
      <div className="field pf-sym-f"><label className="field-l" htmlFor="pf-sym">Symbol</label><span className="field-box">
        <input id="pf-sym" className="field-in" ref={symRef} value={sym} onChange={e => setSym(e.target.value)} list="pf-syms" autoComplete="off" spellCheck={false}
          aria-describedby={bad ? 'pf-bad' : undefined} readOnly={!!edit} /></span><span className="field-hint">NSE symbol or BSE scrip code</span></div>
      <datalist id="pf-syms">{syms.map(s => <option key={s} value={s} />)}</datalist>
      <div className="field"><label className="field-l" htmlFor="pf-qty">Quantity</label><span className="field-box">
        <input id="pf-qty" className="field-in" value={qty} onChange={e => setQty(e.target.value)} inputMode="decimal" autoComplete="off" /></span></div>
      <div className="field"><label className="field-l" htmlFor="pf-cost">Average cost</label><span className="field-box"><span className="field-u pre" aria-hidden="true">Rs</span>
        <input id="pf-cost" className="field-in" value={cost} onChange={e => setCost(e.target.value)} inputMode="decimal" autoComplete="off" /></span></div>
      <span className="pf-act"><button type="submit" className="primary">{edit ? 'Save' : 'Add holding'}</button>
        {edit && <button type="button" className="btn" onClick={onCancel}>Cancel</button>}</span>
      {bad && <p id="pf-bad" className="error" role="alert">{bad}</p>}
      {!edit && <p className="small muted pf-hint">A symbol you already hold adds to it at the weighted average cost.</p>}
    </form>
  )
}

// an Excel export is turned into CSV text by the server (nothing kept); a CSV is read here
async function readSheet(f: File) {
  if (!/\.xlsx$/i.test(f.name)) return f.text()
  const form = new FormData(); form.append('file', f)
  return (await api<{ text: string }>('/api/portfolio/sheet', { method: 'POST', body: form })).text
}

/** CSV paste: "symbol,qty,cost" per line, added to the holdings or replacing them; any bad line saves nothing. */
function Paste({ onDone }: { onDone: (p: PortfolioView) => void }) {
  const [text, setText] = useState('')
  const [replace, setReplace] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true); setErr(null)
    try { onDone(await api<PortfolioView>('/api/portfolio/paste', postJson({ text, replace }))); setText('') }
    catch (e) { setErr((e as Error).message) }
    finally { setBusy(false) }
  }
  return (
    <details className="fold pf-paste">
      <summary>Paste or upload CSV or Excel</summary>
      <p className="small muted">Your holdings, or a broker’s tradebook.</p>
      <p className="pf-file small"><label className="btn">Upload a CSV or Excel file<input type="file" accept=".csv,.txt,.xlsx,text/csv" className="sr"
        onChange={async e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) { setErr(null); const t = await readSheet(f).catch(x => { setErr((x as Error).message); return null }); if (t?.trim()) setText(t); else if (t != null) setErr('That file is empty.') } }} /></label>
        <span className="muted">Read here, then check it and press Add.</span></p>
      <label className="sr" htmlFor="pf-csv">Holdings, one per line: symbol, quantity, average cost</label>
      <textarea id="pf-csv" className="paste" rows={6} value={text} onChange={e => setText(e.target.value)} spellCheck={false}
        placeholder={'symbol,qty,cost\nTCS,100,3200\nHDFCBANK,250,"1,610.50"'} aria-describedby={err ? 'pf-csv-err' : undefined} />
      <fieldset className="pf-mode"><legend className="sr">With the current holdings</legend>
        <label><input type="radio" name="pf-mode" checked={!replace} onChange={() => setReplace(false)} /> Add to what is there</label>
        <label><input type="radio" name="pf-mode" checked={replace} onChange={() => setReplace(true)} /> Replace all holdings and transactions</label>
      </fieldset>
      <button type="button" className="btn" onClick={go} disabled={busy || !text.trim()}>{replace ? 'Replace everything' : 'Add these'}</button>
      {err && <p id="pf-csv-err" className="error" role="alert">{err}</p>}
      <details className="pf-how small"><summary>Which files and columns work</summary>
      <p className="small-note">Holdings: symbol, quantity and average cost, comma or tab separated (a spreadsheet copy works); a broker’s holdings export pastes as it is, header included (Instrument, Qty., Avg. cost; other columns ignored); without a header, put numbers with commas in quotes.
        Tradebook: a CSV or Excel (.xlsx) file whose header names the date, the symbol or ISIN, buy or sell, the quantity and the price. Lines above the header, like your name and the period, are fine.
        It is read by those column names, so it isn’t tied to one broker. It is tested on the columns of Zerodha Console’s tradebook and Groww’s order history, and on the names Upstox, Dhan, Motilal Oswal and ICICI Direct use for trades.
        For Angel One, HDFC Securities, Kotak, 5paisa and others it works when the columns are named this way. Charges columns are added up; cancelled orders, totals, and futures and options are skipped.
        A company’s name (Groww) or a broker’s own code (ICICI Direct) is turned into its NSE symbol by its ISIN, using NSE’s list of about 750 companies; any other row is named for you to fix.
        Your own list works too: <code>date,symbol,type,qty,price,charges,ratio</code> with type buy, sell, dividend, bonus or split (ratio like 1:1). Groww’s file opens with your PAN in capitals as the password: save it without one first.</p></details>
    </details>
  )
}

function BrowserHoldingNames() {
  const [names, setNames] = useState<{ name: string; symbol: string }[]>([])
  useEffect(() => { import('./demo-api').then(m => setNames(m.browserCompanies())) }, [])
  return names.length ? <details className="fold"><summary>Uploaded company identifiers for holdings</summary><p className="small">Use these identifiers in the Symbol field or pasted CSV. Prices come from your saved models.</p><ul>{names.map(n => <li key={n.symbol}><b>{n.symbol}</b> · {n.name}</li>)}</ul></details> : <Notice>Upload company financials first to value holdings from your own models. Live ticker prices are not connected on this shared site.</Notice>
}
