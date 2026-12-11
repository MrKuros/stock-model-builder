import { useEffect, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Menu } from './Shell'
import { useWidth } from './Ruler'
import { niceTicks } from './Chart'
import { api, fmt, money, postJson, px, signed, type Holding, type Ledger, type PortfolioHistory, type PortfolioView, type Txn, type TxnType } from './lib'
import { Notice } from './ui/Notice'
import { TableWrap } from './ui/Table'
import { T } from './Term'
import type { Company } from './Portfolio'

/** Save the opening holdings and the whole transaction list; true when saved. */
export type SaveAll = (opening: Holding[], txns: Txn[], done: ReactNode) => Promise<boolean>

const DEMO = import.meta.env.VITE_DEMO === '1'
const TYPES: Record<TxnType, string> = { buy: 'Buy', sell: 'Sell', dividend: 'Dividend received', bonus: 'Bonus', split: 'Split' }
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const day = (d: string) => `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`
const num = (s: string) => Number(s.replace(/^\s*(rs\.?|₹)/i, '').replace(/[,\s]/g, '') || 'x')
const rsx = (v: number | null | undefined) => v == null ? '–' : `${money(Math.abs(v)) === '0' ? '' : v < 0 ? '−' : '+'}Rs ${money(Math.abs(v))}`
const pct = (v: number | null | undefined) => v == null ? '–' : signed(v, 'pct')
const ratio = (t: { type: TxnType; ratio: [number, number] | null }) => t.ratio
  ? t.type === 'bonus' ? `${t.ratio[0]} free for every ${t.ratio[1]} held` : `${t.ratio[1]} share${t.ratio[1] === 1 ? '' : 's'} became ${t.ratio[0]}` : ''
const amount = (t: Txn) => t.type === 'buy' ? -(t.qty * t.price + t.charges) : t.type === 'bonus' || t.type === 'split' ? null : t.qty * t.price - t.charges

function Card({ k, v, sub, tone = '' }: { k: ReactNode; v: string; sub?: ReactNode; tone?: string }) {
  return <div className="pf-kpi"><dt>{k}</dt><dd className={`num ${tone}`}>{v}</dd>{sub && <dd className="small muted">{sub}</dd>}</div>
}

/** Returns from the transactions: XIRR cards against the Nifty 50, value over time, per-company returns, dividends
 * and the tax view. The Nifty comparison is fetched once the page opens (Yahoo's daily closes). */
export function ReturnsSection({ p }: { p: PortfolioView }) {
  const l = p.ledger
  const txns = p.transactions ?? [], opening = p.opening ?? []
  const [h, setH] = useState<PortfolioHistory | null>(null)
  const key = JSON.stringify([txns, opening.length, p.holdings.map(r => r.price)])
  useEffect(() => {
    setH(null)
    if (!txns.length || opening.length) return
    const ctl = new AbortController()
    const prices = Object.fromEntries(p.holdings.map(r => [r.symbol, r.price]))
    api<PortfolioHistory>('/api/portfolio/history', postJson({ holdings: [], transactions: txns, prices }, ctl.signal))
      .then(setH).catch(e => { if ((e as Error).name !== 'AbortError') setH({ error: (e as Error).message }) })
    return () => ctl.abort()
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!l) return <section className="blk" aria-labelledby="ret-h"><h2 id="ret-h">Returns</h2>
    <p className="small">Add transactions with dates (below, or paste your broker’s tradebook) to see XIRR, realised gains, dividends and the tax view.</p></section>
  const t = l.total
  const bench = h?.total?.bench_xirr
  const byRow = new Map((h?.rows ?? []).map(r => [r.symbol, r]))
  return (
    <section className="blk" aria-labelledby="ret-h">
      <h2 id="ret-h">Returns</h2>
      <dl className="pf-kpis">
        <Card k="XIRR (your yearly return)" v={pct(t.xirr)} tone="ours" sub={t.xirr == null ? (t.why ? `Not worked out: ${t.why}.` : 'Needs money in and out') : 'Money-weighted, over your actual dates'} />
        <Card k="Same money in the Nifty 50" v={pct(bench)} sub={h == null ? (txns.length && !opening.length ? 'Loading Nifty prices…' : 'Needs every holding dated')
          : h.error ? h.error : bench != null && t.xirr != null ? `${t.xirr >= bench ? 'You are ahead by' : 'You are behind by'} ${fmt(Math.abs(t.xirr - bench), 'pct')} a year`
          // your sales took out more rupees than the Nifty side held, so it goes below zero and has no yearly rate
          : (h.total?.bench_value ?? 0) < 0 ? `Not worked out: your sales took out more than this Nifty money held (it ends at −Rs ${money(Math.abs(h.total!.bench_value!))})`
          : 'XIRR of the same rupees on the same dates'} />
        <Card k="Absolute return" v={pct(t.absolute)} sub={`Rs ${money(t.put_in)} put in, Rs ${money(t.taken_out)} taken out`} />
        <Card k="Unrealised P&L" v={rsx(t.unrealised)} sub="On shares you still hold" />
        <Card k="Realised P&L" v={rsx(t.realised)} sub="On shares sold (FIFO)" />
        <Card k="Dividends received" v={`Rs ${money(t.dividends)}`} sub={t.yield_on_cost != null ? `${fmt(t.yield_on_cost, 'pct')} yield on cost (last 12 months)` : 'None in the last 12 months'} />
      </dl>
      {l.problems.length > 0 && <Notice kind="warn" title="Check these">{l.problems.map(x => <span key={x} className="pf-line">{x}</span>)}</Notice>}
      {h?.series && <ValueChart s={h.series} />}
      {h?.source && <p className="small-note">Nifty 50: {h.source}. The Nifty line buys and sells index units with the same rupees on the same dates.</p>}

      <TableWrap title="By company" units="Rs; XIRR a year">
        <table className="pf-table">
          <thead><tr><th scope="col">Company</th><th scope="col">Held</th><th scope="col">Cost of shares held</th><th scope="col">Value</th>
            <th scope="col">Unrealised</th><th scope="col">Realised</th><th scope="col">Dividends</th><th scope="col">Absolute</th>
            <th scope="col">XIRR</th><th scope="col">Nifty 50 XIRR</th></tr></thead>
          <tbody>{l.rows.map(r => <tr key={r.symbol}>
            <th scope="row">{r.symbol}</th><td>{r.qty > 1e-9 ? money(r.qty) : 'sold'}</td><td>{money(r.invested)}</td><td>{money(r.value)}</td>
            <td>{rsx(r.unrealised)}</td><td>{rsx(r.realised)}</td><td>{r.dividends ? money(r.dividends) : '–'}</td><td>{pct(r.absolute)}</td>
            <td className="ours">{r.xirr != null ? pct(r.xirr) : <span className="pf-sub">{r.why ?? '–'}</span>}</td><td>{pct(byRow.get(r.symbol)?.bench_xirr)}</td>
          </tr>)}</tbody>
        </table>
      </TableWrap>

      {l.realised.length > 0 && <details className="fold">
        <summary>Shares sold, lot by lot ({l.realised.length})</summary>
        <TableWrap label="Shares sold, lot by lot">
          <table className="pf-table"><thead><tr><th scope="col">Company</th><th scope="col">Bought</th><th scope="col">Sold</th><th scope="col">Qty</th>
            <th scope="col">Cost</th><th scope="col">Proceeds</th><th scope="col">Gain</th><th scope="col">Term</th></tr></thead>
            <tbody>{l.realised.map((r, i) => <tr key={i}><th scope="row">{r.symbol}</th><td>{r.bought ? day(r.bought) : 'no date'}</td><td>{day(r.sold)}</td>
              <td>{money(r.qty)}</td><td>{money(r.cost)}</td><td>{money(r.proceeds)}</td><td>{rsx(r.gain)}</td>
              <td>{r.term === 'long' ? 'Long' : r.term === 'short' ? 'Short' : '–'}</td></tr>)}</tbody></table>
        </TableWrap>
      </details>}
      <details className="fold mf-words">
        <summary>What these words mean</summary>
        <dl>
          <dt>XIRR</dt><dd>The yearly return that matches every rupee you put in and took out, on its own date, to what you hold today. A rupee invested last month counts for less than one invested five years ago. Excel’s XIRR gives the same number.</dd>
          <dt>Same money in the Nifty 50</dt><dd>What you would have if each buy had bought the Nifty 50 index instead, and each sale or dividend had sold the same rupees of it. It uses the index price, without its dividends, so it slightly flatters you.</dd>
          <dt>Absolute return</dt><dd>(Value today + money taken out − money put in) ÷ money put in. It ignores how long the money was invested.</dd>
          <dt>Realised and unrealised</dt><dd>Realised: profit or loss on shares you have sold. Unrealised: profit or loss on paper, on shares you still hold, at today’s price.</dd>
          <dt>FIFO</dt><dd>First in, first out: a sale uses up the shares you bought first. India’s tax rules count shares in a demat account this way.</dd>
          <dt>Short-term and long-term gains (STCG, LTCG)</dt><dd>Listed shares held 12 months or less give a short-term gain; held longer, a long-term gain. They are taxed at different rates.</dd>
          <dt>Bonus and split</dt><dd>A bonus gives free shares (1:1 = one free share for each held); they cost nothing and count as bought on the bonus date. A split turns each share into several cheaper ones; the buy date stays.</dd>
        </dl>
      </details>
    </section>
  )
}

/** Capital gains tax estimate (backend/ledger.py tax_now and tax): this financial year's sales so far, the extra if
 * every share held were sold today, and each year's gains. An estimate, never advice. */
export function TaxSection({ l }: { l: Ledger }) {
  const r = l.rules, n = l.tax_now
  if (!n) return null
  const now = n.realised, all = n.if_sold
  const rs0 = (v: number) => `Rs ${money(v)}`
  const notes = [
    n.unpriced.length > 0 && `No price today for ${n.unpriced.join(', ')}: left out of “if sold today”.`,
    n.old.length > 0 && `${n.old.join(', ')}: bought before 1 Feb 2018. The law lets the cost be the 31 Jan 2018 price (if higher, up to the sale price); that price isn’t available here, so the actual cost is used and the tax may be lower.`,
    all.unknown !== 0 && `Shares with no buy date (opening holdings, or a sale of more shares than were bought) are left out: add them as dated buys.`,
    now.loss_left > 0 && `A loss of ${rs0(now.loss_left)} this year isn’t used up; it can be carried to later years (not counted here).`,
  ].filter((x): x is string => !!x)
  return (
    <section className="blk" id="tax" aria-labelledby="tax-h">
      <h2 id="tax-h">Capital gains tax estimate</h2>
      <p className="small">{n.fy} (April to March), from your transactions. An estimate, not tax advice.</p>
      <dl className="pf-kpis">
        <Card k="Tax on this year’s sales" v={rs0(now.total)} tone="ours"
          sub={<><T k="stcg" /> {rsx(now.short)} · <T k="ltcg" /> {rsx(now.long)}</>} />
        <Card k="Change in tax if every holding were sold today" v={rsx(n.extra)}
          sub={<>Unsold gains: short-term {rsx(all.short - now.short)} · long-term {rsx(all.long - now.long)}</>} />
        <Card k="Long-term gains free of tax" v={rs0(now.exempt_used)} sub={`Used by this year’s sales, of ${rs0(now.exempt)} a year`} />
      </dl>
      {notes.length > 0 && <ul className="small pf-notes">{notes.map(x => <li key={x}>{x}</li>)}</ul>}
      {l.tax.length > 0 && <details className="fold">
        <summary>Every year’s realised gains ({l.tax.length})</summary>
        <TableWrap label="Realised gains by financial year" units="Rs; April to March">
          <table className="pf-table"><thead><tr><th scope="col">Year</th><th scope="col">Short-term gain</th><th scope="col">Long-term gain</th>
            <th scope="col">No buy date</th><th scope="col">Free of tax</th><th scope="col">Tax</th><th scope="col">With 4% cess</th></tr></thead>
            <tbody>{l.tax.map(y => <tr key={y.fy}><th scope="row">{y.fy}</th><td>{rsx(y.short)}</td><td>{rsx(y.long)}</td>
              <td>{y.unknown ? rsx(y.unknown) : '–'}</td><td>{money(y.exempt_used)}</td><td>{money(y.estimate)}</td><td>{money(y.total)}</td></tr>)}</tbody></table>
        </TableWrap>
      </details>}
      <details className="fold">
        <summary>How this is worked out</summary>
        <p className="small">Listed shares and equity mutual fund units, with securities transaction tax paid. Held 12 months or less: short-term;
          longer: long-term. Sales use the oldest shares first (FIFO). Each sale uses the rates for its own date. From {day(r.as_of)}: short-term{' '}
          {fmt(r.stcg_rate, 'pct')}; long-term {fmt(r.ltcg_rate, 'pct')} on the year’s long-term gains above {rs0(r.ltcg_exempt)} (the whole of FY2024-25 included).
          Before: {fmt(r.before.stcg_rate, 'pct')} and {fmt(r.before.ltcg_rate, 'pct')} above {rs0(r.before.ltcg_exempt)}.
          Income-tax Act 1961 sections 111A and 112A as changed by the Finance (No. 2) Act 2024; the Income-tax Act 2025 keeps them (sections 196 and 198).</p>
        <p className="small">A short-term loss comes off short-term gains first, then long-term ones; a long-term loss only off long-term gains.
          The tax-free amount comes off the gains taxed at the higher rate first. “With 4% cess” adds the health and education cess.
          “If sold today” sells every share at the price shown, without charges.</p>
        <p className="small">Left out: surcharge on high incomes; losses from other years or other assets; other income that changes your slab;
          the exact split of charges (the ledger’s charges count as cost, securities transaction tax included, though the law doesn’t allow that);
          and the 31 Jan 2018 price for older shares. Check with a tax adviser before you file.</p>
      </details>
    </section>
  )
}

/** Value over time: the holdings at each week's close, the same money in the Nifty 50, and the net money put in. */
function ValueChart({ s }: { s: NonNullable<PortfolioHistory['series']> }) {
  const [box, w] = useWidth<HTMLDivElement>(640)
  const H = 240, L = 8, R = 8, T = 16, B = 22
  const n = s.dates.length
  if (n < 2) return null
  const all = [...s.value, ...s.nifty, ...s.invested].filter((v): v is number => v != null)
  const ticks = niceTicks(Math.min(0, ...all), Math.max(...all))
  const lo = ticks[0], hi = ticks[ticks.length - 1]
  const x = (i: number) => L + (i / (n - 1)) * (w - L - R)
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B)
  const path = (vs: (number | null)[]) => vs.map((v, i) => (v == null ? '' : `${i && vs[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join('')
  const last = (vs: (number | null)[]) => vs.at(-1) ?? null
  const years = s.dates.map((d, i) => i && d.slice(0, 4) !== s.dates[i - 1].slice(0, 4) ? [i, d.slice(0, 4)] as const : null).filter(v => v != null)
  const part = (what: string, v: number | null) => v == null ? null : `${what} Rs ${money(v)}`
  const label = `Value over time, ${day(s.dates[0])} to ${day(s.dates[n - 1])}: ${[part('your holdings', last(s.value)), part('the same money in the Nifty 50', last(s.nifty)), part('net money put in', last(s.invested))].filter(Boolean).join(', ')}`
  return <div className="pchart pf-chart">
    <div className="pchart-top"><p className="key2 small" aria-hidden="true"><span><i className="k-px" />Your holdings</span>
      <span><i className="k-nifty" />Same money in the Nifty 50</span><span><i className="k-inv" />Net money put in</span></p></div>
    <div ref={box} className="pchart-box">
      <svg width={w} height={H} role="img" aria-label={label}>
        {ticks.map(t => <g key={t}><line className="grid" x1={L} x2={w - R} y1={y(t)} y2={y(t)} /><text className="tx" x={L} y={y(t) - 3}>{money(t)}</text></g>)}
        {years.filter(([i]) => x(i) < w - R - 18).map(([i, yr]) => <text key={i} className="tx" x={x(i)} y={H - 6} textAnchor="middle">{yr}</text>)}
        <path className="inv" d={path(s.invested)} />
        <path className="nifty" d={path(s.nifty)} />
        <path className="px" d={path(s.value)} />
      </svg>
    </div>
    <p className="small muted">{label}. A point a week.{last(s.value) == null ? ' No price history was found for your holdings, so their line is missing.' : ''}</p>
  </div>
}

const today = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10) }
const blank = (sym = ''): Txn => ({ date: today(), symbol: sym, type: 'buy', qty: 0, price: 0, charges: 0, ratio: null })

/** The transactions: add, edit and delete; opening holdings given a date; bonuses and splits found in kept corporate actions. */
export function TransactionsSection({ p, onSave, companies, msg }: { p: PortfolioView; onSave: SaveAll; companies: Company[]; msg: ReactNode }) {
  const txns = p.transactions ?? [], opening = p.opening ?? []
  const [form, setForm] = useState<{ t: Txn; at: number | null; from?: string } | null>(null)
  const save = (next: Txn[], done: ReactNode, keep = opening) => onSave(keep, next, done)
  const order = txns.map((t, i) => [t, i] as const).sort(([a], [b]) => b.date.localeCompare(a.date))
  const acts = p.ledger?.actions ?? []
  return (
    <section className="blk" aria-labelledby="txn-h">
      <div className="strip-head">
        <h2 id="txn-h">Transactions <span className="cnt">{txns.length}</span></h2>
        {!form && <button type="button" className="btn" onClick={() => setForm({ t: blank(), at: null })}>Add a transaction</button>}
      </div>
      <p className="small muted">Buys, sells, dividends received, bonuses and splits. Holdings and average cost come from these (with any holdings typed without a date).
        To bring in a broker’s tradebook, use Paste or upload under Add a holding.</p>
      {msg && <p className="small pf-msg" role="status">{msg}</p>}
      {acts.length > 0 && <Notice kind="info" title="Corporate actions found for your holdings">
        {acts.map(a => <span key={`${a.symbol}-${a.date}-${a.type}`} className="pf-line">
          <b>{a.symbol}</b>: {a.type === 'bonus' ? 'bonus' : 'split'}, {ratio(a)}, ex-date {day(a.date)} <span className="muted">(NSE: “{a.text}”)</span>{' '}
          <button type="button" className="link" onClick={() => save([...txns, { date: a.date, symbol: a.symbol, type: a.type, qty: 0, price: 0, charges: 0, ratio: a.ratio }],
            `Added the ${a.symbol} ${a.type}.`)}>Add to transactions</button></span>)}
        <span className="small muted pf-line">From the corporate actions kept when the Events page was opened. Check the ratio before adding.</span>
      </Notice>}
      {opening.length > 0 && <p className="small">{opening.length} holding{opening.length > 1 ? 's have' : ' has'} no buy date, so XIRR, the Nifty comparison and the
        short/long-term split leave {opening.length > 1 ? 'them' : 'it'} out:{' '}
        {opening.map((h, i) => <span key={h.symbol}>{i ? ', ' : ''}<button type="button" className="link" onClick={() =>
          setForm({ t: { ...blank(h.symbol), qty: h.qty, price: h.cost }, at: null, from: h.symbol })}>give {h.symbol} a date</button></span>)}.</p>}
      {form && <TxnForm key={`${form.at}-${form.from}`} init={form.t} companies={[...new Map([...p.holdings.map(r => ({ symbol: r.symbol, name: r.name ?? r.symbol })), ...companies].map(c => [c.symbol, c])).values()]} title={form.at != null ? 'Edit transaction' : form.from ? `Buy date for ${form.from}` : 'Add a transaction'}
        onCancel={() => setForm(null)}
        onSave={async t => {
          const next = form.at != null ? txns.map((x, i) => i === form.at ? t : x) : [...txns, t]
          const ok = await save(next, form.at != null ? `Saved the ${t.symbol} ${t.type}.` : `Added the ${t.symbol} ${t.type}.`,
            form.from ? opening.filter(h => h.symbol !== form.from) : opening)
          if (ok) setForm(null)
          return ok
        }} />}
      {txns.length > 0 && <TableWrap label="Transactions">
        <table className="pf-table">
          <thead><tr><th scope="col">Date</th><th scope="col" className="txt">Company</th><th scope="col" className="txt">Type</th><th scope="col">Qty</th><th scope="col">Price</th>
            <th scope="col">Charges</th><th scope="col">Amount</th><th scope="col"><span className="sr">Actions</span></th></tr></thead>
          <tbody>{order.map(([t, i]) => <tr key={i}>
            <th scope="row">{day(t.date)}</th><td className="txt">{t.symbol}</td><td className="txt">{TYPES[t.type]}{t.ratio && <span className="pf-sub">{ratio(t)}</span>}</td>
            <td>{t.ratio ? '–' : money(t.qty)}</td><td>{t.ratio ? '–' : px(t.price)}</td><td>{t.charges ? px(t.charges) : '–'}</td><td>{rsx(amount(t))}</td>
            <td><Menu label={`More for the ${t.symbol} ${t.type} on ${day(t.date)}`} items={[
              { label: 'Edit', onClick: () => setForm({ t, at: i }) },
              { label: 'Delete', danger: true, onClick: () => save(txns.filter((_, j) => j !== i),
                <>Deleted the {t.symbol} {t.type}. <button type="button" className="link" onClick={() => save(txns, 'Restored.')}>Undo</button></>) }]} /></td>
          </tr>)}</tbody>
        </table>
      </TableWrap>}
    </section>
  )
}

function TxnForm({ init, companies, title, onSave, onCancel }: {
  init: Txn; companies: Company[]; title: string; onSave: (t: Txn) => Promise<boolean>; onCancel: () => void
}) {
  const [t, setT] = useState(init)
  const [f, setF] = useState({ qty: init.qty ? String(init.qty) : '', price: init.price ? String(init.price) : '', charges: init.charges ? String(init.charges) : '',
    a: String(init.ratio?.[0] ?? 1), b: String(init.ratio?.[1] ?? 1) })
  const [bad, setBad] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const corp = t.type === 'bonus' || t.type === 'split'
  const set = (k: keyof typeof f) => (e: ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const s = t.symbol.trim().toUpperCase()
    if (!/^\d{4}-\d{2}-\d{2}$/.test(t.date)) return setBad('Enter the date.')
    if (!corp && t.date > today()) return setBad('That date is in the future: check the year.')
    if (!s) return setBad(DEMO ? 'Pick one of your companies, or enter its identifier.' : 'Enter an NSE symbol (or a BSE scrip code).')
    const out: Txn = { ...t, symbol: s, qty: 0, price: 0, charges: 0, ratio: null }
    if (corp) {
      const a = num(f.a), b = num(f.b)
      if (!(a > 0 && b > 0)) return setBad('Both sides of the ratio must be numbers above 0.')
      out.ratio = [a, b]
    } else {
      out.qty = num(f.qty); out.price = num(f.price); out.charges = f.charges.trim() ? num(f.charges) : 0
      if (!(out.qty > 0)) return setBad('Quantity must be a number above 0.')
      if (!(out.price >= 0) || (t.type !== 'buy' && !(out.price > 0))) return setBad('Enter the price, Rs per share.')
      if (!(out.charges >= 0)) return setBad('Charges must be a number, 0 or more.')
    }
    setBad(null); setBusy(true)
    await onSave(out)
    setBusy(false)
  }
  const div = t.type === 'dividend'
  return (
    <form className="pf-form pf-txn" onSubmit={submit} noValidate aria-label={title}>
      <h3 className="pf-sym-f">{title}</h3>
      <div className="field"><label className="field-l" htmlFor="tx-date">Date{corp ? ' (ex-date)' : ''}</label><span className="field-box">
        <input id="tx-date" className="field-in" type="date" value={t.date} onChange={e => setT({ ...t, date: e.target.value })} /></span></div>
      <div className="field"><label className="field-l" htmlFor="tx-type">Type</label><span className="field-box">
        <select id="tx-type" className="field-in" value={t.type} onChange={e => setT({ ...t, type: e.target.value as TxnType })}>
          {Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></span></div>
      <div className="field"><label className="field-l" htmlFor="tx-sym">{DEMO ? 'Company identifier' : 'Symbol'}</label><span className="field-box">
        <input id="tx-sym" className="field-in" value={t.symbol} onChange={e => setT({ ...t, symbol: e.target.value })} list="tx-syms" autoComplete="off" spellCheck={false} /></span></div>
      <datalist id="tx-syms">{companies.map(c => <option key={c.symbol} value={c.symbol}>{c.name}</option>)}</datalist>
      {corp ? <>
        <div className="field"><label className="field-l" htmlFor="tx-a">{t.type === 'bonus' ? 'Free shares' : 'Shares after'}</label><span className="field-box">
          <input id="tx-a" className="field-in" value={f.a} onChange={set('a')} inputMode="decimal" /></span></div>
        <div className="field"><label className="field-l" htmlFor="tx-b">{t.type === 'bonus' ? 'For every … held' : 'For every … before'}</label><span className="field-box">
          <input id="tx-b" className="field-in" value={f.b} onChange={set('b')} inputMode="decimal" /></span>
          <span className="field-hint">{t.type === 'bonus' ? '1 and 1: one free share for each held' : '5 and 1: each share became five (face value Rs 10 to Rs 2)'}</span></div>
      </> : <>
        <div className="field"><label className="field-l" htmlFor="tx-qty">{div ? 'Shares held' : 'Quantity'}</label><span className="field-box">
          <input id="tx-qty" className="field-in" value={f.qty} onChange={set('qty')} inputMode="decimal" autoComplete="off" /></span></div>
        <div className="field"><label className="field-l" htmlFor="tx-price">{div ? 'Dividend a share' : 'Price a share'}</label><span className="field-box"><span className="field-u pre" aria-hidden="true">Rs</span>
          <input id="tx-price" className="field-in" value={f.price} onChange={set('price')} inputMode="decimal" autoComplete="off" /></span></div>
        <div className="field"><label className="field-l" htmlFor="tx-ch">{div ? 'Tax deducted (TDS)' : 'Charges'}</label><span className="field-box"><span className="field-u pre" aria-hidden="true">Rs</span>
          <input id="tx-ch" className="field-in" value={f.charges} onChange={set('charges')} inputMode="decimal" autoComplete="off" /></span>
          <span className="field-hint">{div ? 'Optional' : 'Brokerage, STT, stamp duty and fees; optional'}</span></div>
      </>}
      <div className="pf-act"><button type="submit" className="primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button><button type="button" className="btn" onClick={onCancel}>Cancel</button></div>
      {bad && <p className="field-msg" role="alert">{bad}</p>}
    </form>
  )
}
