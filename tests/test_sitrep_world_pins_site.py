import pytest

from sitrep.publish import export
from sitrep.store import connect
from test_sitrep_site import TIME
from tools import prepare_world


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_close_region_pins(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    monkeypatch.setattr('common.CACHE', str(directory.parent / 'cache'))
    ring = [[-1, 19], [1, 19], [1, 21], [-1, 21], [-1, 19]]
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: dict(type='MultiPolygon', coordinates=[[ring]]))
    for code, name, x in [('xx', 'Area one', 0), ('yy', 'Area two', 0.1)]:
        region = dict(id=code, country=code.upper(), name=name, center=[x, 20], bbox=[-1, 19, 1, 21],
                      boundary=dict(type='Polygon', coordinates=[ring]), timezone='UTC', languages=['en'],
                      layers=['hazards'], feeds=[])
        db = connect(directory.parent / (code + '.db'))
        export(db, region, [], directory / code, TIME, world=True)
        db.close()
    prepare_world.build(directory, directory / 'land.zip')
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.wait_for_selector('#flat' if suffix else '#globe canvas')
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        pins = page.locator('#pins .region-pin')
        api.expect(pins).to_have_count(2)
        api.expect(page.locator('#world-mode')).to_have_text('Use globe' if suffix else 'Use flat map')
        options = page.locator('#world-options')
        size = page.locator('#map').bounding_box()['height']
        page.locator('#world-toggle').tap()
        api.expect(options).to_be_hidden()
        assert page.locator('#map').bounding_box()['height'] > size
        page.locator('#world-layers').tap()
        api.expect(options).to_be_visible()
        page.locator('#world-regions').tap()
        api.expect(page.locator('#area-draw')).to_be_visible()
        for width, height in [(390, 750), (320, 568), (844, 390)]:
            page.set_viewport_size(dict(width=width, height=height))
            page.locator('#reset').tap()
            page.wait_for_function("""() => {
              const pins = [...document.querySelectorAll('#pins .region-pin')];
              const boxes = pins.map(pin => pin.getBoundingClientRect());
              const controls = document.querySelector('#controls').getBoundingClientRect();
              const credit = document.querySelector('#attribution').getBoundingClientRect();
              return pins.length === 2 && boxes.every((box,i) => box.width >= 44 && box.height >= 44 &&
                box.left >= 0 && box.right <= innerWidth && box.top >= controls.bottom &&
                box.bottom <= credit.top && pins[i].contains(document.elementFromPoint(box.x+22, box.y+22))) &&
                (Math.abs(boxes[0].x-boxes[1].x) >= 44 || Math.abs(boxes[0].y-boxes[1].y) >= 44);
            }""")
        page.locator('#pins').get_by_role('link', name='YY Area two').tap()
        page.wait_for_url(url + 'yy/')
        assert not errors
        browser.close()
