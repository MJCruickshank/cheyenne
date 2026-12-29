import json
from urllib.parse import unquote, urlsplit

import pytest

from test_sitrep_map_controls_site import compact_page


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_board_search_and_link(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = compact_page(browser, *site, suffix, errors)
        page.keyboard.press('/')
        search = page.locator('#locate')
        api.expect(search).to_be_focused()
        search.fill('Sample Marine')
        results = page.locator('#locate-results')
        api.expect(results).to_contain_text('Test ship')
        search.fill('89, 180')
        api.expect(results).to_contain_text('Outside')
        search.fill('22.95, -82.2')
        results.locator('button').tap()
        api.expect(page.locator('#panel')).to_be_hidden()
        page.locator('#craft').select_option('civilian')
        page.locator('#periods [value="2"]').tap()
        page.locator('#layers').tap()
        page.locator('#hide-stale').check()
        page.locator('#layers').tap()
        page.locator('#board').tap()
        page.locator('#share-view').tap()
        link = page.locator('#view-link').input_value()
        parts = urlsplit(link)
        assert not (parts.query or parts.username or parts.password)
        assert 'Sample' not in link and 'MMSI' not in link
        view = json.loads(unquote(parts.fragment.removeprefix('view=')))
        assert view['period'] == 2 and view['hideStale']
        assert view['craft'] == 'civilian'
        page.goto('about:blank')
        page.goto(site[1] + suffix + '#' + parts.fragment)
        api.expect(page.locator('#craft')).to_have_value('civilian')
        api.expect(page.locator('#periods [value="2"]')).to_have_attribute('aria-pressed', 'true')
        api.expect(page.locator('#hide-stale')).to_be_checked()
        page.locator('#fit').tap()
        api.expect(page.locator('#craft')).to_have_value('all')
        page.goto('about:blank')
        page.goto(site[1] + suffix + '#view=%7B%22invalid')
        page.wait_for_selector('#map .vehicle')
        api.expect(page.locator('#craft')).to_have_value('all')
        assert not errors
        browser.close()


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_contents_follow_map(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = compact_page(browser, *site, suffix, errors)
        military = page.locator('#map .vehicle.with-military')
        api.expect(military).to_have_count(1)
        contents = page.locator('#contents')
        for choice, count in [('all', 3), ('civilian', 1)]:
            page.locator('#craft').select_option(choice)
            page.locator('#board').tap()
            page.locator('#in-view').tap()
            api.expect(contents.locator('[data-category=aviation]')).to_have_count(count)
            api.expect(contents.locator('[data-category=maritime]')).to_have_count(1)
            page.locator('#contents-filter').select_option(label='Ships (1)')
            api.expect(contents.locator('.row')).to_have_count(1)
            page.locator('#close').tap()
        api.expect(military).to_have_count(0)
        page.locator('#board').tap()
        page.locator('#map-key').tap()
        api.expect(page.locator('.board-key')).to_contain_text('military')
        assert not errors
        browser.close()
