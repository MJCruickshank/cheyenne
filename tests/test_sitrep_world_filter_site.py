import json

import pytest

from sitrep.store import digest
from test_sitrep_last_seen_site import last_seen_site


def world_filter_site(directory, monkeypatch):
    last_seen_site(directory, monkeypatch)
    region = directory / 'xx'
    pointer = region / 'data/latest.json'
    latest = json.loads(pointer.read_bytes())
    data = json.loads((region / latest['snapshot']).read_bytes())
    aircraft = next(row for row in data['events'] if row['title'] == 'First report')
    vessel = next(row for row in data['events'] if row['category'] == 'maritime')
    data['ground'] = [dict(aircraft, id='parked', title='Parked aircraft', identity='ICAO AAAA05',
                           classification='military', category='ground', ground=True)]
    data['events'].append(dict(vessel, id='patrol', title='Patrol ship', identity='MMSI 339000002',
                               classification='military'))
    encoded = json.dumps(data).encode()
    latest['snapshot'] = 'data/snapshots/' + digest(encoded) + '.json'
    (region / latest['snapshot']).write_bytes(encoded)
    pointer.write_text(json.dumps(latest))
    return region


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_world_craft_filter(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    world_filter_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + suffix)
        page.wait_for_selector('#flat' if suffix else '#globe canvas')
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        craft = page.get_by_role('combobox', name='Craft filter')

        def layer(category):
            return page.locator('#layers [data-category=%s]' % category)

        def counts(air, sea, ground, pins):
            for category, count in [('aviation', air), ('maritime', sea), ('ground', ground),
                                    ('lastSeen', pins), ('hazards', 1)]:
                api.expect(layer(category).locator('b')).to_have_text(str(count))

        api.expect(craft).to_have_value('all')
        api.expect(layer('hide-stale')).to_have_count(0)
        api.expect(craft.locator('option')).to_have_text([
            'All craft', 'Exclude civilian', 'Civilian only', 'Military only', 'Unknown only'])
        counts(2, 2, 0, 2)
        layer('ground').tap()
        layer('lastSeen').tap()
        counts(2, 2, 1, 0)
        craft.select_option('exclude')
        counts(1, 1, 1, 0)
        craft.select_option('civilian')
        counts(1, 1, 0, 0)
        craft.select_option('military')
        counts(0, 1, 1, 0)
        api.expect(page.locator('#map .vehicle.with-military svg').first).to_have_css('border-radius', '5px')
        craft.select_option('unknown')
        counts(1, 0, 0, 0)
        api.expect(page.locator('#map .vehicle')).to_have_attribute('data-kind', 'unknown')
        api.expect(layer('ground')).to_have_attribute('aria-pressed', 'true')
        api.expect(layer('lastSeen')).to_have_attribute('aria-pressed', 'false')
        layer('lastSeen').tap()
        counts(1, 0, 0, 2)
        page.locator('#reset').tap()
        api.expect(craft).to_have_value('all')
        counts(2, 2, 0, 2)
        assert not errors
        browser.close()


@pytest.mark.browser
def test_world_stale_traffic(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    region = world_filter_site(directory, monkeypatch)
    latest = json.loads((region / 'data/latest.json').read_bytes())
    data = json.loads((region / latest['snapshot']).read_bytes())
    data['region']['show_saved_traffic'] = True
    feed = next(source for source in data['sources'] if source['category'] == 'aviation')
    feed['error'] = 'HTTP 429'
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (latest['generated'] * 1000))
        page.route('**/xx/data/snapshots/*', lambda route: route.fulfill(json=data))
        page.goto(url + '?simple')
        status = page.locator('#status')
        toggle = page.get_by_role('button', name='Hide stale positions')
        anomalies = page.locator('#layers [data-category=anomaly]')
        api.expect(status).to_contain_text('2 current / 2 stale')
        api.expect(toggle).to_have_attribute('aria-pressed', 'false')
        toggle.tap()
        api.expect(status).to_contain_text('2 current / 2 stale hidden')
        api.expect(status).to_contain_text('HTTP 429')
        api.expect(page.locator('#layers [data-category=aviation] b')).to_have_text('0')
        api.expect(page.locator('#layers [data-category=maritime] b')).to_have_text('2')
        anomalies.tap()
        api.expect(status).to_contain_text('0 current / 1 stale hidden')
        api.expect(page.locator('#map .vehicle')).to_have_count(0)
        toggle.tap()
        api.expect(anomalies).to_have_attribute('aria-pressed', 'true')
        api.expect(page.locator('#map .vehicle.stale')).to_have_count(1)
        anomalies.tap()
        toggle.tap()
        page.evaluate('Date.now = () => %d' % ((latest['generated'] + 7200) * 1000))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        api.expect(status).to_contain_text('0 current / 4 stale hidden')
        api.expect(page.locator('#map .vehicle')).to_have_count(0)
        page.locator('#reset').tap()
        api.expect(toggle).to_have_attribute('aria-pressed', 'false')
        api.expect(status).to_contain_text('Stale positions')
        api.expect(status).to_contain_text('HTTP 429')
        for category in ('aviation', 'maritime'):
            api.expect(page.locator('#layers [data-category=%s] b' % category)).to_have_text('2')
        ground = page.locator('#layers [data-category=ground]')
        ground.tap()
        api.expect(ground.locator('b')).to_have_text('1')
        page.locator('#craft').select_option('unknown')
        marker = page.locator('#map .vehicle.stale')
        api.expect(marker).to_have_count(1)
        marker.tap()
        api.expect(page.locator('#rows')).to_contain_text('First report')
        api.expect(page.locator('#rows')).to_contain_text('Stale position')
        api.expect(page.locator('#rows')).to_contain_text('UTC')
        page.locator('#detail form button').tap()
        toggle.tap()
        api.expect(marker).to_have_count(0)
        page.reload()
        api.expect(toggle).to_have_attribute('aria-pressed', 'false')
        api.expect(status).to_contain_text('2 current / 2 stale')
        browser.close()


@pytest.mark.browser
def test_world_access_change(site, monkeypatch):
    from tools import prepare_world

    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    region = world_filter_site(directory, monkeypatch)
    pointer = region / 'data/latest.json'
    latest = json.loads(pointer.read_bytes())
    data = json.loads((region / latest['snapshot']).read_bytes())
    hazard = next(row for row in data['events'] if row['category'] == 'hazards')
    other = dict(hazard, id='other', title='Other alert', geometry=dict(type='Point', coordinates=[70, 10]))
    second = dict(version=1, events=[other], sources=[s for s in data['sources'] if s['id'] == hazard['source']])
    entries = prepare_world.reports(directory)
    entries.append(('Other area', 'other', 'YY', 70, 10))
    (directory / 'index.html').write_text(prepare_world.render(entries))
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.route('**/other/data/latest.json', lambda route: route.fulfill(json=latest))
        page.route('**/other/data/snapshots/*', lambda route: route.fulfill(json=second))
        page.goto(url + '?simple')
        status = page.locator('#status')
        air = page.locator('#layers [data-category=aviation] b')
        alerts = page.locator('#layers [data-category=hazards] b')
        api.expect(air).to_have_text('2')
        api.expect(alerts).to_have_text('2')

        def reload():
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

        check = url + region.name + '/data/latest.json'
        page.route(check, lambda route: route.abort())
        reload()
        api.expect(status).to_contain_text('Cannot update')
        api.expect(air).to_have_text('2')
        page.unroute(check)
        reload()
        api.expect(status).not_to_contain_text('Cannot update')
        page.locator('#map .vehicle.circling.grouped').tap()
        article = page.locator('#rows article').filter(has_text='Loop flight')
        article.get_by_role('button', name='View track').tap()
        page.locator('#track-card .track-details').tap()
        api.expect(page.locator('#rows')).to_contain_text('Loop flight')
        for code in (401, 403):
            if code == 401:
                page.route(check, lambda route: route.fulfill(status=401))
            else:
                changed = 'data/snapshots/0000000000000000.json'
                page.route(check, lambda route: route.fulfill(json=dict(latest, snapshot=changed)))
                page.route(url + region.name + '/' + changed, lambda route: route.fulfill(status=403))
            reload()
            api.expect(status).to_contain_text('Cannot update')
            api.expect(air).to_have_text('No data')
            api.expect(alerts).to_have_text('1')
            api.expect(page.locator('#detail')).to_be_hidden()
            api.expect(page.locator('#rows')).to_be_empty()
            api.expect(page.locator('#track-card')).to_be_hidden()
            api.expect(page.locator('#map .vehicle')).to_have_count(0)
            api.expect(page.get_by_role('button', name='Other alert')).to_be_visible()
            page.unroute(check)
            reload()
            api.expect(status).not_to_contain_text('Cannot update')
            api.expect(air).to_have_text('2')
            api.expect(alerts).to_have_text('2')
        browser.close()


@pytest.mark.browser
def test_overlapping_regions(site, monkeypatch):
    from tools import prepare_world

    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    region = world_filter_site(directory, monkeypatch)
    latest = json.loads((region / 'data/latest.json').read_bytes())
    data = json.loads((region / latest['snapshot']).read_bytes())
    airport = dict(id='site-xx-port', category='airports', metric='location', source='Airport list',
                   title='Airport', geometry=dict(type='Point', coordinates=[-80.1, 21]))
    data['locations'] = [airport]
    first = next(r for r in data['events'] if r['title'] == 'First report')
    feed = next(s for s in data['sources'] if s['id'] == first['source'])
    previous = dict(first, id='other-flight', source='other', time=first['time'] - 10,
                    classification='military', title='Old report')
    second = dict(version=1, sources=[dict(feed, id='other')], events=[previous],
                  locations=[dict(airport, id='site-yy-port'), dict(airport, id='site-yy-field', title='Field')])
    entries = prepare_world.reports(directory)
    entries.append(('Other area', 'other', 'YY', -78.3, 21))
    (directory / 'index.html').write_text(prepare_world.render(entries))
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.route('**/xx/data/snapshots/*', lambda route: route.fulfill(json=data))
        page.route('**/other/data/latest.json', lambda route: route.fulfill(json=latest))
        page.route('**/other/data/snapshots/*', lambda route: route.fulfill(json=second))
        page.goto(url + '?simple')
        airports = page.locator('#layers [data-category=airports]')
        airports.tap()
        api.expect(airports.locator('b')).to_have_text('2')
        air = page.locator('#layers [data-category=aviation] b')
        api.expect(air).to_have_text('2')
        page.locator('#craft').select_option('military')
        api.expect(air).to_have_text('0')
        browser.close()
