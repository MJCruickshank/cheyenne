import json

import pytest

from sitrep.store import digest
from test_sitrep_tracks_site import track_site


def location_site(directory, monkeypatch):
    track_site(directory, monkeypatch)
    region = directory / 'xx'
    pointer = region / 'data/latest.json'
    latest = json.loads(pointer.read_bytes())
    snapshot = json.loads((region / latest['snapshot']).read_bytes())
    snapshot['locations'] = [dict(id='site-north', title='North Field', category='bases',
                                  metric='location', precision='point', source='Local register',
                                  geometry=dict(type='Point', coordinates=[-80.2, 22.0]))]
    data = json.dumps(snapshot).encode()
    latest['snapshot'] = 'data/snapshots/' + digest(data) + '.json'
    (region / latest['snapshot']).write_bytes(data)
    pointer.write_text(json.dumps(latest))


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_location_layer(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    location_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        aircraft = page.locator('#map .vehicle[data-category=aviation]')
        aircraft.first.wait_for()
        page.locator('#layers').tap()
        page.locator('#legend button[data-only=bases]').tap()
        if page.locator('#legend').is_visible():
            page.locator('#layers').tap()
        marker = page.locator('#map .vehicle[data-category=bases]')
        api.expect(marker).to_have_count(1)
        api.expect(aircraft).to_have_count(0)
        marker.tap()
        detail = page.locator('#detail')
        api.expect(detail).to_contain_text('North Field')
        api.expect(detail).to_contain_text('Local register')
        detail.get_by_role('button', name='Nearby').tap()
        api.expect(detail.locator('.nearby-panel')).to_be_visible()
        page.locator('#close').tap()
        marker.tap()
        detail.get_by_role('button', name='Locate on map').tap()
        api.expect(page.locator('#panel')).to_be_hidden()
        page.locator('#fit').tap()
        api.expect(aircraft.first).to_be_visible()
        page.goto(url + suffix)
        page.wait_for_selector('#flat' if suffix else '#globe canvas')
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        bases = page.locator('#layers button[data-category=bases]')
        api.expect(bases).to_be_enabled()
        api.expect(bases.locator('b')).to_have_text('1')
        initial = bases.get_attribute('aria-pressed')
        bases.tap()
        api.expect(bases).to_have_attribute('aria-pressed', 'false' if initial == 'true' else 'true')
        bases.tap()
        api.expect(bases).to_have_attribute('aria-pressed', initial)
        assert not errors
        browser.close()


def test_location_fields():
    from sitrep.publish import locations

    place = dict(id='field', name='North Field', source='Directory', coordinates=[3, 5], category='bases',
                 secret='private')
    region = dict(id='test', locations=[place, dict(place, id='west', coordinates=[-23, 5])])
    bounds = [0, 0, 9, 9]
    points = locations(region, bounds)
    assert len(points) == 1
    assert points[0]['title'] == place['name'] and 'secret' not in points[0]
    for change in (dict(category='unknown'), dict(source=' '), dict(coordinates=[0, 91]),
                   dict(coordinates=[True, 1]), dict(id='west')):
        with pytest.raises(ValueError):
            locations(dict(region, locations=[dict(place, **change), dict(place, id='west')]), bounds)
