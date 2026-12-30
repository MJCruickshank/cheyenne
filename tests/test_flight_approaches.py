import pytest

from sitrep.flight_analysis import approaches
from test_flight_package import sample_case
from test_flight_pairs import point


def descent():
    return [point(100 + i * 60, altitude_ft=height, lon=1 + i * .01, ground=False)
            for i, height in enumerate([2500, 1700, 750, 1550, 2700, 1800, 650])]


def test_two_sources_do_not_double_count_a_possible_go_around():
    rows = descent()
    others = [dict(p, source='adsblol', time=p['time'] + 10) for p in rows]
    data = approaches(sample_case(*reversed(rows + others)))
    assert data['status'] == 'possible'
    event, = data['events']
    assert (event['low_ft'], event['peak_ft']) == (750, 2700)
    assert event['track'][0] == [100, 1, 2, 2500]
    assert event['track'][-1][0] == event['end'] == 460


@pytest.mark.parametrize('changed', [dict(flight='XYZ123'), dict(altitude_ft=None), dict(lon=3),
                                     dict(altitude_ft=50000), dict(source='adsblol')])
def test_incomplete_approaches_are_inconclusive(changed):
    rows = descent()
    rows[3].update(changed)
    assert approaches(sample_case(*rows))['status'] == 'inconclusive'
    assert approaches(sample_case(*descent()[:5]))['status'] == 'inconclusive'


def test_time_gap_and_other_destinations():
    rows = descent()
    for row in rows[3:]:
        row['time'] += 400
    assert approaches(sample_case(*rows))['status'] == 'inconclusive'
    rows = descent()
    for i, row in enumerate(rows):
        row['lon'] = 1 + i * .05
    assert approaches(sample_case(*rows))['status'] == 'inconclusive'


def test_a_landing_and_high_flight_are_not_go_arounds():
    rows = descent()
    rows[3].update(ground=True, altitude_ft=0)
    assert approaches(sample_case(*rows[:4]))['status'] == 'none'
    assert approaches(sample_case(*rows))['status'] != 'possible'
    high = [dict(p, altitude_ft=p['altitude_ft']+10000) for p in descent()]
    assert approaches(sample_case(*high))['status'] == 'none'
