import pytest

from sitrep import publish, store
from test_sitrep_site import transport_site
from tools import prepare_world


def circling_report(db, region, sources, now):
    report = store.snapshot(db, region, sources, now)
    for row in report['events']:
        if row['classification'] != 'civilian':
            continue
        end = row['time']
        row['circling'] = dict(start=end - 420, end=end, direction='clockwise',
                               degrees=360, samples=12, radius_m=500)
        if row['category'] == 'aviation':
            row.update(compared_at=end, comparison_feed='adsbfi', missing_feed='adsblol')
    return report


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_circling_details(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    monkeypatch.setattr(publish, 'snapshot', circling_report)
    transport_site(directory / 'xx')
    land = dict(type='MultiPolygon', coordinates=[[[[-85, 20], [-75, 20], [-75, 24], [-85, 20]]]])
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: land)
    prepare_world.build(directory, directory / 'land.zip')
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        api.expect(page.locator('#map .vehicle.circling')).to_have_count(2)
        api.expect(page.locator('#turns')).to_contain_text('Loitering')
        api.expect(page.locator('#category option[value=":circling"]')).to_have_text('Loitering')
        api.expect(page.locator('#turns b')).to_have_text('2')
        page.locator('#turns').tap()
        api.expect(page.locator('#map .vehicle')).to_have_count(2)
        api.expect(page.locator('#feed .row')).to_have_count(0)
        page.get_by_role('button', name='Show list').tap()
        api.expect(page.locator('#feed .row')).to_have_count(2)
        page.get_by_role('button', name='Full map').tap()
        api.expect(page.locator('#feed .row')).to_have_count(0)
        page.locator('#turns').tap()
        for category in ('aviation', 'maritime'):
            page.locator('#map .vehicle.circling[data-category=' + category + ']').tap()
            note = page.locator('#detail .circling-note').inner_text()
            assert all(value in note.lower() for value in ('loitering', 'clockwise', 'utc', '12'))
            assert page.locator('#detail .anomaly-note').is_visible() == (category == 'aviation')
            page.locator('#close').tap()
        page.locator('#map .vehicle[data-kind=military]').tap()
        assert not page.locator('#detail .circling-note').count()
        page.goto(url + suffix)
        page.wait_for_selector('#flat' if suffix else '#globe canvas')
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        loitering = page.locator('#layers [data-category=circling]')
        api.expect(loitering).to_contain_text('Loitering')
        loitering.tap()
        api.expect(page.locator('#layers [data-category=circling] b')).to_have_text('2')
        page.locator('#map .vehicle.circling.grouped').tap()
        api.expect(page.locator('#rows .circling-note')).to_have_count(2)
        api.expect(page.locator('#rows .circling-note').first).to_contain_text('Loitering')
        api.expect(page.locator('#rows .anomaly-note')).to_have_count(1)
        browser.close()
