import json
from time import time

import pytest

from sitrep.store import digest
from test_prepare_world import publish
from tools import prepare_world


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_select_published_area(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now = int(time())
    for code, x in [('xx', 0), ('yy', 45)]:
        folder = directory / code
        data = json.loads(publish(folder, code, code.upper(), (x, 20)).read_bytes())
        data['region']['bbox'] = [x-2, 18, x+2, 22]
        data['sources'] = [dict(id='local', name='Local', category='hazards', interval=60, success=now)]
        data['events'] = [dict(id=code, title=code, source='local', category='hazards', time=now,
                               precision='point', geometry=dict(type='Point', coordinates=[x, 20]))]
        body = json.dumps(data).encode()
        path = 'data/snapshots/' + digest(body) + '.json'
        (folder / path).write_bytes(body)
        (folder / 'data/latest.json').write_text(json.dumps(dict(version=1, snapshot=path, generated=now)))
    ring = [[-3, 17], [-3, 23], [3, 23], [3, 17], [-3, 17]]
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: dict(type='MultiPolygon', coordinates=[[ring]]))
    prepare_world.build(directory, directory / 'land.zip')
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.locator('#flat' if suffix else '#globe canvas').wait_for()
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        pins = page.locator('#pins .region-pin')
        api.expect(pins).to_have_count(2)
        marker = page.locator('.observation[aria-label="xx"]')
        api.expect(marker).to_be_visible()
        marker.scroll_into_view_if_needed()
        point = marker.bounding_box()
        x, y = point['x'] + point['width']/2, point['y'] + point['height']/2
        page.locator('#area-draw').tap()
        page.touchscreen.tap(x-15, y-15)
        page.touchscreen.tap(x+15, y+15)
        message = page.locator('#area-message')
        api.expect(message).to_have_text('Map points: 1 / Published areas: XX')
        api.expect(pins).to_have_count(1)
        api.expect(page.locator('#layers [data-category=hazards] b')).to_have_text('1')
        api.expect(page.locator('#detail')).to_be_hidden()
        page.locator('#area-fit').tap()
        page.locator('#area-draw').tap()
        page.keyboard.press('Escape')
        api.expect(page.locator('#area-surface')).to_be_hidden()
        page.locator('#area-clear').tap()
        api.expect(message).to_be_hidden()
        page.locator('#area-view').tap()
        api.expect(message).to_contain_text('Published areas')
        page.locator('#reset').tap()
        api.expect(message).to_be_hidden()
        api.expect(pins).to_have_count(2)
        assert not errors
        browser.close()
