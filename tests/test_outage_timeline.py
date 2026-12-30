from pathlib import Path

import pytest

from sitrep import regional_analysis as ra, trends


def test_seven_utc_days():
    rows = [dict(category=kind, source='sample', title='Observation', metric=metric, time=t)
            for t, kind, metric in [(0, 'power', 'deficit'), (86400, 'power', 'deficit'),
                                   (86401, 'internet', 'reachability_change'),
                                   (86402, 'internet', 'bgp_change'), (86403, 'internet', 'bgp_routing'),
                                   (8 * 86400, 'internet', 'future')]]
    rows[1].update(value=0, unit='MW', time_precision='day')
    result = {}
    ra._outages(dict(events=rows), 7 * 86400, result)
    days = result['outages']
    assert len(days) == 7 and not days[0]['rows']
    assert days[-1]['date'] == '1970-01-02'
    assert [r['label'] for r in days[-1]['rows']] == ['Power', 'Reachability', 'BGP changes', 'BGP']
    power = days[-1]['rows'][0]['samples'][0]
    assert 'time' not in power and power['value'] == '0 MW'


def test_night_light_screen():
    csv = trends.CLEAR_LIGHTS + '\n1970-01-01,3,85,0,90\n1970-01-02,0,90,0,40'
    verified = trends._series(Path('local.csv'), csv.encode())
    ordinary = dict(kind='lights', rows=[['1970-01-03', '0', '98', '0']])
    result = {}
    ra._outages(dict(events=[], trends=[verified, ordinary]), 2 * 86400, result)
    titles = [d['rows'][0]['samples'][0]['title'] for d in result['outages'][:3]]
    assert titles[0].startswith('No cloud mask')
    assert titles[1].startswith('Insufficient coverage')
    assert titles[2].startswith('3 nW/cm2/sr')
    with pytest.raises(ValueError):
        trends._series(Path('bad.csv'), csv.replace(',40', ',150').encode())
