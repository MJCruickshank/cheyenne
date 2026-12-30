import json
import re

import pytest

from sitrep.store import digest, encode
from test_sitrep_airspace_site import airspace_site


def publish(directory, report, stamp):
    index = directory / 'data/latest.json'
    latest = json.loads(index.read_bytes())
    body = encode(report).encode()
    latest.update(generated=stamp, snapshot='data/snapshots/' + digest(body) + '.json')
    (directory / latest['snapshot']).write_bytes(body)
    index.write_text(encode(latest))


def saved_site(directory):
    now = airspace_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    report = json.loads((directory / latest['snapshot']).read_bytes())
    report['region']['show_saved_traffic'] = True
    for source in report['sources']:
        source['max_age'] = 120 if source['category'] == 'aviation' else 240
    publish(directory, report, now)
    return now, report


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_saved_traffic_controls(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, _ = saved_site(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        banner = page.locator('#saved-traffic')
        flights = page.locator('#map .vehicle[data-category=aviation]')
        ships = page.locator('#map .vehicle[data-category=maritime]')
        total = page.locator('#facts [data-layer=air-total] b')
        official = page.locator('#hud-air b')
        api.expect(flights).to_have_count(3)
        api.expect(banner).to_be_hidden()
        api.expect(page.locator('#map .vehicle.stale')).to_have_count(0)
        page.evaluate('Date.now = () => %d' % ((now+130)*1000))
        api.expect(banner).to_be_visible()
        api.expect(banner).to_contain_text('Aircraft / Stale')
        api.expect(banner).to_contain_text(re.compile(r'\d{1,2}:\d{2}'))
        api.expect(flights).to_have_count(3)
        api.expect(page.locator('#map .vehicle.stale[data-category=aviation]')).to_have_count(3)
        api.expect(total).to_have_text('3')
        api.expect(official).to_have_text('1')
        api.expect(page.locator('#brief [data-kind=helicopters] b')).to_have_text('1')
        api.expect(ships).to_have_count(1)
        api.expect(page.locator('#map .vehicle.stale[data-category=maritime]')).to_have_count(0)
        api.expect(page.locator('#hud-age b')).to_have_text('2m')
        api.expect(page.locator('#hud-notams b')).to_have_text('1')
        page.locator('#hud-air').tap()
        api.expect(page.locator('.hud-roster .notice-row')).to_have_count(1)
        api.expect(page.locator('.hud-roster')).to_contain_text('Test flight military')
        api.expect(page.locator('.hud-roster')).to_contain_text('Stale')
        page.locator('#close').tap()
        page.locator('#craft').select_option('civilian')
        api.expect(flights).to_have_count(1)
        api.expect(total).to_have_text('1')
        api.expect(official).to_have_text('0')
        api.expect(ships).to_have_count(1)
        api.expect(page.locator('#map .vehicle.stale')).to_have_count(1)
        api.expect(page.locator('#craft')).to_have_value('civilian')
        page.locator('#fit').tap()
        api.expect(flights).to_have_count(3)
        military = page.locator('#map .vehicle[data-kind=military]')
        military.hover()
        api.expect(military).to_contain_text('T001')
        military.tap()
        api.expect(page.locator('#detail')).to_contain_text('Test flight military')
        api.expect(page.locator('#detail')).to_contain_text('Stale')
        page.locator('#close').tap()
        page.evaluate('Date.now = () => %d' % ((now+250)*1000))
        api.expect(page.locator('#map .vehicle.stale[data-category=maritime]')).to_have_count(1)
        api.expect(ships).to_have_count(1)
        api.expect(page.locator('#hud-ships b')).to_have_text('1')
        api.expect(page.locator('#facts [data-layer=ship-total] b')).to_have_text('1')
        page.locator('#hud-ships').tap()
        api.expect(page.locator('.hud-roster')).to_contain_text('Test ship')
        api.expect(page.locator('.hud-roster')).to_contain_text('Stale')
        page.locator('#close').tap()
        api.expect(flights).to_have_count(3)
        api.expect(total).to_have_text('3')
        assert not errors
        browser.close()


@pytest.mark.browser
def test_individual_positions_expire(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    flight = next(row for row in report['events'] if row['classification'] == 'military')
    flight['time'] = now - 100
    report['airspace']['sources'][1]['error'] = None
    report['ground'] = [dict(flight, category='ground', ground=True, time=now-300, id='parked')]
    publish(directory, report, now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        api.expect(page.locator('#map .vehicle')).to_have_count(4)
        api.expect(page.locator('#saved-traffic')).to_be_hidden()
        page.evaluate('Date.now = () => %d' % ((now+30)*1000))
        api.expect(page.locator('#map .vehicle.stale[data-kind=military]')).to_have_count(1)
        api.expect(page.locator('#map .vehicle:not(.stale)')).to_have_count(3)
        api.expect(page.locator('#saved-traffic')).to_be_hidden()
        page.locator('#hud-age').tap()
        api.expect(page.locator('.traffic-status')).to_contain_text('Aircraft / Current 2 / Stale 1')
        api.expect(page.locator('.traffic-status')).to_contain_text('Ships / Current 1 / Stale 0')
        api.expect(page.locator('.traffic-status')).to_contain_text('On ground / Current 0 / Stale 1')
        api.expect(page.locator('#checked')).to_contain_text('Updated')
        page.locator('#close').tap()
        api.expect(page.locator('#hud-age b')).to_have_text('30s')
        api.expect(page.locator('#facts [data-layer=air-total] b')).to_have_text('3')
        api.expect(page.locator('#hud-air b')).to_have_text('1')
        browser.close()


@pytest.mark.browser
def test_traffic_rate_limit(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    feed = next(source for source in report['sources'] if source['category'] == 'aviation')
    feed.update(error='HTTP 429', success=now-20, checked=now)
    for row in report['events']:
        if row['category'] == 'aviation':
            row['time'] = now-35
    publish(directory, report, now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        banner = page.locator('#saved-traffic')
        api.expect(banner).to_be_visible()
        api.expect(banner).to_contain_text('429')
        api.expect(banner).to_contain_text('Stale')
        api.expect(page.locator('#map .vehicle.stale[data-category=aviation]')).to_have_count(3)
        api.expect(page.locator('#map .vehicle:not(.stale)[data-category=maritime]')).to_have_count(1)
        api.expect(page.locator('#facts [data-layer=air-total] b')).to_have_text('3')
        api.expect(page.locator('#air-update a.overdue')).to_have_attribute('aria-label', re.compile('429'))
        browser.close()


@pytest.mark.browser
def test_saved_traffic_returns_to_live(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    later = now + 300
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (later * 1000))
        page.goto(url + '?simple')
        flights = page.locator('#map .vehicle[data-category=aviation]')
        banner = page.locator('#saved-traffic')
        api.expect(banner).to_be_visible()
        api.expect(flights).to_have_count(3)
        api.expect(page.locator('#map .vehicle.stale')).to_have_count(4)
        with page.expect_response('**/data/latest.json') as unchanged:
            page.evaluate("window.dispatchEvent(new Event('online'))")
        unchanged.value.finished()
        api.expect(banner).to_be_visible()
        report['events'] = [row for row in report['events'] if row['classification'] == 'military'
                            or row['category'] == 'maritime']
        for row in report['events']:
            row.update(time=later-5, title='New flight report' if row['category'] == 'aviation' else 'New ship report')
        for source in report['sources']:
            source.update(success=later, checked=later, count=1)
        publish(directory, report, later)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        api.expect(banner).to_be_hidden()
        api.expect(flights).to_have_count(1)
        api.expect(page.locator('#map .vehicle[data-category=maritime]')).to_have_count(1)
        api.expect(page.locator('#map .vehicle.stale')).to_have_count(0)
        api.expect(page.locator('#facts [data-layer=air-total] b')).to_have_text('1')
        page.locator('#hud-air').tap()
        api.expect(page.locator('.hud-roster')).to_contain_text('New flight report')
        api.expect(page.locator('.hud-roster')).not_to_contain_text('Test flight military')
        browser.close()


@pytest.mark.browser
def test_saved_traffic_after_long_gap(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    later = now + 14 * 86400
    for row in report['events']:
        row['stale'] = True
    publish(directory, report, later)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (later * 1000))
        page.goto(url + '?simple')
        markers = page.locator('#map .vehicle.stale')
        api.expect(markers).to_have_count(4)
        stamp = max(row['time'] for row in report['events'])
        assert page.locator('#saved-traffic time').evaluate('t => Date.parse(t.dateTime)') == stamp * 1000
        page.locator('#periods [value="1"]').tap()
        api.expect(markers).to_have_count(0)
        page.locator('#fit').tap()
        api.expect(markers).to_have_count(4)
        browser.close()


@pytest.mark.browser
def test_saved_traffic_refresh_error(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, _ = saved_site(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        api.expect(page.locator('#map .vehicle')).to_have_count(4)
        banner = page.locator('#saved-traffic')
        markers = page.locator('#map .vehicle.stale')
        target = '**/data/latest.json'
        page.route(target, lambda route: route.fulfill(status=429))
        page.evaluate("window.dispatchEvent(new Event('online'))")
        api.expect(banner).to_contain_text('429')
        api.expect(markers).to_have_count(4)
        page.unroute(target)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        api.expect(banner).to_be_hidden()
        api.expect(markers).to_have_count(0)
        api.expect(page.locator('#map .vehicle')).to_have_count(4)
        page.route(target, lambda route: route.fulfill(status=403))
        page.evaluate("window.dispatchEvent(new Event('online'))")
        api.expect(page.locator('main')).to_be_hidden()
        api.expect(banner).to_be_hidden()
        browser.close()


@pytest.mark.browser
def test_mixed_traffic_group(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    aircraft = [row for row in report['events'] if row['category'] == 'aviation']
    aircraft[0].update(time=now-130, geometry=aircraft[1]['geometry'])
    publish(directory, report, now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        marker = page.locator('#map .vehicle.mixed-stale')
        api.expect(marker).to_have_count(1)
        api.expect(marker).to_have_attribute('data-stale-count', '1')
        api.expect(marker.locator('.stale-badge')).to_have_text('1')
        api.expect(marker).to_have_attribute('aria-label', re.compile('Stale position / 1/2'))
        marker.tap()
        api.expect(page.locator('#detail .stale-tag')).to_have_count(1)
        browser.close()
