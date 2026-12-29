import pytest

from test_sitrep_site import transport_site


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_craft_filter(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    transport_site(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url + suffix)
        page.wait_for_selector('#map .vehicle')
        select = page.locator('#craft')
        api.expect(select).to_have_value('all')

        def count(layer, value):
            api.expect(page.locator('#facts [data-layer=' + layer + '] b')).to_have_text(str(value))

        turns = page.locator('#turns').bounding_box()
        anomaly = page.locator('[data-layer=anomaly]').bounding_box()
        power = page.locator('[data-layer=power]').bounding_box()
        internet = page.locator('[data-layer=internet]').bounding_box()
        planes = page.locator('[data-layer=air-total]').bounding_box()
        ships = page.locator('[data-layer=ship-total]').bounding_box()
        assert turns['y'] == anomaly['y'] == power['y'] == internet['y'] < planes['y'] < ships['y']
        assert power['x'] < internet['x'] < turns['x'] < anomaly['x']
        assert ships['x'] == planes['x'] == power['x']
        page.locator('#periods [value="3"]').tap()
        for choice, air, sea, unknown in [('exclude', 2, 0, 1), ('military', 1, 0, 0),
                                         ('unknown', 1, 0, 1), ('civilian', 1, 1, 0), ('all', 3, 1, 1)]:
            select.select_option(choice)
            count('air-total', air)
            count('ship-total', sea)
            count('unknown', unknown)
            api.expect(page.locator('#periods [value="3"]')).to_have_attribute('aria-pressed', 'true')
        select.select_option('exclude')
        api.expect(page.locator('#map .vehicle[data-kind=civilian]')).to_have_count(0)
        page.get_by_role('button', name='Show list').tap()
        api.expect(page.locator('#feed .row')).to_have_count(2)
        page.locator('#fit').tap()
        api.expect(select).to_have_value('all')
        api.expect(page.locator('#feed .row')).to_have_count(4)
        for width in (320, 375, 390):
            page.set_viewport_size(dict(width=width, height=700))
            assert page.locator('#tools').evaluate('el => el.scrollWidth <= el.clientWidth')
        browser.close()
