import json
import time

import pytest

from test_sitrep_site import transport_site


def notices(directory):
    transport_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    path = directory / latest['snapshot']
    report = json.loads(path.read_bytes())
    now = int(time.time())
    source = dict(id='faa-tfr', name='Example', url='https://example.org/', interval=300,
                  success=now, checked=now, error=None)
    box = [[-80, 22.5], [-79, 22.5], [-79, 23.5], [-80, 23.5], [-80, 22.5]]
    zone = dict(id='zone', title='Sample zone', number='0/1234', source=source['id'],
                url='https://example.org/zone', kind='tfr', starts=now-60, ends=now+3600, status='active',
                geometry=dict(type='Polygon', coordinates=[box]))
    point = dict(zone, id='point', number='0/1235', title='Scheduled point', starts=now+120, status='scheduled',
                 geometry=dict(type='Point', coordinates=[-81, 24]))
    line = dict(zone, id='route', number='0/1236', title='Sample route', kind='route',
                geometry=dict(type='MultiLineString', coordinates=[[[-80, 25], [-78, 25]]]))
    old = dict(zone, id='old', number='0/1237', starts=now-120, ends=now-60)
    report['airspace'] = dict(complete=True, sources=[source], notices=[zone, point, line, old])
    path.write_text(json.dumps(report))


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_airspace_map(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    notices(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        vehicles = page.locator('#map .vehicle')
        api.expect(vehicles).to_have_count(4)
        page.locator('#map .vehicle[data-kind=military]').tap()
        api.expect(page.locator('#detail')).to_contain_text('Test flight military')
        page.locator('#close').tap()
        page.locator('#craft').select_option('unknown')
        api.expect(vehicles).to_have_count(1)
        zone = page.locator('#detail [data-notice=zone]')
        top = page.locator('#facts').bounding_box()
        bottom = page.locator('#scale').bounding_box()
        page.touchscreen.tap(195, (top['y'] + top['height'] + bottom['y']) / 2)
        api.expect(zone).to_be_visible()
        page.locator('#locate-notice').tap()
        api.expect(vehicles).to_have_count(0)
        page.locator('#fit').tap()
        api.expect(vehicles).to_have_count(4)
        if not suffix:
            page.locator('.maplibregl-canvas').dispatch_event('webglcontextlost')
        shapes = page.locator('.simple-map .airspace-shape')
        api.expect(shapes).to_have_count(3)
        page.locator('[data-notice=point][role=button]').press('Enter')
        api.expect(page.locator('#detail')).to_contain_text('Scheduled point')
        page.locator('#close').tap()
        page.locator('#layers').tap()
        page.locator('#map-airspace').uncheck()
        api.expect(shapes).to_have_count(0)
        page.locator('#layers').tap()
        page.locator('#fit').tap()
        api.expect(shapes).to_have_count(3)
        page.set_viewport_size(dict(width=844, height=390))
        top = page.locator('#facts').bounding_box()
        bottom = page.locator('#scale').bounding_box()
        assert bottom['y'] - top['y'] - top['height'] >= 145
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert not errors
        browser.close()
