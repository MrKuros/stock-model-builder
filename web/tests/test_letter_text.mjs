// A rating letter's page laid out like pdftotext -layout (web/src/letter-text.ts), from pdf.js-style text items.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import ts from 'typescript'
const out = mkdtempSync(join(tmpdir(), 'stock-letter-text-'))
try {
  const source = readFileSync(new URL('../src/letter-text.ts', import.meta.url), 'utf8')
  writeFileSync(join(out, 'letter-text.cjs'), ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText)
  const { layoutPage } = createRequire(import.meta.url)(join(out, 'letter-text.cjs'))
  // 10 pt type, 5 pt a glyph: one character is 4 pt (0.8 of a glyph), so x = 40 + 4n starts at column n
  const at = (str, x, y) => ({ str, transform: [10, 0, 0, 10, x, y], width: str.length * 5 })
  const page = layoutPage([
    at('Current Rating', 200, 700), at('Instrument', 40, 700), at('Previous Rating', 120, 700),
    at('Long Term Bank', 40, 680), at('IVR A/ Stable', 120, 680.6), at('IVR A/RWNI', 200, 680),
    at('Facilities', 40, 670),
    at('We request you to take this on record.', 40, 600), at(' ', 300, 600), at('\u0007', 310, 600),
  ])
  assert.deepEqual(page.split('\n'), [
    'Instrument          Previous Rating     Current Rating',
    'Long Term Bank      IVR A/ Stable       IVR A/RWNI',
    'Facilities',
    '',
    'We request you to take this on record.',
  ], 'top to bottom, each word at its column, a blank line over a wide gap, blank items dropped')
  assert.equal(layoutPage([at('CRISIL', 40, 700), at('AA+/Stable', 40 + 6 * 5 + 3, 700)]), 'CRISIL AA+/Stable', 'a word space is one space, not a column')
  assert.equal(layoutPage([at('Upgra', 40, 700), at('ded', 40 + 5 * 5, 700)]), 'Upgraded', 'touching pieces of one word join')
  assert.equal(layoutPage([]), '')
  console.log('OK: rating letters laid out like pdftotext: columns in place, lines in order, gaps kept')
} finally { rmSync(out, { recursive: true, force: true }) }
