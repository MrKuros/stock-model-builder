import { useEffect, useId, useState, useSyncExternalStore } from 'react'
import { Sheet, slugOf } from './Shell'
import { pathOf, type Page } from './route'
import { api, clock, postJson, properName, rs, type ModelSummary, type Watched } from './lib'
import { Notice } from './ui/Notice'

/** One alert, as backend/alerts.py keeps it (models/alerts.json on your computer; this browser on the online app). */
export interface Alert {
  id: string; key: string; name: string; slug: string | null; kind: Kind; level: number | null
  scenario: 'bear' | 'base' | 'bull' | null; category: string | null; created_at: string
  fired_at: string | null; reason: string | null; link: string | null; count: number
  dismissed_at: string | null; snoozed_until: string | null
}
interface View { alerts: Alert[]; damaged: boolean; fired?: Alert[] }
/** What a page loaded anyway, for the rules: library rows, watched tickers, the Today panel's feeds, or facts per key. */
export interface Check { rows?: unknown[]; watch?: unknown[]; today?: unknown; facts?: Record<string, unknown> }

type Kind = typeof KINDS[number][0]
/** [kind, what it watches for, unit of its number ('' = no number), who it suits]. The rules are in backend/alerts.py. */
const KINDS = [
  ['price_above', 'Price rises above', 'Rs', 'any'], ['price_below', 'Price falls below', 'Rs', 'any'],
  ['fv_above', 'Price rises above a fair value', '', 'model'], ['fv_below', 'Price falls below a fair value', '', 'model'],
  ['upside_above', 'Upside to base fair value is more than', '%', 'model'],
  ['day_move', 'Price moves more than this in a day (NSE close)', '%', 'model'],
  ['rsi_above', 'RSI (14-day) goes above', 'RSI', 'model'], ['rsi_below', 'RSI (14-day) goes below', 'RSI', 'model'],
  ['golden_cross', 'Golden cross: the 50-day average crosses above the 200-day', '', 'model'],
  ['death_cross', 'Death cross: the 50-day average crosses below the 200-day', '', 'model'],
  ['results', 'New results filed', '', 'model'], ['filing', 'A new filing of a kind', '', 'model'],
  ['rating', 'Credit rating downgraded, or a negative outlook', '', 'model'], ['red_flag', 'A new red flag', '', 'model'],
  ['promoter_down', 'Promoter stake falls (shareholding filing)', '', 'model'], ['pledge_up', 'Promoters pledge more shares', '', 'model'],
  ['deal', 'A bulk or block deal in the company', '', 'model'],
  ['ex_date', 'An ex-date (dividend, bonus, split) is this many days away or less', 'days', 'model'],
  ['promoter_buy', 'A promoter buys shares in the market (insider-trade filing)', '', 'model'],
  ['results_filed', 'Results filed on NSE (its results feed)', '', 'model'], ['annual_report', 'New annual report on NSE', '', 'model'],
] as const
const CATEGORIES: [string, string][] = [['any', 'Any filing'], ['results', 'Financial results'], ['board', 'Board meetings'],
  ['dividend', 'Dividends and corporate actions'], ['rating', 'Credit ratings'], ['merger', 'Acquisitions, mergers and sales'],
  ['people', 'Management and auditor changes'], ['insider', 'Insider and promoter trades']]
const LEVEL: Partial<Record<Kind, number>> = { upside_above: 20, day_move: 5, rsi_above: 70, rsi_below: 30, ex_date: 7 } // a sensible first number
const NOTIFY = 'financial-model:alert-notify' // browser notifications: 'on' after you allowed them here

// ---------- the list, shared by the bell, Coverage and every Add alert button ----------

let view: View | null = null
let loading: Promise<void> | null = null
const subs = new Set<() => void>()
const set = (v: View) => { view = v; subs.forEach(f => f()) }
const load = () => loading ??= api<View>('/api/alerts').then(set).catch(() => set({ alerts: [], damaged: false })).finally(() => { loading = null })
function subscribe(f: () => void) { subs.add(f); if (!view) void load(); return () => { subs.delete(f) } }
export const useAlerts = () => useSyncExternalStore(subscribe, () => view)

/** Add, delete, dismiss, snooze or check; the list comes back with what fired, which may notify. */
export async function alertOp(op: Record<string, unknown>): Promise<View> {
  const v = await api<View>('/api/alerts', postJson(op))
  set(v)
  if (v.fired?.length) notify(v.fired)
  return v
}
/** The list again, after a scheduled check on the server ran: what fired there may notify here. */
export function refreshAlerts() {
  const before = new Map(view?.alerts.map(a => [a.id, a.fired_at]))
  return api<View>('/api/alerts').then(v => {
    set(v)
    if (before.size) notify(v.alerts.filter(a => a.fired_at && a.fired_at !== before.get(a.id)))
  }).catch(() => { /* the next look tries again */ })
}
/** Check the alerts against what the page loaded; quiet on failure (the page itself shows its own errors). */
let lastCheck: Check = {} // what the pages last checked with, so an alert saved later is checked at once, not on the next load
export const checkAlerts = (c: Check) => {
  lastCheck = { ...lastCheck, ...c }
  void alertOp({ check: c }).catch(() => { /* an older server, or no alerts file yet */ })
}

export const isTriggered = (a: Alert, now = new Date().toISOString()) =>
  !!a.fired_at && !(a.dismissed_at && a.dismissed_at >= a.fired_at) && !(a.snoozed_until && a.snoozed_until > now)

const keyOf = (m: ModelSummary) => m.symbol || m.ticker || slugOf(m.id)
/** Library rows trimmed to what the rules read (backend/alerts.from_rows). */
export const alertRows = (ms: ModelSummary[]) => ms.map(m => ({
  id: m.id, symbol: m.symbol ?? null, ticker: m.ticker ?? null, company: m.company, price: m.price ?? null, values: m.values ?? null,
  results_to: m.results_to ?? null, flags: m.flags ?? null,
  technicals: m.technicals ? { rsi: m.technicals.rsi, cross: m.technicals.cross } : null,
  eod: m.eod ? { date: m.eod.date, change_pct: m.eod.change_pct, close: m.eod.close } : null,
  insider: m.insider ? { buys: m.insider.buys } : null, // promoters' market buys, for "a promoter buys shares in the market"
}))

function notifyOn() { try { return localStorage.getItem(NOTIFY) === 'on' && typeof Notification === 'function' && Notification.permission === 'granted' } catch { return false } }
function notify(fired: Alert[]) {
  if (!notifyOn()) return
  for (const a of fired) try { new Notification(`Alert: ${properName(a.name)}`, { body: a.reason ?? '', tag: a.id }) } catch { /* some phones allow them only from a service worker */ }
}

/** Where an alert's evidence is: a filing or letter (outside link), a page of its model, or the Coverage list. */
function evidence(a: Alert): { href: string; out: boolean } {
  const l = a.link ?? ''
  if (/^https?:\/\//.test(l)) return { href: l, out: true }
  if (l.startsWith('/')) return { href: l, out: false }
  return { href: a.slug ? pathOf(a.slug, l as Page || 'summary') : '/#watching', out: false }
}
const what = (a: Alert) => {
  const k = KINDS.find(x => x[0] === a.kind)
  const n = a.level == null ? '' : k?.[2] === 'Rs' ? ` Rs ${rs(a.level)}` : k?.[2] === '%' ? ` ${a.level}%` : k?.[2] === 'days' ? ` (${a.level} days)` : ` ${a.level}`
  const extra = a.kind === 'filing' ? `: ${CATEGORIES.find(c => c[0] === (a.category ?? 'any'))?.[1].toLowerCase()}` : a.scenario ? ` (${a.scenario})` : ''
  return `${k?.[1] ?? a.kind}${n}${extra}`
}

// ---------- the pieces on the pages ----------

const BELL = <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 11.5V7a4 4 0 0 1 8 0v4.5l1.3 1.3H2.7zM6.5 14a1.6 1.6 0 0 0 3 0" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" /></svg>
/** The bell in the top bar: how many alerts fired and wait for you; it opens the Alerts section on Coverage. */
export function AlertBell({ className = 'bell' }: { className?: string }) {
  const v = useAlerts()
  const n = v?.alerts.filter(a => isTriggered(a)).length ?? 0
  return <a className={className} href="/#alerts" aria-label={n ? `Alerts: ${n} triggered` : 'Alerts'} title={n ? `${n} alert${n > 1 ? 's' : ''} triggered` : 'Alerts'}>
    {BELL}<span className="bell-l">Alerts</span>{n > 0 && <span className="bell-n">{n}</span>}</a>
}

export interface Target { key: string; name: string; slug?: string | null; price?: number | null; values?: ModelSummary['values'] | null; model: boolean }
export const targetOf = (m: ModelSummary): Target => ({ key: keyOf(m), name: m.company, slug: slugOf(m.id), price: m.price, values: m.values, model: true })
export const watchTarget = (w: Watched): Target => ({ key: w.symbol, name: w.name, price: w.price, model: false })

/** "Add alert": what to watch for, the number where it needs one, then Save. Given no target, pick the company; given
 * many (a tag, a list or the companies picked on Coverage), the same alert is set on each. */
export function AddAlert({ target, targets, many, label = 'Add alert', className = 'btn' }: { target?: Target; targets?: Target[]; many?: Target[]; label?: string; className?: string }) {
  const [open, setOpen] = useState(false)
  return <>
    <button type="button" className={className} onClick={() => setOpen(true)} aria-haspopup="dialog">{label}</button>
    <Sheet open={open} title={target ? `Alert for ${properName(target.name)}` : many ? `Alert on each of ${many.length} companies` : 'Add alert'} onClose={() => setOpen(false)}>
      <AlertForm target={target} targets={targets ?? []} many={many} onDone={() => setOpen(false)} />
    </Sheet>
  </>
}

function AlertForm({ target, targets, many, onDone }: { target?: Target; targets: Target[]; many?: Target[]; onDone: () => void }) {
  const id = useId()
  const [pick, setPick] = useState(target?.key ?? targets[0]?.key ?? '')
  const t = target ?? (many ? many[0] : targets.find(x => x.key === pick))
  // many are library companies; no alert at a price in rupees there: one number can't suit them all
  const kinds = KINDS.filter(k => many ? k[2] !== 'Rs' : t?.model || k[3] === 'any')
  const [picked, setKind] = useState<Kind>(kinds[0][0])
  const kind = kinds.some(k => k[0] === picked) ? picked : kinds[0][0] // a watched ticker has price alerts only
  const unit = KINDS.find(k => k[0] === kind)![2]
  const [text, setText] = useState('')
  const [scenario, setScenario] = useState<'bear' | 'base' | 'bull'>('base')
  const [category, setCategory] = useState('any')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { // a first number that makes sense: 10% above or below today's price (today's own would fire at once), or the usual RSI and move levels
    setText(unit === 'Rs' && t?.price ? String(Math.round(t.price * (kind === 'price_below' ? 0.9 : 1.1))) : LEVEL[kind] != null ? String(LEVEL[kind]) : '')
  }, [kind, t?.key]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!t) return <p className="small">Add a company or watch a ticker first.</p>
  const level = Number(text.replace(/,/g, ''))
  // the numbers each kind can take: a price above zero, RSI 0 to 100, days ahead, a day's move, an upside
  const range = !unit ? null : text.trim() === '' || !Number.isFinite(level) ? 'Enter a number.'
    : unit === 'Rs' && !(level > 0 && level < 1e7) ? 'Enter a price above zero and under Rs 1 crore a share.'
    : unit === 'RSI' && !(level >= 0 && level <= 100) ? 'RSI runs from 0 to 100.'
    : unit === 'days' && !(level >= 0 && level <= 365) ? 'Enter 0 to 365 days.'
    : kind === 'day_move' && !(level > 0 && level <= 100) ? 'Enter a move from 0 to 100%.'
    : kind === 'upside_above' && !(level >= -100 && level <= 1000) ? 'Enter a percent from −100 to 1,000.' : null
  const bad = !!range
  const save = async () => {
    if (range) { setError(range); return }
    setBusy(true); setError(null)
    let done = 0
    try {
      for (const x of many ?? [t]) { // one after another: each add saves the whole list
        await alertOp({ add: { key: x.key, name: x.name, slug: x.slug ?? null, kind, level: unit ? level : null,
          scenario: kind === 'fv_above' || kind === 'fv_below' ? scenario : null, category: kind === 'filing' ? category : null } })
        done++
      }
      if (lastCheck.rows || lastCheck.watch) checkAlerts(lastCheck) // true already? it fires now
      onDone()
    } catch (e) { setError(`${many && done ? `Set on ${done} of ${many.length}; the rest weren’t: ` : ''}${(e as Error).message}`) } finally { setBusy(false) }
  }
  return (
    <form className="alert-form" onSubmit={e => { e.preventDefault(); void save() }}>
      {many && <p className="small">The same alert is set on each: {many.map(x => properName(x.name)).join(', ')}.</p>}
      {!target && !many && <div className="field"><label className="field-l" htmlFor={`${id}-c`}>Company</label>
        <select id={`${id}-c`} className="sel" value={pick} onChange={e => setPick(e.target.value)}>
          {targets.map(x => <option key={x.key} value={x.key}>{properName(x.name)}{x.model ? '' : ' (watchlist)'}</option>)}</select></div>}
      <div className="field"><label className="field-l" htmlFor={`${id}-k`}>Tell me when</label>
        <select id={`${id}-k`} className="sel" value={kind} onChange={e => setKind(e.target.value as Kind)}>
          {kinds.map(k => <option key={k[0]} value={k[0]}>{k[1]}</option>)}</select></div>
      {unit && <div className="field"><label className="field-l" htmlFor={`${id}-n`}>{unit === 'Rs' ? 'Price, Rs a share' : unit === '%' ? 'Percent' : unit === 'days' ? 'Days before the ex-date' : 'RSI, 0 to 100'}</label>
        <span className="field-box"><input id={`${id}-n`} className="field-in" value={text} inputMode="decimal" autoComplete="off" aria-invalid={bad || undefined}
          aria-describedby={`${id}-h`} onChange={e => setText(e.target.value)} /><span className="field-u" aria-hidden="true">{unit === 'RSI' ? '' : unit}</span></span></div>}
      {(kind === 'fv_above' || kind === 'fv_below') && <div className="field"><label className="field-l" htmlFor={`${id}-s`}>Fair value</label>
        <select id={`${id}-s`} className="sel" value={scenario} onChange={e => setScenario(e.target.value as typeof scenario)}>
          {(['bear', 'base', 'bull'] as const).map(s => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}{!many && t.values?.[s] != null ? ` (Rs ${rs(t.values[s]!)})` : ''}</option>)}</select></div>}
      {kind === 'filing' && <div className="field"><label className="field-l" htmlFor={`${id}-f`}>Kind of filing</label>
        <select id={`${id}-f`} className="sel" value={category} onChange={e => setCategory(e.target.value)}>
          {CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></div>}
      <p id={`${id}-h`} className="small muted">{!many && t.price != null ? <>CMP now Rs {rs(t.price)}{t.values?.base != null ? <>, base fair value Rs {rs(t.values.base)}</> : null}. </> : null}
        It fires once when this becomes true, and again only after it has stopped being true. Checked when Coverage opens{import.meta.env.VITE_DEMO === '1' ? '' : ' and in the scheduled checks'}.</p>
      {error && <p className="error" role="alert">{error}</p>}
      <p><button type="submit" className="primary" disabled={busy}>{busy ? 'Saving…' : many ? `Save on all ${many.length}` : 'Save alert'}</button></p>
    </form>
  )
}

/** Coverage · Alerts: the ones that fired first (when, why in one sentence, the evidence), then the ones set. Checking
 * here uses the library rows and watched prices this page has already loaded; nothing new is fetched. */
export function AlertsSection({ models, watch }: { models: ModelSummary[]; watch: Watched[] }) {
  const v = useAlerts()
  const [error, setError] = useState<string | null>(null)
  const key = JSON.stringify(alertRows(models)) + JSON.stringify(watch.map(w => [w.symbol, w.price]))
  useEffect(() => { checkAlerts({ rows: alertRows(models), watch: watch.map(w => ({ symbol: w.symbol, price: w.price })) }) }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const targets = [...models.map(targetOf), ...watch.filter(w => !models.some(m => keyOf(m) === w.symbol)).map(watchTarget)]
  const all = v?.alerts ?? []
  const now = new Date().toISOString()
  const fired = all.filter(a => isTriggered(a, now)).sort((a, b) => b.fired_at!.localeCompare(a.fired_at!))
  const rest = all.filter(a => !isTriggered(a, now))
  const act = (op: Record<string, unknown>) => alertOp(op).then(() => setError(null)).catch(e => setError((e as Error).message))
  return (
    <section className="alerts" id="alerts" tabIndex={-1} aria-labelledby="alerts-h">
      <div className="today-head">
        <h2 id="alerts-h">Alerts {fired.length > 0 && <span className="bell-n">{fired.length} new</span>}</h2>
        {targets.length > 0 && <AddAlert targets={targets} className="link small" />}
      </div>
      {v?.damaged && <Notice kind="error">alerts.json in the models folder is damaged, so no alert is checked. Move it away to start a new list.</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {!all.length && <p className="small muted">None set. Alert on a price, fair value, new results, a filing, a rating cut or promoter selling.</p>}
      {fired.length > 0 && <ul className="today-list">{fired.map(a => {
        const e = evidence(a)
        return <li key={a.id}>
          <span className="today-meta"><span className="tag flag">Fired</span>{clock(a.fired_at!)}</span>
          <span>{a.reason} <span className="small muted today-text">Your alert: {what(a)}.</span></span>
          <span className="alert-act">
            <a className="small" href={e.href} {...(e.out ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>Evidence</a>
            <button type="button" className="link small" onClick={() => act({ snooze: a.id, days: 1 })} aria-label={`Snooze ${a.name} alert for a day`}>Snooze a day</button>
            <button type="button" className="link small" onClick={() => act({ dismiss: a.id })} aria-label={`Dismiss ${a.name} alert`}>Dismiss</button>
          </span>
        </li>
      })}</ul>}
      {rest.length > 0 && <details className="fold" open={!fired.length}>
        <summary>Set <span className="small muted">{rest.length}</span></summary>
        <ul className="today-list">{rest.map(a => <li key={a.id}>
          <span className="today-meta">{a.snoozed_until && a.snoozed_until > now ? `Snoozed to ${clock(a.snoozed_until)}` : a.fired_at ? `Last fired ${clock(a.fired_at)}` : 'Waiting'}</span>
          <span><b>{properName(a.name)}</b> · {what(a)}</span>
          <button type="button" className="link small" onClick={() => act({ delete: a.id })} aria-label={`Delete ${a.name} alert: ${what(a)}`}>Delete</button>
        </li>)}</ul>
      </details>}
      {all.length > 0 && <Notify />}
    </section>
  )
}

/** Browser notifications while the app is open; permission is asked only when you press the button. */
function Notify() {
  const [on, setOn] = useState(notifyOn)
  if (typeof Notification !== 'function') return null
  const flip = async () => {
    try {
      if (on) { localStorage.setItem(NOTIFY, 'off'); setOn(false); return }
      if ((await Notification.requestPermission()) === 'granted') localStorage.setItem(NOTIFY, 'on')
    } catch { /* private window: stays off */ }
    setOn(notifyOn())
  }
  return <p className="small muted">{on ? 'Browser notifications on while this app is open.' : Notification.permission === 'denied'
    ? 'This browser blocks notifications from the app; allow them in its site settings to get them.' : 'Get a browser notification when an alert fires while the app is open.'}{' '}
    {Notification.permission !== 'denied' && <button type="button" className="link" onClick={flip}>{on ? 'Turn off' : 'Turn on'}</button>}</p>
}
