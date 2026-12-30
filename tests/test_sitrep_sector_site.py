import json

import pytest

from test_sitrep_site import transport_site


@pytest.mark.browser
@pytest.mark.parametrize('limited', [True, False])
def test_air_check(site, limited):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    transport_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    path = directory / latest['snapshot']
    report = json.loads(path.read_bytes())
    now = latest['generated']
    feed = next(s for s in report['sources'] if s['category'] == 'aviation')
    feed.update(id='adsbfi', name='adsb.fi', max_age=120)
    report['sources'].append(dict(feed, id='adsblol', name='adsb.lol', success=now - 140,
                                  error='HTTP 429' if limited else None))
    check = dict(index=2, total=21, lat=22.0, lon=-80.25, radius_nm=236, next=now + 90)
    for row in report['events']:
        if row['category'] == 'aviation':
            row.update(source='adsbfi', feeds=['adsbfi'])
    if limited:
        check.update(error='HTTP 429')
    else:
        check.update(compared=now - 140, shared=8, only_fi=1, only_lol=0)
        flight = next(r for r in report['events'] if r['title'] == 'Test flight civilian')
        flight.update(missing_feed='adsblol', compared_at=check['compared'], comparison_feed='adsbfi')
    report['air_check'] = check
    path.write_text(json.dumps(report))
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=320, height=568), is_mobile=True, has_touch=True, locale='en')
        page.set_default_timeout(5000)
        page.goto(url + '?simple')
        control = page.locator('#air-update .air-check')
        api.expect(control).to_have_text('Rate limit' if limited else 'Area 2/21')
        api.expect(page.locator('#air-update a.overdue')).to_have_count(int(limited))
        api.expect(page.locator('#facts [data-layer=air-total] b')).to_have_text('3')
        api.expect(page.locator('#map .vehicle.anomaly')).to_have_count(int(not limited))
        for width in (320, 390):
            page.set_viewport_size(dict(width=width, height=670))
            assert page.locator('#air-update').evaluate('e => e.scrollWidth <= e.clientWidth')
        control.tap()
        summary = page.locator('#detail .air-summary')
        api.expect(summary).to_contain_text('Aircraft comparison')
        api.expect(summary).to_contain_text('Area 2/21 / 22.00, -80.25 / radius 236 NM')
        api.expect(summary).to_contain_text('Earliest next check')
        if limited:
            api.expect(summary).to_contain_text('HTTP 429')
            api.expect(summary).to_contain_text('No paired comparison')
            api.expect(summary.locator('.air-counts')).to_have_count(0)
        else:
            api.expect(summary.locator('b')).to_have_text(['8', '1', '0'])
            page.locator('#close').tap()
            page.locator('#map .vehicle.anomaly').tap()
            api.expect(page.locator('#detail')).to_contain_text('Area 2/21')
            api.expect(page.locator('#detail')).to_contain_text('Missing from adsb.lol')
        page.locator('#close').tap()
        page.locator('#layers').tap()
        page.locator('#lang').tap()
        page.locator('#health').tap()
        api.expect(summary).to_contain_text('Zona 2/21')
        browser.close()
