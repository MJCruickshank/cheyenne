import json
from urllib.parse import parse_qs, urlsplit

import pytest

from sitrep.layers import collect
from sitrep.regions import load_region
from test_regions import sample_region
from test_sitrep_aishub import response, ship
from test_sitrep_layers import NOW, _source


BOUNDS = [-92.5, 17, -73, 33.75]
ZONE = dict(sample_region(), wide_traffic=True, aishub_counts=True,
            aviation_bbox=BOUNDS, maritime_bbox=BOUNDS)


def test_larger_air_area():
    assert not _source('adsblol', dict(ZONE, wide_traffic=False))['_circles']
    source = _source('adsblol', ZONE)
    assert len(source['_circles']) == 12
    assert all(0 < r <= 250 for _, _, r in source['_circles'])
    assert source['interval'] >= 12 * 360
    assert not _source('adsblol', dict(ZONE, aviation_bbox=[-110, 0, -70, 50]))['_circles']


def test_larger_sea_area():
    calls = []

    def fetch(url, headers):
        box, = parse_qs(urlsplit(url).query)['bbox']
        s, w, n, e = map(float, box.split(','))
        assert 0 < (e - w) * (n - s) <= 100
        calls.append((w, s, e, n))
        row = ship(123456780 + len(calls), lon=(w + e) / 2, source='udp:sample', license='CC0-1.0')
        row['geometry']['coordinates'][1] = (s + n) / 2
        edge = ship(123456789, 55, lon=-82.75)
        edge['geometry']['coordinates'][1] = 25.375
        return json.dumps(response(row, edge))

    rows = collect(_source('openwaters', ZONE), ZONE, fetch, NOW)
    assert len(rows) == len(set(calls)) == 4
    assert sum((e - w) * (n - s) for w, s, e, n in calls) == 19.5 * 16.75
    assert rows.aishub == (NOW, 1, 0, 1)
    assert _source('openwaters', dict(ZONE, wide_traffic=False))['_limited']
    assert _source('openwaters', dict(ZONE, maritime_bbox=[-110, 0, -70, 50]))['_limited']


def test_partial_ship_area():
    def fetch(url, headers):
        data = response(ship(123456789, lon=-80))
        if calls:
            data.update(attribution={}, truncated=truncate)
        calls.append(url)
        return json.dumps(data)

    source = _source('openwaters', ZONE)
    calls, truncate = [], False
    rows = collect(source, ZONE, fetch, NOW)
    assert not getattr(rows, 'aishub', None)
    calls, truncate = [], True
    with pytest.raises(ValueError, match='Incomplete'):
        collect(source, ZONE, fetch, NOW)
    assert len(calls) == 2


def test_wide_option(tmp_path):
    profile = tmp_path / 'region.json'
    profile.write_text(json.dumps(dict(ZONE, wide_traffic='false')))
    with pytest.raises(ValueError, match='wide_traffic'):
        load_region(str(profile))


@pytest.mark.parametrize('provider', ['adsbfi', 'adsblol'])
@pytest.mark.parametrize('west,air_calls,ship_calls', [(-106.25, 18, 6), (-113, 21, 8)])
def test_full_area_and_spacing(monkeypatch, provider, west, air_calls, ship_calls):
    bounds = [west, 16.5, -72.5, 33.55]
    zone = dict(ZONE, aviation_bbox=bounds, maritime_bbox=bounds, aircraft_source=provider)
    air = _source(provider, zone)
    clock = [1000.0]
    starts = []

    def advance(seconds):
        clock[0] += seconds

    def request(url):
        starts.append(clock[0])
        advance(0.35)
        return json.dumps(dict(now=NOW * 1000, ac=[]))

    monkeypatch.setattr('sitrep.layers.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('sitrep.layers.time.sleep', advance)
    collect(air, zone, request, NOW)
    assert len(starts) == air_calls
    assert all(b - a > 1.34 for a, b in zip(starts, starts[1:]))
    assert starts[-1] - starts[0] < 30
    calls = []

    def vessels(url, headers):
        box, = parse_qs(urlsplit(url).query)['bbox']
        s, w, n, e = map(float, box.split(','))
        assert 0 < (e - w) * (n - s) <= 100
        calls.append((w, s, e, n))
        return json.dumps(response())

    collect(_source('openwaters', zone), zone, vessels, NOW)
    assert len(set(calls)) == ship_calls
    assert sum((e - w) * (n - s) for w, s, e, n in calls) == pytest.approx((-72.5 - west) * 17.05)


def test_credit_for_each_reporting_area():
    def fetch(url, headers):
        s, w, n, e = map(float, parse_qs(urlsplit(url).query)['bbox'][0].split(','))
        if w <= -80 <= e and s <= 21.334455 <= n:
            return json.dumps(response(ship(123456780, 55, lon=-80)))
        return json.dumps(dict(type='FeatureCollection', features=[]))

    rows = collect(_source('openwaters', ZONE), ZONE, fetch, NOW)
    assert rows.aishub == (NOW, 1, 0, 1)


@pytest.mark.parametrize('west,south', [(3, 7), (-37, -28)])
def test_rectangular_search_cells(west, south):
    from sitrep.regions import distance_nm
    from sitrep.rotation import aircraft_circles

    east, north = west + 31.5, south + 21
    area = dict(ZONE, aviation_bbox=[west, south, east, north])
    assert not aircraft_circles(dict(area, wide_traffic=False))
    cells = aircraft_circles(area)
    assert len(cells) == 20
    for i, (lat, lon, radius) in enumerate(cells):
        assert 0 < radius <= 250
        for column in (i % 5, i % 5 + 1):
            for row in (i // 5, i // 5 + 1):
                x = west + column * (east - west) / 5
                y = south + row * (north - south) / 4
                assert distance_nm(x, y, round(lon, 4), round(lat, 4)) < radius
    assert not aircraft_circles(dict(area, aviation_bbox=[west, south, west + 42, north]))
