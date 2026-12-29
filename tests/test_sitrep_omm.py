import csv
import io
import json

import pytest

from sitrep import orbits
from test_sitrep_orbits import FIRST, REGION, SECOND


SAMPLE = dict(OBJECT_NAME='Test satellite', OBJECT_ID='2026-001A', EPOCH='2026-04-10T12:00:00.000000',
              MEAN_MOTION='15.5', ECCENTRICITY='.0005', INCLINATION='51.6400', RA_OF_ASC_NODE='170',
              ARG_OF_PERICENTER='40', MEAN_ANOMALY='320', EPHEMERIS_TYPE='0', CLASSIFICATION_TYPE='U',
              NORAD_CAT_ID='99999', ELEMENT_SET_NO='999', REV_AT_EPOCH='1', BSTAR='.12E-3',
              MEAN_MOTION_DOT='.0001', MEAN_MOTION_DDOT='0')


def table(*rows):
    file = io.StringIO()
    writer = csv.DictWriter(file, fieldnames=SAMPLE)
    writer.writeheader()
    writer.writerows(rows)
    return file.getvalue().encode()


def test_omm_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(orbits.common, 'CACHE', tmp_path)
    folder = tmp_path / 'sitrep' / 'orbits'
    folder.mkdir(parents=True)
    (folder / 'sample.csv').write_bytes(table(SAMPLE))
    assert orbits.read_orbits(REGION) == [
        dict(name='Test satellite', norad='99999', epoch=1775822400, l1=FIRST, l2=SECOND)]
    (folder / 'sample.tle').write_text(FIRST + '\n' + SECOND)
    with pytest.raises(ValueError, match='one orbit file'):
        orbits.read_orbits(REGION)


@pytest.mark.parametrize('number,code', [('5', '00005'), ('100000', 'A0000'), ('180001', 'J0001'),
                                         ('230000', 'P0000'), ('339999', 'Z9999')])
def test_omm_cache(number, code):
    data = table(dict(SAMPLE, NORAD_CAT_ID=number, OBJECT_NAME='Satellite, test', BSTAR='-.123456E-5',
                      MEAN_MOTION_DOT='-.25E-5', MEAN_MOTION_DDOT='.209E-3'))
    records = orbits.parse_orbits(data, '.csv')
    row, = records
    assert row['norad'] == row['l1'][2:7] == row['l2'][2:7] == code
    assert row['l1'][33:61] == '-.00000250  20900-3 -12346-5'
    assert orbits.parse_orbits(json.dumps(dict(sats=records)).encode(), '.json') == records


def test_omm_rounding():
    data = table(dict(SAMPLE, EPOCH='2024-12-31T23:59:59.999999Z', MEAN_ANOMALY='359.999999',
                      INCLINATION='51.64126', ECCENTRICITY='.00051488', MEAN_MOTION='15.500123456'))
    row, = orbits.parse_orbits(data, '.csv')
    assert row['l1'][18:32] == '25001.00000000'
    assert row['l2'][8:63] == ' 51.6413 170.0000 0005149  40.0000   0.0000 15.50012346'


@pytest.mark.parametrize('fields', [
    dict(NORAD_CAT_ID='0'), dict(NORAD_CAT_ID='340000'), dict(NORAD_CAT_ID='1.5'),
    dict(OBJECT_NAME='\u00ff'), dict(OBJECT_NAME='bad\nname'), dict(OBJECT_ID='1234-A'),
    dict(EPOCH='2026-02-29T12:00:00'), dict(EPOCH='2026-01-19T12:00:00+02:00'),
    dict(EPOCH='9999-12-31T23:59:59.999999'), dict(EPOCH='2056-12-31T23:59:59.999999'),
    dict(BSTAR='-Inf'), dict(MEAN_MOTION_DOT='NaN'), dict(MEAN_MOTION_DDOT='1e99'),
    dict(MEAN_MOTION='0'), dict(MEAN_MOTION='1e200'), dict(ECCENTRICITY='1'),
    dict(INCLINATION='180.00001'), dict(RA_OF_ASC_NODE='360'), dict(ARG_OF_PERICENTER='-1'),
    dict(MEAN_ANOMALY='NaN'), dict(REV_AT_EPOCH='-1'), dict(ELEMENT_SET_NO='10000'),
])
def test_bad_omm(fields):
    with pytest.raises(ValueError):
        orbits.parse_orbits(table(dict(SAMPLE, **fields)), '.csv')


def test_omm_limits():
    for data in (b'', b'NOSUCH,NAME\r\n1,2', b'NORAD_CAT_ID\n1', table(SAMPLE, SAMPLE),
                 table(SAMPLE) + b'"', table(SAMPLE).replace(b'OBJECT_ID', b'OBJECT_NAME')):
        with pytest.raises(ValueError):
            orbits.parse_orbits(data, '.csv')
    rows = (dict(SAMPLE, NORAD_CAT_ID=str(n)) for n in range(1, orbits.LIMIT + 2))
    with pytest.raises(ValueError, match='1024'):
        orbits.parse_orbits(table(*rows), '.csv')
