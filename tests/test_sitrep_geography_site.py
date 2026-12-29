import json

import pytest

from sitrep.publish import export
from sitrep.regions import load_region
from sitrep.store import connect
from test_sitrep_site import SOURCE


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_map_geography(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    region = load_region('jamaica')
    features = []

    def add(shape, coords, **properties):
        geometry = dict(type='Feature', geometry=dict(type=shape, coordinates=coords), properties=properties)
        features.append(geometry)

    add('Polygon', [[[-79, 17], [-75, 17], [-75, 19], [-79, 19], [-79, 17]]])
    add('MultiPolygon', [[[[-78, 18], [-77.7, 18], [-77.7, 18.3], [-78, 18.3], [-78, 18]]]], kind='lake',
        name='Blue Lake', anchors=[[-77.85, 18.15]])
    add('MultiLineString', [[[-78.7, 18.3], [-77, 18.5]]], kind='river', rank=3, name='North River')
    add('LineString', [[-78.7, 18.1], [-77, 18.2]], kind='river', rank=9)
    add('LineString', [[-77, 18.4], [-76, 18.6]], kind='river', intermittent=True)
    add('LineString', [[-77, 17.4], [-76.9, 18.8]], kind='border')
    add('LineString', [[-77.2, 17.4], [-77.1, 18.8]], kind='border', disputed=True)
    add('Point', [-77.5, 18.5], name='Town', country=region['country'], population=5000, capital=False)
    land = directory.parent / 'local.geojson'
    countries = [dict(name='West', anchors=[[-77.3, 17.65]])]
    land.write_text(json.dumps(dict(type='FeatureCollection', features=features, countries=countries)))
    db = connect(directory.parent / 'site.db')
    export(db, region, [SOURCE], directory, land=land)
    db.close()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.wait_for_selector('.simple-map text' if suffix else '.city')
        names = page.locator('.map-name')
        api.expect(names).to_have_text(['West'])
        page.mouse.move(190, 400)
        page.mouse.wheel(0, -460)
        api.expect(page.locator('.map-name.river')).to_have_text('North River')
        api.expect(page.locator('.map-name.lake')).to_have_text('Blue Lake')
        api.expect(page.locator('.map-name.country')).to_have_text('West')
        page.locator('#layers').tap()
        for kind in ('country', 'border', 'lake', 'river'):
            control = page.locator('#map-' + kind)
            api.expect(control).to_be_checked()
            control.tap()
            api.expect(control).not_to_be_checked()
            api.expect(page.locator('.map-name.' + kind)).to_have_count(0)
        page.locator('#layers').tap()
        if not suffix:
            page.locator('.maplibregl-canvas').dispatch_event('webglcontextlost')
        page.wait_for_selector('svg.simple-map')
        api.expect(names).to_have_count(0)
        groups = page.locator('svg.simple-map [data-geography]')
        assert groups.count() == 6
        for group in groups.all():
            api.expect(group).to_be_hidden()
        page.locator('#fit').tap()
        api.expect(names).to_have_text(['West'])
        for group in groups.all():
            api.expect(group).to_be_visible()
        page.locator('#layers').tap()
        page.locator('#map-lake').tap()
        api.expect(page.locator('[data-geography=lake]')).to_be_hidden()
        api.expect(page.locator('[data-geography=border]').first).to_be_visible()
        api.expect(page.locator('[data-geography=river]').first).to_be_visible()
        assert not errors
        browser.close()
