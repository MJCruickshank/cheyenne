import json

import pytest

from sitrep import orbits
from test_sitrep_orbits import FIRST, REGION, SECOND, checksum


def record(code='99999', catalog=99999):
    return dict(OBJECT_NAME='Test satellite', NORAD_CAT_ID=catalog,
                TLE_LINE1=checksum(FIRST.replace('99999', code)),
                TLE_LINE2=checksum(SECOND.replace('99999', code)),
                extra='private')


def test_gp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(orbits.common, 'CACHE', tmp_path)
    root = tmp_path / 'sitrep' / 'orbits'
    root.mkdir(parents=True)
    (root / 'sample.json').write_text(json.dumps([record()]))
    assert orbits.read_orbits(REGION) == [
        dict(name='Test satellite', norad='99999', epoch=1775822400, l1=FIRST, l2=SECOND)]


@pytest.mark.parametrize('code, catalog', [
    ('00001', '1'), ('00001', '00001'), ('A0000', 100000), ('J0001', '180001'),
    ('P9999', 239999), ('Z9999', 'Z9999'), ('Z9999', '339999'),
])
def test_gp_numbers(code, catalog):
    data = json.dumps([record(code, catalog)]).encode()
    row, = orbits.parse_orbits(data, '.json')
    assert row['norad'] == code


@pytest.mark.parametrize('rows', [
    [None], [{}], [record(), record()], [record('I0000', 180000)], [record('O0000', 230000)],
    [record('A0000', 100001)], [record('00001', True)], [record(catalog=99999.0)],
    [record(catalog=None)], [record(catalog=' 99999')], [record(catalog=[])],
    [dict(record(), TLE_LINE2=SECOND[:-1] + '0')], [dict(record(), OBJECT_NAME='bad\nname')],
])
def test_bad_gp_rows(rows):
    with pytest.raises(ValueError):
        orbits.parse_orbits(json.dumps(rows).encode(), '.json')


def test_gp_limits():
    with pytest.raises(ValueError, match='1 MiB'):
        orbits.parse_orbits(b'[]' + b' ' * orbits.MAX_BYTES, '.json')
    rows = [record(f'{n:05}', n) for n in range(1, orbits.LIMIT + 2)]
    with pytest.raises(ValueError, match='1024'):
        orbits.parse_orbits(json.dumps(rows).encode(), '.json')
