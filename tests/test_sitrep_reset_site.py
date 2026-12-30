import pytest

from test_sitrep_tracks_site import track_site


def marker_positions(page):
    markers = page.locator('#map .vehicle, #map .region-pin, #map .observation')
    return markers.evaluate_all('''items => items.flatMap(item =>
        [parseFloat(item.style.left),parseFloat(item.style.top)])''')


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_reset_view(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    track_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        flight = page.locator('.vehicle[aria-label="First report"]')
        flight.wait_for()
        initial = marker_positions(page)
        flight.tap()
        page.get_by_role('button', name='Locate on map').tap()
        api.expect(page.locator('.vehicle[data-category=maritime]')).to_have_count(0)
        page.get_by_role('button', name='Show list').tap()
        page.locator('#query').fill('First report')
        page.locator('#week').tap()
        page.locator('#category').select_option('aviation')
        page.get_by_role('button', name='Full map').tap()
        page.locator('#fit').tap()
        api.expect(page.locator('#query')).to_have_value('')
        api.expect(page.locator('#day')).to_have_attribute('aria-pressed', 'true')
        api.expect(page.locator('#category')).to_have_value('')
        api.expect(page.locator('.vehicle.located')).to_have_count(0)
        assert marker_positions(page) == pytest.approx(initial, abs=.1)
        page.goto(url + suffix)

        def world_ready():
            page.wait_for_selector('#flat' if suffix else '#globe canvas')
            if not suffix:
                page.locator('#flat').wait_for(state='detached')
            page.wait_for_selector('#map .vehicle')

        world_ready()
        page.locator('#night').tap()
        page.locator('#grid').tap()
        page.locator('#layers [data-category=maritime]').tap()
        page.locator('#layers [data-category=circling]').tap()
        page.set_viewport_size(dict(width=530, height=850))
        page.locator('#plus').tap()
        page.locator('#reset').tap()
        for selector in ('#grid', '#night', '#layers [data-category=maritime]'):
            api.expect(page.locator(selector)).to_have_attribute('aria-pressed', 'true')
        api.expect(page.locator('#layers [data-category=circling]')).to_have_attribute('aria-pressed', 'false')
        after = marker_positions(page)
        page.reload()
        world_ready()
        assert marker_positions(page) == pytest.approx(after, abs=.1)
        assert not errors
        browser.close()
