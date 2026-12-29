import json

import pytest

from sitrep.regions import area_for, contains, load_region, map_area
from sitrep.rotation import searches
from test_sitrep_layers import NOW, _run, _source


def profile(tmp_path, radius=250, **settings):
    path = tmp_path / 'region.json'
    data = dict(id='area', name='Area', timezone='UTC', country='US', languages=['en'],
                layers=['aviation'], bbox=[-1, 34, 1, 36], aviation_radius_nm=radius,
                compare_aircraft=True, rotate_comparisons=True)
    data.update(settings)
    path.write_text(json.dumps(data))
    return path


def test_aircraft_search_circle(tmp_path):
    region = load_region(profile(tmp_path))
    assert region['bbox'] == [-1, 34, 1, 36]
    area = area_for(region, 'aviation')
    assert contains(area['boundary'], [0, 39])
    assert not contains(area['boundary'], [4, 39])
    assert map_area(region) == area['bbox']
    assert searches(region) == [(35, 0, 250)]
    for provider in ('adsblol', 'adsbfi'):
        assert _source(provider, region)['_circles'] == searches(region)
        rows, calls = _run(provider, dict(now=NOW * 1000, ac=[
            dict(hex='aaa001', lat=39, lon=0, seen_pos=1),
            dict(hex='aaa002', lat=39, lon=4, seen_pos=1)]), dict(region, rotate_comparisons=False))
        assert len(calls) == 1
        assert [row['identity'] for row in rows] == ['ICAO AAA001']


@pytest.mark.parametrize('radius', [4, 251, True, 10.1, '10', None, []])
def test_bad_radius(tmp_path, radius):
    with pytest.raises(ValueError, match='radius'):
        load_region(profile(tmp_path, radius))


def test_radius_limits_and_override(tmp_path):
    for settings in (dict(center=[179, 35]), dict(center=[0, 83]), dict(aviation_bbox=[-1, 33, 1, 37])):
        with pytest.raises(ValueError, match='aircraft'):
            load_region(profile(tmp_path, **settings))
    path = profile(tmp_path, 5)
    assert searches(load_region(path)) == [(35, 0, 5)]
    boundary = tmp_path / 'boundary.json'
    boundary.write_text(json.dumps(load_region(path)['boundary']))
    assert 'aviation_radius_nm' not in load_region(path, boundary)
