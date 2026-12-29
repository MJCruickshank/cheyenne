import pytest

from test_sitrep_tracks_site import track_site


@pytest.mark.browser
def test_phone_perspective(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site

    track_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True,
                                reduced_motion='reduce')
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        toggle = page.locator('#view-3d')
        north = page.locator('#view-north')
        for path, reset, flat in [('xx/', '#fit', '.simple-map'), ('', '#reset', '#flat')]:
            page.goto(url + path + '?simple')
            page.wait_for_selector(flat)
            api.expect(toggle).to_be_hidden()
            api.expect(north).to_be_hidden()
            page.goto(url + path)
            page.wait_for_selector('.maplibregl-canvas')
            api.expect(toggle).to_be_in_viewport(ratio=1)
            api.expect(toggle).to_have_text('3D')
            toggle.tap()
            api.expect(toggle).to_have_text('2D')
            api.expect(toggle).to_have_attribute('aria-pressed', 'true')
            api.expect(north).to_be_in_viewport(ratio=1)
            if path:
                flight = page.locator('#map .vehicle.circling')
                flight.tap()
                api.expect(page.locator('#track-card')).to_be_visible()
                page.locator('.track-fit').tap()
                api.expect(flight).to_be_in_viewport()
                page.locator('#track-back').tap()
                api.expect(toggle).to_have_attribute('aria-pressed', 'true')
            north.tap()
            page.locator(reset).tap()
            api.expect(toggle).to_have_attribute('aria-pressed', 'false')
            api.expect(toggle).to_have_text('3D')
        assert not errors
        browser.close()
