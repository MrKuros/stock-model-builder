import { useEffect, useState } from 'react'
import { More, Next, PageHead } from './Shell'
import { TableWrap } from './ui/Table'
import { Notice } from './ui/Notice'
import { Chip } from './ui/Chip'
import { EmptyState } from './ui/EmptyState'
import { useHref } from './route'
import { api, postJson, type Parsed } from './lib'

/** POST /api/company/governance (governance.py): the board, committees, KMP and auditor from the company's NSE
 * filings, three years of appointments and exits, and four rules. */
interface Director {
  name: string; din: string | null; woman: boolean; category: string | null; independent: boolean; executive: boolean
  roles: string[]; chair: boolean; promoter_chair: boolean; appointed: string | null; committees: { name: string; position: string }[]
}
interface Change {
  date: string | null; name: string; role: string; kind: string; action: string; type: string; reason: string | null
  appointed: string | null; term_end: string | null; listed: boolean; entity: string | null; filed: string | null; url: string | null; file?: string | null
}
interface Person { name: string | null; source: string }
export interface GovRule { key: string; title: string; rule: string; status: 'flagged' | 'clear' | 'not_tested'; detail: string; filings: { label: string; url: string }[] }
export interface Governance {
  symbol: string; published: boolean; notice: string | null; error: string | null; cut: string | null; links: { label: string; url: string }[]
  filing: { date: string | null; filed: string | null; xbrl: string | null; page: string | null; file?: string; problem?: string } | null
  company: { name?: string | null; isin?: string | null; bse_code?: string | null; industry?: string | null; listed?: string | null } | null
  board: Director[] | null
  summary: { directors: number; independent: number; independent_pct: number | null; women: number; executive: number; chair: string | null
    chair_executive: boolean; chair_promoter: boolean; meetings: string[]; as_of: string | null
    said: { regular_chair: boolean | null; chair_related_to_md: boolean | null; board_as_per_sebi: boolean | null } } | null
  committees: { name: string; members: { name: string; din: string | null; category: string | null; position: string }[] }[]
  kmp: { md_ceo: Person[]; cfo: Person; cs: Person } | null
  auditor: { names: string[]; as_of: string | null; url: string | null; file?: string } | null
  changes: Change[]; changes_read: number | null; changes_listed: number; since: string; rules: GovRule[]
}

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const day = (d: string | null | undefined) => (d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}` : '–')
const STATUS = { flagged: ['high', 'Flagged'], clear: ['ok', 'Clear'], not_tested: ['not_checked', 'Not tested'] } as const
/** Roles a reader of the board cares about first; senior management and other staff are behind a switch. */
const MAIN = new Set(['auditor', 'independent director', 'director', 'md_ceo', 'cfo', 'cs', 'kmp', 'rta'])
const ROLE: Record<string, string> = { md_ceo: 'MD / CEO', cfo: 'CFO', cs: 'Company secretary' }
const seen = new Map<string, Governance>() // per symbol while the app is open: Risks and this page share one load

async function loadGovernance(symbol: string) {
  const d = await api<Governance>('/api/company/governance', postJson({ symbol }))
  seen.set(symbol, d)
  return d
}

const category = (d: Director) => (d.independent ? 'Independent' : d.executive ? 'Executive' : 'Non-executive')

/** Diligence · Board & management: who runs and oversees the company, from its own filings with NSE, with the
 * changes of the last three years and four rules. Every change links the filing it was read from. */
export function GovernancePage({ parsed }: { parsed: Parsed }) {
  const href = useHref()
  const own = parsed.company.source?.symbol ?? ''
  const [sym, setSym] = useState(own)
  const [typed, setTyped] = useState(own)
  const [data, setData] = useState<Governance | null>(() => seen.get(own) ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [all, setAll] = useState(false)

  async function load(symbol: string) {
    setBusy(true); setError(null)
    try { setData(await loadGovernance(symbol)) } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  /** Filings the user downloaded (governance, change or results XBRL, or a resignation's zip), read on the server in
   * memory: the online app's way in. */
  async function upload(files: FileList) {
    const body = new FormData()
    for (const f of Array.from(files)) body.append('files', f)
    if (sym) body.append('symbol', sym)
    setBusy(true); setError(null)
    try {
      const d = await api<Governance>('/api/company/governance/files', { method: 'POST', body })
      if (d.symbol) seen.set(d.symbol, d)
      setData(d)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  useEffect(() => {
    if (!sym) return
    const kept = seen.get(sym)
    if (kept) setData(kept)
    else { setData(null); void load(sym) }
  }, [sym]) // eslint-disable-line react-hooks/exhaustive-deps

  const s = data?.summary, k = data?.kmp
  const flagged = data?.rules.filter(r => r.status === 'flagged') ?? []
  const changes = data?.changes.filter(c => all || (c.listed && MAIN.has(c.kind))) ?? []
  const hidden = (data?.changes.length ?? 0) - changes.length
  const answer = !sym && !data ? <>No NSE symbol for this company yet. Type one below to read its filings.</>
    : error && !data ? <>{error}</>
    : data && s ? <>{s.directors} directors at {day(s.as_of)}: {s.independent} independent ({s.independent_pct ?? 0}%), {s.women} {s.women === 1 ? 'woman' : 'women'}.
        {s.chair ? <> Chaired by {s.chair} ({s.chair_executive ? 'executive' : 'non-executive'}{s.chair_promoter ? ', related to the promoter' : ''}).</> : ' No chairperson named.'}
        {' '}{flagged.length ? `${flagged.length} of ${data.rules.length} rules flagged.` : 'No rule flagged.'}</>
    : data && !data.published ? <>The online app doesn’t read exchange data for you: add {data.symbol}’s governance and change XBRL files, or open them on NSE.</>
    : data ? <>No corporate governance report read for {data.symbol}{data.changes.length ? `; ${data.changes.length} changes read` : ''}.</> : null
  const symbolForm = <form className="feed-row" onSubmit={e => { e.preventDefault(); const t = typed.trim().toUpperCase(); if (t) { setSym(t); if (t === sym) void load(t) } }}>
    <label htmlFor="gov-sym" className="label">NSE symbol</label>
    <input id="gov-sym" className="cell-in wide" value={typed} onChange={e => setTyped(e.target.value)} placeholder="TCS" maxLength={20} autoCapitalize="characters" spellCheck={false} />
    <button type="submit" className="btn" disabled={busy || !typed.trim()}>{busy ? 'Reading NSE…' : 'Read filings'}</button>
  </form>
  const person = (p: Person | undefined) => (p?.name ? <>{p.name}<span className="cell-sub small muted">{p.source}</span></> : <span className="muted">{p?.source ?? 'Not named'}</span>)

  return <>
    <PageHead page="board" loading={busy && !data}
      purpose={<>Who runs and oversees {parsed.company.name}, from its own filings with NSE: the board and its committees, the key managers, the auditor, every appointment and exit of the last three years, and four rules.</>}
      answer={answer}
      actions={data?.published ? <button type="button" className="btn" disabled={busy} onClick={() => load(sym)}>{busy ? 'Reading NSE…' : 'Read again'}</button> : undefined} />
    {(!own || sym !== own) && symbolForm}
    {error && data && <Notice kind="error" alert>{error}</Notice>}
    {data?.error && <Notice kind="warn" title="NSE refused part of the request">{data.error} What was fetched before is shown.</Notice>}
    {data?.cut && <Notice kind="info">{data.cut}</Notice>}
    {data && !data.published && <Notice kind="info" title="Read from files you add">{data.notice}{' '}
      {data.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noreferrer">{l.label}</a></span>)}</Notice>}
    <p className="feed-row small"><label className="btn">Add filing files<input type="file" accept=".xml,.zip,text/xml,application/xml,application/zip" multiple className="sr" disabled={busy}
      onChange={e => { const f = e.target.files; if (f?.length) void upload(f); e.target.value = '' }} /></label>
      <span className="muted">Governance report, change-in-directors or results XBRL from NSE (a resignation’s zip too); read here and not kept.</span></p>

    {!sym && !data ? <EmptyState title="Type the company’s NSE symbol to read its board and management, or add its filing files.">Listed companies file a corporate governance report every quarter and report each change of director, key manager or auditor.</EmptyState>
    : data && <>
      {s && <div className="card wb-hero" role="group" aria-label={`Board at ${day(s.as_of)}`}>
        <p className="kpi"><span className="label">Directors</span><b className="sm">{s.directors}</b><span className="small">{s.executive} executive</span></p>
        <p className="kpi"><span className="label">Independent</span><b className="sm">{s.independent_pct ?? 0}%</b><span className="small">{s.independent} of {s.directors}</span></p>
        <p className="kpi"><span className="label">Women</span><b className="sm">{s.women}</b><span className="small">on the board</span></p>
        <p className="kpi"><span className="label">Board meetings</span><b className="sm">{s.meetings.length}</b><span className="small">in the quarter</span></p>
      </div>}

      <section className="blk" aria-labelledby="gov-rules-h">
        <h2 id="gov-rules-h">Rules</h2>
        <GovRuleList rules={data.rules} />
      </section>

      <section className="blk" aria-labelledby="gov-people-h">
        <h2 id="gov-people-h">Key people</h2>
        <TableWrap className="narrow" label="Key people and company facts">
          <table className="deal-table kv gov-t"><tbody>
            <tr><th scope="row">Chairperson</th><td className="txt">{s?.chair ?? '–'}{s?.chair && <span className="cell-sub small muted">{s.chair_executive ? 'Executive director' : 'Non-executive director'}{s.chair_promoter ? ', related to the promoter' : ''}</span>}</td></tr>
            <tr><th scope="row">MD / CEO</th><td className="txt">{k?.md_ceo.length ? k.md_ceo.map((p, i) => <span key={i}>{i ? ', ' : ''}{p.name}</span>) : <span className="muted">No director holds the role in the latest report</span>}</td></tr>
            <tr><th scope="row">CFO</th><td className="txt">{person(k?.cfo)}</td></tr>
            <tr><th scope="row">Company secretary</th><td className="txt">{person(k?.cs)}</td></tr>
            <tr><th scope="row">Statutory auditor</th><td className="txt">{data.auditor ? <>{data.auditor.names.join(' and ')}<span className="cell-sub small muted">
              {data.auditor.url ? <a href={data.auditor.url} target="_blank" rel="noreferrer">Results filing{data.auditor.as_of ? ` for ${day(data.auditor.as_of)}` : ''}</a> : data.auditor.file ? `From your file ${data.auditor.file}` : 'Results filing'}</span></>
              : <span className="muted">Named in the results filing; not read</span>}</td></tr>
            {data.company?.isin && <tr><th scope="row">ISIN</th><td className="txt num">{data.company.isin}</td></tr>}
            {data.company?.bse_code && <tr><th scope="row">BSE code</th><td className="txt num">{data.company.bse_code}</td></tr>}
            {data.company?.listed && <tr><th scope="row">Listed on NSE since</th><td className="txt">{day(data.company.listed)}</td></tr>}
            {data.company?.industry && <tr><th scope="row">Industry</th><td className="txt">{data.company.industry}</td></tr>}
            <tr><th scope="row">Registrar (share transfer agent)</th><td className="txt"><span className="muted">Named in the annual report; the exchange filings read here list it only when it changes</span></td></tr>
          </tbody></table>
        </TableWrap>
      </section>

      {data.board && <section className="blk" aria-labelledby="gov-board-h">
        <h2 id="gov-board-h">Board of directors</h2>
        <TableWrap title={`At ${day(s?.as_of)}`} units={data.filing?.page || data.filing?.xbrl
          ? <a href={data.filing.page ?? data.filing.xbrl!} target="_blank" rel="noreferrer">Corporate governance report</a> : data.filing?.file ? `From your file ${data.filing.file}` : undefined}>
          <table className="deal-table gov-t">
            <thead><tr><th scope="col" className="txt">Director</th><th scope="col" className="txt">Category</th><th scope="col" className="txt">Role</th>
              <th scope="col" className="txt">Committees</th><th scope="col">On the board since</th><th scope="col">DIN</th></tr></thead>
            <tbody>{data.board.map(d => <tr key={d.din ?? d.name}>
              <th scope="row">{d.name}{d.woman && <span className="cell-sub small muted">Woman director</span>}</th>
              <td className="txt">{category(d)}</td>
              <td className="txt">{d.roles.join(', ') || '–'}</td>
              <td className="small">{d.committees.length ? d.committees.map(c => `${c.name}${c.position.toLowerCase().startsWith('chair') ? ' (chair)' : ''}`).join('; ') : '–'}</td>
              <td className="num">{day(d.appointed)}</td><td className="num">{d.din ?? '–'}</td>
            </tr>)}</tbody>
          </table>
        </TableWrap>
        {s && s.said.board_as_per_sebi != null && <p className="small muted">The company states its board {s.said.board_as_per_sebi ? 'meets' : 'does not meet'} SEBI’s composition rules.
          {s.said.chair_related_to_md ? ' It says the chairperson is related to the MD or CEO.' : ''}</p>}
      </section>}

      {data.committees.length > 0 && <More title={<span><b>Committees</b> · {data.committees.map(c => c.name).join(', ')}</span>} n={data.committees.length}>
        <ul className="small">{data.committees.map(c => <li key={c.name}><b>{c.name}:</b>{' '}
          {c.members.map((m, i) => <span key={m.name + i}>{i ? ', ' : ''}{m.name}{m.position.toLowerCase().startsWith('chair') ? ' (chair)' : ''}{m.category && !/director/i.test(m.category) ? ` – ${m.category}` : ''}</span>)}</li>)}</ul>
      </More>}

      <section className="blk" aria-labelledby="gov-changes-h">
        <h2 id="gov-changes-h">Appointments and exits since {day(data.since)}</h2>
        {data.changes_read == null ? <p className="small">The change filings weren’t read{data.published ? '' : '; add them as files'}.</p> : <>
          <p className="feed-row small"><label><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /> Also show senior managers, other staff and subsidiaries{hidden > 0 && !all ? ` (${hidden} more)` : ''}</label></p>
          {changes.length ? <TableWrap title={`${changes.length} ${changes.length === 1 ? 'change' : 'changes'}`} units={`from ${data.changes_read} filings, newest first`}>
            <table className="deal-table gov-t">
              <thead><tr><th scope="col">Effective</th><th scope="col" className="txt">Person or firm</th><th scope="col" className="txt">Role</th>
                <th scope="col" className="txt">What happened</th><th scope="col" className="txt">Reason given</th><th scope="col" className="txt">Filing</th></tr></thead>
              <tbody>{changes.map((c, i) => <tr key={i}>
                <td className="num">{day(c.date)}</td>
                <th scope="row">{c.name}{!c.listed && <span className="cell-sub small muted">At {c.entity ?? 'a subsidiary'}</span>}</th>
                <td className="txt">{c.role || ROLE[c.kind] || '–'}</td>
                <td className="txt">{c.action === 'resigned' ? <b>resigned</b> : c.action}{c.term_end && <span className="cell-sub small muted">Term was to end {day(c.term_end)}</span>}</td>
                <td className="small">{c.reason ?? '–'}</td>
                <td className="num">{c.url ? <a href={c.url} target="_blank" rel="noreferrer">Filed {day(c.filed?.slice(0, 10))}</a> : c.file ?? '–'}</td>
              </tr>)}</tbody>
            </table>
          </TableWrap> : <p className="small">No change of director, key manager or auditor filed since {day(data.since)}.</p>}
        </>}
      </section>

      <More title="What the terms mean">
        <dl className="small">
          <div><dt><b>DIN</b></dt><dd>Director Identification Number: a unique number every director in India gets from the government.</dd></div>
          <div><dt><b>Independent director</b></dt><dd>A director with no ties to the company, its promoters or its managers, there to protect ordinary shareholders.</dd></div>
          <div><dt><b>Executive / non-executive</b></dt><dd>An executive director works in the company full time; a non-executive one only sits on the board.</dd></div>
          <div><dt><b>KMP</b></dt><dd>Key managerial personnel: by law, the MD or CEO, the whole-time directors, the CFO and the company secretary.</dd></div>
          <div><dt><b>Senior management</b></dt><dd>The managers one level below the board, such as business and function heads.</dd></div>
          <div><dt><b>Statutory auditor</b></dt><dd>The outside firm that checks and signs off the yearly accounts, usually for a five-year term.</dd></div>
          <div><dt><b>Committees</b></dt><dd>Small groups of directors for set jobs: the audit committee oversees the accounts, nomination and remuneration picks and pays the leaders.</dd></div>
        </dl>
        <p className="small">The filings: {data.links.map((l, i) => <span key={l.url}>{i ? ' · ' : ''}<a href={l.url} target="_blank" rel="noreferrer">{l.label}</a></span>)}.</p>
      </More>
    </>}
    <Next lead="These rules sit beside the forensic checks on the reported numbers."><a className="btn" href={href('risks')}>Risks & forensics</a></Next>
  </>
}

function GovRuleList({ rules }: { rules: GovRule[] }) {
  return <ul className="risk-cards">{rules.map(r => {
    const [sev, word] = STATUS[r.status]
    return <li key={r.key} className="risk-card" id={`a-gov-${r.key}`}>
      <div className="rk-main">
        <p className="rk-head"><Chip sev={sev}>{word}</Chip> <b>{r.title}</b></p>
        <p className="rk-fact">{r.detail}</p>
        {r.filings.length > 0 && <p className="small">{r.filings.map((f, i) => <span key={i}>{i ? ' · ' : ''}<a href={f.url} target="_blank" rel="noreferrer">{f.label}</a></span>)}</p>}
      </div>
      <p className="rk-why">{r.rule}</p>
    </li>
  })}</ul>
}

/** On Risks & forensics: the four board and management rules, loaded on request (they read the exchange's filings)
 * or shown at once when this session already read them. */
export function GovernanceRules({ symbol }: { symbol: string }) {
  const href = useHref()
  const [data, setData] = useState<Governance | null>(() => seen.get(symbol) ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function load() {
    setBusy(true); setError(null)
    try { setData(await loadGovernance(symbol)) } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const flagged = data?.rules.filter(r => r.status === 'flagged').length ?? 0
  return <section className="blk" id="governance" tabIndex={-1} aria-labelledby="gov-risk-h">
    <h2 id="gov-risk-h">Board and management rules {data && <span className="cnt">{flagged}</span>}</h2>
    <p className="why">From the company’s own filings with NSE: the auditor resigning mid-term, the CFO or MD/CEO changing often, independent directors resigning, and board independence under SEBI’s rule.
      {' '}<a href={href('board')}>Board & management</a> has the board and every change.</p>
    {data ? <GovRuleList rules={data.rules} />
      : <div className="rk-act"><button type="button" className="btn" disabled={busy || !symbol} aria-busy={busy} onClick={load}>{busy ? 'Reading NSE…' : 'Check the board and management rules'}</button>
        {!symbol && <span className="small muted"> This company has no NSE symbol.</span>}</div>}
    {error && <Notice kind="error" alert>{error}</Notice>}
  </section>
}
