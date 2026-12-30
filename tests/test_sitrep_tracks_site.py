import math
from time import time

import pytest

from sitrep.collector import collect
from sitrep.publish import export
from test_regions import sample_region
from sitrep.store import connect, ingest
from test_sitrep_site import SOURCE
from tools import prepare_world


def track_site(directory, monkeypatch, *, replay_at=None):
    now = int(time()) if replay_at is None else replay_at
    region = dict(sample_region(), publish_tracks=True)
    air = dict(SOURCE, id='air', category='aviation', interval=30)
    sea = dict(SOURCE, id='sea', category='maritime', interval=30)
    heat = dict(SOURCE, id='firms', category='hazards')

    def worker(source, region, fetch, stamp):
        i = 8 + (stamp - now) // 35
        point = dict(time=stamp, precision='point', metric='transport', classification='civilian')
        if source == sea:
            return [dict(point, id='ship', title='Cargo vessel', identity='MMSI 339000001', role='Cargo',
                         geometry=dict(type='Point', coordinates=[-78.3 + i * .00001, 20.7 + i * .00001]))]
        angle = math.pi * i / 4
        xy = [-82.22 + .02 * math.cos(angle), 22.95 + .02 * math.sin(angle)]
        rows = [dict(point, id='loop', title='Loop flight', identity='ICAO AAAA01',
                     geometry=dict(type='Point', coordinates=xy))]
        if i == 8:
            rows.append(dict(point, id='new', title='First report', identity='ICAO AAAA02',
                             geometry=dict(type='Point', coordinates=[-76.2, 23.2])))
        return rows

    db = connect(directory.parent / 'tracks.db')
    for i in range(9):
        collect(db, region, [(air, worker), (sea, worker)], now - (8 - i) * 35)
    nearby = dict(id='heat', title='Local heat signal', time=now - 60, precision='point',
                  metric='fire_power', value=7, unit='MW', geometry=dict(type='Point', coordinates=[-82, 22.94]))
    ingest(db, heat, region, [nearby], now)
    export(db, region, [air, sea, heat], directory / 'xx', now, world=True, history=replay_at is not None)
    db.close()
    land = dict(type='MultiPolygon', coordinates=[[[[-85, 20], [-75, 20], [-75, 24], [-85, 20]]]])
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: land)
    prepare_world.build(directory, directory / 'land.zip')


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_selected_track(site, monkeypatch, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    track_site(directory, monkeypatch)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        card = page.locator('#track-card')
        line = page.locator('svg.track-overlay .track-line')
        turn = page.locator('svg.track-overlay .track-loitering')
        page.goto(url + 'xx/' + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        overview = page.locator('.track-overview .overview-loitering')
        api.expect(overview).to_have_count(0)
        page.locator('#layers').tap()
        page.locator('#all-tracks').check()
        page.locator('#layers').tap()
        api.expect(overview).to_be_visible()
        page.locator('#fit').tap()
        api.expect(overview).to_have_count(0)
        page.locator('.vehicle[aria-label="First report"]').tap()
        api.expect(page.locator('#detail')).to_contain_text('First report')
        api.expect(page.locator('#detail').get_by_role('button', name='Nearby')).to_be_visible()
        api.expect(card).to_be_hidden()
        page.locator('#close').tap()
        for category, title in [('aviation', 'Loop flight'), ('maritime', 'Cargo vessel')]:
            page.locator('.vehicle.circling' if category == 'aviation' else '.vehicle[data-category=maritime]').tap()
            api.expect(card).to_be_visible()
            api.expect(card.locator('.track-history')).to_contain_text('9 positions')
            api.expect(card.locator('.track-nearby')).to_have_text('Nearby')
            api.expect(card.locator('.track-position')).to_contain_text(' N / ')
            api.expect(page.locator('.track-scale')).to_be_visible()
            api.expect(line).to_be_visible()
            if category == 'maritime':
                api.expect(card.locator('.track-static')).to_contain_text('within 13 m')
            api.expect(turn).to_have_count(int(category == 'aviation'))
            card.locator('.track-details').tap()
            api.expect(page.locator('#detail')).to_contain_text(title)
            page.locator('#close').tap()
            if category == 'aviation':
                switch = card.locator('.track-loop')
                api.expect(switch).to_have_attribute('aria-pressed', 'true')
                switch.tap()
                api.expect(switch).to_have_attribute('aria-pressed', 'false')
                card.locator('.track-nearby').tap()
                nearby = page.locator('.nearby-panel')
                api.expect(nearby.locator('.nearby-report')).to_contain_text('7 MW')
                nearby.locator('[data-km="10"]').tap()
                api.expect(nearby.locator('.nearby-report')).to_have_count(0)
                nearby.locator('[data-km="50"]').tap()
                api.expect(nearby.locator('.nearby-report')).to_have_count(1)
                nearby.locator('.nearby-counts [data-kind=fire_power]').tap()
                api.expect(nearby.locator('.nearby-source')).to_contain_text('UTC')
                nearby.locator('.nearby-counts [data-kind=magnitude]').tap()
                api.expect(nearby.locator('.nearby-caption')).to_have_text('No current data.')
                page.locator('#close').tap()
            page.locator('#track-back').tap()
            api.expect(card).to_be_hidden()
            api.expect(line).to_have_count(0)
            page.locator('#fit').tap()
        page.goto(url + suffix)
        page.wait_for_selector('#flat' if suffix else '#globe canvas')
        if not suffix:
            page.locator('#flat').wait_for(state='detached')
        page.locator('#layers [data-category=tracks]').tap()
        api.expect(page.locator('#layers [data-category=tracks]')).to_have_attribute('aria-pressed','true')
        page.locator('#map .vehicle.circling.grouped').tap()
        article = page.locator('#rows article').filter(has_text='Loop flight')
        article.get_by_role('button', name='View track').tap()
        api.expect(card).to_be_visible()
        api.expect(line).to_be_visible()
        api.expect(turn).to_be_visible()
        card.locator('.track-details').tap()
        api.expect(page.locator('#rows')).to_contain_text('Loop flight')
        page.locator('#detail form button').tap()
        page.locator('#track-back').tap()
        api.expect(card).to_be_hidden()
        assert not errors
        browser.close()


@pytest.mark.browser
def test_nearby_at_replay_time(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    track_site(directory, monkeypatch, replay_at=1700002800)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.goto(url + 'xx/?simple')
        page.locator('#layers').tap()
        page.locator('#open-replay').tap()
        page.locator('#replay output').filter(has_text='Replay').wait_for()
        page.locator('.vehicle.circling').tap()
        page.locator('#track-card .track-nearby').tap()
        report = page.locator('.nearby-report[data-kind=fire_power]')
        api.expect(report).to_contain_text('7 MW')
        api.expect(report).to_contain_text('1 min ago')
        browser.close()
