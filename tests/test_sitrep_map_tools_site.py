import pytest

from test_sitrep_map_controls_site import compact_page


def tools(page):
    page.locator('#board').tap()
    page.locator('#draw-tools').tap()


def start(page, kind):
    tools(page)
    page.locator('#map-tool-menu [data-tool=' + kind + ']').tap()


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_map_ruler(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = compact_page(browser, *site, suffix, errors)
        overlay = page.locator('#map-marks')
        route = overlay.locator('[data-kind=ruler]')
        status = page.locator('#map-tool-bar [role=status]')
        save = page.locator('#mark-save')
        start(page, 'ruler')
        overlay.tap(position=dict(x=140, y=225))
        api.expect(save).to_be_disabled()
        overlay.tap(position=dict(x=205, y=260))
        api.expect(save).to_be_enabled()
        first = status.inner_text()
        assert 'km / ' in first and first.endswith(' NM')
        overlay.tap(position=dict(x=228, y=230))
        total = status.inner_text()
        km, _, _, nm, _ = total.split()
        assert float(km) > float(first.split()[0]) > 0
        assert float(km) / 1.852 == pytest.approx(float(nm), abs=.1)
        page.locator('#mark-undo').tap()
        api.expect(status).to_have_text(first)
        overlay.tap(position=dict(x=228, y=230))
        save.tap()
        api.expect(page.locator('#map-tool-bar')).to_be_hidden()
        api.expect(route.locator('text')).to_have_text(total)
        assert overlay.evaluate('el => getComputedStyle(el).pointerEvents') == 'none'
        points = route.locator('circle').evaluate_all('els => els.map(el => [el.cx.baseVal.value,el.cy.baseVal.value])')
        assert len(points) == 3
        for actual, expected in zip(points, [(140, 225), (205, 260), (228, 230)]):
            assert actual == pytest.approx(expected, abs=2)
        page.reload()
        api.expect(route.locator('text')).to_have_text(total)
        tools(page)
        page.locator('#mark-list summary').tap()
        api.expect(page.locator('#mark-list details div')).to_have_count(2)
        page.locator('#mark-list [data-action=locate]').tap()
        page.wait_for_function('''() => {
            const line = document.querySelector('#map-marks [data-kind=ruler] polyline');
            return line && line.getBBox().width > 110;
        }''')
        api.expect(route.locator('text')).to_have_text(total)
        tools(page)
        page.locator('#mark-clear').tap()
        api.expect(route).to_have_count(1)
        page.locator('#mark-confirm').tap()
        api.expect(route).to_have_count(0)
        page.reload()
        api.expect(overlay).to_be_attached()
        api.expect(overlay.locator('g')).to_have_count(0)
        assert not errors
        browser.close()


@pytest.mark.browser
def test_map_notes_and_areas(site):
    api = pytest.importorskip('playwright.sync_api')
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = compact_page(browser, *site, '?simple', errors)
        overlay = page.locator('#map-marks')
        save = page.locator('#mark-save')
        start(page, 'area')
        overlay.tap(position=dict(x=90, y=185))
        overlay.tap(position=dict(x=180, y=300))
        save.tap()
        api.expect(overlay.locator('polygon')).to_have_count(1)
        api.expect(overlay.locator('[data-kind=area] text')).to_contain_text('km\u00b2')
        start(page, 'pin')
        page.locator('#mark-center').tap()
        page.keyboard.press('Escape')
        api.expect(overlay.locator('[data-kind=pin]')).to_have_count(0)
        start(page, 'note')
        page.locator('#mark-center').tap()
        api.expect(save).to_be_disabled()
        literal = '<b>My note</b>'
        page.locator('#mark-text').fill(literal)
        save.tap()
        page.evaluate('''() => {
            const key = Object.keys(localStorage).find(k => k.includes('marks:'));
            const rows = JSON.parse(localStorage.getItem(key));
            rows.push({kind:'pin', points:[[0,100]], label:''}, {kind:'constructor', points:[], label:''});
            localStorage.setItem(key,JSON.stringify(rows));
        }''')
        page.reload()
        api.expect(overlay.locator('g')).to_have_count(2)
        api.expect(overlay.locator('[data-kind=note] text')).to_have_text(literal)
        tools(page)
        api.expect(page.locator('#mark-list strong').last).to_have_text(literal)
        api.expect(page.locator('#mark-list b')).to_have_count(0)
        page.locator('#mark-list [data-action=remove]').first.tap()
        api.expect(overlay.locator('polygon')).to_have_count(0)
        api.expect(overlay.locator('[data-kind=note]')).to_have_count(1)
        assert not errors
        browser.close()
