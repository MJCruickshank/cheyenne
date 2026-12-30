import json
from time import time

import pytest

from sitrep.store import digest
from test_prepare_world import publish
from tools import prepare_world


@pytest.mark.browser
def test_flat_map_recovery_and_pinch(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    folder = directory / 'xx'
    report = json.loads(publish(folder, center=(0, 0)).read_bytes())
    now = int(time())
    report['sources'] = [dict(id='local', name='Example', category='hazards', interval=60, success=now)]
    report['events'] = [dict(id=str(i), source='local', title='Event ' + str(i), category='hazards',
                             time=now, precision='point', geometry=dict(type='Point', coordinates=[0, 0]))
                        for i in range(27)]
    body = json.dumps(report).encode()
    path = 'data/snapshots/' + digest(body) + '.json'
    (folder / path).write_bytes(body)
    (folder / 'data/latest.json').write_text(json.dumps(dict(version=1, snapshot=path, generated=now)))
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: dict(type='MultiPolygon', coordinates=[]))
    prepare_world.build(directory, directory / 'land.zip')
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.route('**/world-assets/maplibre-gl.js', lambda route: route.abort())
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url)
        api.expect(page.locator('#world-mode')).to_contain_text('Flat map in use')
        point = page.locator('#points .observation')
        api.expect(point).to_have_text('27')
        rect = page.locator('#flat').bounding_box()
        x = rect['x'] + rect['width']/2
        y = rect['y'] + rect['height']/2
        coast = page.locator('#flat .land')
        initial = coast.get_attribute('transform')
        dev = page.context.new_cdp_session(page)
        for action, offsets in [('touchStart', [-40, 40]), ('touchMove', [-80, 80])]:
            touches = [dict(id=i, x=x+dx, y=y) for i, dx in enumerate(offsets)]
            dev.send('Input.dispatchTouchEvent', dict(type=action, touchPoints=touches))
        api.expect(coast).not_to_have_attribute('transform', initial)
        dev.send('Input.dispatchTouchEvent', dict(type='touchEnd', touchPoints=[]))
        api.expect(point).to_be_visible()
        api.expect(page.locator('#detail')).to_be_hidden()
        point.tap()
        api.expect(page.locator('#rows article')).to_have_count(24)
        page.locator('#world-more').tap()
        api.expect(page.locator('#rows article')).to_have_count(27)
        api.expect(page.locator('#world-more')).to_have_count(0)
        page.locator('#detail form button').tap()
        page.locator('#reset').tap()
        api.expect(coast).to_have_attribute('transform', initial)
        assert not errors
        browser.close()
