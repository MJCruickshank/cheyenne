import json

import pytest

from sitrep.store import digest
from test_sitrep_tracks_site import track_site


def last_seen_site(directory, monkeypatch):
    track_site(directory, monkeypatch)
    region = directory / 'xx'
    pointer = region / 'data/latest.json'
    latest = json.loads(pointer.read_bytes())
    snapshot = json.loads((region / latest['snapshot']).read_bytes())
    now = latest['generated']
    feed = next(s for s in snapshot['sources'] if s['category'] == 'aviation')
    feed.update(id='adsbfi', name='adsb.fi', max_age=120)
    for row in snapshot['events']:
        if row['category'] == 'aviation':
            row.update(source=feed['id'], feeds=[feed['id']])
    flight = next(r for r in snapshot['events'] if r['title'] == 'First report')
    flight['classification'] = 'unknown'

    def aircraft(code, x, stamp):
        return dict(flight, id='adsbfi-' + digest(code.encode()), title='Flight ' + code,
                    identity='ICAO ' + code, time=stamp, changed=stamp, acquired=stamp,
                    geometry=dict(type='Point', coordinates=[x, 20.8]))

    def publish():
        data = json.dumps(snapshot).encode()
        latest['snapshot'] = 'data/snapshots/' + digest(data) + '.json'
        (region / latest['snapshot']).write_bytes(data)
        pointer.write_text(json.dumps(latest))

    pins = []
    for code, x, age in [('AAAA03', -81.3, 855), ('AAAA04', -76.1, 780)]:
        row = aircraft(code, x, now - age)
        pins.append(dict(row, id='last-' + row['id'], last_seen=row['time'], absent_at=now - 60,
                         expires=row['time'] + 900, checked_feeds=[feed['id']]))
    snapshot['last_seen'] = pins
    publish()

    def return_flight():
        latest['generated'] = now + 70
        feed.update(success=now + 70, checked=now + 70, count=3)
        snapshot['events'].append(aircraft('AAAA04', -76.1, now + 70))
        snapshot['last_seen'] = []
        publish()

    return return_flight


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_last_seen_layer(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    return_flight = last_seen_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        aircraft = page.locator('#map .vehicle[data-category=aviation]')
        pins = page.locator('#map .vehicle[data-category=lastSeen]')

        def counts(total, unknown):
            api.expect(page.locator('#facts [data-layer=air-total] b')).to_have_text(str(total))
            api.expect(page.locator('#facts [data-layer=unknown] b')).to_have_text(str(unknown))

        aircraft.first.wait_for()
        counts(2, 1)
        page.locator('#facts [data-layer=unknown]').tap()
        api.expect(aircraft).to_have_count(1)
        api.expect(aircraft).to_have_attribute('data-kind', 'unknown')
        counts(1, 1)
        page.locator('#fit').tap()
        counts(2, 1)
        page.locator('#layers').tap()
        page.locator('#legend button[data-only=lastSeen]').tap()
        if page.locator('#legend').is_visible():
            page.locator('#layers').tap()
        api.expect(aircraft).to_have_count(0)
        api.expect(pins).to_have_count(2)
        counts(0, 0)
        pins.first.tap()
        detail = page.locator('#detail')
        api.expect(detail).to_contain_text('Last seen')
        api.expect(detail).to_contain_text('adsb.fi')
        page.locator('#close').tap()
        page.evaluate('() => { const clock = Date.now; Date.now = () => clock() + 70000; }')
        api.expect(pins).to_have_count(1)
        pins.tap()
        api.expect(detail).to_contain_text('AAAA04')
        page.locator('#close').tap()
        page.locator('#fit').tap()
        counts(2, 1)
        return_flight()
        page.evaluate("window.dispatchEvent(new Event('online'))")
        counts(3, 2)
        api.expect(pins).to_have_count(0)
        page.get_by_role('button', name='Show list').tap()
        api.expect(page.locator('#feed .row').filter(has_text='AAAA04')).to_have_count(1)
        assert not errors
        browser.close()
