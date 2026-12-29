import pytest

from test_regions import sample_region
import test_sitrep_tracks_site as tracks
from test_sitrep_reset_site import marker_positions


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_start_area(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site

    def region():
        return dict(sample_region(), view_bbox=[-83, 22, -81.4, 23.9])

    monkeypatch.setattr(tracks, 'sample_region', region)
    tracks.track_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        area = page.locator('#area')
        flights = page.locator('#facts [data-layer=air-total] b')
        hour = page.locator('#periods [value="1"]')
        api.expect(area).to_have_text('Full area')
        api.expect(flights).to_have_text('1')
        initial = marker_positions(page)
        hour.tap()
        area.tap()
        api.expect(area).to_have_text('Start area')
        api.expect(flights).to_have_text('2')
        api.expect(hour).to_have_attribute('aria-pressed', 'true')
        page.locator('#map .vehicle.circling').tap()
        api.expect(area).to_be_hidden()
        page.locator('#track-back').tap()
        api.expect(area).to_be_visible()
        api.expect(flights).to_have_text('2')
        area.tap()
        api.expect(flights).to_have_text('1')
        api.expect(hour).to_have_attribute('aria-pressed', 'true')
        area.tap()
        page.locator('#fit').tap()
        api.expect(area).to_have_text('Full area')
        api.expect(flights).to_have_text('1')
        api.expect(page.locator('#day')).to_have_attribute('aria-pressed', 'true')
        assert marker_positions(page) == pytest.approx(initial, abs=.1)
        page.set_viewport_size(dict(width=320, height=568))
        page.locator('#layers').tap()
        page.locator('#lang').tap()
        page.locator('#layers').tap()
        api.expect(area).to_have_text('Zona completa')
        assert area.evaluate('''item => {
            const clock = document.getElementById('health').getBoundingClientRect();
            const r = item.getBoundingClientRect();
            return r.left >= 0 && r.right <= clock.left && clock.right <= innerWidth;
        }''')
        area.tap()
        api.expect(area).to_have_text('Zona inicial')
        api.expect(flights).to_have_text('2')
        if not suffix:
            page.locator('.maplibregl-canvas').dispatch_event('webglcontextlost')
            page.wait_for_selector('.simple-map')
            api.expect(flights).to_have_text('2')
            area.tap()
            api.expect(flights).to_have_text('1')
        page.goto(url + 'xx/?text')
        api.expect(page.locator('#events')).to_be_visible()
        api.expect(area).to_be_hidden()
        assert not errors
        browser.close()
