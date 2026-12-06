"""Real browser smoke test; run after `cd web && npm run build`.

Needs Chromium and chromedriver on PATH, but no browser automation Python package.
Uploads a synthetic workbook, edits with the keyboard, checks autosave and reload,
then downloads and inspects a live-formula Excel model. Also checks annual lender
tracking and approved multi-year KPIs on desktop and at 390px. All data is temporary;
the normal models/ library is never opened. AI replies come from an offline mock
command; no exchange or AI provider requests are made.
"""
import contextlib
import base64
import io
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import openpyxl

from tests.test_model import bank_company, bank_quarter, fake_export


ROOT = Path(__file__).resolve().parents[1]
ELEMENT = "element-6066-11e4-a52e-4f735466cecf"
GUIDANCE_QUOTE = 'Management guides FY2025 advances of at least Rs 1000 crore on a standalone basis.'


def wait_for(description, check, seconds=25):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        try:
            value = check()
            if value:
                return value
        except (OSError, ValueError, RuntimeError) as exc:
            last = exc
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {description}" + (f": {last}" if last else ""))


_GIVEN = set()


def free_port():
    """A free local port, never one already handed out: two picks made before either is bound (the app's and
    chromedriver's) can otherwise get the same port from the OS."""
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in _GIVEN:
            _GIVEN.add(port)
            return port


class Browser:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.session = None
        # Ignore HTTP proxy environment settings for these local control requests.
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method, path, data=None):
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            # a new session launches Chrome, slow on a cold CI runner; any other command answers in well under 10 s
            with self.http.open(req, timeout=90 if path == "/session" else 10) as response:
                value = json.load(response)["value"]
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"WebDriver {method} {path}: {exc.read().decode()}") from exc
        if isinstance(value, dict) and value.get("error"):
            raise RuntimeError(str(value))
        return value

    def command(self, method, path, data=None):
        return self.request(method, f"/session/{self.session}" + path, data)

    def script(self, source, *args):
        return self.command("POST", "/execute/sync", {"script": source, "args": list(args)})

    def element(self, selector):
        return self.command("POST", "/element", {"using": "css selector", "value": selector})[ELEMENT]

    def click(self, selector):
        element = wait_for(selector, lambda: self.element(selector))
        self.command("POST", f"/element/{element}/click", {})

    def click_text(self, text, selector="button"):
        element = wait_for(text, lambda: self.script(
            "return [...document.querySelectorAll(arguments[1])].find(e => e.textContent.trim() === arguments[0]) || null",
            text, selector))
        self.command("POST", f"/element/{element[ELEMENT]}/click", {})

    def keys(self, selector, text):
        element = wait_for(selector, lambda: self.element(selector))
        self.command("POST", f"/element/{element}/value", {"text": text})

    def navigate(self, url):
        self.command("POST", "/url", {"url": url})


def seed_lender(root):
    """Save a pre-results forecast and advance it by one filed year, through the production path, then two quarters
    after that year (each a quarter of its flows, as a bank's Q1 and Q2 filings read)."""
    from backend import lender
    from backend import model
    from backend import server
    from tests.test_lender_ai import PAGE

    company = {**bank_company(), 'source': {
        'symbol': '', 'exchange': 'NSE', 'basis': 'standalone',
        'fetched_at': '2026-05-01T10:00:00', 'price_at': '2026-05-01T10:00:00',
        'years': {}, 'missing': [], 'from': None, 'mismatches': [], 'notes': [], 'documents': [],
    }}
    cut = lambda n: {**company, "dates": company["dates"][:n], "hist": company["hist"][:n]}
    initial = cut(3)
    defaults = lender.defaults(initial["hist"])
    defaults["adv_growth"] = 0.05  # Filed growth is 15%: make the visible miss unambiguous.
    defaults["nim"] -= 0.003
    defaults["credit_cost"] += 0.005
    doc = server.ModelDoc.model_validate({
        "version": 6, "company": initial, "n": 5, "saved_at": "2026-05-01T10:00:00",
        "reports": [{"id": "a" * 12, "file": "bank-call.pdf", "year": "FY2024", "kind": "transcript",
                     "date": "2024-05-01", "pages": 1}],
        "scenarios": {s: {k: {"start": v, "end": None} for k, v in defaults.items()}
                      for s in model.SCENARIOS}})
    page = PAGE + '\n' + GUIDANCE_QUOTE
    server._write(root / server.REPORTS / ("a" * 12 + ".json"),
                  json.dumps({"file": "bank-call.pdf", "pages": [[page, page]]}).encode())
    model_id, _ = server.save_model(doc, root)
    refreshed, years, _ = server.with_results(doc, cut(4))
    assert refreshed is not None and years and len(refreshed.track) == 1
    from datetime import datetime  # noqa: PLC0415
    r = lender.quarter_row(bank_quarter(refreshed.company.hist[-1]))
    refreshed.company.quarters = server.Quarters(dates=[datetime(2025, 6, 30), datetime(2025, 9, 30)],
                                                 rows={k: [r[k], r[k]] for k in lender.Q_KEYS})
    server.save_model(refreshed, root)
    return model_id.split("/")[0]


def mock_ai_command(temp):
    """An offline command exercises the real AI process/HTTP/UI boundaries without a provider."""
    from tests.test_lender_ai import GROWTH_QUOTE, driver, note_reply

    draft = {"drivers": [driver('adv_growth', 18, 21, 15, GROWTH_QUOTE)]}
    script = temp / 'mock_ai.py'
    script.write_text("import json, sys\nprompt=sys.stdin.read()\n"
                      f"reply={draft!r} if 'You set the forecast assumptions' in prompt else {note_reply()!r}\n"
                      "print(json.dumps(reply))\n")
    return shlex.join([sys.executable, str(script)])


def check_lender(browser, url, slug, models):
    browser.navigate(f"{url}/c/{slug}/summary")
    card = "return document.querySelector('#q4')?.closest('article')?.innerText || ''"
    summary = wait_for("lender advances result on Summary", lambda: (
        text if "Advances" in (text := browser.script(card)) else None))
    assert "Revenue" not in summary and "Not scored" not in summary, summary
    browser.click(f'a[href="/c/{slug}/tracking"]')
    wait_for("lender variance table", lambda: browser.script("return !!document.querySelector('#trk-h')"))
    text = browser.script("return document.body.innerText")
    assert "Market-implied RoE" in text and "Reverse-DCF implied revenue growth" not in text, text
    assert "not scored" not in text.lower() and "isn't scored" not in text.lower(), text
    # the latest quarter on the lender lines, each term said in plain words under the table
    q = browser.script("return [...document.querySelectorAll('#variance tbody tr')].map(r => r.children[0].innerText)")
    assert {"NII", "PPOP", "NIM", "Credit cost", "GNPA %"} <= set(q) and "Revenue" not in q, q
    assert "NII (net interest income): interest earned" in text and "Latest quarter: Q2" in text, text
    # Assert rendered forecast/actual/variance cells, rather than matching glossary words elsewhere.
    rows = browser.script("return [...document.querySelectorAll('section[aria-labelledby=\"trk-h\"] tbody tr')]"
                          ".map(r => [...r.children].map(c => c.innerText))")
    for label in ("NIM", "Credit cost"):
        row = next((r for r in rows if r[0] == label), None)
        assert row is not None and len(row) == 6 and "%" in row[1] and "%" in row[2] and "pp" in row[3], rows
        assert row[1] != row[2], row
    browser.command("POST", "/refresh", {})
    wait_for("lender tracking restored on reload", lambda: browser.script(
        "return !!document.querySelector('#trk-h') && document.body.innerText.includes('Market-implied RoE')"))
    browser.navigate(f"{url}/c/{slug}/forecast")
    browser.click('button[aria-controls="draft"]')
    wait_for("lender document-assumption panel", lambda: browser.script(
        "return !!document.querySelector('#a-draft')"))
    browser.click_text('Read and suggest (about a minute)')
    wait_for('lender cited growth proposal', lambda: browser.script(
        "return !!document.querySelector('#a-draft button[aria-label^=\"Use Loan growth\"]')"))
    path = next((models / slug).glob('*.json'))
    wait_for('lender proposals autosaved', lambda: json.loads(path.read_text()).get('proposals'))
    proposed = json.loads(path.read_text())
    assert math.isclose(proposed['scenarios']['base']['adv_growth']['start'], 0.05), 'AI draft changed inputs without approval'
    browser.click('#a-draft button[aria-label^="Use Loan growth"]')
    wait_for('reviewed lender growth persisted', lambda: math.isclose(
        json.loads(path.read_text())['scenarios']['base']['adv_growth']['start'], 0.18))
    browser.navigate(f"{url}/c/{slug}/note")
    note_text = wait_for("lender research note", lambda: browser.script(
        "return document.body.innerText.includes('Lender thesis') && document.body.innerText"))
    assert 'residual-income' in note_text and 'not supported' not in note_text.lower(), note_text
    browser.click_text('Write the note (about a minute)')
    wait_for('checked lender research note saved', lambda: (
        n if (n := json.loads(path.read_text()).get('note')) and n.get('status') == 'written' else None))
    browser.command('POST', '/refresh', {})
    wait_for('lender note restored after reload', lambda: browser.script(
        "return document.body.innerText.includes('Loan expansion and capital discipline shape the lender outlook')"))
    browser.navigate(f"{url}/c/{slug}/valuation")
    other = wait_for('lender other intrinsic methods', lambda: browser.script(
        "const s = document.querySelector('#other-methods'); s?.scrollIntoView(); return s?.innerText"))
    assert 'Residual income, excess return held' in other and 'Dividend discount' in other and 'PEG' not in other, other
    if os.environ.get('BROWSER_ARTIFACTS'):
        (Path(os.environ['BROWSER_ARTIFACTS']) / 'lender-other-methods.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
    print("OK: lender saved forecast → new annual results → advances Summary → NIM/credit-cost variance → implied RoE → reload")
    print('OK: mocked AI command → cited lender proposal → explicit acceptance → checked research note → reload')


def check_kpis(browser, url, slug):
    browser.navigate(f"{url}/c/{slug}/financials")
    text = wait_for("multi-year operating KPI history", lambda: browser.script(
        "return document.querySelector('#kpis tbody')?.innerText || ''"))
    for expected in ("Headcount", "FY2024", "FY2025", "+25 employees (+25%)"):
        assert expected in text, (expected, text)
    browser.click("#kpis details summary")
    source = browser.script("return document.querySelector('#kpis details[open]')?.innerText || ''")
    assert "p. 12" in source and "Headcount was 125 employees" in source, source
    print("OK: approved FY2024/FY2025 KPI observations → Financials YoY change → accessible source disclosure")


def check_guidance(browser, url, slug, models):
    browser.navigate(f'{url}/c/{slug}/tracking')
    browser.click_text('Record cited guidance')
    form = 'form[aria-label="Record cited management guidance"]'
    wait_for('guidance form', lambda: browser.element(form))
    # Native date inputs differ across OS locales. Set the date through the native
    # input setter and dispatch the same bubbling event React handles for edits.
    browser.script("const e=document.querySelector(arguments[0]); "
                   "Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,arguments[1]); "
                   "e.dispatchEvent(new Event('input',{bubbles:true}));", form + ' input[type="date"]', '2025-03-31')
    browser.keys(form + ' input[type="number"]', '1000')
    browser.keys(form + ' textarea', GUIDANCE_QUOTE)
    path = next((models / slug).glob('*.json'))
    before = json.loads(path.read_text())
    browser.click_text('Check source and guidance')
    wait_for('source-checked guidance ready for review', lambda: browser.script(
        "return [...document.querySelectorAll('button')].some(e=>e.textContent==='Save checked guidance' && !e.disabled)"))
    assert not any(k.startswith('guidance:') for k in json.loads(path.read_text())['notes']), 'Checking guidance saved without review'
    browser.click_text('Save checked guidance')
    def saved_guidance():
        doc = json.loads(path.read_text())
        return doc if any(k.startswith('guidance:') for k in doc['notes']) else None
    saved = wait_for('approved guidance saved to disk', saved_guidance)
    assert saved['scenarios'] == before['scenarios'], 'Guidance changed forecast assumptions'
    wait_for('guidance scored against reported actuals', lambda: browser.script(
        "return /Achieved|Missed/.test(document.querySelector('#guidance tbody')?.innerText || '')"))
    wait_for('research note flagged stale after evidence changes', lambda: browser.script(
        "return document.querySelector('#review-queue')?.innerText.includes('Research note is stale')"))
    browser.command('POST', '/refresh', {})
    wait_for('guidance restored on reload', lambda: browser.script(
        "return document.querySelector('#guidance tbody')?.innerText.includes('FY2025')"))
    browser.click('#guidance details summary')
    text = browser.script("return document.querySelector('#guidance details[open]').innerText")
    assert GUIDANCE_QUOTE in text and '2024-05-01' in text, text
    print('OK: cited guidance → source checks → explicit save → actual comparison → stale-note review queue → reload')


def check_phone(browser, url, bank_slug, industrial_slug):
    browser.command("POST", "/goog/cdp/execute", {"cmd": "Emulation.setDeviceMetricsOverride", "params": {
        "width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True}})
    for slug, page, table in ((bank_slug, "tracking", "section[aria-labelledby='trk-h'] table"),
                              (industrial_slug, "financials", "#kpis table")):
        browser.navigate(f"{url}/c/{slug}/{page}")
        wait_for(f"390px {page} table", lambda: browser.script(
            "return innerWidth === 390 && !!document.querySelector(arguments[0])", table))
        widths = browser.script("return {viewport: innerWidth, page: document.documentElement.scrollWidth, "
                                "body: document.body.scrollWidth}")
        assert widths["page"] <= 391 and widths["body"] <= 391, (page, widths)
    print("OK: 390px lender tracking and KPI history keep table scrolling inside the viewport")


# The library pages: address, the start of the tab title, the rail link that is marked current.
TOP_PAGES = (('/', 'Coverage'), ('/portfolio', 'Portfolio'), ('/screens', 'Screens'), ('/compare', 'Compare companies'), ('/search', 'Search filings'),
             ('/funds', 'Mutual funds'), ('/indices', 'Indices'), ('/ipos', 'IPOs'), ('/market', 'Market today'),
             ('/insiders', 'Insiders & deals'), ('/economy', 'Economy'), ('/add', 'Add company'))


def offline():
    """Cut the server off from exchange, regulator and Yahoo data, as on a machine with no network: every fetch fails
    the way an unreachable site does, and the pages say so. Called in the test server's process before it starts."""
    from backend import sources, yahoo

    def refuse(*args, **kwargs):
        raise sources.Offline("Offline in tests.")

    def no_yahoo(*args, **kwargs):
        raise yahoo.Unavailable("Offline in tests.")
    sources.Client.fetch = refuse
    yahoo._get = no_yahoo


def check_top_pages(browser, url):
    """Each library page opens from its own address with its tab title, its heading and its rail link marked, settles,
    and has no sideways scroll at 390px. A page lost from the routes, the rail or the titles in a merge fails here.
    Exchange data is offline, so a 503 from our own API is expected; any other failed request or script error is not."""
    for width in (1440, 390):
        browser.command("POST", "/goog/cdp/execute", {"cmd": "Emulation.setDeviceMetricsOverride", "params": {
            "width": width, "height": 900, "deviceScaleFactor": 1, "mobile": width < 500}})
        for path, title in TOP_PAGES:
            browser.navigate(url + path)
            wait_for(f"{path} at {width}px", lambda: browser.script(
                "return document.title.startsWith(arguments[0] + ' · ') && !!document.querySelector('#page-h')?.textContent", title))
            wait_for(f"{path} settles", lambda: browser.script("return !document.querySelector('[aria-busy=\"true\"]')"))
            if width > 500:
                here = browser.script("return document.querySelector('.rail-nav a[aria-current=\"page\"]')?.getAttribute('href')")
                assert here == path, (path, here)
            else:
                size = browser.script("return [innerWidth, document.documentElement.scrollWidth]")
                assert max(size) <= width + 1, (path, size)
    # a file picker hidden in its button-styled label (Portfolio's upload): Tab to it and the label shows the focus
    browser.navigate(url + "/portfolio")
    wait_for("portfolio upload", lambda: browser.script(
        "const d = document.querySelector('.pf-paste'); if (d) { d.open = true; d.querySelector('summary').focus() } return !!d"))
    tab = {"actions": [{"type": "key", "id": "k", "actions": [{"type": "keyDown", "value": ""}, {"type": "keyUp", "value": ""}]}]}
    for _ in range(3):
        browser.command("POST", "/actions", tab)
        if browser.script("return document.activeElement?.type") == "file":
            break
    assert browser.script("return getComputedStyle(document.activeElement.closest('label')).outlineStyle") == "solid", "no visible focus"
    errors = [r for r in browser.command("POST", "/log", {"type": "browser"})
              if r.get("level") == "SEVERE" and "status of 503" not in r["message"]]
    assert not errors, f"Browser console errors on the library pages: {errors}"
    print(f"OK: {len(TOP_PAGES)} library pages open by address with title, heading and rail link, no errors, no sideways scroll at 390px")


def check_tags(browser, url, models):
    """Pick both companies on Coverage, tag them in one go, then filter and group by the tag from the address, and run
    Screens on it: the tag is kept in tags.json and the view in the address."""
    browser.navigate(url + "/")
    n = wait_for("coverage rows", lambda: browser.script("return document.querySelectorAll('.c-pick').length"))
    browser.click_text(f"Pick all {n} shown")
    browser.click_text("Tag or add to a list")
    browser.keys('.tag-ed input[list]', "Core")
    browser.click_text("Add tag")
    book = wait_for("tags saved", lambda: (models / "tags.json").is_file() and json.loads((models / "tags.json").read_text()))
    assert list(book["tags"].values()) == [["Core"]] * n, book
    browser.navigate(url + "/?tag=Core&group=sector")
    wait_for("grouped by sector", lambda: browser.script("return document.querySelectorAll('.cov-g').length") >= 1)
    assert browser.script("return document.querySelectorAll('.cov-row .c-tag').length") == n
    assert browser.script("return location.search") == "?tag=Core&group=sector", "the view stays in the address"
    browser.navigate(url + "/screens?tag=Core")
    wait_for("screen runs on the tag", lambda: browser.script("return document.querySelector('#scr-on')?.value") == "tag:Core")
    print("OK: tag every company at once; Coverage filters and groups by the tag from the address; Screens runs on it")


def check_library_views(browser, url, slug, bank_slug):
    """What the library pages say matches what they do: Insiders doesn't call companies without an NSE symbol "not
    read yet"; Compare's chart tags tell two names apart and its margin key leaves out the lender it doesn't draw;
    Search filings with a tag that has no documents says so and searches nothing."""
    browser.command("POST", "/goog/cdp/execute", {"cmd": "Emulation.setDeviceMetricsOverride", "params": {
        "width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False}})
    browser.navigate(url + "/insiders")
    answer = wait_for("insiders headline", lambda: browser.script(
        "const t = document.querySelector('main').innerText; return t.includes('promoters bought') && t"))
    assert "no NSE symbol" in answer and "been read yet" not in answer, answer
    browser.navigate(f"{url}/compare?c={slug},{bank_slug}")
    wait_for("compare charts", lambda: browser.script("return document.querySelectorAll('.cmp-chart').length") == 2)
    tags = browser.script("return [...document.querySelectorAll('section[aria-labelledby=cmp-rev-h] .lvl-t')].map(t => t.textContent)")
    assert len(tags) == 2 and len(set(tags)) == 2, tags
    key = browser.script("return document.querySelector('section[aria-labelledby=cmp-mar-h] .cmp-key').innerText")
    assert "Test Industries" in key and "Test Bank" not in key, key
    # Compare an index's companies: no company here has an NSE symbol, so none is in it and the picks are cleared
    browser.script("const s = [...document.querySelectorAll('main select')].find(s => s.querySelector('option[value^=\"index:\"]')); "
                   "Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(s, 'index:Nifty 50'); "
                   "s.dispatchEvent(new Event('change', {bubbles: true}))")
    wait_for("compare an index", lambda: "Nifty 50: no company in your library" in browser.script("return document.querySelector('main').innerText"))
    browser.navigate(url + "/search?tag=Nobody")
    wait_for("search for a tag without documents", lambda: "No company tagged “Nobody” has documents attached." in browser.script(
        "return document.querySelector('main').innerText"))
    browser.keys('input[type="search"]', "advances")
    browser.click_text("Search")
    assert not browser.script("return document.querySelector('.srch-out').innerText.trim()"), "nothing to search, so no result line"
    # the rail's Search filings link, from the same page: the tag goes with the address, not left behind in the page
    browser.script("document.querySelector('.rail-nav a[href=\"/search\"]').click()")
    wait_for("search without the tag", lambda: browser.script("return location.search") == "" and "Nobody" not in browser.script(
        "return document.querySelector('main').innerText"))
    browser.command("POST", "/back", {})
    wait_for("back to the tag", lambda: "No company tagged “Nobody”" in browser.script("return document.querySelector('main').innerText"))
    # Coverage by an index (the index page's link): picked from the address; no company here has an NSE symbol, so none is in it
    browser.navigate(url + "/?index=Nifty%2050")
    shown = wait_for("coverage by index", lambda: browser.script(
        "const t = document.querySelector('main').innerText; return t.includes('No company matches') && t"))
    assert "none is in Nifty 50" in shown and re.search(r"\D0 of \d+ companies in Nifty 50", shown), shown
    assert browser.script("return document.querySelector('.cov-org select').value") == "index:Nifty 50"
    print("OK: Insiders, Compare and Search filings say what they do (no-symbol companies, distinct chart tags, empty tag); "
          "a library page reads its address again on each visit; Coverage filters by an index")


def check_design(browser, url, slug):
    """Check principal research pages at desktop, laptop and phone widths.

    BROWSER_ARTIFACTS optionally saves screenshots from this disposable test session
    for visual review. No screenshots of the user's model library are collected.
    """
    artifact_path = os.environ.get('BROWSER_ARTIFACTS')
    artifacts = Path(artifact_path) if artifact_path else None
    if artifacts:
        artifacts.mkdir(parents=True, exist_ok=True)
    pages = (('coverage', '/'), ('summary', f'/c/{slug}/summary'),
             ('valuation', f'/c/{slug}/valuation'), ('forecast', f'/c/{slug}/forecast'),
             ('financials', f'/c/{slug}/financials'),
             ('statements', f'/c/{slug}/statements/profit-and-loss'))
    for width in (1440, 1024, 390):
        browser.command('POST', '/goog/cdp/execute', {'cmd': 'Emulation.setDeviceMetricsOverride', 'params': {
            'width': width, 'height': 1000 if width > 760 else 844, 'deviceScaleFactor': 1, 'mobile': width <= 760}})
        for page, route in pages:
            browser.navigate(url + route)
            wait_for(f'{width}px {page} renders', lambda: browser.script(
                "return document.querySelector('#page-h')?.textContent && document.querySelector('main')"))
            if page != 'coverage':
                wait_for(f'{width}px {page} calculation completed', lambda: browser.script(
                    "return !!document.querySelector('button[aria-label=\"Download as Excel, with live formulas\"]:not(:disabled)')"))
            widths = browser.script('return {viewport:innerWidth, page:document.documentElement.scrollWidth, body:document.body.scrollWidth}')
            assert max(widths['page'], widths['body']) <= width + 1, (page, width, widths)
            if width > 760:
                selected = browser.script("return [...document.querySelectorAll('.rail-nav a[aria-current] .rn:not(.warn)')]"
                                          ".map(e=>({text:e.textContent,color:getComputedStyle(e).color,background:getComputedStyle(e.closest('a')).backgroundColor}))")
                assert all(s['color'] != s['background'] and s['color'] not in ('rgb(255, 255, 255)', 'rgba(0, 0, 0, 0)') for s in selected), selected
            if artifacts:
                (artifacts / f'{page}-{width}.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
            if page == 'valuation':  # the dividend discount and residual income beside the DCF, with the cross-checks
                other = wait_for(f'{width}px other intrinsic methods', lambda: browser.script(
                    "const s = document.querySelector('#other-methods'); s?.scrollIntoView(); return s?.innerText"))
                assert 'Dividend discount' in other and 'Residual income' in other and 'PEG' in other, other
                if artifacts:
                    (artifacts / f'other-methods-{width}.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
        if width == 1440:
            browser.click('button[aria-label="Switch light or dark theme"]')
            assert browser.script("return document.documentElement.dataset.theme") == 'dark'
            if artifacts:
                (artifacts / 'statements-dark.png').write_bytes(base64.b64decode(browser.command('GET', '/screenshot')))
            browser.click('button[aria-label="Switch light or dark theme"]')
    print('OK: coverage, summary, valuation, forecast, financials and statements at 1440px, 1024px and 390px; theme switch')


def check_workbook_review(browser, url, temp, models):
    """Add company with an analyst's own workbook: the review before saving shows where each line came from; cash is
    pointed at one row (two clicks), the company saved with it, and the next file of the layout gets it by itself."""
    from tests.test_import_workflow import CASH, CASH_CELLS, PICK
    from tests.test_workbook import _book, separate
    first, later = temp / "Review Co model.xlsx", temp / "Review Co model FY24.xlsx"
    first.write_bytes(_book(separate()).getvalue())
    later.write_bytes(_book(separate(years=["FY 21-22 A", "FY 22-23 A", "FY 23-24 A", "FY 24-25 E", "FY 25-26 E"], times=2)).getvalue())
    browser.navigate(url + "/add#upload")
    browser.keys('#upload input[type="file"]', str(first))
    wait_for("the review before saving", lambda: browser.script("return !!document.querySelector('#wbp-h')"), seconds=60)
    widths = browser.script("return [innerWidth, document.documentElement.scrollWidth, document.body.scrollWidth]")
    assert max(widths[1:]) <= widths[0] + 1, widths  # the table scrolls inside its frame, never the page
    browser.command("POST", "/goog/cdp/execute", {"cmd": "Emulation.setDeviceMetricsOverride", "params": {
        "width": 1440, "height": 1100, "deviceScaleFactor": 1, "mobile": False}})
    assert browser.script(CASH_CELLS) == ["40", "50", "70"], browser.script(CASH_CELLS)
    browser.script(PICK, CASH, "Balance Sheet!A9")
    wait_for("cash read from the one row", lambda: browser.script(CASH_CELLS) == ["30", "40", "60"], seconds=30)
    browser.click_text("Create company")
    wait_for("reviewed workbook saved", lambda: browser.script("return location.pathname.endsWith('/summary')"), seconds=60)
    saved = wait_for("reviewed workbook on disk", lambda: list(models.glob("review-co/*.json")))
    assert json.loads(saved[0].read_text())["company"]["hist"][-1]["cash"] == 60
    browser.navigate(url + "/add#upload")
    browser.keys('#upload input[type="file"]', str(later))
    wait_for("saved choice applied", lambda: browser.script(
        "return document.querySelector('.wb-review')?.innerText.includes('Your saved choices for this layout were applied')"), seconds=60)
    assert browser.script(CASH_CELLS) == ["60", "80", "120"], browser.script(CASH_CELLS)
    browser.click_text("Cancel")
    print("OK: an analyst workbook is checked before saving; a repointed line is saved and sticks to the layout")


def main():
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    driver = shutil.which("chromedriver")
    if not chromium or not driver:
        raise SystemExit("Browser smoke test requires chromium and chromedriver on PATH.")
    if not (ROOT / "web/dist/index.html").is_file():
        raise SystemExit("Build the frontend first: cd web && npm run build")
    with tempfile.TemporaryDirectory(prefix="stock-model-browser-") as folder:
        temp = Path(folder)
        models, downloads = temp / "models", temp / "downloads"
        downloads.mkdir()
        source = temp / "synthetic.xlsx"
        fake_export(source)
        bank_slug = seed_lender(models)
        app_port, driver_port = free_port(), free_port()
        url = f"http://127.0.0.1:{app_port}"
        browser = Browser(driver_port)
        processes = []
        with (temp / "server.log").open("w+") as app_log, (temp / "driver.log").open("w+") as driver_log:
            try:
                # Set MODELS before uvicorn starts; scheduler and every storage path use it.
                code = ("import sys; from pathlib import Path; from backend import server; import uvicorn; "
                        "from tests.test_browser import offline; offline(); server.MODELS=Path(sys.argv[1]); "
                        "uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[2]))")
                env = {**os.environ, "AUTO_CHECKS": "0", "LLM_CMD": mock_ai_command(temp)}
                processes.append(subprocess.Popen([sys.executable, "-u", "-c", code, str(models), str(app_port)],
                                                  cwd=ROOT, env=env, stdout=app_log, stderr=subprocess.STDOUT))
                processes.append(subprocess.Popen([driver, f"--port={driver_port}", "--allowed-ips=127.0.0.1"],
                                                  stdout=driver_log, stderr=subprocess.STDOUT))
                wait_for("chromedriver startup", lambda: browser.request("GET", "/status"))
                def app_ready():
                    with browser.http.open(url + "/api/models", timeout=2) as response:
                        return response.status == 200
                wait_for("isolated server startup", app_ready)
                session = browser.request("POST", "/session", {"capabilities": {"alwaysMatch": {
                    "browserName": "chrome", "goog:chromeOptions": {
                        "binary": chromium,
                        "args": ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                                 "--window-size=1440,1100", f"--user-data-dir={temp / 'profile'}"],
                        "prefs": {"download.default_directory": str(downloads),
                                  "download.prompt_for_download": False}},
                    "goog:loggingPrefs": {"browser": "ALL"}}}})
                browser.session = session["sessionId"]
                browser.command("POST", "/timeouts", {"pageLoad": 20000, "script": 10000})
                browser.navigate(url + "/add#upload")
                # the first-visit question (Simple or Pro view): "I work in finance" keeps every page and term
                browser.click('.view-pick .vp-act button:last-child')
                assert browser.script("return localStorage.getItem('financial-model:view')") == 'pro'
                assert not browser.script("return document.querySelector('.view-pick')")
                browser.keys('input[type="file"]', str(source))
                wait_for("uploaded company's summary", lambda: browser.script(
                    "return location.pathname.endsWith('/summary') && document.body.innerText.includes('Test Industries')"))
                saved = wait_for("initial autosave", lambda: list(models.glob("test-industries-ltd/*.json")))
                doc = json.loads(saved[0].read_text())
                before = doc["scenarios"]["base"]["growth"]["start"]
                slug = saved[0].parent.name
                browser.click(f'a[href="/c/{slug}/forecast"]')
                browser.click("#a-growth > button")
                selector = '#a-growth [role="slider"]'
                before_ui = browser.script("return Number(document.querySelector(arguments[0]).getAttribute('aria-valuenow'))", selector)
                browser.keys(selector, "\ue014")  # WebDriver ArrowRight: genuine keyboard input.
                expected = round((before + 0.001) / 0.001) * 0.001
                def edited_saved():
                    current = json.loads(saved[0].read_text())
                    growth = current["scenarios"]["base"]["growth"]["start"]
                    return current if math.isclose(growth, expected, abs_tol=1e-9) else None
                wait_for("keyboard edit persisted by autosave", edited_saved)
                after_ui = browser.script("return Number(document.querySelector(arguments[0]).getAttribute('aria-valuenow'))", selector)
                assert after_ui > before_ui, (before_ui, after_ui)
                browser.command("POST", "/refresh", {})
                wait_for("forecast restored on reload", lambda: browser.script("return !!document.querySelector('#a-growth > button')"))
                browser.click("#a-growth > button")
                restored = browser.script("return Number(document.querySelector(arguments[0]).getAttribute('aria-valuenow'))", selector)
                assert math.isclose(restored, after_ui, abs_tol=1e-9), (restored, after_ui)
                export = 'button[aria-label="Download as Excel, with live formulas"]'
                wait_for("projection ready to export", lambda: browser.script(
                    "return [...document.querySelectorAll(arguments[0])].some(e => !e.disabled)", export))
                browser.click(export)
                workbook = wait_for("completed Excel download", lambda: next(downloads.glob("*.xlsx"), None))
                wb = openpyxl.load_workbook(io.BytesIO(workbook.read_bytes()), data_only=False)
                assert {"Assumptions", "Scenario Analysis", "Valuation", "Income Statement", "Balance Sheet", "Cash Flow Statement"} <= set(wb.sheetnames), wb.sheetnames
                formulas = [c.value for name in ("Assumptions", "Income Statement", "Balance Sheet") for row in wb[name] for c in row if c.data_type == "f"]
                assert any("CHOOSE(" in f for f in formulas), "Model has no live scenario-selector formulas"
                growth_rows = [row for row in wb["Scenario Analysis"] if row[0].value == "Revenue growth"]
                assert growth_rows and math.isclose(growth_rows[0][1].value, expected, abs_tol=1e-9), \
                    "Export lost the base scenario's edited first-year growth input"
                # Seed approved evidence only in the throwaway library, then open it afresh via the UI.
                evidence_doc = json.loads(saved[0].read_text())
                evidence_doc["notes"] = {f"ar:kpis:FY{year}": {
                    "year": f"FY{year}", "file": f"Annual report FY{year}.pdf", "rows": [{
                        "label": "Headcount", "unit": "employees", "amount": amount,
                        "page": 12, "quote": f"Headcount was {amount} employees"}]}
                    for year, amount in ((2024, 100), (2025, 125))}
                saved[0].write_text(json.dumps(evidence_doc))
                check_lender(browser, url, bank_slug, models)
                check_guidance(browser, url, bank_slug, models)
                check_kpis(browser, url, slug)
                check_phone(browser, url, bank_slug, slug)
                check_design(browser, url, slug)
                check_workbook_review(browser, url, temp, models)
                logs = browser.command("POST", "/log", {"type": "browser"})
                errors = [r for r in logs if r.get("level") == "SEVERE"]
                assert not errors, f"Browser console errors: {errors}"
                check_top_pages(browser, url)
                check_tags(browser, url, models)
                check_library_views(browser, url, slug, bank_slug)
                print("OK: browser upload → summary → keyboard forecast edit → disk autosave → reload → live-formula Excel download")
                print(f"Growth {before:.4%} → {expected:.4%}; {len(formulas)} live Model formulas; temporary library only")
            except Exception:
                if browser.session:
                    with contextlib.suppress(Exception):
                        print("Browser URL:", browser.command("GET", "/url"), file=sys.stderr)
                        print("Browser text:", browser.script("return document.body.innerText")[-5000:], file=sys.stderr)
                        print("Browser console:", browser.command("POST", "/log", {"type": "browser"}), file=sys.stderr)
                for name, log in (("Server", app_log), ("Chromedriver", driver_log)):
                    log.flush()
                    log.seek(0)
                    print(f"{name} log:\n{log.read()[-6000:]}", file=sys.stderr)
                raise
            finally:
                if browser.session:
                    with contextlib.suppress(Exception):
                        browser.command("DELETE", "")
                for process in reversed(processes):
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


if __name__ == "__main__":
    main()
