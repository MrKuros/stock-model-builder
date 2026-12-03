"""Unified company-import UX verification with the official Jio statement.

Runs in a fresh browser profile against an isolated API, or DEMO_PUBLIC_URL.
No personal library is used. Jio inputs are public statements downloaded from
Jio's investor-relations site; automatic resolutions must be backed by those files; unresolved values remain exceptions.
"""
import base64
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import openpyxl

from tests.test_browser import Browser, ROOT, free_port, wait_for
from tests.test_hosted_workstation import api, current, PAGES, open_page, text_pdf, finish_company_import
from tests.test_model import fake_export

JIO = ROOT / 'data/financial-statements/jio-platforms/Jio-Platforms-Consolidated-Financial-Statements-FY2025-26.pdf'
STANDALONE = ROOT / 'data/financial-statements/jio-platforms/Jio-Platforms-Standalone-Financial-Statements-FY2025-26.pdf'
# Two statement pages printed side by side on each landscape sheet
SPREAD = ROOT / 'data/financial-statements/asian-paints/Asian-Paints-Standalone-Financial-Statements-FY2025-26.pdf'


def check_upload_contract(browser):
    return browser.script('''
      const input=document.querySelector('#upload input[type=file]');
      return input && {count:document.querySelectorAll('#upload input[type=file]').length,
        accept:input.accept,multiple:input.multiple};
    ''')


def review_values(browser):
    return browser.script('''return [...document.querySelectorAll('[data-field][data-year]')]
      .map(e=>({field:e.dataset.field,year:e.dataset.year,value:e.value}));''')


def assert_jio_model(doc):
    assert doc['company']['name'].lower().startswith('jio platforms'), doc['company']['name']
    by_year = {date[:4]: row for date, row in zip(doc['company']['dates'], doc['company']['hist'])}
    # Primary audited balance sheet and P&L, FY2026 PDF pp.8–9. These values
    # deliberately distinguish total liabilities from total equity+liabilities.
    for year, revenue, assets in [('2025', 128218, 581234), ('2026', 146885, 615594)]:
        row = by_year[year]
        assert row['revenue'] == revenue, (year, row['revenue'])
        assert row['total_assets'] == assets, (year, row['total_assets'])
        assert row['total_liab'] == assets, (year, row['total_liab'])
    assert doc['company']['source']['basis'] == 'consolidated'
    # Spectrum and its deferred-payment funding must not disappear from the
    # financial statement merely because they use industry-specific labels.
    for year, debt, fixed, cwip in [('2025', 194842, 361032, 132221), ('2026', 189183, 478988, 29906)]:
        row = by_year[year]
        assert row['borrowings'] == debt, (year, 'borrowings', row['borrowings'])
        assert row['net_block'] == fixed, (year, 'net_block', row['net_block'])
        assert row['cwip'] == cwip, (year, 'cwip', row['cwip'])
    assert doc['reports'], 'Source PDF must be attached while creating the company'


SET = """const [sel, i, v] = arguments; const el = document.querySelectorAll(sel)[i];
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v); el.dispatchEvent(new Event('input', {bubbles: true}))"""


def check_update(browser, url, export):
    """A 10-year Excel company (FY2016-25) with a typed price, then Update financials from the newer Jio PDF (FY2025-26):
    older years, the typed price and shares and the single library entry survive."""
    browser.script('localStorage.clear()')
    browser.navigate(url + '/add')
    browser.keys('#upload input[type=file]', str(export))
    wait_for('Excel review', lambda: browser.script('return !!document.querySelector(".import-review")'), seconds=60)
    browser.script(SET, '#company-name', 0, 'Jio Platforms Limited')
    browser.click('input[name="reporting-basis"][value="consolidated"]')
    browser.script('document.querySelector(".import-market").open = true')
    browser.script(SET, '.import-market input', 0, '1250'); browser.script(SET, '.import-market input', 1, '900')
    browser.click_text('Create company')
    wait_for('Excel company created', lambda: browser.script("return location.pathname.endsWith('/summary')"), seconds=60)
    slug = browser.script("return location.pathname.split('/')[2]")
    browser.navigate(url + '/add')
    browser.keys('#upload input[type=file]', str(JIO))
    wait_for('Update company ready', lambda: browser.script("return [...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Update company' && !b.disabled)"), seconds=120)
    browser.click_text('Update company')
    wait_for('company updated', lambda: browser.script("return location.pathname.endsWith('/summary')"), seconds=60)
    company = wait_for('update saved', lambda: (lambda d: d if d and len(d['company']['dates']) == 11 else None)(current(browser, slug)))['company']
    assert company['dates'][0][:4] == '2016' and company['dates'][-1][:4] == '2026', company['dates']
    assert company['market']['price'] == 1250 and company['market']['shares'] == 900, company['market']
    assert company['hist'][-2]['capex'] is not None, 'the first new year is derived against the saved year before it'
    rows = api(browser, '/api/models')['body']  # the replaced version is kept as a dated copy of the same company
    assert {r['id'].split('/')[0] for r in rows} == {slug} and {r['company'] for r in rows} == {'Jio Platforms Limited'}, rows
    print('OK: Update financials keeps older years, the typed price and shares, and one library entry')


PICK = """const [label, value] = arguments; const el = document.querySelector(`select[aria-label="${label}"]`);
Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(el, value); el.dispatchEvent(new Event('change', {bubbles: true}))"""
CASH = 'Where cash and bank comes from'
CASH_CELLS = "return [...document.querySelectorAll('.wb-table tr')].find(r=>r.querySelector('th')?.textContent==='Cash and bank')?.querySelectorAll('td.num')?.length && [...[...document.querySelectorAll('.wb-table tr')].find(r=>r.querySelector('th')?.textContent==='Cash and bank').querySelectorAll('td.num')].map(c=>c.textContent)"


def check_workbook_review(browser, url, temp):
    """An analyst's own workbook (no Data Sheet): "Where each line came from" shows each line's sheet, cell and label;
    pointing cash at one row takes two clicks and updates the figures; the company is created with it; the next file
    from the same template applies the choice by itself."""
    from tests.test_workbook import _book, separate
    first, later = temp / 'Test Co model.xlsx', temp / 'Test Co model FY24.xlsx'
    first.write_bytes(_book(separate()).getvalue())
    later.write_bytes(_book(separate(years=['FY 21-22 A', 'FY 22-23 A', 'FY 23-24 A', 'FY 24-25 E', 'FY 25-26 E'], times=2)).getvalue())
    browser.script('localStorage.clear()')
    browser.navigate(url + '/add')
    browser.keys('#upload input[type=file]', str(first))
    wait_for('where each line came from', lambda: browser.script("return !!document.querySelector('#wb-h')"), seconds=60)
    text = ' '.join(browser.script("return document.querySelector('.wb-review').innerText").split())
    assert 'Balance Sheet A9 · Cash and Cash Equivalents + Balance Sheet A10 · Other Bank Balances' in text, text
    assert 'FY2024–FY2025 left out (forecast)' in text, text
    assert browser.script(CASH_CELLS) == ['40', '50', '70'], browser.script(CASH_CELLS)
    browser.script(PICK, CASH, 'Balance Sheet!A9')
    wait_for('cash read from the one row', lambda: browser.script(CASH_CELLS) == ['30', '40', '60'], seconds=30)
    assert 'your choice' in browser.script("return document.querySelector('.wb-review').innerText").lower()
    artifacts = Path(os.environ.get('IMPORT_ARTIFACTS', '/tmp/company-import-review'))
    artifacts.mkdir(parents=True, exist_ok=True)
    browser.script("document.querySelector('#wb-h').scrollIntoView({block: 'start'})")
    (artifacts / 'workbook-review.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
    browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 390, 'height': 844, 'deviceScaleFactor': 1, 'mobile': True}})
    widths = browser.script('return [innerWidth,document.documentElement.scrollWidth,document.body.scrollWidth]')
    assert max(widths[1:]) <= 391, widths
    browser.script("document.querySelector('#wb-h').scrollIntoView({block: 'start'})")
    (artifacts / 'workbook-review-390.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
    browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False}})
    finish_company_import(browser)
    wait_for('workbook company created', lambda: browser.script("return location.pathname.endsWith('/summary')"), seconds=60)
    slug = browser.script("return location.pathname.split('/')[2]")
    doc = wait_for('workbook company saved', lambda: current(browser, slug))
    assert doc['company']['hist'][-1]['cash'] == 60, doc['company']['hist'][-1]['cash']
    # the workbook's E columns: the Analyst case on Valuation, copied into the base case year by year on request
    browser.navigate(f'{url}/c/{slug}/valuation')
    wait_for('analyst case valued', lambda: browser.script("return document.querySelector('#analyst')?.innerText.includes('Use as the base case')"), seconds=60)
    text = ' '.join(browser.script("return document.querySelector('#analyst').innerText").split())
    assert 'FY2024E–FY2025E' in text and 'enter the share count' in text, text  # no shares in this workbook: no value per share yet
    browser.script("document.querySelector('#analyst').scrollIntoView({block: 'start'})")
    (artifacts / 'analyst-case.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
    browser.click_text('Use as the base case')
    wait_for('analyst case in use', lambda: browser.script("return document.querySelector('#analyst').innerText.includes('In use as the base case')"))
    saved = wait_for('base case saved year by year', lambda: (lambda d: d if d and d['scenarios']['base']['growth'].get('path') else None)(current(browser, slug)))
    assert len(saved['scenarios']['base']['growth']['path']) == 2 and saved['assumption_sources']['base']['growth'] == 'analyst', saved['scenarios']['base']['growth']
    browser.navigate(f'{url}/c/{slug}/forecast')
    wait_for('forecast says where the driver came from', lambda: 'From the analyst’s forecast, year by year' in browser.script("return document.body.innerText"), seconds=30)
    browser.navigate(url + '/add')
    browser.keys('#upload input[type=file]', str(later))
    wait_for('saved choice applied', lambda: browser.script("return document.querySelector('.wb-review')?.innerText.includes('Your saved choices for this layout were applied')"), seconds=60)
    assert browser.script(CASH_CELLS) == ['60', '80', '120'], browser.script(CASH_CELLS)  # FY2022-24, twice the figures
    print('OK: an analyst workbook shows where each line came from; a line repointed in two clicks sticks to the layout')


def main():
    if not JIO.is_file():
        raise SystemExit(f'Official Jio PDF is required: {JIO}')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    driver = shutil.which('chromedriver')
    if not chromium or not driver:
        raise SystemExit('Install Chromium and chromedriver first.')
    public = os.environ.get('DEMO_PUBLIC_URL', '').rstrip('/')
    with tempfile.TemporaryDirectory(prefix='company-import-ux-') as folder:
        temp = Path(folder)
        static = temp / 'site'
        downloads = temp / 'downloads'; downloads.mkdir()
        corrupt = temp / 'unreadable.pdf'; corrupt.write_bytes(b'This is not a PDF.')
        export = temp / 'financials.xlsx'; fake_export(export)
        report = temp / 'management.pdf'; text_pdf(report)
        private = temp / 'private'; private.mkdir()
        (private / 'sentinel.txt').write_text('The import workflow must never touch this library.')
        app_port, driver_port = free_port(), free_port()
        url = public or f'http://127.0.0.1:{app_port}'
        if not public:
            env = {**os.environ, 'VITE_DEMO_API_URL': '', 'VITE_DEMO': '1'}
            env.pop('VERCEL', None)
            subprocess.run(['npm', 'exec', '--', 'vite', 'build', '--mode', 'demo', '--outDir', str(static)],
                           cwd=ROOT / 'web', env=env, check=True)
        browser = Browser(driver_port)
        processes = []
        with (temp / 'api.log').open('w+') as log, (temp / 'driver.log').open('w+') as driver_log:
            try:
                if not public:
                    code = ('import sys; from pathlib import Path; from backend import server,demo_server; import uvicorn; '
                            'server.MODELS=Path(sys.argv[2]); from backend import feeds; feeds._get=lambda *a: ([], None); '
                            "demo_server.app.mount('/',server.AppPages(directory=sys.argv[1],html=True),name='web'); "
                            "uvicorn.run(demo_server.app,host='127.0.0.1',port=int(sys.argv[3]))")
                    processes.append(subprocess.Popen([sys.executable, '-u', '-c', code, str(static), str(private), str(app_port)],
                        cwd=ROOT, env={**os.environ, 'AUTO_CHECKS': '0'}, stdout=log, stderr=subprocess.STDOUT))
                processes.append(subprocess.Popen([driver, f'--port={driver_port}', '--allowed-ips=127.0.0.1'], stdout=driver_log, stderr=subprocess.STDOUT))
                wait_for('chromedriver', lambda: browser.request('GET', '/status'))
                def ready():
                    with browser.http.open(url + '/api/health', timeout=5) as response:
                        return response.status == 200
                wait_for('import API', ready)
                session = browser.request('POST', '/session', {'capabilities': {'alwaysMatch': {
                    'browserName': 'chrome', 'goog:chromeOptions': {'binary': chromium,
                    'args': ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--window-size=1440,1100', f'--user-data-dir={temp / "profile"}'],
                    'prefs': {'download.default_directory': str(downloads), 'download.prompt_for_download': False}},
                    'goog:loggingPrefs': {'browser': 'ALL'}}}})
                browser.session = session['sessionId']
                browser.command('POST', '/timeouts', {'pageLoad': 30000, 'script': 20000})
                browser.navigate(url + '/add')
                contract = wait_for('unified PDF/Excel uploader', lambda: check_upload_contract(browser))
                assert contract['count'] == 1 and contract['multiple'], contract
                assert '.pdf' in contract['accept'] and '.xlsx' in contract['accept'], contract
                browser.keys('#upload input[type=file]', str(corrupt))
                wait_for('actionable unreadable-PDF error', lambda: browser.script('return [...document.querySelectorAll("[role=alert]")].some(e=>e.innerText.trim())'))
                assert '/summary' not in browser.script('return location.pathname')
                print('OK: one uploader accepts both formats; unreadable PDF remains an actionable import error')
                browser.navigate(url + '/add')
                browser.keys('#upload input[type=file]', str(JIO) + '\n' + str(STANDALONE))
                wait_for('mixed-basis PDFs ready for review', lambda: browser.script('return !!document.querySelector("[data-field][data-year]")'), seconds=80)
                mixed_figures = review_values(browser)
                assert any(f['field'] == 'revenue' and float(f['value'] or 0) == 146885 for f in mixed_figures), mixed_figures
                assert browser.script("return document.querySelector('[name=\"reporting-basis\"]:checked')?.value") == 'consolidated'
                print('OK: consolidated+standalone inputs retain a single explicit consolidated model basis')
                if SPREAD.is_file():
                    browser.navigate(url + '/add')
                    browser.keys('#upload input[type=file]', str(SPREAD))
                    wait_for('two-up statement figures', lambda: browser.script('return !!document.querySelector("[data-field][data-year]")'), seconds=80)
                    spread = {(f['field'], f['year'][:4]): f['value'] for f in review_values(browser)}
                    assert spread[('revenue', '2026')] == '30769.48' and spread[('pat', '2026')] == '4244.17' and spread[('total_assets', '2026')] == '30084.26', spread
                    print('OK: a sheet printing two statement pages side by side reads as two pages')
                browser.navigate(url + '/add')
                browser.keys('#upload input[type=file]', str(JIO))
                wait_for('PDF figures ready for review', lambda: browser.script('return !!document.querySelector("[data-field][data-year]")'), seconds=80)
                figures = review_values(browser)
                assert len(figures) >= 20, figures
                assert not browser.script("return !!document.querySelector('#review-confirm')"), 'No mandatory all-fields approval should remain'
                dividends = [item for item in figures if item['field'] == 'dividend']
                assert len(dividends) >= 2 and all(float(item['value']) == 0 for item in dividends), dividends
                attention = browser.script("return [...document.querySelectorAll('[data-review=attention] input[data-field],input[data-review=attention][data-field]')].filter(e=>e.getClientRects().length).map(e=>({field:e.dataset.field,value:e.value}))")
                assert not attention, ('A complete reconciled statement must not require manual dividend entry', attention)
                all_details = browser.script("return [...document.querySelectorAll('details')].find(e=>e.querySelector('summary')?.textContent.includes('View all extracted figures'))?.open")
                assert all_details is False, 'All extracted figures should be available on demand, not the default form'
                browser.script("[...document.querySelectorAll('details')].find(e=>e.querySelector('summary')?.textContent.includes('View all extracted figures')).querySelector('summary').click()")
                revenue = next(item for item in figures if item['field'] == 'revenue' and item['value'])
                revenue_selector = f'input[data-field="revenue"][data-year="{revenue["year"]}"]'
                browser.keys(revenue_selector, '\ue009a\ue003')
                browser.click_text('Create company')
                assert not browser.script("return location.pathname.endsWith('/summary')"), 'A manually cleared reported revenue must still block creation'
                assert browser.script("return !!document.querySelector('[role=alert]')"), 'Explain the unresolved required value'
                # The same field may now be rendered in the exceptions panel.
                browser.script("const e=[...document.querySelectorAll(arguments[0])].find(e=>e.getClientRects().length);e.focus();", revenue_selector)
                visible_selector = revenue_selector
                if browser.script("return document.querySelectorAll(arguments[0]).length", revenue_selector) > 1:
                    visible_selector = '[data-review="attention"] ' + revenue_selector
                    if not browser.script('return !!document.querySelector(arguments[0])', visible_selector):
                        visible_selector = revenue_selector + '[data-review="attention"]'
                browser.keys(visible_selector, revenue['value'])
                assert any(f['field'] == 'revenue' and float(f['value'] or 0) == 146885 for f in figures), figures
                print('OK: reconciled dividend zeros fill automatically; only exceptions need input and all figures remain available on demand')
                artifacts = Path(os.environ.get('IMPORT_ARTIFACTS', '/tmp/company-import-review'))
                artifacts.mkdir(parents=True, exist_ok=True)
                browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 390, 'height': 844, 'deviceScaleFactor': 1, 'mobile': True}})
                review_widths = browser.script('return [innerWidth,document.documentElement.scrollWidth,document.body.scrollWidth]')
                assert max(review_widths[1:]) <= 391, review_widths
                (artifacts / 'review-390.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
                browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False}})
                browser.click_text('Create company')
                wait_for('Jio model created from PDF without requiring Excel', lambda: browser.script("return location.pathname.endsWith('/summary') && document.body.innerText.includes('Jio Platforms')"), seconds=45)
                slug = browser.script("return location.pathname.split('/')[2]")
                doc = wait_for('Jio browser model saved', lambda: current(browser, slug))
                assert_jio_model(doc)
                for page in PAGES:
                    open_page(browser, url, slug, page)
                print('OK: official consolidated Jio PDF → reviewed financials → full company with source attached; both reporting bases not required')
                browser.navigate(f'{url}/c/{slug}/valuation')
                wait_for('PDF-built model recalculated after reload', lambda: browser.script('return !!document.querySelector(\'button[aria-label="Download as Excel, with live formulas"]:not(:disabled)\')'))
                browser.click('button[aria-label="Download as Excel, with live formulas"]')
                workbook = wait_for('PDF-built formula model downloaded', lambda: next(downloads.glob('*.xlsx'), None))
                book = openpyxl.load_workbook(io.BytesIO(workbook.read_bytes()))
                count = sum(c.data_type == 'f' for ws in book for row in ws for c in row)
                assert count > 100, count
                book.close()
                print(f'OK: reviewed PDF model survives deep reload and exports Excel ({count} formulas)')
                browser.navigate(url + '/add')
                browser.keys('#upload input[type=file]', str(export) + '\n' + str(report))
                finish_company_import(browser)
                wait_for('mixed Excel/PDF company created', lambda: browser.script("return location.pathname.endsWith('/summary') && document.body.innerText.includes('Test Industries')"), seconds=60)
                excel_slug = browser.script("return location.pathname.split('/')[2]")
                mixed = wait_for('supporting report retained with Excel company', lambda: current(browser, excel_slug))
                assert len(mixed['reports']) == 1, mixed['reports']
                assert mixed['reports'][0]['file'] == 'management.pdf', mixed['reports']
                print('OK: Excel plus supporting PDF opens with one Create action and attaches the report during creation')
                artifacts = Path(os.environ.get('IMPORT_ARTIFACTS', '/tmp/company-import-review'))
                artifacts.mkdir(parents=True, exist_ok=True)
                browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 390, 'height': 844, 'deviceScaleFactor': 1, 'mobile': True}})
                browser.navigate(url + '/add')
                wait_for('mobile unified uploader', lambda: check_upload_contract(browser))
                widths = browser.script('return [innerWidth,document.documentElement.scrollWidth,document.body.scrollWidth]')
                assert max(widths[1:]) <= 391, widths
                (artifacts / 'add-390.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
                assert [p.name for p in private.iterdir()] == ['sentinel.txt']
                print('OK: mobile upload layout and personal-library isolation')
                browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False}})
                check_update(browser, url, export)
                check_workbook_review(browser, url, temp)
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
