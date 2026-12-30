from contextlib import closing
import sqlite3

import pytest

from sitrep import regional_analysis as ra


REGION = dict(id='sample')
RULE = dict(action='save', name='Bay', points=[[0, 0], [1, 0], [1, 1], [0, 1]],
            kind='both', dwell=1, events=['entry', 'exit', 'dwell'])


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(ra.common, 'STATE', str(tmp_path))
    with closing(sqlite3.connect(tmp_path / 'reports.db')) as conn:
        yield conn


def show(db, now, events=(), **kwargs):
    data = dict(events=list(events), **kwargs)
    ra.update(db, REGION, data, now)
    return data.get('analysis', {})


def position(db, now, x, kind='aviation', **changes):
    item = dict(category=kind, identity='test', metric='transport', source='sample', time=now,
                geometry=dict(type='Point', coordinates=[x, 0.5]))
    item.update(changes)
    return show(db, now, [item])


def test_transitions(db, tmp_path):
    ra.change('sample', RULE)
    for t, x in [(100, -1), (110, -1), (120, 0.5)]:
        assert not position(db, t, x)['alerts']
    first = position(db, 130, 0.5)['alerts']
    assert [a['event'] for a in first] == ['entry']
    assert first[0]['start'] == dict(time=110, source='sample', point=[-1, 0.5])
    with closing(sqlite3.connect(tmp_path / 'reports.db')) as again:
        assert position(again, 130, 0.5)['alerts'] == first
        position(again, 180, 0.5)
        position(again, 190, 2)
        assert [a['event'] for a in position(again, 200, 2)['alerts']] == ['exit', 'dwell', 'entry']
    ra.change('sample', dict(action='remove', name='Bay'))
    assert not show(db, 210).get('areas')


def test_uncertain_crossing(db):
    ra.change('sample', RULE)
    for t, x in [(100, -1), (110, -1), (120, 0), (130, 0.5), (140, 0.5), (600, -1), (610, -1)]:
        assert not position(db, t, x)['alerts']
    position(db, 620, 0.5, stale=True)
    for t in (630, 640):
        assert not position(db, t, 0.5)['alerts']


def test_suppress_private_alerts(db):
    db.execute('CREATE TABLE reviews (id TEXT, status TEXT)')
    ra.change('sample', RULE)
    for t, x in [(100, -1), (110, -1), (120, 0.5), (130, 0.5)]:
        alerts = position(db, t, x)['alerts']
    assert len(alerts) == 1
    db.execute("INSERT INTO reviews VALUES('test', 'hidden')")
    assert not show(db, 150)['alerts']


def test_rule_validation(db):
    for changes in [dict(points=[[0, 0], [1, 1], [1, 0], [0, 1]]), dict(events=['bad']),
                    dict(points=[[0, 0], [1, 1], [1, float('nan')]]), dict(name='../bad'),
                    dict(dwell=True), dict(user='other'), dict(kind='invalid')]:
        with pytest.raises(ValueError):
            ra.change('sample', dict(RULE, **changes))
    with pytest.raises(ValueError):
        ra.rules('../sample')
    assert not ra.rules('sample')['rules']


def test_port_phases_and_gaps(db):
    ra.change('sample', dict(RULE, kind='anchorage'))
    ra.change('sample', dict(RULE, name='Quay', kind='berth', points=[[1, 0], [2, 0], [2, 1], [1, 1]]))
    for t, x in [(100, -1), (160, -1), (220, 0.5), (280, 0.5), (340, 1.5), (400, 1.5)]:
        calls = position(db, t, x, 'maritime')['calls']
    quay, bay = calls
    assert (bay['kind'], bay['status'], bay['entry']) == ('anchorage', 'Exit observed', True)
    assert bay['end']['time'] - bay['start']['time'] == 60
    assert (quay['kind'], quay['status']) == ('berth', 'In area')
    calls = position(db, 2000, 1.5, 'maritime')['calls']
    assert calls[0]['status'] == 'AIS gap' and calls[0]['end']['time'] == 400
    calls = position(db, 2060, 1.5, 'maritime')['calls']
    assert len(calls) == 3 and not calls[0]['entry']
    assert calls[0]['start']['time'] == 2000


def test_no_aircraft_in_port_calls(db):
    ra.change('sample', dict(RULE, kind='berth'))
    for t in (100, 200, 300):
        assert not position(db, t, 0.5)['calls']
