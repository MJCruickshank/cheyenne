import json

import pytest

from sitrep.flight_links import attach
from sitrep.store import digest
from test_sitrep_flight_links import REVIEW, save
from test_sitrep_tracks_site import track_site


@pytest.mark.browser
def test_flight_link_layers(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    track_site(directory, monkeypatch)
    region = directory / 'xx'
    pointer = region / 'data/latest.json'
    latest = json.loads(pointer.read_bytes())
    report = json.loads((region / latest['snapshot']).read_bytes())
    flight = next(row for row in report['events'] if row['title'] == 'First report')
    flight.update(identity='ICAO 12345A', registration='C-ABCD')
    report['events'] = [flight]
    groups = save(directory.parent / 'groups', {'Example': ['12345a']})
    reviews = save(directory.parent / 'reviews', [dict(REVIEW, through='2099-12-31')])
    attach(report, directory, groups, reviews)
    body = json.dumps(report).encode()
    latest['snapshot'] = 'data/snapshots/' + digest(body) + '.json'
    (region / latest['snapshot']).write_bytes(body)
    save(pointer, latest)

    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        for path in ('xx/', ''):
            page.goto(url + path + '?simple')
            plane = page.locator('#map .vehicle')
            api.expect(plane).to_have_count(1)
            api.expect(plane.locator('.link-ring')).to_have_count(0)
            for status, source, href in [
                ('unverified', 'Widely Reported', 'https://widelyreported.org/adsb?group=Example'),
                ('confirmed', REVIEW['source'], REVIEW['url']),
            ]:
                if path:
                    page.locator('#layers').tap()
                check = page.locator('#links-' + status)
                api.expect(check).not_to_be_checked()
                if status == 'unverified':
                    api.expect(page.locator('#links-confirmed')).not_to_be_checked()
                else:
                    page.locator('#links-unverified').tap()
                check.tap()
                if path:
                    page.locator('#layers').tap()
                api.expect(plane.locator('.link-ring')).to_have_count(1)
                api.expect(plane.locator('.link-ring.' + status)).to_have_count(1)
                plane.tap()
                evidence = page.locator('#detail .flight-evidence')
                api.expect(evidence.locator('.link-tag.' + status)).to_be_visible()
                api.expect(evidence.locator('a')).to_contain_text(source)
                api.expect(evidence.locator('a')).to_have_attribute('href', href)
                page.locator('#close' if path else '#detail form button').tap()
            page.locator('#fit' if path else '#reset').tap()
            api.expect(plane.locator('.link-ring')).to_have_count(0)
        assert not errors
        browser.close()
