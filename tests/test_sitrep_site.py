import json
import re
from http.server import SimpleHTTPRequestHandler
from unittest.mock import patch

import pytest

from sitrep.publish import export
from sitrep.regions import load_region, map_path
from test_regions import sample_region
from sitrep.store import WEEK, connect, ingest

TIME = 1798465500
SOURCE = dict(id='sample', name='Test source', category='news', url='https://example.org/',
              interval=300, license='Test', token='TEST_SECRET')
ITEM = dict(id='first', time=TIME - 5, title='A report from Port City')
OTHER = dict(id='second', time=TIME - 90, title='A report from Kingston and Spanish Town',
             url='https://example.org/other')


@pytest.fixture(autouse=True)
def local_cache(tmp_path, monkeypatch):
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))


def build(path, aliases=True):
    region = load_region('jamaica')
    region['languages'] = ['en', 'es']
    if aliases:
        region['aliases'] = {'Kingston': ['Port City']}
    features = [dict(type='Feature', geometry=region['boundary'], properties={})]
    for name, x in [('Kingston', -76.7), ('Spanish Town', -78.3)]:
        features.append(dict(type='Feature', geometry=dict(type='Point', coordinates=[x, 18]),
                             properties=dict(name=name, country='JM', population=1000, capital=name == 'Kingston')))
    cartography = map_path(region['id'])
    cartography.parent.mkdir(parents=True, exist_ok=True)
    cartography.write_text(json.dumps(dict(type='FeatureCollection', features=features)))
    db = connect(path.parent / 'archive.db')
    ingest(db, SOURCE, region, [ITEM, OTHER], TIME)
    export(db, region, [SOURCE], path, TIME)
    return db, region


@pytest.mark.parametrize('aliases', [True, False])
def test_release(tmp_path, aliases):
    out = tmp_path / 'site'
    db, region = build(out, aliases)
    latest = json.loads((out / 'data/latest.json').read_bytes())
    data = json.loads((out / latest['snapshot']).read_bytes())
    assert (out / latest['snapshot']).is_file()
    assert (out / latest['assets'] / 'app.js').is_file()
    assert 'TEST_SECRET' not in str(data)
    assert data['region']['id'] == 'jamaica'
    assert data['events'][0]['precision'] == ('mention' if aliases else 'unlocated')
    assert data['events'][1]['precision'] == 'unlocated'
    assert not any(file.suffix in ('.db', '.py', '.env') for file in out.rglob('*'))
    assert json.loads((out / 'manifest.webmanifest').read_text())['start_url'] == './'
    export(db, region, [SOURCE], out, TIME + 5)
    assert latest == json.loads((out / 'data/latest.json').read_bytes())
    db.close()


def test_offline_imports(tmp_path):
    out = tmp_path / 'site'
    db, _ = build(out)
    db.close()
    prefix = json.loads((out / 'data/latest.json').read_bytes())['assets']
    bundle = out / prefix
    saved = (bundle / 'offline.js').read_text(encoding='ascii')
    worker = (out / 'sw.js').read_text(encoding='ascii')
    allowed = re.search(r'const asset = /(.+)/\.test\(path\)', worker).group(1)
    pending, checked = {'app.js'}, set()
    while pending:
        name = pending.pop()
        assert repr(name) in saved, name
        assert re.fullmatch(allowed, prefix + name), name
        checked.add(name)
        module = (bundle / name).read_text(encoding='utf-8')
        pending.update(set(re.findall(r"^import .*?from '\./([^']+\.js)'", module, re.M)) - checked)


def test_separate_cache(tmp_path):
    from sitrep.publish import check_output
    cache = tmp_path / 'cache'
    for path in (cache, cache / 'site', tmp_path):
        with pytest.raises(ValueError, match='cache'):
            check_output(path)
    check_output(tmp_path / 'site')


def test_local_land(tmp_path):
    from sitrep.publish import assets
    region = load_region("jamaica")
    target = tmp_path / "custom.geojson"
    target.write_bytes(b'{"type":"FeatureCollection","features":[]}\n')
    assert assets(region, land=target)["land.geojson"] == target.read_bytes()
    assert json.loads(assets(region)["land.geojson"])["features"] == []
    cached = map_path(region["id"])
    cached.parent.mkdir(parents=True)
    cached.write_bytes(target.read_bytes())
    assert assets(region)["land.geojson"] == target.read_bytes()
    cached.unlink()
    cached.symlink_to(target)
    with pytest.raises(ValueError, match="map cache"):
        assets(region)
    assert assets(region, land=target)["land.geojson"] == target.read_bytes()
    target.write_bytes(b'{"type":"Point","coordinates":[10,20]}')
    with pytest.raises(ValueError, match="GeoJSON"):
        assets(region, land=target)


def test_offline_build_time(tmp_path, monkeypatch):
    import publish
    import sys
    monkeypatch.setattr(publish, 'STATE', str(tmp_path))
    monkeypatch.setenv('SOURCE_DATE_EPOCH', str(TIME))
    copies = []
    for name in ('first', 'second'):
        out = tmp_path / name
        monkeypatch.setattr(sys, 'argv', ['publish.py', '--region', 'jamaica', '--output', str(out), '--offline'])
        publish.main()
        assert json.loads((out / 'data/latest.json').read_bytes())['generated'] == TIME
        copies.append({p.relative_to(out): p.read_bytes() for p in out.rglob('*') if p.is_file()})
    assert copies[0] == copies[1]
    with pytest.raises(SystemExit):
        publish.main()
    assert copies[1] == {p.relative_to(out): p.read_bytes() for p in out.rglob('*') if p.is_file()}
    for option in ('--history', '--flight-archive'):
        monkeypatch.setattr(sys, 'argv', ['publish.py', '--region', 'jamaica', '--output', str(out), '--offline', option])
        with pytest.raises(SystemExit):
            publish.main()


def test_publish_modes(tmp_path, monkeypatch):
    import publish
    import sys
    calls = []
    monkeypatch.setattr(publish, 'STATE', str(tmp_path))
    monkeypatch.setattr(publish, 'collect',
                        lambda db, region, pairs: calls.append([s['category'] for s, _ in pairs]))
    args = ['publish.py', '--region', 'jamaica', '--output', str(tmp_path / 'site')]
    for extra in (['--offline'], ['--aircraft-only'], ['--traffic-only'], []):
        if not extra:
            monkeypatch.setenv('SOURCE_DATE_EPOCH', 'ignored')
        monkeypatch.setattr(sys, 'argv', args + extra)
        publish.main()
    assert len(calls) == 3
    assert calls[0] == ['aviation']
    assert calls[1] == ['aviation', 'maritime']
    assert 'aviation' in calls[2] and 'hazards' in calls[2]


def test_world_link(tmp_path):
    out = tmp_path / 'world' / 'xx'
    db, region = build(out)
    page = out / 'index.html'
    assert 'id="world" href="../" hidden' in page.read_text()
    export(db, region, [SOURCE], out, TIME, world=True)
    assert 'id="world" href="../" >' in page.read_text()
    db.close()


def test_airspace_publish_modes(tmp_path, monkeypatch):
    import publish
    import sys
    calls = []
    profile = tmp_path / 'region.json'
    profile.write_text(json.dumps(dict(load_region('jamaica'), satellite=True, airspace=True)))
    monkeypatch.setattr(publish, 'STATE', str(tmp_path))
    monkeypatch.setattr(publish, 'collect', lambda *args: calls.append('feeds'))
    monkeypatch.setattr('sitrep.airspace.refresh_airspace', lambda region: calls.append('airspace'))
    monkeypatch.setattr('tools.prepare_imagery.refresh_imagery', lambda region: calls.append('satellite'))
    args = ['publish.py', '--region', str(profile), '--output', str(tmp_path / 'site')]
    for extra, expected in [(['--offline'], []), (['--airspace-only'], ['airspace']),
                            (['--traffic-only'], ['feeds']), ([], ['feeds', 'airspace', 'satellite'])]:
        calls.clear()
        monkeypatch.setattr(sys, 'argv', args + extra)
        publish.main()
        assert calls == expected


def test_broken_publish(tmp_path):
    out = tmp_path / 'site'
    db, region = build(out)
    previous = (out / 'data/latest.json').read_bytes()
    with patch('sitrep.publish.write_file', side_effect=OSError('full')), pytest.raises(OSError):
        export(db, region, [SOURCE], out, TIME + WEEK)
    assert previous == (out / 'data/latest.json').read_bytes()
    assert (out / json.loads(previous)['snapshot']).is_file()
    db.close()


def check_layers(page):
    def box(selector):
        return page.locator(selector).bounding_box()

    assert not page.locator('aside').is_visible()
    assert page.locator('#expand').get_attribute('aria-pressed') == 'true'
    page.get_by_role('button', name='Show list').tap()
    for width, height in ((320, 568), (390, 664), (844, 390), (390, 844)):
        page.set_viewport_size(dict(width=width, height=height))
        original = box('#workspace')
        page.locator('#layers').tap()
        menu = box('#legend')
        assert menu['y'] + menu['height'] <= original['y'] + original['height']
        last = page.locator('#legend label').last
        last.tap()
        assert not last.locator('input').is_checked()
        last.tap()
        page.locator('#layers').tap()
        page.locator('#expand').tap()
        assert not page.locator('aside').is_visible()
        full = box('#workspace')
        assert full['width'] * full['height'] > original['width'] * original['height']
        page.locator('#layers').tap()
        page.locator('#legend label').first.tap()
        page.locator('#legend label').first.tap()
        page.locator('#expand').tap()
        assert page.locator('aside').is_visible()
        assert not page.locator('#legend').is_visible()


@pytest.mark.browser
def test_reader(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    db, region = build(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        context = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.set_default_timeout(12000)
        page.goto(url)
        page.wait_for_selector('.city')
        check_layers(page)
        cdp = context.new_cdp_session(page)
        manifest = cdp.send('Page.getAppManifest')
        assert not manifest['errors']
        assert json.loads(manifest['data'])['display'] == 'standalone'
        assert page.locator('.row').count() == 2
        assert not page.evaluate('caches.keys().then(keys => keys.length)')
        assert not page.evaluate('navigator.serviceWorker.getRegistrations().then(items => items.length)')
        page.locator('.row').first.click()
        assert 'headline names' in page.locator('#detail').inner_text()
        page.locator('#close').click()
        assert page.locator('header #lang').count() == 0
        page.locator('#layers').tap()
        page.locator('#legend #lang').tap()
        assert page.locator('h1').inner_text() == 'Eventos'
        page.locator('#legend #lang').tap()
        assert page.locator('h1').inner_text() == 'Event feed'
        page.locator('#layers').tap()
        page.locator('#query').fill('Spanish Town')
        assert page.locator('.row').count() == 1
        page.locator('#query').fill('')
        page.locator('#week').click()
        assert page.locator('#week').get_attribute('aria-pressed') == 'true'
        page.locator('#text').click()
        assert not page.locator('#workspace').is_visible()
        page.locator('#text').click()
        page.locator('#layers').click()
        page.locator('#legend input').first.uncheck()
        assert page.locator('.row').count() == 0
        page.locator('#legend input').first.check()
        page.locator('#layers').click()
        page.reload()
        page.get_by_role('button', name='Show list').tap()
        page.wait_for_selector('.row')
        ingest(db, SOURCE, region, [dict(ITEM, title='A change in Kingston')], TIME + 120)
        export(db, region, [SOURCE], directory, TIME + 120)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        page.get_by_text('A change in Kingston').wait_for()
        page.locator('#new').click()
        page.wait_for_selector('.row')
        assert page.locator('.row').count() == 1
        assert 'change in Kingston' in page.locator('.row').first.inner_text()
        assert page.locator('#save').count() == 0
        page.locator('#health').tap()
        page.locator('#manage-copy').tap()
        page.locator('#detail .primary').click()
        page.locator('#panel').wait_for(state='hidden')
        page.wait_for_function('caches.keys().then(keys => keys.length > 0)')
        page.wait_for_function('!!navigator.serviceWorker.controller')
        for status in (401, 403):
            for route in ('**/data/latest.json', '**/data/snapshots/*.json'):
                page.route(route, lambda request: request.fulfill(status=status))
                page.reload()
                page.get_by_text('Access denied.', exact=False).wait_for()
                assert not page.locator('main').is_visible()
                page.unroute(route)
        page.reload()
        page.get_by_role('button', name='Show list').tap()
        page.wait_for_selector('.row')
        context.set_offline(True)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_selector('.row')
        assert 'Offline copy' in page.locator('#alert').inner_text()
        assert not page.locator('#workspace').is_visible()
        context.set_offline(False)
        page.reload()
        page.wait_for_selector('.city')
        page.locator('#health').tap()
        page.locator('#manage-copy').tap()
        page.get_by_text('Delete saved copy').click()
        page.wait_for_function('caches.keys().then(keys => !keys.length)')
        page.wait_for_function('navigator.serviceWorker.getRegistrations().then(items => !items.length)')
        page.set_viewport_size(dict(width=1400, height=800))
        page.reload()
        page.wait_for_selector('.city')
        assert not page.locator('aside').is_visible()
        page.get_by_role('button', name='Show list').tap()
        assert page.locator('aside').is_visible()
        page.locator('#sources').click()
        assert 'Test source' in page.locator('#detail').inner_text()
        assert not errors
        browser.close()
    db.close()


@pytest.mark.browser
def test_worker_upgrade(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    db, _ = build(directory)
    db.close()
    worker = directory / 'sw.js'
    current = worker.read_bytes()
    worker.write_text("self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))")
    (directory / 'other.js').write_bytes(worker.read_bytes())
    (directory / 'setup.html').write_text('<title>Setup</title>')
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(12000)
        page.goto(url + 'setup.html')
        page.evaluate("""async () => {
            await navigator.serviceWorker.register('other.js', {scope: './other/'})
            await navigator.serviceWorker.register('sw.js')
            await navigator.serviceWorker.ready
        }""")
        page.goto(url + '?simple')
        page.wait_for_selector('svg.simple-map path')
        page.wait_for_function('navigator.serviceWorker.getRegistration().then(item => !item)')
        assert page.evaluate("navigator.serviceWorker.getRegistration('./other/').then(item => item.scope)") == url + 'other/'
        worker.write_bytes(current)
        page.evaluate("navigator.serviceWorker.register('sw.js').then(item => item.scope)")
        page.wait_for_function('navigator.serviceWorker.getRegistration().then(item => !item)')
        browser.close()


@pytest.mark.browser
def test_worker_retry(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    db, _ = build(directory)
    db.close()
    original = SimpleHTTPRequestHandler.send_head

    def deny_page(handler):
        if handler.path == '/index.html':
            handler.send_error(403)
            return None
        return original(handler)

    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        page.set_default_timeout(12000)
        page.goto(url + '?simple')
        page.wait_for_selector('svg.simple-map path')
        page.locator('#health').click()
        page.locator('#manage-copy').click()
        page.locator('#detail .primary').click()
        page.locator('#panel').wait_for(state='hidden')
        page.wait_for_function('!!navigator.serviceWorker.controller')
        monkeypatch.setattr(SimpleHTTPRequestHandler, 'send_head', deny_page)
        assert page.goto(url + 'index.html').status == 403
        assert not page.locator('main').count()
        page.goto(url + '?simple')
        page.wait_for_selector('svg.simple-map path')
        page.evaluate('caches.keys().then(keys => Promise.all(keys.map(name => caches.delete(name))))')
        context.set_offline(True)
        response = page.reload(wait_until='domcontentloaded')
        assert response.status == 503
        assert 'no-store' in response.headers['cache-control']
        assert 'Cannot load the map' in page.locator('h1').inner_text()
        context.set_offline(False)
        page.get_by_role('link', name='Try again').click()
        page.wait_for_selector('svg.simple-map path')
        browser.close()


@pytest.mark.browser
def test_simple_map(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    db, _ = build(directory)
    db.close()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--disable-webgl'])
        page = browser.new_page(viewport={'width': 390, 'height': 664}, is_mobile=True, has_touch=True)
        page.set_default_timeout(12000)
        page.goto(url)
        page.wait_for_selector('svg.simple-map path')
        page.locator('.simple-map [role=button]').first.tap()
        assert 'headline names' in page.locator('#detail').inner_text()
        page.locator('#close').tap()
        check_layers(page)
        page.goto(url + '?simple')
        page.wait_for_selector('svg.simple-map path')
        assert page.locator('canvas').count() == 0
        browser.close()


def transport_site(directory, crowded=False):
    import time
    now = int(time.time())
    region = sample_region()
    db = connect(directory.parent / 'traffic.db')
    aircraft = dict(SOURCE, id='sample-air', name='Example ADS-B', category='aviation')
    vessels = dict(SOURCE, id='sample-sea', name='Example AIS', category='maritime')
    records = []
    for kind, x, y in (('civilian', -82.2, 22.95), ('military', -76.2, 23.2), ('unknown', -75.9, 20.25)):
        records.append(dict(id=kind, title='Test flight ' + kind, time=now - 15, precision='point',
                            status='measured', metric='transport', classification=kind, basis='Test data.',
                            operator='Sample Air', registration='TEST-1', role='Test aircraft',
                            geometry=dict(type='Point', coordinates=[x, y])))
    records[1].update(model='T001', heading=275, speed_kt=230, altitude_ft=12500)
    if crowded:
        records.append(dict(records[0], id='rotor', title='Test helicopter', rotorcraft=True,
                            geometry=dict(type='Point', coordinates=[-82.19, 22.95])))
    ingest(db, aircraft, region, records, now)
    vessel = dict(records[0], id='ship', title='Test ship', identity='MMSI 339000001', role='Cargo',
                  receiver='station', operator='Sample Marine', heading=95,
                  geometry=dict(type='Point', coordinates=[-78.3, 20.7]))
    ingest(db, vessels, region, [vessel], now)
    export(db, region, [aircraft, vessels], directory, now)
    db.close()


@pytest.mark.browser
@pytest.mark.parametrize('simple', [False, True])
def test_aircraft_and_ships(site, simple):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    transport_site(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url + ('?simple' if simple else ''))
        page.wait_for_selector('.simple-map' if simple else '.maplibregl-canvas')
        page.wait_for_selector('#map [data-kind=military]')
        assert page.locator('#map [data-kind]').count() == 4
        assert page.locator('#feed .row').count() == 0
        page.get_by_role('button', name='Show list').tap()
        assert page.locator('#feed .row').count() == 4
        page.locator('#days button').first.tap()
        assert page.locator('.row').count() == 0
        assert page.locator('#facts [data-layer=air-total] b').inner_text().strip() == '0'
        page.locator('#day').tap()
        for kind in ('civilian', 'military'):
            control = page.locator('#facts [data-layer=%s]' % kind)
            assert control.locator('b').inner_text().strip() == '1'
            assert control.locator('svg').is_visible()
            control.tap()
            assert page.locator('#map [data-kind]').count() == 1
            assert page.locator('.row').count() == 1
            mark = page.locator('#map [data-kind=%s]' % kind)
            if kind == 'military':
                assert 'T001' in mark.inner_text()
                assert '230 kt' in mark.inner_text()
                assert 'rotate(275' in mark.locator('svg path').get_attribute('transform')
            mark.tap()
            detail = page.locator('#detail').inner_text()
            assert ('22.95, -82.2' if kind == 'civilian' else '23.2, -76.2') in detail
            assert 'Example ADS-B' in detail and 'Test data.' in detail
            assert 'Sample Air' in detail and 'TEST-1' in detail
            page.locator('#close').tap()
            control.tap()
        assert page.locator('#map [data-kind=unknown]').is_visible()
        ships = page.locator('#facts [data-layer=ship-civilian]')
        assert ships.locator('b').inner_text().strip() == '1'
        assert page.locator('#facts [data-layer=ship-military] b').inner_text().strip() == '0'
        ships.tap()
        assert page.locator('#map .vehicle').count() == 1
        ship = page.locator('#map [data-category=maritime]')
        assert 'rotate(95' in ship.locator('svg path').first.get_attribute('transform')
        ship.tap()
        detail = page.locator('#detail').inner_text()
        assert 'Example AIS' in detail and 'MMSI / JAMAICA' in detail and 'Cargo' in detail
        assert 'Sample Marine' in detail and 'station' in detail
        page.locator('#close').tap()
        ships.tap()
        page.route('**/data/latest.json', lambda route: route.abort())
        page.evaluate('''() => {
            const start = Date.now();
            Date.now = () => start + 900000;
            window.dispatchEvent(new Event('online'));
        }''')
        page.locator('#map [data-kind]').first.wait_for(state='detached')
        assert page.locator('#facts [data-layer=military] b').inner_text().strip() == '--'
        assert page.locator('#air-update a.overdue').get_attribute('aria-label') == 'Example ADS-B / Update overdue'
        assert page.locator('#sea-update a.overdue').get_attribute('aria-label') == 'Example AIS / Update overdue'
        assert page.locator('.row').count() == 0
        browser.close()


@pytest.mark.browser
@pytest.mark.parametrize('simple', [False, True])
def test_nearby_aircraft(site, simple):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    transport_site(directory, crowded=True)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 390, 'height': 750}, is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url + ('?simple' if simple else ''))
        page.wait_for_selector('.simple-map' if simple else '.maplibregl-canvas')
        group = page.locator('#map [aria-label="1 plane, 1 helicopter"]')
        api.expect(page.locator('#scale #brief')).to_be_visible()
        api.expect(page.locator('#events')).to_be_hidden()
        civilians = page.locator('#facts [data-layer=civilian] b')
        military = page.locator('#facts [data-layer=military] b')
        ships = page.locator('#facts [data-layer=ship-civilian] b')
        api.expect(page.locator('#brief [data-kind=milPlanes] b')).to_have_text('1')
        api.expect(page.locator('#brief [data-kind=govShips] b')).to_have_text('0')
        helicopter = page.locator('#brief [data-kind=helicopters]')
        api.expect(helicopter.locator('b')).to_have_text('1')
        helicopter.tap()
        api.expect(page.locator('#events #brief')).to_be_visible()
        api.expect(page.locator('#map .vehicle')).to_have_count(1)
        api.expect(page.locator('#feed .row')).to_contain_text('Test helicopter')
        helicopter.tap()
        group.tap()
        assert page.locator('#panel .row').count() == 2
        api.expect(civilians).to_have_text('2')
        api.expect(military).to_have_text('1')
        api.expect(ships).to_have_text('1')
        if simple:
            shore = page.locator('svg.simple-map > g').first
            before = shore.get_attribute('transform')
        page.get_by_text('Zoom in on this group').tap()
        api.expect(military).to_have_text('0')
        api.expect(ships).to_have_text('0')
        api.expect(civilians).to_have_text('2')
        if simple:
            assert shore.get_attribute('transform') != before
        page.locator('#fit').tap()
        api.expect(military).to_have_text('1')
        api.expect(ships).to_have_text('1')
        if simple:
            assert shore.get_attribute('transform') == before
        group.tap()
        page.locator('#panel .row').filter(has_text='Test helicopter').tap()
        assert '22.95, -82.19' in page.locator('#detail').inner_text()
        browser.close()


@pytest.mark.browser
def test_routing_status(site):
    from time import time
    from sitrep.store import failure

    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now = int(time())
    region = sample_region()
    db = connect(directory.parent / 'routing.db')
    source = dict(SOURCE, id='ripestat', name='RIPEstat', category='internet', interval=900)
    reach = dict(source, id='ioda', name='IODA')
    item = dict(id='sample', metric='bgp_routing', title='Major change in IPv4 prefixes.',
                time=now - 3600, precision='national', status='measured', value=1)
    ingest(db, source, region, [dict(item, bgp_counts=[80, 10, 4], bgp_previous=[100, 10, 4])], now)
    ingest(db, reach, region, [dict(item, title='Reachability reading.', metric='reachability_change', value=4)], now)
    export(db, region, [source, reach], directory, now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--disable-webgl'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url)
        control = page.locator('#facts [data-layer=internet]')
        api.expect(control).to_contain_text('BGP change')
        api.expect(control).to_contain_text('+4%')
        control.tap()
        detail = page.locator('#detail').inner_text()
        assert 'IPv4 prefixes' in detail and 'UTC' in detail and 'Reachability reading' in detail
        assert page.locator('#detail .routes .routing-change td').all_inner_texts() == ['100', '80']
        assert 'undefined' not in detail
        page.locator('#close').tap()
        failure(db, source, now + 5, 'Connection failed')
        export(db, region, [source, reach], directory, now + 5)
        page.reload()
        api.expect(control).to_contain_text('BGP --')
        api.expect(control).to_contain_text('+4%')
        browser.close()
    db.close()
