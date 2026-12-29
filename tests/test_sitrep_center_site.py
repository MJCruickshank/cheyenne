import json

import pytest

from sitrep.publish import export
from test_regions import sample_region
from sitrep.store import connect
from test_sitrep_site import SOURCE


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_center_city_before_site_caption(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    field = dict(id='field', name='Western Regional Air Field', category='bases',
                 source='Directory', coordinates=[-81.5, 22])
    region = dict(sample_region(), center=[-80, 22], view_bbox=[-81.6, 20.7, -78.4, 23.3],
                  locations=[field])
    city = dict(type='Feature', geometry=dict(type='Point', coordinates=region['center']),
                properties=dict(name='Center', country=region['country'], population=1000, capital=False))
    land = directory.parent / 'land.geojson'
    land.write_text(json.dumps(dict(type='FeatureCollection', features=[city])))
    db = connect(directory.parent / 'site.db')
    export(db, region, [SOURCE], directory, land=land)
    db.close()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.goto(url + suffix)
        label = page.locator('.simple-map text' if suffix else '.city').filter(has_text='Center')
        caption = page.locator('#map .vehicle-caption')
        api.expect(caption).to_have_text(field['name'])
        api.expect(label).to_be_visible()
        a, b = label.or_(caption).evaluate_all('''items => items.map(item => {
            const {top, bottom} = item.getBoundingClientRect();
            return [top, bottom];
        })''')
        assert a[0] < a[1] and b[0] < b[1]
        assert a[0] > b[1] or b[0] > a[1]
        browser.close()
