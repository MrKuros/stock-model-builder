import { useId, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Sheet } from './Shell'
import { api, postJson } from './lib'
import { INDICES, NAME_MAX, allTags, dropList, listNames, relist, retag, type TagBook } from './library'
export { pickOf, pickTo } from './library'
import { Notice } from './ui/Notice'

const HOSTED = import.meta.env.VITE_DEMO === '1'
type Book = TagBook & { damaged: boolean }

// ---------- the book, shared by Coverage, the company bar, Screens, Compare and the alerts ----------

let book: Book | null = null
let loading: Promise<void> | null = null
const subs = new Set<() => void>()
const set = (b: Book) => { book = b; subs.forEach(f => f()) }
const load = () => loading ??= api<Book>('/api/tags').then(set).catch(() => set({ tags: {}, lists: {}, damaged: false })).finally(() => { loading = null })
function subscribe(f: () => void) { subs.add(f); if (!book) void load(); return () => { subs.delete(f) } }
/** Your tags and lists; null while they load. */
export const useTags = () => useSyncExternalStore(subscribe, () => book)
/** Save the whole book; the page shows what the server kept. */
export async function saveTags(next: TagBook) { set(await api<Book>('/api/tags', postJson({ tags: next.tags, lists: next.lists }))) }

/** The <option>s for every tag and list (and, with indices, each NSE index, by its companies today), grouped; the
 * chosen one stays even when it is no longer in the book. */
export function PickOptions({ b, value, indices }: { b: TagBook | null; value: string; indices?: boolean }) {
  const tags = b ? allTags(b) : [], lists = b ? listNames(b) : []
  const gone = value && !tags.some(t => `tag:${t}` === value) && !lists.some(l => `list:${l}` === value) && !(indices && INDICES.some(n => `index:${n}` === value))
  return <>
    {gone && <option value={value}>{value.replace(/^(tag|list|index):/, '')} (none now)</option>}
    {tags.length > 0 && <optgroup label="Tags">{tags.map(t => <option key={t} value={`tag:${t}`}>{t}</option>)}</optgroup>}
    {lists.length > 0 && <optgroup label="Lists">{lists.map(l => <option key={l} value={`list:${l}`}>{l}</option>)}</optgroup>}
    {indices && <optgroup label="NSE indices (companies in them today)">{INDICES.map(n => <option key={n} value={`index:${n}`}>{n}</option>)}</optgroup>}
  </>
}

// ---------- tag and list companies ----------

/** "Tags and lists" for one company (Coverage's ⋯ menu, the company bar) or several picked on Coverage. */
export function TagSheet({ open, onClose, slugs, title }: { open: boolean; onClose: () => void; slugs: string[]; title: string }) {
  return <Sheet open={open} title={title} onClose={onClose}><TagEditor slugs={slugs} /></Sheet>
}

function TagEditor({ slugs }: { slugs: string[] }) {
  const id = useId()
  const b = useTags()
  const [tag, setTag] = useState('')
  const [list, setList] = useState('')
  const [msg, setMsg] = useState<{ bad?: boolean; text: ReactNode } | null>(null)
  if (!b) return <p className="small muted">Loading your tags…</p>
  if (b.damaged) return <Notice kind="error">tags.json in the models folder is damaged, so your tags and lists can’t be shown or changed. Move the file away (or fix it) and reload.</Notice>
  const n = slugs.length, many = n > 1
  const save = (next: TagBook, done: ReactNode) => saveTags(next).then(() => setMsg({ text: done })).catch(e => setMsg({ bad: true, text: `Not saved: ${(e as Error).message}` }))
  const has = allTags(b).map(t => [t, slugs.filter(s => b.tags[s]?.includes(t)).length] as const).filter(([, k]) => k > 0)
  const lists = listNames(b)
  const addTag = () => {
    const t = tag.trim()
    if (!t) { setMsg({ bad: true, text: 'Type a tag first.' }); return }
    void save(retag(b, slugs, [t]), `Tagged ${many ? `${n} companies` : 'it'} “${t}”.`).then(() => setTag(''))
  }
  const newList = () => {
    const l = list.trim()
    if (!l) { setMsg({ bad: true, text: 'Name the list first.' }); return }
    void save(relist(b, l, slugs, true), `Added ${many ? `${n} companies` : 'it'} to “${l}”.`).then(() => setList(''))
  }
  return (
    <div className="tag-ed">
      <p className="small muted">Tags are your own labels, like Core, Auto or Watching for entry. A list is a named set of companies, like a review queue.
        Filter and group Coverage by them, and run a screen or a comparison on them. {HOSTED ? 'Kept in this browser.' : <>Kept in <code>models/tags.json</code>.</>}</p>
      <h3 id={`${id}-t`}>Tags</h3>
      {has.length ? <ul className="chips cmp-picks" aria-labelledby={`${id}-t`}>{has.map(([t, k]) => <li key={t}>
        <span className="chip-b">{t}{many && <span className="muted"> {k} of {n}</span>}
          <button type="button" className="cmp-x" aria-label={`Remove tag ${t}${many ? ` from the ${k} picked` : ''}`}
            onClick={() => void save(retag(b, slugs, [], [t]), `Removed “${t}”.`)}>×</button></span></li>)}</ul>
        : <p className="small muted">{many ? 'None of these has a tag yet.' : 'No tags yet.'}</p>}
      <form className="cmp-add" onSubmit={e => { e.preventDefault(); addTag() }}>
        <label htmlFor={`${id}-tag`}>Add a tag{many ? ` to all ${n}` : ''}</label>
        <span className="cmp-row">
          <input id={`${id}-tag`} list={`${id}-tags`} value={tag} maxLength={NAME_MAX} autoComplete="off" placeholder="e.g. Core" onChange={e => setTag(e.target.value)} />
          <datalist id={`${id}-tags`}>{allTags(b).map(t => <option key={t} value={t} />)}</datalist>
          <button type="submit" className="btn">Add tag</button>
        </span>
      </form>
      <fieldset className="tag-lists">
        <legend>Lists</legend>
        {lists.length ? lists.map(l => {
          const k = slugs.filter(s => b.lists[l].includes(s)).length
          return <div key={l} className="tag-list"><label>
            <input type="checkbox" checked={k === n} ref={el => { if (el) el.indeterminate = k > 0 && k < n }}
              onChange={() => void save(relist(b, l, slugs, k < n), k < n ? `Added to “${l}”.` : `Taken out of “${l}”.`)} />
            {l} <span className="small muted">{b.lists[l].length} {b.lists[l].length === 1 ? 'company' : 'companies'}{many && k > 0 && k < n ? `, ${k} of these` : ''}</span></label>
            <button type="button" className="link small" aria-label={`Delete the list ${l}`} onClick={() => void save(dropList(b, l), <>Deleted the list “{l}”.{' '}
              <button type="button" className="link" onClick={() => void save(b, `Restored “${l}”.`)}>Undo</button></>)}>Delete list</button>
          </div>
        }) : <p className="small muted">No lists yet.</p>}
      </fieldset>
      <form className="cmp-add" onSubmit={e => { e.preventDefault(); newList() }}>
        <label htmlFor={`${id}-list`}>New list{many ? `, with all ${n}` : ''}</label>
        <span className="cmp-row">
          <input id={`${id}-list`} value={list} maxLength={NAME_MAX} autoComplete="off" placeholder="e.g. Q3 review" onChange={e => setList(e.target.value)} />
          <button type="submit" className="btn">Make list</button>
        </span>
      </form>
      {msg && <p className={`small${msg.bad ? ' bad' : ''}`} role="status">{msg.text}</p>}
    </div>
  )
}
