import pytest

from test_sitrep_site import ITEM, OTHER, TIME, build


def open_notebook(page):
    page.locator('#board').tap()
    page.locator('#journal').tap()


@pytest.mark.browser
def test_sitrep_notebook(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    monkeypatch.setattr('common.CACHE', str(directory.parent / 'cache'))
    db, _ = build(directory)
    db.close()
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.add_init_script('Date.now = () => %d' % (TIME * 1000))
        page.goto(url + '?simple')
        page.wait_for_selector('.simple-map')
        open_notebook(page)
        entries = page.locator('#evidence-list [data-evidence]')
        api.expect(entries).to_have_count(0)
        question = 'Which report came first?'
        notes = 'Check both sources.\n<img src=x onerror=alert(1)>'
        page.locator('#case-question').fill(question)
        page.locator('#case-notes').fill(notes)
        key = 'sitrep:/notebook:jamaica'
        assert page.evaluate('key => localStorage.getItem(key)', key) is None
        page.locator('#case-save').tap()
        page.locator('#close').tap()
        page.locator('#expand').tap()
        for item, count in [(ITEM, 1), (ITEM, 1), (OTHER, 2)]:
            page.locator('#feed .row').filter(has_text=item['title']).tap()
            page.locator('#save-evidence').tap()
            api.expect(entries).to_have_count(count)
            api.expect(entries.last.locator('.case-credit')).to_contain_text('Test source')
            if count == 1:
                page.locator('#close').tap()
        api.expect(entries.first.locator('[data-action=up]')).to_be_disabled()
        entries.last.locator('[data-action=up]').tap()
        titles = [OTHER['title'], ITEM['title']]
        api.expect(entries.locator('h3')).to_have_text(titles)
        page.reload()
        page.wait_for_selector('.simple-map')
        open_notebook(page)
        api.expect(page.locator('#case-question')).to_have_value(question)
        api.expect(page.locator('#case-notes')).to_have_value(notes)
        api.expect(entries.locator('h3')).to_have_text(titles)
        with page.expect_download() as download:
            entries.first.locator('[data-action=png]').tap()
        assert download.value.suggested_filename == 'cheyenne-01.png'
        assert download.value.path().read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
        page.evaluate('() => {window.print = () => {window.printRequested = true;};}')
        page.locator('#case-print').tap()
        assert page.evaluate('window.printRequested')
        page.emulate_media(media='print')
        report = page.locator('#notebook-report')
        api.expect(report).to_be_visible()
        api.expect(report.locator('h1')).to_have_text(question)
        api.expect(report.locator('h3')).to_have_text(titles)
        api.expect(report).to_contain_text(notes)
        api.expect(report.locator('img, a')).to_have_count(0)
        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
        page.emulate_media(media='screen')
        api.expect(report).to_have_count(0)
        entries.first.locator('[data-action=remove]').tap()
        api.expect(entries.locator('h3')).to_have_text([ITEM['title']])
        page.evaluate("key => localStorage.setItem(key, '{}')", key)
        page.locator('#case-save').tap()
        api.expect(page.locator('.case-status')).to_contain_text('Another tab')
        page.locator('#close').tap()
        open_notebook(page)
        api.expect(page.locator('#detail')).to_contain_text('Cannot read')
        assert page.evaluate('key => localStorage.getItem(key)', key) == '{}'
        assert not errors
        browser.close()
