import base64
from copy import deepcopy
import json
import struct

import pytest

from sitrep.flight_analysis import route_weather


STAMP = 1704067200


def grid(folder, **overrides):
    def component(value):
        raw = bytearray(360 * 181 * 2)
        struct.pack_into('<h', raw, 2 * (90 * 360 + 359), value)
        return base64.b64encode(raw).decode('ascii')

    data = dict(field='wind250', units='m/s', run='2024-01-01T00:00:00Z', valid='2024-01-01T00:00:00Z',
                nx=360, ny=181, lat0=90, lon0=0, d=1, scale=0.1, u=component(-101), v=component(189))
    data.update(overrides)
    path = folder / 'wind250_2024010100_f000.json'
    path.write_text(json.dumps(data))
    return path


def test_route_weather_uses_cached_fields_and_utc(tmp_path):
    path = grid(tmp_path)
    route = dict(actual=[[STAMP, -1, 0], [STAMP+5401, 0, 0]], reference=[[STAMP-60, -1, 0]], status='deviation')
    original = deepcopy(route)
    result = route_weather(route, tmp_path)
    assert result['missing'] == 2
    assert result['actual'][0] == dict(time=STAMP, lon=-1, lat=0, run=STAMP, valid=STAMP,
                                       level='250 hPa', u=-10.1, v=18.9)
    assert 'u' not in result['reference'][0]
    assert route_weather(route, tmp_path, field='wind10')['missing'] == 3
    path.unlink()
    assert route_weather(route, tmp_path)['missing'] == 3
    assert original == route
    with pytest.raises(ValueError):
        route_weather(route, tmp_path, field='../wind250')


@pytest.mark.parametrize('bad', [dict(scale=1), dict(u='x'), dict(valid='invalid'), dict(lat0=-90)])
def test_bad_cache_is_a_gap(tmp_path, bad):
    grid(tmp_path, **bad)
    assert route_weather(dict(reference=[[STAMP, 359, 0]]), tmp_path)['missing'] == 1
