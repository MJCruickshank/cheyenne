import json

import pytest

from sitrep.regions import LAYERS, area_for, contains, load_region, read_boundary


def sample_region():
    region = dict(id='sample', name='Sample area', country='XX', timezone='UTC',
                  languages=['en', 'es'], layers=list(LAYERS), feeds=[], center=[-79.5, 22],
                  aviation_bbox=[-84, 19, -75, 27], maritime_bbox=[-84, 19, -75, 27],
                  view_bbox=[-84, 20, -75, 24])
    region = area_for(region, 'view')
    del region['view_bbox']
    return region


def test_regions(tmp_path):
    region = load_region('jamaica')
    assert contains(region['boundary'], [-76.8, 18])
    assert not contains(region['boundary'], [1, 2])
    path = tmp_path / 'shape.geojson'
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [
            [[1, 0], [5, 0], [5, 5], [1, 0]],
            [[3, 1], [4, 1], [4, 2], [3, 1]]
        ]}}]}))
    region = load_region('jamaica', path)
    assert region['bbox'] == [1, 0, 5, 5]
    assert contains(region['boundary'], [4, 3])
    assert not contains(region['boundary'], [3.8, 1.2])
    assert not contains(region['boundary'], [1.5, 4])
    with pytest.raises(ValueError):
        read_boundary({'type': 'Point', 'coordinates': [2, 2]})


@pytest.mark.parametrize('bad', [
    {'view_bbox': [0, 0, 1, 2]},
    {'view_bbox': [1, False, 2, 4]},
    {'view_bbox': [-80, 20, -81, 22]},
    {'aviation_bbox': [0, 0, 0, 2]},
    {'aviation_bbox': [0, 0, 8, 92]},
    {'aviation_bbox': [1, True, 2, 4]},
    {'aircraft_source': 'other'},
    {'bgp': 'false'},
    {'compare_aircraft': 1},
    {'publish_tracks': 'true'},
    {'publish_last_seen': 'true'},
    {'satellite': 'true'},
    {'show_saved_traffic': 'false'},
    {'compact_controls': 'true'},
    {'airspace': {}},
    {'airspace': 1},
    {'airspace': {'states': ['invalid']}},
])
def test_source_settings(tmp_path, bad):
    region = dict(load_region('jamaica'), **bad)
    profile = tmp_path / 'custom.json'
    profile.write_text(json.dumps(region))
    with pytest.raises(ValueError):
        load_region(str(profile))
