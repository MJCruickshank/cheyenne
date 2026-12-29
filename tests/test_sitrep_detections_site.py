import json

import pytest

from sitrep.publish import export
from test_sitrep_site import SOURCE, TIME, build


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_detections_stay_separate_from_live_ships(site, suffix, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    monkeypatch.setattr('common.CACHE', str(directory.parent / 'cache'))
    path = directory.parent / 'analysis.geojson'
    target = dict(type='Feature', geometry=dict(type='Point', coordinates=[-77.4, 17.8]),
                  properties={'class': 'DARK CANDIDATE', 'pixels': 68, 'db_above_sea': 12.3,
                              'length_m': 110, 'width_m': 26, 'ais_name': 'PRIVATE'})
    meta = dict(scene='S1_TEST', time='2025-01-03T04:05:06.000Z', aisCompared=True, aisCredits=['Local data'])
    path.write_text(json.dumps(dict(type='FeatureCollection', properties=meta, features=[target])))
    db, region = build(directory)
    region['compact_controls'] = True
    export(db, region, [SOURCE], directory, TIME, detections=path)
    db.close()
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    data = (directory / latest['snapshot']).read_bytes()
    assert b'PRIVATE' not in data
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        marker = page.locator('#map .vehicle[data-category=detections]')
        api.expect(marker).to_have_count(0)
        page.locator('#layers').tap()
        page.locator('[data-only=detections]').tap()
        api.expect(marker).to_have_count(1)
        api.expect(page.locator('#map .vehicle[data-category=maritime]')).to_have_count(0)
        marker.tap()
        detail = page.locator('#detail')
        for part in ('S1_TEST', '2025-01-03 04:05:06 UTC', '110 x 26 m', 'AIS', 'Local data'):
            api.expect(detail).to_contain_text(part)
        page.locator('#save-evidence').tap()
        api.expect(page.locator('#evidence-list')).to_contain_text('110 x 26 m')
        assert not errors
        browser.close()
