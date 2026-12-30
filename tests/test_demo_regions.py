import pytest

from sitrep.regions import load_region, map_area
from sitrep.rotation import searches


@pytest.mark.parametrize('name', [
    'area51', 'baltics', 'caracas', 'caribbean', 'cuba', 'curacao', 'erbil',
    'greatlakes', 'gulf', 'israel', 'myanmar', 'redsea', 'sahel', 'sudan', 'taiwan', 'ukraine'
])
def test_demo_region(name):
    profile = load_region(name)
    assert profile['id'] == name and profile['feeds'] == []
    assert not {'locations', 'news', 'sources'}.intersection(profile)
    assert 'news' not in profile['layers']
    assert 1 <= len(searches(profile)) <= 21
    west, south, east, north = map_area(profile)
    x, y = profile['center']
    assert west < x < east and south < y < north
