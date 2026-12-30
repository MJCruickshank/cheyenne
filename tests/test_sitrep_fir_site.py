import json

import pytest

from test_sitrep_airspace_site import airspace_site


@pytest.mark.browser
def test_region_notice_layer(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now = airspace_site(directory, international=True)
    pointer = json.loads((directory / 'data/latest.json').read_bytes())
    path = directory / pointer['snapshot']
    report = json.loads(path.read_bytes())
    west, south, east, north = report['region']['bbox']
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    sector = dict(code='XXXX', name='Example', url='https://example.org/boundary', attribution='Example map',
                  geometry=dict(type='Polygon', coordinates=[ring]))
    report['airspace']['firs'] = [sector]
    report['airspace']['notices'][0].update(fir='XXXX', whole_fir='XXXX', ends=now+3600)
    path.write_text(json.dumps(report))
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + '?simple')
        label = page.locator('.fir-label[data-sector=XXXX]')
        api.expect(label).to_have_attribute('data-state', 'ban')
        api.expect(label).to_contain_text('Certain flights')
        label.tap()
        api.expect(page.locator('#detail')).to_contain_text('Example FIR / XXXX')
        api.expect(page.locator('#detail a')).to_have_count(2)
        page.locator('#close').tap()
        page.locator('#layers').tap()
        page.locator('#map-flight-ban').uncheck()
        api.expect(label).to_have_count(0)
        page.locator('#layers').tap()
        page.locator('#fit').tap()
        api.expect(label).to_be_visible()
        page.evaluate('Date.now = () => %d' % ((now+721)*1000))
        api.expect(label).to_have_attribute('data-state', 'unknownTime')
        api.expect(label).to_contain_text('Check notice')
        api.expect(page.locator('.airspace-shape[data-notice=first] g').last).to_have_attribute('fill', 'none')
        assert not errors
        browser.close()
