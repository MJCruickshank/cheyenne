from contextlib import closing
import json
import sqlite3

import pytest

from sitrep import flight_analysis as analysis, flight_archive as archive
from sitrep.flight_links import attach
from sitrep.store import connect
from test_flight_archive import aircraft


def test_separate_aircraft_and_callsigns():
    first = aircraft(time=90, flight='FIRST')
    next_plane = dict(first, identity='ICAO 12345B', time=120)
    changed = dict(first, flight='SECOND', time=120)
    duplicate = dict(first, time=95)
    paired = dict(first, source_reports=[first, dict(first, source='adsblol', registration='C-ABCE')])
    result = analysis.identity_history(dict(records=[changed, next_plane, paired, first, duplicate]))
    periods = result['periods']
    assert len(periods) == 4
    first_run = next(p for p in periods if p['count'] == 2)
    assert (first_run['first'], first_run['last']) == (90, 95)
    assert first_run['flight'] == 'FIRST'
    assert any(p['source'] == 'adsblol' and p['registration'] == 'C-ABCE' for p in periods)
    assert all(not p['confirmed'] and not p['unverified'] and 'owner' not in p for p in periods)


def test_dated_links_stay_out_of_direct_reports_and_cases(tmp_path):
    now = 1704067200
    reviews = tmp_path / 'confirmed'
    groups = tmp_path / 'groups'
    reviewed = dict(icao='12345a', tail='C-ABCD', source='Source', label='Example owner', reviewed=True,
                    relationship='owner', date='2024-01-01', through='2024-01-02', url='https://example.org/review')
    reviewed['from'] = '2023-12-01'
    reviews.write_text(json.dumps([reviewed]))
    groups.write_text(json.dumps({'Other group': ['12345a']}))
    folder = tmp_path / 'archive'
    with closing(connect(tmp_path / 'source.db')) as db:
        for t in (now - 86400, now, now + 86400 * 4):
            data = dict(events=[aircraft(time=t)])
            attach(data, tmp_path / 'output', groups, reviews)
            archive.record(folder, db, 'test', data, t)
    page = archive.search(folder)
    assert 'Example owner' not in json.dumps(page)
    result = analysis.identity_history(page, archive=folder)
    latest, middle, early = result['periods']
    assert middle['owner'] == 'Example owner'
    assert not latest['confirmed'] and not early['confirmed']
    assert middle['unverified'][0]['label'] == 'Other group'
    case = archive.case_export(folder, 'C-ABCD', start=0, end=now + 5 * 86400)
    assert 'Other group' not in json.dumps(case)
    assert 'Example owner' not in json.dumps(case)


def test_old_reports_do_not_acquire_new_links(tmp_path):
    folder = tmp_path / 'archive'
    with closing(connect(tmp_path / 'source.db')) as db:
        row = aircraft(time=1000)
        archive.record(folder, db, 'aa', dict(events=[row]), 1000)
        row['flight_links'] = [dict(status='unverified', label='Later')]
        archive.record(folder, db, 'aa', dict(events=[row, dict(row, time=1100)]), 1300)
    assert 'Later' not in json.dumps(analysis.identity_history(archive.search(folder), archive=folder))


def test_identity_history_clips_nested_reports_and_limits_links(tmp_path):
    folder = tmp_path / 'archive'
    row = aircraft(time=90, flight_links=[dict(status='unverified', label='Example')])
    with closing(connect(tmp_path / 'source.db')) as db:
        archive.record(folder, db, 'aa', dict(events=[row]), 100)
    page = archive.search(folder, start=80, end=120)
    item, = page['records']
    outside = dict(item, time=79, source='adsblol')
    item['source_reports'] = [dict(item), outside, dict(outside, time=121)]
    period, = analysis.identity_history(page, archive=folder)['periods']
    assert period['source'] == 'adsbfi' and period['count'] == 1
    with closing(sqlite3.connect(folder / 'flights.db')) as db:
        for value in ('x' * (2 * 1024 * 1024 + 1), json.dumps([dict(label='A')] * 2001)):
            with db:
                db.execute('UPDATE report_links SET body=?', (value,))
            with pytest.raises(ValueError, match='shorter period'):
                analysis.identity_history(page, archive=folder)


def test_different_dated_owner_claims_have_no_single_owner(tmp_path):
    folder = tmp_path / 'archive'
    claims = [dict(status='confirmed', label=name, relationship='owner', date='1970-01-01',
                   through='1970-01-02', **{'from': '1970-01-01'}) for name in ('First', 'Second')]
    with closing(connect(tmp_path / 'source.db')) as db:
        archive.record(folder, db, 'aa', dict(events=[aircraft(time=90, flight_links=claims)]), 100)
    period, = analysis.identity_history(archive.search(folder), archive=folder)['periods']
    assert len(period['confirmed']) == 2 and 'owner' not in period
