"""Real browser OCR checks with generated image-only PDFs and no network OCR service.

Run with .venv/bin/python -u -m tests.test_pdf_ocr_browser; optionally set DEMO_PUBLIC_URL.
Requires Chromium, chromedriver, pdftoppm, opj_compress and qpdf. Fixtures use only Python stdlib.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zlib

from tests.test_browser import Browser, ROOT, free_port, wait_for
from tests.test_hosted_workstation import api, text_pdf

BS = ['Example Manufacturing Limited', 'Consolidated Balance Sheet',
      'As at 31 March 2026 and 31 March 2025', '(in crore)',
      'Property Plant and Equipment|250|180', 'Capital Work in Progress|14|60',
      'Investments|37|28', 'Trade Receivables|25|24', 'Cash and Cash Equivalents|165|80',
      'Inventories|2|1', 'Total Assets|1000|900', 'Equity Share Capital|89|89',
      'Other Equity|327|296', 'Borrowings|51|45', 'Total Equity and Liabilities|1000|900']
PL = ['Example Manufacturing Limited', 'Consolidated Statement of Profit and Loss',
      'For the year ended 31 March 2026 and 31 March 2025', '(in crore)',
      'Revenue from Operations|1468|1282', 'Other Income|28|11', 'Finance Costs|86|49',
      'Depreciation and Amortisation Expense|272|241', 'Profit Before Tax|403|351',
      'Tax Expense|103|90', 'Profit for the year|300|261']


def pdf(path, pages):
    """Write either vector text pages or raster PPM pages, without PDF libraries."""
    objects = [b'', b'']
    page_ids = []
    for page in pages:
        media = '0 0 612 792'
        page_id = len(objects) + 1
        page_ids.append(page_id)
        objects.append(b'')
        rotate = ''
        if isinstance(page, dict) and 'rotated' in page:
            # Landscape table drawn turned 90 degrees and displayed upright with /Rotate.
            cell_text = lambda t: t.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
            rows = [f'BT /F1 11 Tf 0 1 -1 0 {50+i*28} {x} Tm ({cell_text(cell)}) Tj ET' for i, line in enumerate(page['rotated'])
                    for x, cell in zip((40, 440, 525), line.split('|'))]
            content = '\n'.join(rows).encode(); rotate = ' /Rotate 90'
            resource = b'/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>'
        elif isinstance(page, dict):
            # JPEG 2000 scan: pdf.js needs its same-origin OpenJPEG decoder to render it.
            image_id = len(objects) + 1
            objects.append(f'<< /Type /XObject /Subtype /Image /Width {page["width"]} /Height {page["height"]} /Filter /JPXDecode /Length {len(page["jp2"])} >>\nstream\n'.encode() + page['jp2'] + b'\nendstream')
            content = b'q 612 0 0 792 0 0 cm /Im0 Do Q'
            resource = f'/XObject << /Im0 {image_id} 0 R >>'.encode()
        elif isinstance(page, list):
            def escaped(text):
                return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
            rows = []
            for i, line in enumerate(page):
                for x, cell in zip((40, 440, 525), line.split('|')):
                    rows.append(f'BT /F1 11 Tf {x} {740-i*28} Td ({escaped(cell)}) Tj ET')
            content = '\n'.join(rows).encode()
            resource = b'/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>'
        else:
            # (width, height, pixels[, footer]): a 180 dpi scan; an optional searchable footer
            # sits over it, like a statement table pasted as an image into a text report.
            width, height, pixels, *footer = page
            media = f'0 0 {width*72/180:g} {height*72/180:g}'
            image_id = len(objects) + 1
            packed = zlib.compress(pixels)
            objects.append(f'<< /Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(packed)} >>\nstream\n'.encode() + packed + b'\nendstream')
            content = f'q {width*72/180:g} 0 0 {height*72/180:g} 0 0 cm /Im0 Do Q'.encode()
            resource = f'/XObject << /Im0 {image_id} 0 R >>'.encode()
            if footer:
                content += f'\nBT /F1 9 Tf 40 14 Td ({footer[0]}) Tj ET'.encode()
                resource += b' /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>'
        content_id = len(objects) + 1
        objects.append(f'<< /Length {len(content)} >>\nstream\n'.encode() + content + b'\nendstream')
        objects[page_id-1] = f'<< /Type /Page /Parent 2 0 R /MediaBox [{media}]{rotate} /Resources << '.encode() + resource + f' >> /Contents {content_id} 0 R >>'.encode()
    objects[0] = b'<< /Type /Catalog /Pages 2 0 R >>'
    objects[1] = f'<< /Type /Pages /Kids [{" ".join(f"{i} 0 R" for i in page_ids)}] /Count {len(page_ids)} >>'.encode()
    data = bytearray(b'%PDF-1.4\n'); offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data)); data.extend(f'{i} 0 obj\n'.encode() + obj + b'\nendobj\n')
    start = len(data)
    data.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]: data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode())
    path.write_bytes(data)


def ppm(path):
    with path.open('rb') as f:
        assert f.readline().strip() == b'P6'
        line = f.readline()
        while line.startswith(b'#'): line = f.readline()
        width, height = map(int, line.split())
        assert f.readline().strip() == b'255'
        data = f.read()
    assert len(data) == width * height * 3
    return width, height, data


def main():
    for command in ('chromium', 'chromedriver', 'pdftoppm', 'opj_compress', 'qpdf'):
        if not shutil.which(command): raise SystemExit(f'{command} is required')
    public = os.environ.get('DEMO_PUBLIC_URL', '').rstrip('/')
    with tempfile.TemporaryDirectory(prefix='pdf-ocr-browser-') as folder:
        temp = Path(folder)
        original = temp / 'original.pdf'; pdf(original, [BS, PL])
        subprocess.run(['pdftoppm', '-r', '180', str(original), str(temp / 'raster')], check=True)
        images = [ppm(path) for path in sorted(temp.glob('raster-*.ppm'))]
        scanned = temp / 'scanned-statements.pdf'; pdf(scanned, images)
        mixed = temp / 'mixed-statements.pdf'; pdf(mixed, [BS, images[1]])
        long_scan = temp / 'long-scan.pdf'; pdf(long_scan, images * 5)
        jpx_pages = []
        for path in sorted(temp.glob('raster-*.ppm')):
            subprocess.run(['opj_compress', '-i', str(path), '-o', str(path.with_suffix('.jp2')), '-r', '20'], check=True, capture_output=True)
            width, height, _ = ppm(path)
            jpx_pages.append({'width': width, 'height': height, 'jp2': path.with_suffix('.jp2').read_bytes()})
        jpx = temp / 'jpeg2000-scan.pdf'; pdf(jpx, jpx_pages)
        footer = 'Example Manufacturing Limited - Annual Report 2025-26 - Consolidated Statement of Profit and Loss - continued'
        image_table = temp / 'image-table.pdf'; pdf(image_table, [BS, (*images[1], footer)])
        turned_source = temp / 'turned-source.pdf'
        subprocess.run(['qpdf', '--rotate=+90', str(original), str(turned_source)], check=True)
        subprocess.run(['pdftoppm', '-r', '180', str(turned_source), str(temp / 'sideways')], check=True)
        sideways = temp / 'sideways-scan.pdf'; pdf(sideways, [ppm(path) for path in sorted(temp.glob('sideways-*.ppm'))])
        rotated = temp / 'rotated-landscape.pdf'; pdf(rotated, [{'rotated': BS}, {'rotated': PL}])
        damaged = temp / 'damaged.pdf'; damaged.write_bytes(original.read_bytes()[:400])
        locked = temp / 'locked.pdf'
        subprocess.run(['qpdf', '--encrypt', 'open-sesame', 'owner-secret', '256', '--', str(original), str(locked)], check=True)
        reference = temp / 'management.pdf'; text_pdf(reference)
        # This fixture genuinely has no text layer; OCR must supply all text.
        extracted = subprocess.run(['pdftotext', str(scanned), '-'], capture_output=True, check=True).stdout
        assert not extracted.strip(), extracted
        static = temp / 'site'; port, driver_port = free_port(), free_port()
        url = public or f'http://127.0.0.1:{port}'
        env = {**os.environ, 'VITE_DEMO_API_URL': '', 'VITE_DEMO': '1'}; env.pop('VERCEL', None)
        if not public:
            subprocess.run(['npm', 'exec', '--', 'vite', 'build', '--mode', 'demo', '--outDir', str(static)], cwd=ROOT / 'web', env=env, check=True)
        browser = Browser(driver_port); processes = []
        with (temp / 'server.log').open('w+') as log, (temp / 'driver.log').open('w+') as driver_log:
            try:
                if not public:
                    code = ('import sys;from pathlib import Path;from backend import server,demo_server;import uvicorn;'
                            "demo_server.app.mount('/',server.AppPages(directory=sys.argv[1],html=True),name='web');"
                            "uvicorn.run(demo_server.app,host='127.0.0.1',port=int(sys.argv[2]))")
                    processes.append(subprocess.Popen([sys.executable, '-u', '-c', code, str(static), str(port)], cwd=ROOT, env={**env, 'AUTO_CHECKS': '0'}, stdout=log, stderr=subprocess.STDOUT))
                processes.append(subprocess.Popen(['chromedriver', f'--port={driver_port}', '--allowed-ips=127.0.0.1'], stdout=driver_log, stderr=subprocess.STDOUT))
                wait_for('driver', lambda: browser.request('GET', '/status'))
                def ready():
                    with browser.http.open(url + '/api/health', timeout=5) as response: return response.status == 200
                wait_for('app', ready)
                session = browser.request('POST', '/session', {'capabilities': {'alwaysMatch': {'browserName': 'chrome', 'goog:chromeOptions': {'binary': shutil.which('chromium'), 'args': ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--window-size=1440,1000', f'--user-data-dir={temp / "profile"}']}, 'goog:loggingPrefs': {'browser': 'ALL'}}}})
                browser.session = session['sessionId']
                browser.command('POST', '/timeouts', {'pageLoad': 30000, 'script': 20000})
                browser.navigate(url + '/add')
                browser.keys('#upload input[type=file]', str(reference))
                wait_for('reference-only state', lambda: browser.script('return !!document.querySelector(".import-reference")'))
                assert not browser.script('return !!document.querySelector(".import-review")')
                print('OK: nonfinancial PDF retained as reference without blank model form')
                browser.navigate(url + '/add')
                browser.keys('#upload input[type=file]', str(long_scan))
                wait_for('scan progress', lambda: browser.script('return document.querySelector(".import-reading")?.innerText.includes("Reading scanned page")'), seconds=90)
                browser.click_text('Cancel reading')
                wait_for('cancel completed', lambda: browser.script('return !document.querySelector(".import-reading") && document.body.innerText.includes("Reading stopped")'), seconds=30)
                assert not browser.script('return !!document.querySelector(".import-files .failed")')
                browser.keys('#upload input[type=file]', str(long_scan))
                wait_for('cancelled upload can restart', lambda: browser.script('return document.querySelector(".import-reading")?.innerText.includes("Reading scanned page")'), seconds=60)
                browser.click_text('Cancel reading')
                wait_for('second cancel', lambda: browser.script('return !document.querySelector(".import-reading")'), seconds=30)
                print('OK: long scan exposes progress, cancels and can restart')
                for fixture, expected in ((damaged, 'damaged or is not a valid PDF'), (locked, 'password protected')):
                    browser.navigate(url + '/add')
                    browser.keys('#upload input[type=file]', str(fixture))
                    wait_for(f'{fixture.name} explained', lambda: browser.script('return document.querySelector(".import-files .failed")?.innerText || ""'), seconds=30)
                    message = browser.script('return document.querySelector(".import-files .failed").innerText')
                    assert expected in message, (fixture.name, message)
                print('OK: damaged and password-protected PDFs get a specific explanation')
                for fixture, expected_ocr in ((scanned, [1, 2]), (mixed, [2]), (jpx, [1, 2]), (rotated, []), (image_table, [2]), (sideways, [1, 2])):
                    browser.navigate(url + '/add')
                    browser.keys('#upload input[type=file]', str(fixture))
                    wait_for(f'{fixture.name} financial review', lambda: browser.script('return !!document.querySelector(".import-review")'), seconds=150)
                    values = browser.script('return [...document.querySelectorAll("input[data-review=all][data-field]")].map(e=>({field:e.dataset.field,year:e.dataset.year,value:e.value}))')
                    for key, year, expected in [('revenue', '2026-03-31', 1468), ('revenue', '2025-03-31', 1282), ('total_assets', '2026-03-31', 1000), ('total_assets', '2025-03-31', 900), ('pat', '2026-03-31', 300)]:
                        actual = next((v['value'] for v in values if v['field'] == key and v['year'] == year), None)
                        assert actual is not None and float(actual) == expected, (fixture.name, key, year, actual, values, browser.script('return document.body.innerText'))
                    report_id = hashlib.sha1(fixture.read_bytes()).hexdigest()[:12]
                    result = api(browser, f'/api/reports/{report_id}/2')
                    assert result['status'] == 200 and '1468' in result['body']['text'], result
                    if expected_ocr: assert browser.script('return document.body.textContent.includes("Scan recognition used")')
                    ocr = browser.command('POST', '/execute/async', {'script': '''const done=arguments[arguments.length-1];const r=indexedDB.open('stock-model-browser-documents-v1');r.onsuccess=()=>{const q=r.result.transaction('reports').objectStore('reports').get(arguments[0]);q.onsuccess=()=>done({pages:q.result.ocrPages,low:q.result.lowConfidencePages});};''', 'args': [report_id]})
                    assert ocr['pages'] == expected_ocr, ocr
                    if ocr['low']: assert browser.script('return document.body.textContent.includes("Lower-quality scan recognition")')
                    print(f'OK: {fixture.name}: source-aligned values, annual dates, durable page text, OCR pages {ocr["pages"]}, warnings checked')
                resources = browser.script('return performance.getEntriesByType("resource").map(e=>e.name).filter(u=>/^https?:/.test(u)&&new URL(u).origin!==location.origin&&!(["fonts.googleapis.com","fonts.gstatic.com"].includes(new URL(u).hostname)))')
                assert not resources, ('OCR must use same-origin assets', resources)
                errors = browser.command('POST', '/log', {'type': 'browser'})
                severe = [e for e in errors if e.get('level') == 'SEVERE' and 'favicon' not in e.get('message', '')]
                assert not severe, severe
                print('OK: OCR assets and processing stay local; no severe browser errors')
            finally:
                if browser.session:
                    try: browser.command('DELETE', '')
                    except Exception: pass
                for process in reversed(processes):
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()


if __name__ == '__main__': main()
