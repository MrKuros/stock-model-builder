"""Full shared-workstation browser verification, using only disposable data.

.venv/bin/python -u -m tests.test_hosted_workstation
DEMO_PUBLIC_URL=https://... .venv/bin/python -u -m tests.test_hosted_workstation

Requires npm, Chromium and chromedriver. The offline test builds the hosted
frontend, mounts it on the isolated stateless API with SPA fallback, and uses a
fresh browser profile. The public mode sends only a synthetic financials file.
"""
import base64
from datetime import datetime, timedelta
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import openpyxl

from tests.test_browser import Browser, ROOT, check_top_pages, free_port, wait_for
from tests.test_model import fake_export, _bankify

# Every company page, read from route.ts's Page type, so a new page is checked here without editing this list
PAGES = tuple('statements/profit-and-loss' if p == 'statements' else p for p in re.findall(
    r"'([a-z-]+)'", re.search(r"export type Page =(.*?)\n(?!\s*\|)", (ROOT / 'web/src/route.ts').read_text(), re.S).group(1)))


def api(browser, path, body=None):
    """Exercise the frontend's fetch transport, including its local library adapter."""
    return browser.command('POST', '/execute/async', {'script': '''
      const [path, body, done] = arguments;
      const init = body == null ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
      fetch(path,init).then(async r => done({status:r.status,body:await r.json()}))
        .catch(e => done({error:e.message}));
    ''', 'args': [path, body]})


def open_page(browser, url, slug, page):
    target = f'/c/{slug}/{page}'
    # Real navigation inside the app preserves the open model and tests its links.
    selector = f'.rail-nav a[href="{target}"]'
    if browser.script('const e=document.querySelector(arguments[0]); return !!e && e.getClientRects().length > 0', selector):
        browser.click(selector)
    else:
        browser.script("history.pushState({},'',arguments[0]);dispatchEvent(new Event('app:navigate'))", target)
    wait_for(page + ' page', lambda: browser.script(
        "return location.pathname === arguments[0] && !!document.querySelector('#page-h')?.textContent", target))
    alerts = browser.script("return [...document.querySelectorAll('[role=alert]')].map(e=>e.innerText).filter(Boolean)")
    assert not alerts, (page, alerts)


def current(browser, slug):
    listing = api(browser, '/api/models')
    assert listing.get('status') == 200, listing
    rows = [r for r in listing['body'] if r['id'].split('/')[0] == slug]
    if not rows:
        return None
    opened = api(browser, '/api/models/' + rows[0]['id'])
    assert opened.get('status') == 200, opened
    return opened['body']['doc']


def text_pdf(path):
    stream = (b'BT /F1 11 Tf 40 700 Td (Management expects revenue growth and capex expansion.) Tj '
              b'0 -16 Td (FY2025 consolidated revenue at least Rs 1000 crore.) Tj ET')
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    data = bytearray(b'%PDF-1.4\n'); offsets = [0]
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data)); data.extend(str(n).encode() + b' 0 obj\n' + obj + b'\nendobj\n')
    start = len(data)
    data.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]: data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode())
    path.write_bytes(data)


def check_notebook_and_documents(browser, url, slug, report, public=False):
    open_page(browser, url, slug, 'note')
    notes = 'Analyst test: monitor working capital, capex execution and forecast margins.'
    browser.keys('#analyst-note', notes)
    browser.click_text('Save research notes')
    wait_for('manual research notes saved', lambda: (current(browser, slug) or {}).get('notes', {}).get('user:research', {}).get('text') == notes)
    browser.navigate(f'{url}/c/{slug}/note')
    wait_for('manual research notes restored after deep reload', lambda: browser.script('return document.querySelector("#analyst-note")?.value === arguments[0]', notes))
    # with nothing attached, the floating panel offers the attach control itself rather than a link away
    browser.click('.ask-fab')
    wait_for('attach from the empty Ask panel', lambda: browser.script("return !document.querySelector('.ask-dock').hidden && !!document.querySelector('.ask-dock input[type=file][accept=\".pdf,application/pdf\"]')"))
    browser.click('.ask-x')
    open_page(browser, url, slug, 'documents')
    browser.keys('.attach input[type=file][accept=".pdf,application/pdf"]', str(report))
    wait_for('PDF browser extraction and attachment', lambda: browser.script('return document.body.innerText.includes("Attached management.pdf (1 pages)")'), seconds=40)
    wait_for('PDF reference saved with model', lambda: len((current(browser, slug) or {}).get('reports', [])) == 1)
    # Ask the filings floats over every company page: not a sidebar tab, and Documents opens it rather than embedding a box.
    assert not browser.script("return [...document.querySelectorAll('.rail-nav a')].some(a => a.textContent.includes('Ask the filings'))"), 'not a sidebar tab'
    assert not browser.script("return !!document.querySelector('main .ask-form')"), 'no second search box on Documents'
    browser.script("[...document.querySelectorAll('main .p-head button')].find(b => b.textContent.includes('Ask the filings')).click()")
    wait_for('floating panel opened from Documents', lambda: browser.script("return !document.querySelector('.ask-dock').hidden && document.activeElement === document.querySelector('.ask-dock input[type=text]')"))
    browser.keys('.ask-dock input[type=text]', '\ue00c')  # Esc
    wait_for('Esc closes the panel', lambda: browser.script("return document.querySelector('.ask-dock').hidden && document.activeElement === document.querySelector('.ask-fab')"))
    open_page(browser, url, slug, 'valuation')
    # A labelled research control, not a chat bubble; the A key opens it (never while typing in a box).
    assert browser.script("const b = document.querySelector('.ask-fab'); return b.innerText.includes('Ask') && b.getAttribute('aria-keyshortcuts') === 'A'")
    browser.keys('body', 'a')
    wait_for('A key opens the panel', lambda: browser.script("return !document.querySelector('.ask-dock').hidden"))
    browser.keys('.ask-dock input[type=text]', 'revenue growth')
    assert browser.script("return document.querySelector('.ask-dock input[type=text]').value === 'revenue growth'"), 'A types inside the box'
    browser.script("[...document.querySelectorAll('.ask-dock button')].find(b => ['Search pages', 'Keyword search only'].includes(b.textContent.trim())).click()")
    wait_for('search from the floating panel on another page', lambda: browser.script('return document.querySelector(".ask-dock .ask-hits")?.innerText.includes("revenue growth")'))
    assert browser.script("return location.pathname.endsWith('/valuation')"), 'asking never leaves the page'
    if not public:  # the offline AI service (fake_groq) answers; rules check the quote against the page sent
        browser.script("[...document.querySelectorAll('.ask-dock button')].find(b => b.textContent.trim() === 'Ask').click()")
        wait_for('AI answer with a citation in the panel', lambda: browser.script(
            "const c = document.querySelector('.ask-dock .ask-card'); return !!c && c.textContent.includes('Answered from the filings') && c.textContent.includes('rule checks passed') && !!c.querySelector('.ask-cites button.link')"), seconds=30)
        browser.click('.ask-dock .ask-cites button.link')
        wait_for('cited page opens from browser storage, quote marked', lambda: browser.script('return !!document.querySelector("dialog[open] pre.page-text mark")?.innerText.toLowerCase().includes("revenue growth")'))
        browser.click('dialog[open] .sheet-h button')
        wait_for('answer kept in this browser', lambda: api(browser, f'/api/answers/{slug}').get('body', {}).get('answers', [{}])[0].get('status') == 'answered')
    browser.navigate(f'{url}/c/{slug}/ask')
    wait_for('keyword search after deep reload', lambda: browser.script('return !!document.querySelector(".ask-form input[type=text]")'))
    browser.keys('.ask-form input[type=text]', 'revenue growth')
    browser.script("[...document.querySelectorAll('.ask-form button')].find(b => ['Search pages', 'Keyword search only'].includes(b.textContent.trim())).click()")
    wait_for('original PDF source hit', lambda: browser.script('return document.querySelector(".ask-hits")?.innerText.includes("revenue growth")'))
    # the model's statements rank beside the PDF; open the PDF's own hit
    browser.script("[...document.querySelectorAll('.ask-hits li')].find(li => !li.innerText.includes('financial statements')).querySelector('button.link').click()")
    wait_for('PDF original page text', lambda: browser.script('return document.querySelector("pre.page-text")?.innerText.includes("capex expansion")'))
    browser.click('dialog[open] .sheet-h button')
    # Search filings: every company's documents in this browser, ranked here; the answer across companies by the same service
    browser.navigate(f'{url}/search')
    browser.keys('.srch-page input[type=search]', 'capex expansion')
    browser.click('.srch-page button[type=submit]')
    wait_for('hits grouped by company, words marked', lambda: browser.script(
        'const c = document.querySelector(".srch-co"); return !!c && [...c.querySelectorAll("mark")].some(m => m.innerText.toLowerCase() === "capex")'))
    browser.click('.srch-hits button.link')
    wait_for('the found page opens from browser storage', lambda: browser.script('return document.querySelector("pre.page-text")?.innerText.includes("capex expansion")'))
    browser.click('dialog[open] .sheet-h button')
    if not public:
        browser.click_text('Answer across companies')
        wait_for('answer across companies, each citation naming its company', lambda: browser.script(
            "const c = document.querySelector('.srch-page .ask-card'); return !!c && c.textContent.includes('rule checks passed') && c.querySelector('.ask-cites button.link')?.innerText.includes(' · ')"), seconds=30)
    print('OK: manual notebook save/reload; browser PDF worker → extraction → durable reference → keyword search → AI answer (offline service) with a checked citation → original page; Search filings across the browser library')


def fake_groq(messages, *args, **kwargs):
    """The AI service's reply for the offline run (pdf_ai.chat swapped in the test server): an answer quoting the first
    full line of the first page it was sent, as ai.ask_prompt asks."""
    import re
    doc, page, text = re.search(r"=== (D\d+) \(.*?\) PAGE (\d+) ===\n(.*?)\n\n(?:===|Answer from)", messages[-1]['content'], re.S).groups()
    line = next(x.strip() for x in text.splitlines() if len(x.split()) >= 5)
    return json.dumps({'answer': f'The filing says: {line}', 'complete': True, 'driver': None,
                       'citations': [{'doc': doc, 'page': int(page), 'quote': line}]})


def fake_yahoo(path, params):
    """Yahoo's chart and search answers for the offline run (yahoo._get swapped in the test server): 300 days."""
    if 'recommendationsbysymbol' in path:
        return {'finance': {'result': [{'recommendedSymbols': [{'symbol': 'PEERONE.NS'}]}]}}
    if 'timeseries' in path:  # four reported years, Rs crore x 1e7 = rupees as Yahoo gives them
        base = {'TotalRevenue': 2000, 'OperatingIncome': 300, 'ReconciledDepreciation': 60, 'InterestExpense': 10, 'PretaxIncome': 320,
                'TaxProvision': 80, 'NetIncomeCommonStockholders': 240, 'CommonStockEquity': 1500, 'TotalDebt': 200,
                'LongTermCapitalLeaseObligation': 20, 'CashAndCashEquivalents': 100, 'OtherShortTermInvestments': 50,
                'TotalAssets': 2500, 'OperatingCashFlow': 280, 'OrdinarySharesNumber': 10,
                'NetPPE': 900, 'CommonStock': 10, 'AccountsReceivable': 300, 'Inventory': 200, 'CashDividendsPaid': -60}  # statements()
        return {'timeseries': {'result': [{'meta': {'type': ['annual' + k]}, 'annual' + k: [
            {'asOfDate': f'{2023 + y}-03-31', 'reportedValue': {'raw': v * 1.1 ** y * 1e7}} for y in range(4)]} for k, v in base.items()]}}
    if path.endswith('/search'):
        return {'quotes': [{'symbol': 'TESTIND.NS', 'longname': 'Test Industries Limited', 'quoteType': 'EQUITY', 'industry': 'Testing'}]}
    nifty = path.endswith('%5ENSEI')
    ts = [1700000000 + 86400 * i for i in range(300)]
    close = [(20000.0 if nifty else 1000.0) * (1 + 0.01 * math.sin(i / 7) + 0.0005 * i) for i in range(300)]
    sym = path.rsplit('/', 1)[-1].replace('%5E', '^')
    return {'chart': {'result': [{'meta': {'symbol': sym, 'longName': 'Test Industries Limited' if sym == 'TESTIND.NS' else sym.split('.')[0].title() + ' Ltd', 'currency': 'INR', 'gmtoffset': 19800,
        'regularMarketPrice': 1234.5, 'fiftyTwoWeekLow': 1001.0, 'fiftyTwoWeekHigh': 1300.0, 'regularMarketTime': ts[-1]},
        'timestamp': ts, 'indicators': {'quote': [{'close': close}], 'adjclose': [{'adjclose': close}]}}]}}


def check_deals(browser, url, slug, public=False):
    """Deals: comps valuation on Peers, precedents pasted from a spreadsheet, the football field and the exit check."""
    wait_for('comps valuation', lambda: browser.script("return document.querySelector('#comps-value')?.innerText.includes('Implied value')"))
    open_page(browser, url, slug, 'precedents')
    browser.script("document.querySelector('details.fold summary').click()")
    browser.keys('textarea.paste', 'Deal, Date, EV, Stake, Revenue, EBITDA, Premium, Source\nAlpha / Beta, 2025-01, 5000, 51%, 2500, 500, 25%, press release\nGamma / Delta, 2024-06, 3000, 100, 2000, 400, , filing')
    browser.click_text('Add these deals')
    wait_for('precedent multiples and implied value', lambda: browser.script("return document.querySelector('#prec-v-h') && document.body.innerText.includes('EV/EBITDA') && document.querySelectorAll('.deal-edit tbody tr').length === 2"))
    saved = wait_for('deals saved', lambda: ((current(browser, slug) or {}).get('deals') or {}).get('precedents'))
    assert [round(d['stake'], 2) if d['stake'] else d['stake'] for d in saved] == [0.51, 1.0] and saved[0]['premium'] == 0.25, saved
    open_page(browser, url, slug, 'football')
    wait_for('market feed box', lambda: browser.script("return !!document.querySelector('#feed-sym')"))
    # prices, CMP and the 52-week range from the market feed (a fake Yahoo offline; the real one in public mode)
    browser.script("const i = document.querySelector('#feed-sym'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(i, arguments[0]); i.dispatchEvent(new Event('input', {bubbles: true}))", 'RELIANCE.NS' if public else 'TESTIND.NS')
    browser.click_text('Fetch prices')
    fed = wait_for('market feed saved', lambda: (lambda d: d if ((d.get('deals') or {}).get('prices') or {}).get('close') else None)(current(browser, slug) or {}), seconds=40)
    m = fed['deals']['market']
    assert m['symbol'].endswith('.NS') and 0 < m['low52'] <= m['high52'] and fed['valuation']['price'] > 0, m
    assert len(fed['deals']['prices']['close']) >= 200 and sum(x is not None for x in fed['deals']['prices']['index']) >= 200
    if not public:
        assert (m['low52'], m['high52'], fed['valuation']['price']) == (1001.0, 1300.0, 1234.5), (m, fed['valuation'])
    wait_for('52-week bar from the feed', lambda: browser.script("return [...document.querySelectorAll('.deal-table th')].some(t => t.textContent === '52-week range')"))
    wait_for('football field bars', lambda: browser.script("return document.querySelectorAll('.pa-row:not(.ghost) .pa-band').length >= 3"))
    open_page(browser, url, slug, 'valuation')
    wait_for('exit multiple cross-check', lambda: browser.script("return document.querySelector('#exit-check')?.innerText.includes('Perpetuity TV implies')"))
    open_page(browser, url, slug, 'lbo')
    wait_for('LBO returns', lambda: browser.script("return /IRR is \\d/.test(document.querySelector('.p-head')?.innerText || '') && !!document.querySelector('#lbo-sch-h')"))
    browser.click_text('Add a tranche')
    wait_for('a third tranche saved', lambda: len((((current(browser, slug) or {}).get('deals') or {}).get('lbo') or {}).get('tranches') or []) == 3)
    wait_for('IRR recalculated with the new tranche', lambda: browser.script("return [...document.querySelectorAll('#lbo-debt-h ~ .table-wrap tbody tr')].length === 3 && document.body.innerText.includes('PIK interest')"))
    open_page(browser, url, slug, 'merger')
    wait_for('merger target list', lambda: browser.script("return [...document.querySelectorAll('#mg-pick option')].some(o => o.textContent.includes('Comparison Industries'))"))
    browser.script("const s = document.querySelector('#mg-pick'); s.value = [...s.options].find(o => o.textContent.includes('Comparison Industries')).value; s.dispatchEvent(new Event('change', {bubbles: true}))")
    browser.click_text('Choose target')
    wait_for('accretion / dilution', lambda: browser.script("return /(accretive|dilutive) to year-one EPS/.test(document.querySelector('.p-head')?.innerText || '') && !!document.querySelector('#mg-eps-h')"))
    wait_for('merger target saved', lambda: ((((current(browser, slug) or {}).get('deals') or {}).get('merger') or {}).get('target') or {}).get('name') == 'Comparison Industries Ltd')
    # a target by ticker: Yahoo's last reported year held flat (run-rate), said so on the page
    browser.script("const i = document.querySelector('#mg-ticker'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(i, arguments[0]); i.dispatchEvent(new Event('input', {bubbles: true}))", 'BERGEPAINT' if public else 'PEERONE')
    browser.click_text('Use this ticker')
    tgt = wait_for('ticker target saved', lambda: (lambda t: t if (t.get('basis') or '').startswith('Yahoo') else None)(((((current(browser, slug) or {}).get('deals') or {}).get('merger') or {}).get('target') or {})), seconds=40)
    assert len(set(tgt['pat'])) == 1 and tgt['price'] > 0 and tgt['shares'] > 0, tgt
    wait_for('accretion on the ticker target', lambda: browser.script("return /(accretive|dilutive) to year-one EPS/.test(document.querySelector('.p-head')?.innerText || '') && /held flat/.test(document.body.innerText)"))
    if not public:  # typing a name lists matches (fake Yahoo search); picking one sets the target without the button
        browser.keys('#mg-ticker', 'test')
        wait_for('ticker matches listed', lambda: browser.script("return document.querySelectorAll('.tk-list [role=option]').length > 0"))
        browser.script("document.querySelector('.tk-list [role=option]').dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
        wait_for('picked target saved', lambda: ((((current(browser, slug) or {}).get('deals') or {}).get('merger') or {}).get('target') or {}).get('name') == 'Test Industries Limited')
    open_page(browser, url, slug, 'sotp')
    browser.click_text('Add a part')
    browser.keys('input[aria-label="Part 1 name"]', 'Core business')
    browser.keys('input[aria-label="Core business EBITDA"]', '400\ue004')
    browser.keys('input[aria-label="Core business multiple"]', '10\ue007')
    wait_for('sum of the parts value', lambda: browser.script("return /add up to Rs/.test(document.querySelector('.p-head')?.innerText || '')"))
    open_page(browser, url, slug, 'quality')
    wait_for('credit and quality', lambda: browser.script("return !!document.querySelector('#q-credit-h') && /Piotroski/.test(document.body.innerText)"))
    open_page(browser, url, slug, 'qoe')
    wait_for('quality of earnings', lambda: browser.script("return /Normalised EBITDA Rs/.test(document.querySelector('.p-head')?.innerText || '')"))
    # market risk from pasted daily prices; its beta goes into the WACC
    import random
    rng, price, nifty, day, lines = random.Random(5), 1000.0, 20000.0, datetime(2024, 1, 1), []
    for _ in range(260):
        m = rng.gauss(0.0004, 0.01)
        nifty *= 1 + m
        price *= 1 + 1.3 * m + rng.gauss(0, 0.005)
        lines.append(f"{day:%Y-%m-%d},{price:.2f},{nifty:.2f}")
        day += timedelta(days=1)
    open_page(browser, url, slug, 'market')
    # the paste box's own fold, once Market risk has drawn (not a fold left over from the page before)
    wait_for('market risk page', lambda: browser.script("return !!document.querySelector('#rk-in-h') && !!document.querySelector('textarea.paste')"))
    browser.script("document.querySelector('textarea.paste').closest('details').open = true")
    browser.script("const t = document.querySelector('textarea.paste'); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(t, arguments[0]); t.dispatchEvent(new Event('input', {bubbles: true}))", 'Date,Close,Nifty\n' + '\n'.join(lines))
    browser.click_text('Use these prices')
    last = (day - timedelta(days=1)).strftime('%Y-%m-%d')  # the pasted prices' last day: not the fetched ones' result
    wait_for('market risk', lambda: browser.script("return new RegExp('to ' + arguments[0] + ': volatility .* a year, beta 1\\\\.\\\\d').test(document.querySelector('.p-head')?.innerText || '')", last))
    # the price chart: the pasted closes, the rebased Nifty and the fair values, a period switch when there is more than a year
    chart = wait_for('price chart', lambda: browser.script("const s = document.querySelector('.pchart svg[role=img]'); return s && s.querySelector('path.px') && s.querySelector('path.nifty') ? s.getAttribute('aria-label') : null"))
    assert chart.startswith('Share price ') and ' Base Rs ' in chart and 'Nifty' in chart, chart
    # technical indicators from the same prices, each with its plain sentence; the 50-day average on the chart when asked
    tech = wait_for('technical indicators', lambda: browser.script("return document.querySelector('#rk-t-h')?.parentElement.innerText || null"))
    assert 'RSI, 14 days' in tech and '200-day moving average' in tech and 'not advice to buy or sell' in tech, tech
    browser.script("[...document.querySelectorAll('.pchart-avg button')].find(b => /^50-day/.test(b.textContent)).click()")
    wait_for('50-day average line', lambda: browser.script("return !!document.querySelector('.pchart svg path.ma50')"))
    # returns against the Nifty from ten years of (fake) prices; delivery on the hosted site: NSE's published file, or
    # (offline here) a note pointing to the app on your computer and NSE's quote page, never an error
    wait_for('returns against the Nifty', lambda: browser.script("return /52-week high/.test(document.querySelector('#rk-r-h')?.parentElement.innerText || '')"))
    if not public:
        note = wait_for('delivery note', lambda: browser.script("const r = [...document.querySelectorAll('#rk-r-h ~ * tr')].find(t => /^Delivery \\(NSE\\)/.test(t.innerText)); return r && /app on your computer/.test(r.innerText) && r.querySelector('a[href*=\"get-quotes/equity?symbol=TESTIND\"]') ? r.innerText : null"))
        assert 'Delivery' in note, note
    browser.script("[...document.querySelectorAll('button')].find(b => /^Use beta/.test(b.textContent)).click()")
    wait_for('beta used in the WACC', lambda: 1.1 < ((current(browser, slug) or {}).get('valuation') or {}).get('beta', 1.0) < 1.5)
    open_page(browser, url, slug, 'montecarlo')
    # runs by itself on open, at the default spreads
    wait_for('fair value distribution', lambda: browser.script("return /half the draws fall between Rs/.test(document.querySelector('.p-head')?.innerText || '') && document.querySelectorAll('svg.mc-hist rect').length > 10 && /LBO IRR/.test(document.body.innerText)"), seconds=60)
    open_page(browser, url, slug, 'tearsheet')
    wait_for('tear sheet', lambda: browser.script("return !!document.querySelector('.tear-page') && /Football field/i.test(document.querySelector('.tear-page').innerText) && /LBO/i.test(document.querySelector('.tear-page').innerText)"))
    print('OK: deals — comps valuation, precedents, football field, exit check, LBO, merger, sum of the parts, credit & quality, quality of earnings, market risk, Monte Carlo, tear sheet')


def finish_company_import(browser):
    """Automatically read workbook figures need one Create action, not a blanket approval."""
    stage = wait_for('import summary or saved company', lambda: browser.script(
        "return location.pathname.endsWith('/summary') ? 'done' : document.querySelector('#review-h') ? 'review' : null"), seconds=60)
    if stage == 'review':
        assert not browser.script("return !!document.querySelector('#review-confirm')"), 'Do not require a blanket all-fields approval'
        if not browser.script("return !!document.querySelector('[name=\"reporting-basis\"]:checked')"):
            company = browser.script("return document.querySelector('#company-name')?.value || ''")
            basis = 'standalone' if 'bank' in company.lower() or 'nbfc' in company.lower() else 'consolidated'
            browser.click(f'input[name="reporting-basis"][value="{basis}"]')
        wait_for('Create company enabled', lambda: browser.script("return [...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Create company' && !b.disabled)"))
        browser.click_text('Create company')


def main():
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    driver = shutil.which('chromedriver')
    if not chromium or not driver:
        raise SystemExit('Install Chromium and chromedriver first.')
    public = os.environ.get('DEMO_PUBLIC_URL', '').rstrip('/')
    with tempfile.TemporaryDirectory(prefix='hosted-workstation-') as folder:
        temp = Path(folder)
        downloads = temp / 'downloads'; downloads.mkdir()
        static = temp / 'site'
        source = temp / 'financials.xlsx'; fake_export(source)
        report = temp / 'management.pdf'; text_pdf(report)
        bank = temp / 'bank.xlsx'; fake_export(bank); _bankify(bank)
        workbook = openpyxl.load_workbook(bank); workbook['Data Sheet']['B1'] = 'Test Bank Ltd'; workbook.save(bank); workbook.close()
        # The same bank's newer export (FY2024-26): updating keeps FY2016-23 from the saved company
        newer = temp / 'bank-newer.xlsx'; fake_export(newer, years=3, quarters=False); _bankify(newer)
        workbook = openpyxl.load_workbook(newer); workbook['Data Sheet']['B1'] = 'Test Bank Ltd'
        for row in workbook['Data Sheet'].iter_rows():
            if row[0].value == 'Report Date':
                for i, cell in enumerate(row[1:4]): cell.value = datetime(2024 + i, 3, 31)
        workbook.save(newer); workbook.close()
        private = temp / 'private-library'; private.mkdir()
        (private / 'sentinel.txt').write_text('Never read or mutate the personal library')
        app_port, driver_port = free_port(), free_port()
        url = public or f'http://127.0.0.1:{app_port}'
        if not public:
            env = {**os.environ, 'VITE_DEMO_API_URL': '', 'VITE_DEMO': '1'}
            env.pop('VERCEL', None)
            subprocess.run(['npm', 'exec', '--', 'vite', 'build', '--mode', 'demo', '--outDir', str(static)],
                           cwd=ROOT / 'web', env=env, check=True)
        processes = []
        browser = Browser(driver_port)
        with (temp / 'api.log').open('w+') as log, (temp / 'driver.log').open('w+') as driver_log:
            try:
                if not public:
                    # offline: NSE's published bhavcopy isn't reachable, so delivery degrades to its note (the hosted
                    # site never reads NSE's site data: SITE_API False, as demo_server sets it)
                    code = ("import sys; from pathlib import Path; from backend import server, demo_server, yahoo, sources; import uvicorn; from tests import test_hosted_workstation as t; "
                            "from tests.test_browser import offline; offline(); "
                            "server.MODELS=Path(sys.argv[2]); yahoo._get=t.fake_yahoo; from backend import pdf_ai; pdf_ai.chat=t.fake_groq; "
                            "sources.SITE_API=False; server._bhav_delivery=lambda *a, **k: None; from backend import feeds; feeds._get=lambda *a: ([], None); "
                            "demo_server.app.mount('/',server.AppPages(directory=sys.argv[1],html=True),name='web'); "
                            "uvicorn.run(demo_server.app,host='127.0.0.1',port=int(sys.argv[3]))")
                    processes.append(subprocess.Popen([sys.executable, '-u', '-c', code, str(static), str(private), str(app_port)],
                        cwd=ROOT, env={**{k: v for k, v in os.environ.items() if k != 'LLM_CMD'}, 'AUTO_CHECKS': '0', 'GROQ_API_KEY': 'offline-fake'},
                        stdout=log, stderr=subprocess.STDOUT))
                processes.append(subprocess.Popen([driver, f'--port={driver_port}', '--allowed-ips=127.0.0.1'],
                                                  stdout=driver_log, stderr=subprocess.STDOUT))
                wait_for('chromedriver', lambda: browser.request('GET', '/status'))
                def ready():
                    with browser.http.open(url + '/api/health', timeout=5) as response:
                        return response.status == 200
                wait_for('stateless calculation API', ready)
                session = browser.request('POST', '/session', {'capabilities': {'alwaysMatch': {
                    'browserName': 'chrome', 'goog:chromeOptions': {'binary': chromium,
                    'args': ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--window-size=1440,1100', f'--user-data-dir={temp / "profile"}'],
                    'prefs': {'download.default_directory': str(downloads), 'download.prompt_for_download': False}},
                    'goog:loggingPrefs': {'browser': 'ALL'}}}})
                browser.session = session['sessionId']
                browser.command('POST', '/timeouts', {'pageLoad': 30000, 'script': 20000})
                # Add company by typing: NSE's list is offline here, so the typed symbol is offered as it is; the build
                # streams its steps, reads Yahoo's statements (fake_yahoo) and opens the company, kept in this browser
                browser.navigate(url + '/add')
                browser.keys('#find-h ~ .addbox input', 'PEERONE')
                wait_for('typed symbol offered', lambda: browser.script("return !!document.querySelector('.add-list [role=option]')"))
                browser.keys('#find-h ~ .addbox input', '')  # Enter builds
                wait_for('company built by name', lambda: browser.script(
                    "return /^\\/c\\/peerone[^/]*\\/summary$/.test(location.pathname) && document.body.innerText.includes('Yahoo Finance’s annual statements')"), seconds=60)
                built = current(browser, browser.script("return location.pathname.split('/')[2]"))
                assert set(built['company']['source']['years'].values()) == {'Yahoo Finance'} and len(built['company']['hist']) == 4, built['company']['source']
                print('OK: hosted Add company by symbol → streamed build from Yahoo Finance → summary, kept in this browser')
                browser.navigate(url + '/add#upload')
                assert not browser.script("return document.body.innerText.includes('Adding ')"), 'no guide without a symbol'
                browser.keys('#upload input[type=file]', str(source))
                finish_company_import(browser)
                wait_for('full uploaded summary', lambda: browser.script(
                    "return location.pathname.endsWith('/summary') && document.body.innerText.includes('Test Industries')"))
                slug = browser.script("return location.pathname.split('/')[2]")
                def calculated():
                    return browser.script('return !!document.querySelector(\'button[aria-label="Download as Excel, with live formulas"]:not(:disabled)\')')
                wait_for('initial valuation', calculated)
                before = current(browser, slug)
                assert before is not None
                links = browser.script('return [...document.querySelectorAll(".rail-nav a")].map(a=>a.getAttribute("href"))')
                for page in PAGES:
                    if page != 'ask':  # Ask the filings floats over every page (.ask-fab) instead of a rail link
                        assert f'/c/{slug}/{page}' in links, (page, links)
                    open_page(browser, url, slug, page)
                    if page == 'documents':
                        text = browser.script('return document.body.innerText')
                        assert 'LLM_CMD' not in text and 'restart the app' not in text, text
                    if page != 'ask':
                        wait_for(f'Ask the filings button on {page}', lambda: browser.script("return !!document.querySelector('.ask-fab')"))
                print(f'OK: all {len(PAGES)} workstation pages render without API alerts')
                # go-to finds tools by synonym and statement tabs, not only by page label
                for query, first in (('irr', 'LBO'), ('comps', 'Peers & trading comps'), ('balance sheet', 'Balance sheet'), ('accretion', 'Accretion / dilution')):
                    browser.keys('body', '/')
                    wait_for('go-to box', lambda: browser.script("return !!document.querySelector('dialog[open] .fi-q')"))
                    browser.keys('dialog[open] .fi-q', query)
                    first_hit = lambda: browser.script("return document.querySelector('dialog[open] .fi-list li b')?.textContent")  # noqa: E731
                    wait_for(f'go-to {query!r} lists {first!r} first', lambda: first_hit() == first, seconds=5)
                    browser.keys('dialog[open] .fi-q', '')  # Esc
                print('OK: go-to finds pages by synonym (irr, comps) and sub-pages (balance sheet, accretion)')

                open_page(browser, url, slug, 'forecast')
                browser.click('#a-growth > button')
                selector = '#a-growth [role=slider]'
                old_ui = browser.script('return Number(document.querySelector(arguments[0]).getAttribute("aria-valuenow"))', selector)
                browser.keys(selector, '\ue014')
                expected = round((before['scenarios']['base']['growth']['start'] + .001) / .001) * .001
                def saved_edit():
                    doc = current(browser, slug)
                    return doc if doc and math.isclose(doc['scenarios']['base']['growth']['start'], expected, abs_tol=1e-9) else None
                wait_for('same-horizon keyboard edit autosaved in this browser', saved_edit)
                new_ui = browser.script('return Number(document.querySelector(arguments[0]).getAttribute("aria-valuenow"))', selector)
                assert new_ui > old_ui
                wait_for('edited valuation recalculated', calculated)
                browser.navigate(f'{url}/c/{slug}/valuation')
                wait_for('deep-link reload reopens browser-local model', calculated)
                restored = current(browser, slug)
                assert math.isclose(restored['scenarios']['base']['growth']['start'], expected, abs_tol=1e-9)
                browser.click('button[aria-label="Download as Excel, with live formulas"]')
                path = wait_for('live-formula Excel download', lambda: next(downloads.glob('*.xlsx'), None))
                wb = openpyxl.load_workbook(io.BytesIO(path.read_bytes()))
                count = sum(c.data_type == 'f' for ws in wb for row in ws for c in row)
                assert count > 100, count
                wb.close()
                print(f'OK: keyboard edit → browser autosave → deep reload → Excel ({count} formulas)')

                check_notebook_and_documents(browser, url, slug, report, public=bool(public))

                artifacts = Path(os.environ.get('DEMO_ARTIFACTS', '/tmp/stock-workstation-review'))
                artifacts.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {
                        'width': width, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': width == 390}})
                    for page in ('summary', 'valuation', 'reverse-dcf', 'forecast', 'financials', 'statements/profit-and-loss'):
                        open_page(browser, url, slug, page)
                        wait_for('responsive calculation', calculated)
                        widths = browser.script('return [innerWidth,document.documentElement.scrollWidth,document.body.scrollWidth]')
                        assert max(widths[1:]) <= width + 1, (page, widths)
                        (artifacts / f'{page.replace("/", "-")}-{width}.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
                print('OK: complete analysis pages at 1440px and 390px with no global overflow')
                browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {
                    'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False}})
                browser.navigate(url + '/add#upload')
                browser.keys('#upload input[type=file]', str(bank))
                finish_company_import(browser)
                wait_for('lender upload summary', lambda: browser.script("return location.pathname.endsWith('/summary') && document.body.innerText.includes('Test Bank')"))
                bank_slug = browser.script("return location.pathname.split('/')[2]")
                wait_for('lender valuation', calculated)
                for page in ('valuation', 'reverse-dcf', 'financials', 'forecast', 'statements/balance-sheet', 'tracking'):
                    open_page(browser, url, bank_slug, page)
                    wait_for('lender page calculation', calculated)
                open_page(browser, url, bank_slug, 'valuation')
                wait_for('residual income valuation shown', lambda: 'residual' in browser.script('return document.body.innerText').lower())
                browser.click('button[aria-label="Download as Excel, with live formulas"]')
                lender_file = wait_for('lender formula workbook', lambda: next(downloads.glob('Test Bank*.xlsx'), None))
                lender_book = openpyxl.load_workbook(io.BytesIO(lender_file.read_bytes()))
                assert sum(c.data_type == 'f' for ws in lender_book for row in ws for c in row) > 100
                lender_book.close()
                print('OK: lender upload → residual income / implied RoE / financials / forecast / tracking → formula Excel')
                saved = current(browser, bank_slug)['company']
                browser.navigate(url + '/add#upload')
                browser.keys('#upload input[type=file]', str(newer))
                wait_for('lender update review', lambda: browser.script("return [...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Update company' && !b.disabled)"), seconds=60)
                browser.click('input[name="reporting-basis"][value="standalone"]')
                browser.click_text('Update company')
                wait_for('lender updated', lambda: browser.script("return location.pathname.endsWith('/summary')"), seconds=60)
                updated = wait_for('lender update saved', lambda: (lambda d: d if d and len(d['company']['dates']) == 11 else None)(current(browser, bank_slug)))['company']
                assert updated['kind'] == 'lender' and updated['dates'][0][:4] == '2016' and updated['dates'][-1][:4] == '2026', updated['dates']
                assert updated['hist'][:8] == saved['hist'][:8], 'saved FY2016-23 kept as they were'
                assert {r['id'].split('/')[0] for r in api(browser, '/api/models')['body'] if r['company'] == 'Test Bank Ltd'} == {bank_slug}
                print('OK: updating a bank from a newer export keeps its older years')
                peer_doc = current(browser, slug)
                own = peer_doc['company']['name']
                # A copy of the open company under another capitalisation is the same company, not a peer.
                assert api(browser, '/api/models', {**peer_doc, 'company': {**peer_doc['company'], 'name': own.upper()}})['status'] == 200
                peer_doc['company']['name'] = 'Comparison Industries Ltd'
                saved_peer = api(browser, '/api/models', peer_doc)
                assert saved_peer['status'] == 200, saved_peer
                open_page(browser, url, slug, 'peers')
                wait_for('uploaded peer chooser', lambda: browser.script("return [...document.querySelectorAll('.browser-peers label')].some(e=>e.textContent.includes('Comparison Industries'))"))
                listed = browser.script("return [...document.querySelectorAll('.browser-peers label')].map(e=>e.textContent.toLowerCase())")
                assert not any(own.lower() in name for name in listed), ('the open company is never its own peer', listed)
                browser.script("[...document.querySelectorAll('.browser-peers label')].find(e=>e.textContent.includes('Comparison Industries')).querySelector('input').click()")
                browser.click_text('Compare selected companies')
                wait_for('relative comparison calculated', lambda: browser.script("return document.querySelector('#peers table')?.innerText.includes('Peer median')"))
                stored = current(browser, slug)
                wait_for('peer comparison persisted', lambda: (current(browser, slug).get('peers') or {}).get('approved_at'))
                if not public:  # a peer by ticker from (fake) Yahoo joins the uploaded one
                    browser.script("const i = document.querySelector('#peer-tickers'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(i, arguments[0]); i.dispatchEvent(new Event('input', {bubbles: true}))", 'peerone')
                    browser.click_text('Add peers')
                    rows = wait_for('ticker peer saved beside the uploaded one', lambda: (lambda r: r if len(r) == 2 else None)((current(browser, slug).get('peers') or {}).get('rows') or []))
                    yahoo_row = next(r for r in rows if r['symbol'] == 'PEERONE.NS')
                    assert yahoo_row['source'].startswith('Yahoo') and yahoo_row['year'] == 'FY2026' and yahoo_row['metrics']['ev_ebitda'] > 0, yahoo_row
                    assert any(r['symbol'].startswith('UPLOAD-') for r in rows), rows
                    wait_for('ticker peer in the table', lambda: browser.script("return document.querySelector('#peers table')?.innerText.includes('Peerone Ltd')"))
                check_deals(browser, url, slug, public=bool(public))
                # Coverage refreshes the fed ticker's price from Yahoo by itself (never quoted yet, so stale)
                browser.navigate(url + '/')
                wait_for('Yahoo price refresh on Coverage', lambda: browser.script("return /Yahoo prices as of/.test(document.querySelector('.prices')?.innerText || '')"), seconds=40)
                cov = next(r for r in api(browser, '/api/models')['body'] if r['id'].startswith(slug + '/'))
                assert cov['ticker'].endswith('.NS') and cov['price_live'] and cov['price'] > 0, cov
                holdings = api(browser, '/api/portfolio', {'holdings': [{'symbol': slug.upper()[:20], 'qty': 10, 'cost': 100}]})
                assert holdings['status'] == 200, holdings
                assert holdings['body']['total']['value'] is not None, holdings
                browser.navigate(url + '/portfolio')
                wait_for('portfolio renders', lambda: browser.script("return document.querySelector('#page-h')?.textContent === 'Portfolio' && !!document.querySelector('a[href=\"/api/portfolio.xlsx\"]')"))
                browser.click('a[href="/api/portfolio.xlsx"]')
                portfolio_file = wait_for('portfolio native-anchor export', lambda: next(downloads.glob('Portfolio*.xlsx'), None))
                book = openpyxl.load_workbook(portfolio_file); assert len(book.sheetnames) >= 1; book.close()
                browser.click_text('Calculate value at risk')
                wait_for('portfolio value at risk', lambda: browser.script("return /99% VaR/.test(document.querySelector('#risk')?.innerText || '') && /Worst 20-day fall/.test(document.querySelector('#risk').innerText)"))
                for i, (d, a, idx) in enumerate((('2020-01-01', '-100', '12000'), ('2022-01-01', '60', '17000'))):
                    if i:
                        browser.click_text('Add a cash flow')
                    browser.script("const e = document.querySelector(arguments[0]); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, arguments[1]); e.dispatchEvent(new Event('input', {bubbles: true}))", f'input[aria-label="Flow {i + 1} date"]', d)
                    browser.keys(f'input[aria-label="Flow {i + 1} amount"]', a)
                    browser.keys(f'input[aria-label="Flow {i + 1} index level"]', idx)
                browser.keys('input[aria-label="Value still held (NAV)"]', '90')
                browser.script("const e = document.querySelector('input[aria-label=\"NAV date\"]'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, '2024-01-01'); e.dispatchEvent(new Event('input', {bubbles: true}))")
                browser.keys('input[aria-label="Nifty on the NAV date"]', '21000')
                browser.click_text('Calculate returns')
                wait_for('fund returns', lambda: browser.script("return /TVPI/.test(document.querySelector('#fund')?.innerText || '') && /1\\.50x/.test(document.querySelector('#fund').innerText)"))
                print('OK: uploaded peer comparison → saved peer set; browser holdings → portfolio UI, value at risk, fund returns → native-anchor Excel export')

                # exchange data is offline here (offline()), so a page's 503 from our own API is expected; nothing else is
                errors = [e for e in browser.command('POST', '/log', {'type': 'browser'}) if e['level'] == 'SEVERE'
                          and not (not public and 'status of 503' in e['message'])]
                assert not errors, errors
                assert [p.name for p in private.iterdir()] == ['sentinel.txt']
                assert (private / 'sentinel.txt').read_text() == 'Never read or mutate the personal library'
                print('OK: no severe browser errors; private server library untouched')
                if not public:  # the published site reads live feeds: its pages are not offline
                    check_top_pages(browser, url)
            except BaseException:
                log.flush(); log.seek(0); print(log.read(), file=sys.stderr)
                if browser.session:
                    try: print(browser.script('return document.body.innerText'), file=sys.stderr)
                    except Exception: pass
                raise
            finally:
                if browser.session:
                    try: browser.command('DELETE', '', {})
                    except Exception: pass
                for process in reversed(processes):
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()


if __name__ == '__main__':
    main()
