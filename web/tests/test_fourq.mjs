// Summary's four questions (fourq.ts): the rule-of-thumb cut-offs and the marks they give, on made-up numbers.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const root = fileURLToPath(new URL('..', import.meta.url))
const out = mkdtempSync(join(root, 'node_modules', '.test-fourq-'))
try {
  const built = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), join(root, 'src/fourq.ts'),
    '--target', 'ES2020', '--module', 'commonjs', '--skipLibCheck', '--outDir', out], { encoding: 'utf8' })
  assert.equal(built.status, 0, built.stdout + built.stderr)
  const { RULES, level, combine, priceAnswer, companyHealth, lenderHealth, insurerHealth, riskAnswer, changeAnswer } = createRequire(import.meta.url)(join(out, 'fourq.js'))

  // the cut-offs agree with the backend's forensic rules where those exist
  assert.deepEqual([RULES.netDebtEbitda, RULES.gnpa, RULES.cet1, RULES.crar, RULES.solvency, RULES.combined],
    [[2, 3.5], [0.03, 0.06], [0.11, 0.09], [0.165, 0.15], [1.7, 1.5], [1.05, 1.10]])
  // edges: the cut-off itself is the better side
  assert.equal(level(2, RULES.netDebtEbitda, true), 'green')
  assert.equal(level(2.01, RULES.netDebtEbitda, true), 'amber')
  assert.equal(level(3.51, RULES.netDebtEbitda, true), 'red')
  assert.equal(level(0.15, RULES.returns), 'green')
  assert.equal(level(0.1, RULES.returns), 'amber')
  assert.equal(level(0.099, RULES.returns), 'red')
  assert.equal(combine(['green', 'green', 'none']), 'green')
  assert.equal(combine(['green', 'red', 'green']), 'amber', 'one red among greens is mixed')
  assert.equal(combine(['red', 'red', 'green']), 'red')
  assert.equal(combine(['red', 'none', 'none']), 'none', 'one known measure is not enough')

  // 1. price against base, inside or outside bear–bull
  const v = { bear: 600, base: 740, bull: 900 }
  assert.equal(priceAnswer(388, v).mark, 'green'); assert.equal(priceAnswer(388, v).word, 'Below range')
  assert.equal(priceAnswer(700, v).word, 'Below')
  assert.equal(priceAnswer(800, v).mark, 'amber')
  assert.equal(priceAnswer(950, v).mark, 'red')
  assert.equal(priceAnswer(950, { ...v, base: -5 }).mark, 'none')
  assert.equal(priceAnswer(null, v).mark, 'none')
  assert.match(priceAnswer(388, v).text, /below the whole estimate range \(Rs 600 to Rs 900\); the base estimate, Rs 740, is 91% above it/)

  // 2. health: a company, a bank, an NBFC (CRAR), an insurer; missing figures said
  const strong = companyHealth({ ndEbitda: -1.2, fcf: [1, 2, 3, 4, 5], roce: 0.35, year: 'FY2026' })
  assert.equal(strong.mark, 'green'); assert.match(strong.text, /^No net debt .*5 of the last 5 years.*35\.0% return on capital \(RoCE\) in FY26\.$/)
  assert.equal(companyHealth({ ndEbitda: 3, fcf: [1, -2, 3, 4, 5], roce: 0.2, year: 'FY2026' }).mark, 'amber')
  assert.equal(companyHealth({ ndEbitda: 5, fcf: [-1, -2, 3, -4, 5], roce: 0.05, year: 'FY2026' }).mark, 'red')
  const thin = companyHealth({ ndEbitda: null, fcf: [1], roce: 0.2, year: 'FY2026' })
  assert.equal(thin.mark, 'none'); assert.match(thin.text, /not available/)
  assert.equal(lenderHealth({ gnpa: 0.012, cet1: 0.17, crar: null, roa: 0.018, year: 'FY2026' }).mark, 'green')
  assert.equal(lenderHealth({ gnpa: 0.07, cet1: null, crar: 0.14, roa: 0.003, year: 'FY2026' }).mark, 'red')
  assert.match(lenderHealth({ gnpa: 0.02, cet1: null, crar: 0.2, roa: 0.02, year: 'FY2026' }).text, /capital \(CRAR\) at 20\.0%/)
  assert.equal(insurerHealth({ solvency: 1.9, combined: 1.2, roe: 0.16, life: false, year: 'FY2026' }).mark, 'amber')
  assert.doesNotMatch(insurerHealth({ solvency: 1.9, combined: null, roe: 0.16, life: true, year: 'FY2026' }).text, /combined/, 'a life insurer has no combined ratio')

  // 3. red flags: worst severity sets the mark; top two named; pledge when known
  const f = (key, severity, value = null) => ({ key, title: key, severity, value })
  const r = riskAnswer([f('cash', 'high'), f('debt', 'medium'), f('dio', 'low'), f('pledge', 'medium', 0.25)])
  assert.equal(r.mark, 'red'); assert.match(r.text, /^4 red flags \(1 high, 2 medium and 1 low\): cash and debt\. Promoters have pledged 25\.0%/)
  assert.equal(riskAnswer([f('dio', 'low'), f('pledge', 'not_checked')]).mark, 'green')
  assert.match(riskAnswer([f('a', 'ok'), f('b', 'not_checked')]).text, /No red flags in the 1 check that/)
  assert.equal(riskAnswer([]).mark, 'none')

  // 4. what changed: unreviewed annual results first, then the quarter's status, then nothing new
  assert.equal(changeAnswer({ annual: { year: 'FY2026', label: 'Revenue', err: -0.05 }, latest: 'Q4 FY26', saved: '1 May' }).mark, 'amber')
  assert.equal(changeAnswer({ annual: { year: 'FY2026', label: 'Revenue', err: -0.15 }, latest: 'Q4 FY26', saved: null }).word, 'Well behind')
  assert.equal(changeAnswer({ annual: { year: 'FY2026', label: 'Revenue', err: 0.01 }, latest: 'Q4 FY26', saved: null }).mark, 'green')
  const q = (status, gaps) => changeAnswer({ quarter: { name: 'H1 FY27', status, gaps }, latest: 'Q2 FY27', saved: null })
  assert.equal(q('in_line', [['revenue', 0.01]]).mark, 'green')
  assert.equal(q('behind', [['revenue', -0.079], ['profit (PAT)', 0.43]]).mark, 'amber')
  assert.equal(q('behind', [['revenue', 0.2], ['profit (PAT)', -0.217]]).mark, 'red')
  assert.match(q('behind', [['revenue', 0.2], ['profit (PAT)', -0.217]]).text, /revenue 20\.0% ahead and profit \(PAT\) 21\.7% behind/)
  const none = changeAnswer({ latest: 'Q2 FY27', saved: '5 Dec' })
  assert.equal(none.mark, 'none'); assert.match(none.text, /saved 5 Dec\); latest filed: Q2 FY27/)

  // neutral words only: never advice
  const all = [priceAnswer(388, v), priceAnswer(950, v), strong, r, none].map(a => `${a.word} ${a.text}`).join(' ')
  assert.doesNotMatch(all, /\b(buy|sell|hold|should|recommend)/i)
  console.log('OK: four questions: cut-offs, marks and words')
} finally {
  rmSync(out, { recursive: true, force: true })
}
