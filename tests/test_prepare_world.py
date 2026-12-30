import json
import sys
import zipfile

import pytest

from sitrep.store import digest
from tools import prepare_world


def publish(folder, name='Example', country='XX', center=(-79.5, 22)):
    (folder / 'data/snapshots').mkdir(parents=True)
    (folder / 'index.html').write_text('Regional report')
    region = dict(name=name, country=country, center=center)
    body = json.dumps(dict(version=1, region=region, sources=[], events=[dict(title='Sample event')])).encode()
    path = 'data/snapshots/' + digest(body) + '.json'
    (folder / path).write_bytes(body)
    (folder / 'data/latest.json').write_text(json.dumps(dict(version=1, snapshot=path)))
    return folder / path


def test_world(tmp_path, monkeypatch):
    publish(tmp_path / 'jm', 'Jamaica', 'JM', (-77.4, 18.1))
    publish(tmp_path / 'xx')
    publish(tmp_path / 'west-1', 'A & B "<script>" \u00f1', 'XX', (-81, 23))
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: dict(type='MultiPolygon', coordinates=[]))
    monkeypatch.setattr(sys, 'argv', ['prepare_world.py', '--output', str(tmp_path), '--land', 'land.zip'])
    prepare_world.main()
    page = (tmp_path / 'index.html').read_text(encoding='ascii')
    for folder in ('xx', 'jm', 'west-1'):
        assert page.count('href="./%s/"' % folder) == 1
    assert 'A &amp; B &quot;&lt;script&gt;&quot; &#241;' in page
    assert page.count('<script') == 1 and 'Sample event' not in page
    assert 'data-lon="-79.5" data-lat="22"' in page
    assert 'world-assets/world.js' in page and 'world-assets/board.css' in page
    assets = tmp_path / 'world-assets'
    assert json.loads((assets / 'land.geojson').read_bytes())['type'] == 'MultiPolygon'
    for name in ('globe.js', 'basemap.js', 'util.js', 'state.js'):
        assert (assets / name).read_bytes() == (prepare_world.ROOT / 'web/js' / name).read_bytes()
    for name in ('traffic.js', 'i18n.js', 'world.js', 'world.css', 'maplibre-gl.js', 'maplibre-gl.css'):
        assert (assets / name).is_file()
    assert not (assets / 'main.js').exists()
    assert page.index('./xx/') < page.index('./jm/')
    assert (tmp_path / 'xx/index.html').read_text() == 'Regional report'
    (tmp_path / 'jm/data/latest.json').unlink()
    prepare_world.main()
    assert './jm/' not in (tmp_path / 'index.html').read_text()


def test_keep_world_outside_cache(tmp_path, monkeypatch):
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    with pytest.raises(ValueError, match='cache'):
        prepare_world.build(tmp_path, None)


def test_protect_assets(tmp_path):
    publish(tmp_path / 'xx')
    (tmp_path / 'world-assets').symlink_to(tmp_path / 'xx', target_is_directory=True)
    with pytest.raises(ValueError, match='separate'):
        prepare_world.build(tmp_path, tmp_path / 'land.zip')


def test_skip_invalid_reports(tmp_path):
    publish(tmp_path / 'xx')
    publish(tmp_path / 'bad center', center=(200, 1))
    publish(tmp_path / 'invalid', center=(200, 1))
    publish(tmp_path / 'nested/other')
    publish(tmp_path / 'wrong').write_bytes(b'{}')
    publish(tmp_path / 'redirect')
    (tmp_path / 'redirect/data/latest.json').write_text('{"version":1,"snapshot":"../xx/data/latest.json"}')
    publish(tmp_path / 'broken')
    (tmp_path / 'broken/data/latest.json').write_text('{')
    (tmp_path / 'alias').symlink_to(tmp_path / 'xx', target_is_directory=True)
    link = publish(tmp_path / 'link')
    link.unlink()
    link.symlink_to(tmp_path / 'xx/data/snapshots' / link.name)
    assert [entry[1] for entry in prepare_world.reports(tmp_path)] == ['xx']


def test_keep_existing_site(tmp_path):
    with pytest.raises(ValueError, match='Publish'):
        prepare_world.build(tmp_path, tmp_path / 'land.zip')
    publish(tmp_path / 'xx')
    (tmp_path / 'index.html').write_text('Other site')
    with pytest.raises(ValueError, match='existing site'):
        prepare_world.build(tmp_path, tmp_path / 'land.zip')
    assert (tmp_path / 'index.html').read_text() == 'Other site'


def test_land_zip(tmp_path):
    shapefile = pytest.importorskip('shapefile')
    pytest.importorskip('shapely', minversion='2')
    base = tmp_path / 'ne_10m_land'
    with shapefile.Writer(str(base)) as writer:
        writer.field('name', 'C')
        writer.poly([[[-20, 0], [-20, 10], [10, 10], [10, 0], [-20, 0]]])
        writer.record('Land')
    land = base.with_suffix('.zip')
    with zipfile.ZipFile(land, 'w') as archive:
        for suffix in ('.shp', '.shx', '.dbf'):
            archive.write(base.with_suffix(suffix), base.name + suffix)
    coast = prepare_world.coastline(land)
    assert coast['type'] == 'MultiPolygon'
    ring = coast['coordinates'][0][0]
    assert ring[0] == ring[-1] and [-20, 10] in ring and [10, 0] in ring


@pytest.mark.browser
def test_board(tmp_path, monkeypatch):
    from time import time
    from urllib.parse import urlsplit

    api = pytest.importorskip('playwright.sync_api')
    now = int(time())
    folder = tmp_path / 'xx'
    body = json.loads(publish(folder).read_bytes())
    source = dict(name='Local source', id='air', category='aviation', interval=30, success=now,
                  max_age=120, url='https://example.invalid/')
    plane = dict(id='one', title='Aircraft', source='air', category='aviation', metric='transport',
                 precision='point', model='B738', time=now, classification='civilian',
                 geometry=dict(type='Point', coordinates=[-79, 21]))
    ais = dict(source, name='Local AIS', category='maritime', id='sea')
    ship = dict(id='ship', title='Cargo ship', source='sea', category='maritime', metric='transport',
                precision='point', role='Cargo', time=now, classification='civilian', flag='JM',
                identity='MMSI 339000001', operator='Sample Marine',
                geometry=dict(type='Point', coordinates=[-124, 21]))
    difference = dict(plane, id='two', compared_at=now, missing_feed='adsblol', comparison_feed='adsbfi')
    body.update(sources=[source, ais], compared_at=now,
                events=[plane, difference, dict(plane, id='old', time=now-121), ship])
    data = json.dumps(body).encode()
    snapshot = 'data/snapshots/' + digest(data) + '.json'
    (folder / snapshot).write_bytes(data)
    (folder / 'data/latest.json').write_text(json.dumps(dict(version=1, snapshot=snapshot, generated=now)))
    land = dict(type='MultiPolygon', coordinates=[[[[-85, 20], [-75, 20], [-75, 24], [-85, 20]]]])
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: land)
    prepare_world.build(tmp_path, tmp_path / 'land.zip')
    errors = []

    def serve(route):
        url = urlsplit(route.request.url)
        path = tmp_path / url.path.removeprefix('/world/')
        if url.hostname != '127.0.0.1' or not path.resolve().is_relative_to(tmp_path):
            errors.append(route.request.url)
            return route.abort()
        if path.is_dir():
            path = path / 'index.html'
        if not path.is_file():
            errors.append(route.request.url)
            return route.abort()
        route.fulfill(path=path)

    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for suffix, selector in (('?simple', '#flat'), ('', '#globe canvas')):
            page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
            page.route('**/*', serve)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.set_default_timeout(12000)
            page.goto('https://127.0.0.1/world/' + suffix)
            planes = page.locator('.vehicle[data-category=aviation]')
            planes.wait_for()
            page.locator(selector).wait_for()
            if not suffix:
                page.locator('#flat').wait_for(state='detached')
            aircraft = page.locator('#layers [data-category=aviation]')
            ships = page.locator('#layers [data-category=maritime]')
            anomalies = page.locator('#layers [data-category=anomaly]')
            api.expect(aircraft.locator('b')).to_have_text('2')
            api.expect(ships.locator('b')).to_have_text('1')
            api.expect(anomalies.locator('b')).to_have_text('1')
            pin = page.locator('.region-pin').bounding_box()
            caption = planes.locator('.vehicle-caption').bounding_box()
            assert pin['y'] + pin['height'] < caption['y'] or caption['y'] + caption['height'] < pin['y']
            assert page.locator('#attribution a').filter(has_text=source['name']).get_attribute('href') == source['url']
            assert planes.locator('.anomaly-badge').is_visible()
            planes.tap()
            assert page.locator('#rows article').count() == 2
            note = page.locator('#rows article').first.locator('.anomaly-note').inner_text()
            assert 'Reported by adsb.fi' in note and 'Missing from adsb.lol' in note and 'UTC' in note
            page.locator('#rows button').first.tap()
            api.expect(ships.locator('b')).to_have_text('0')
            api.expect(aircraft.locator('b')).to_have_text('2')
            page.locator('#reset').tap()
            api.expect(ships.locator('b')).to_have_text('1')
            anomalies.tap()
            assert page.locator('.vehicle').count() == 1
            planes.tap()
            assert page.locator('#rows article').count() == 1
            assert page.locator('#rows .anomaly-note').inner_text() == note
            page.locator('#detail form button').tap()
            anomalies.tap()
            page.locator('#night').tap()
            assert page.locator('#night').get_attribute('aria-pressed') == 'false'
            aircraft.tap()
            page.locator('.vehicle[data-category=maritime]').tap()
            info = page.locator('#rows article').inner_text()
            assert 'Vessel type / Cargo' in info and 'Reported flag / JM' in info and 'Sample Marine' in info
            page.locator('#detail form button').tap()
            ships.tap()
            assert not page.locator('.vehicle').count()
            page.locator('.region-pin').tap()
            page.wait_for_url('**/world/xx/')
            page.close()
        browser.close()
    assert not errors
