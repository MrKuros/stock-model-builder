// Organise the library (src/library.ts, src/csv.ts): tags and lists cleaned and changed, Coverage's filters by tag,
// list, NSE index, sector and industry, groups with subtotals, the address that keeps them, and the CSV as shown.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(tmpdir(), 'stock-library-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/library.ts'),
    '--target', 'ES2022', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const L = createRequire(import.meta.url)(join(out, 'library.js'))
  const { csv } = createRequire(import.meta.url)(join(out, 'csv.js'))

  const co = (slug, extra = {}) => ({ id: `${slug}/2026-12-01`, company: `${slug} Ltd`, price: 100, values: { bear: 80, base: 120, bull: 150 }, flags: 0, ...extra })
  const tcs = co('tcs', { symbol: 'TCS', sector: 'Information Technology', industry: 'IT - Software', flags: 2 })
  const infy = co('infosys', { symbol: 'INFY', sector: 'Information Technology', industry: 'IT - Software', price: 150 }) // −20% upside
  const maruti = co('maruti', { symbol: 'MARUTI', sector: 'Automobile and Auto Components', industry: 'Passenger Cars', price: 80, flags: 1 }) // +50%
  const up = co('uploaded', { values: null }) // no sector, no fair value
  const rows = [tcs, infy, maruti, up]

  // ---- the book: cleaned as the server keeps it, refused when it breaks a rule ----
  assert.deepEqual(L.cleanBook({ tags: { tcs: [' Core', 'Core', 'IT'], infosys: [] }, lists: { ' Q3 ': ['tcs', 'tcs'] } }),
    { tags: { tcs: ['Core', 'IT'] }, lists: { Q3: ['tcs'] } }, 'trimmed, kept once, empty dropped')
  assert.deepEqual(L.cleanBook({}), { tags: {}, lists: {} })
  for (const bad of [null, [], { tags: [] }, { tags: { 'TCS': ['x'] } }, { tags: { tcs: [''] } }, { tags: { tcs: ['x'.repeat(41)] } },
    { tags: { tcs: Array.from({ length: 21 }, (_, i) => `t${i}`) } }, { lists: { ' ': [] } }, { lists: { L: ['../x'] } }])
    assert.equal(L.cleanBook(bad), null, JSON.stringify(bad))

  // ---- changing it ----
  let b = { tags: {}, lists: {} }
  b = L.retag(b, ['tcs', 'infosys'], ['Core'])
  b = L.retag(b, ['maruti'], ['core', 'Auto']) // a tag in other capitals takes the spelling in use
  assert.deepEqual(b.tags, { tcs: ['Core'], infosys: ['Core'], maruti: ['Core', 'Auto'] })
  assert.deepEqual(L.allTags(b), ['Auto', 'Core'])
  b = L.retag(b, ['infosys'], [], ['Core'])
  assert.ok(!('infosys' in b.tags), 'a company with no tags left is dropped')
  b = L.relist(b, 'Watching for entry', ['maruti', 'infosys'], true)
  b = L.relist(b, 'Watching for entry', ['maruti'], true)
  assert.deepEqual(b.lists['Watching for entry'], ['maruti', 'infosys'])
  assert.deepEqual(L.relist(b, 'Watching for entry', ['maruti'], false).lists['Watching for entry'], ['infosys'])
  assert.deepEqual(L.dropList(b, 'Watching for entry').lists, {})

  // ---- the address ----
  const v = L.readView('?tag=Core&group=sector&c=x')
  assert.deepEqual(v, { tag: 'Core', list: '', index: '', sector: '', industry: '', group: 'sector' })
  assert.equal(L.readView('?group=nonsense').group, 'none')
  assert.equal(L.viewSearch({ ...v, tag: 'Watching for entry' }, '?c=x'), '?c=x&tag=Watching+for+entry&group=sector', 'others kept')
  assert.equal(L.viewSearch({ tag: '', list: '', sector: '', industry: '', group: 'none' }, '?tag=Core'), '')
  assert.deepEqual(L.readView(L.viewSearch({ tag: 'A&B', list: '', sector: 'Oil, Gas', industry: '', group: 'tag' })).sector, 'Oil, Gas', 'round trip')
  // an index, live: ?index=, kept through the address and the one <select> choice
  assert.equal(L.viewSearch({ ...L.readView(''), index: 'Nifty Oil & Gas' }), '?index=Nifty+Oil+%26+Gas')
  assert.equal(L.readView('?index=Nifty%2050').index, 'Nifty 50')
  assert.equal(L.readView(L.viewSearch({ ...L.readView(''), index: 'Nifty Oil & Gas' })).index, 'Nifty Oil & Gas', 'index round trip')
  for (const p of ['tag:Core', 'list:Q3 review', 'index:Nifty 50', '']) assert.equal(L.pickOf(L.pickTo(p)), p, `pick round trip ${p}`)
  assert.deepEqual(L.pickTo('index:Nifty Bank'), { tag: '', list: '', index: 'Nifty Bank' })
  assert.equal(L.pickOf({ tag: '', list: '' }), '', 'a pick without an index')
  // the indices offered are the ones the server reads (backend/indices.py LISTS, TOTAL among them), in its order
  const py = readFileSync(join(root, '../backend/indices.py'), 'utf8')
  const total = py.match(/^TOTAL = "([^"]+)"/m)[1]
  const lists = py.slice(py.indexOf('LISTS = ['), py.indexOf(']\n', py.indexOf('LISTS = [')))
  assert.deepEqual(L.INDICES, [...lists.matchAll(/\((?:"([^"]+)"|TOTAL), "ind_/g)].map(m => m[1] ?? total))

  // ---- filters ----
  const none = { tag: '', list: '', index: '', sector: '', industry: '', group: 'none' }
  const ids = rs => rs.map(r => r.id.split('/')[0])
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, tag: 'Core' })), ['tcs', 'maruti'])
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, list: 'Watching for entry' })), ['infosys', 'maruti'])
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, tag: 'Core', list: 'Watching for entry' })), ['maruti'], 'both apply')
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, sector: 'Information Technology' })), ['tcs', 'infosys'])
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, industry: 'Passenger Cars' })), ['maruti'])
  assert.deepEqual(ids(L.filterRows(rows, null, { ...none, tag: 'Core' })), ids(rows), 'before the book loads, tags do not hide everything')
  assert.deepEqual(ids(L.filterRows([...rows, { ...tcs, id: 'tcs/2026-01-01' }], b, { ...none, tag: 'Core' })), ['tcs', 'maruti', 'tcs'], 'every version of a tagged company')
  // by index: the members reply (NSE symbol -> its indices); a company without an NSE symbol is in none
  const members = { TCS: ['Nifty 50', 'Nifty IT'], INFY: ['Nifty IT'], MARUTI: ['Nifty 50', 'Nifty Auto'] }
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, index: 'Nifty 50' }, members)), ['tcs', 'maruti'])
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, index: 'Nifty IT', list: 'Watching for entry' }, members)), ['infosys'], 'index and list both apply')
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, index: 'Nifty 50' }, null)), ids(rows), 'before the members load, the index does not hide everything')
  assert.deepEqual(ids(L.filterRows(rows, b, { ...none, index: 'Nifty 50' }, {})), [], 'no member known: none')
  assert.deepEqual([...L.inIndex(members, 'Nifty Auto', [co('m', { ticker: 'maruti.ns' }), co('b', { symbol: '532500' }), up])], ['m'], 'a Yahoo .NS ticker counts; a BSE code and no symbol do not')
  assert.deepEqual(L.sectors(rows), [['Automobile and Auto Components', ['Passenger Cars']], ['Information Technology', ['IT - Software']]])
  assert.deepEqual(L.sectors([...rows, co('x', { industry: 'Banks' })]).at(-1), [L.NO_SECTOR, ['Banks']], 'unknown sector last')

  // ---- groups and subtotals ----
  assert.equal(L.median([]), null)
  assert.equal(L.median([3, 1, 2]), 2)
  assert.equal(L.median([4, 1, 3, 2]), 2.5)
  const bySector = L.groupRows(rows, b, 'sector')
  assert.deepEqual(bySector.map(g => [g.name, ids(g.rows)]), [['Automobile and Auto Components', ['maruti']], ['Information Technology', ['tcs', 'infosys']], [L.NO_SECTOR, ['uploaded']]])
  const it = bySector[1]
  assert.ok(Math.abs(it.upside - 0) < 1e-9, 'median of +20% and −20%')
  assert.equal(it.flags, 2)
  assert.equal(it.flagged, 1)
  assert.equal(bySector[2].upside, null, 'no fair value: no upside')
  const byTag = L.groupRows(rows, b, 'tag')
  assert.deepEqual(byTag.map(g => [g.name, ids(g.rows)]), [['Auto', ['maruti']], ['Core', ['tcs', 'maruti']], [L.NO_TAG, ['infosys', 'uploaded']]], 'a company in each of its tags; untagged last')
  assert.ok(Math.abs(byTag[1].upside - 0.35) < 1e-9, 'median of +20% and +50%')
  assert.deepEqual(L.groupRows(rows, b, 'none').map(g => g.rows.length), [4])

  // ---- CSV ----
  assert.equal(csv([['a', 'b,c', 'say "hi"', null, 1.5, NaN], ['=SUM(A1)', '-2', '+x', '@me']]),
    'a,"b,c","say ""hi""",,1.5,\r\n\'=SUM(A1),-2,\'+x,\'@me\r\n', 'quoted; formulas kept as text; negative numbers stay numbers')
  const lines = L.coverageCsv(byTag, b, 'tag').trim().split('\r\n')
  assert.equal(lines[0].split(',')[0], 'Tag')
  assert.equal(lines.length, 1 + 5, 'one line per company per group, as shown')
  assert.equal(lines[2], 'Core,tcs Ltd,TCS,Information Technology,IT - Software,Core,,100,80,120,150,20,2,,')
  assert.equal(lines[3].split(',').slice(0, 7).join(','), 'Core,maruti Ltd,MARUTI,Automobile and Auto Components,Passenger Cars,Core; Auto,Watching for entry')
  assert.ok(!L.coverageCsv(L.groupRows(rows, b, 'none'), b, 'none').startsWith('Tag'), 'no group column when not grouped')
  console.log('OK: tags and lists cleaned and changed; Coverage filters, groups, subtotals, the address and the CSV')
} finally {
  rmSync(out, { recursive: true, force: true })
}
