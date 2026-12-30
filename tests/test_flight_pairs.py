import pytest

from sitrep.flight_analysis import paired_tracks
from test_flight_package import sample_case


def point(stamp, source='adsbfi', **changes):
    report = sample_case()['evidence']['records'][0]
    return dict(report, source=source, **dict({'time': stamp}, **changes))


def test_pairs_use_nearest_time_once_and_preserve_missing_altitudes():
    r1 = point(65, 'adsblol', altitude_ft=200)
    r2 = point(100, 'adsblol', altitude_ft=None)
    rows = [point(60), point(64), point(115), point(150), r2, r1, r1]
    result = paired_tracks(sample_case(*rows))
    assert result['unpaired'] == 2
    first, second = result['pairs']
    assert first['left']['time'] == 64 and first['right']['time'] == 65
    assert (first['seconds'], first['altitude_ft']) == (1, 200)
    assert second['seconds'] == 15 and second['altitude_ft'] is None
    assert second['distance_nm'] == 0


def test_paired_rows_respect_utc_bounds_and_identity():
    first = point(65, lon=179.99)
    second = point(66, 'adsblol', lon=-179.99)
    combined = dict(first, source_reports=[first, second, point(59), point(65, identity='ICAO 12345B')])
    result = paired_tracks(sample_case(combined, first, second))
    assert result['unpaired'] == 0
    assert 1 < result['pairs'][0]['distance_nm'] < 1.5
    with pytest.raises(ValueError):
        paired_tracks(sample_case(first, dict(second, identity='ICAO 12345B')))


def test_uncertain_or_late_reports_do_not_form_a_pair():
    result = paired_tracks(sample_case(point(80), point(80, lon=0), point(80, 'adsblol'), point(96)))
    assert not result['pairs'] and result['unpaired'] == 3
