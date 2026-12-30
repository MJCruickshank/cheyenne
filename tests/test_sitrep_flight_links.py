import json
import sys
from datetime import datetime, timezone

import pytest

from sitrep.flight_links import attach
from sitrep.aircraft import merge_aircraft


WHEN = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp())
AIR = dict(identity='ICAO 12345A', registration='C-ABCD', time=WHEN, category='aviation', metric='transport')
REVIEW = {'icao': '12345a', 'tail': 'CABCD', 'source': 'Test register', 'label': 'Test group',
          'url': 'https://example.org/record', 'reviewed': True, 'date': '2024-01-02',
          'from': '2024-01-01', 'through': '2024-01-31', 'notes': 'Do not publish'}


def save(path, data):
    path.write_text(json.dumps(data))
    return path


def test_separate_aircraft_links(tmp_path):
    groups = save(tmp_path / 'groups', {'Test group': ['12345A'], 'Second / group': ['12345A', '12345a'],
                                         'Dated': ['12345A@20240101'], 'Unused': ['abcdef']})
    reviews = save(tmp_path / 'reviews', [REVIEW])
    rows = [dict(AIR), dict(AIR, registration='C-ABCE'), dict(AIR, time=WHEN-1),
            dict(AIR, time=WHEN+31*86400), dict(AIR, category='maritime'), dict(AIR, identity='ICAO 12345B')]
    report = dict(events=rows, last_seen=[dict(AIR)], ground=[dict(AIR, category='ground')])
    attach(report, tmp_path / 'site', groups, reviews)
    assert report['flight_layers'] == ['confirmed', 'unverified']
    confirmed, other = rows[0]['flight_links']
    assert confirmed['status'] == 'confirmed' and confirmed['source'] == 'Test register'
    assert other['status'] == 'unverified' and other['url'].endswith('Second%20%2F%20group')
    assert all(report[k][0]['flight_links'] == [confirmed, other] for k in ('last_seen', 'ground'))
    for row in rows[1:4]:
        assert [x['status'] for x in row['flight_links']] == ['unverified', 'unverified']
    assert all('flight_links' not in row for row in rows[4:])
    for value in ('Do not publish', 'Dated', 'Unused'):
        assert value not in json.dumps(report)


@pytest.mark.parametrize('bad', [
    {'status': 'rumored'}, {'status': 'unverified'}, {'confirmed': False}, {'rumored': True},
    {'reviewed': 1}, {'url': 'https://widelyreported.org/group'}, {'url': 'https://www.widelyreported.org/group'},
    {'url': 'javascript:example'}, {'url': 'https://test@example.org/path'}, {'url': 'https://example.org/a?token=x'},
    {'date': '2099-01-01'}, {'through': '2023-12-31'}, {'from': '20240101'}, {'date': 'invalid'},
    {'icao': '000000'}, {'icao': 'ffffff'}, {'tail': 'UNKNOWN'}, {'tail': 'NONE'}, {'tail': 'a\u017fb'}
])
def test_bad_confirmation(tmp_path, bad):
    item = dict(REVIEW, **bad)
    report = dict(events=[dict(AIR, registration=item['tail'], identity='ICAO '+item['icao'])])
    attach(report, tmp_path / 'site', confirmations=save(tmp_path / 'reviews', [item]))
    assert 'flight_links' not in report['events'][0]


@pytest.mark.parametrize('stamp', [None, 'unknown', 0, False, -1, 10**30, float('nan')])
def test_unverified_without_a_report_date(tmp_path, stamp):
    checks = save(tmp_path / 'checks', [REVIEW])
    groups = save(tmp_path / 'groups', {'TEST GROUP': ['12345a']})
    report = dict(events=[dict(AIR, time=stamp), dict(AIR)])
    attach(report, tmp_path / 'site', groups, checks)
    first, second = report['events']
    assert [item['status'] for item in first['flight_links']] == ['unverified']
    assert [item['status'] for item in second['flight_links']] == ['confirmed']
    attach(report, tmp_path / 'site')
    assert all('flight_links' not in row for row in report['events'])
    assert 'flight_layers' not in report


def test_conflicting_registrations(tmp_path):
    flight = dict(AIR, model='A')
    merge_aircraft(flight, dict(AIR, registration='C-ABCE', model='B'))
    groups = save(tmp_path / 'groups', {'Example': ['12345a']})
    checks = save(tmp_path / 'reviews', [REVIEW])
    attach(dict(events=[flight]), tmp_path / 'site', groups, checks)
    assert [item['status'] for item in flight['flight_links']] == ['unverified']


def test_input_limits(tmp_path):
    output = tmp_path / 'site'
    output.mkdir()
    duplicate = tmp_path / 'duplicate'
    duplicate.write_text('[{"reviewed":false,"reviewed":true}]')
    with pytest.raises(ValueError):
        attach({}, output, confirmations=duplicate)
    with pytest.raises(ValueError):
        attach({}, output, save(output / 'inside', {}))
    with pytest.raises(ValueError):
        attach({}, output, save(tmp_path / 'groups', []))
    with pytest.raises(ValueError):
        attach({}, output, save(tmp_path / 'groups', {'test': ['x' * 2097152]}))


def test_publish_aircraft_links(tmp_path, monkeypatch):
    import publish
    import sitrep.publish as site
    output = tmp_path / 'site'
    groups = save(tmp_path / 'groups', {'Member': ['12345A']})
    checks = save(tmp_path / 'checks', [REVIEW])
    monkeypatch.setattr(publish, 'STATE', str(tmp_path))
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    original = site.snapshot

    def snapshot(*args):
        data = original(*args)
        data['events'] = [dict(AIR, title='Flight', id='example', precision='point',
                               geometry=dict(type='Point', coordinates=[-77, 18]))]
        return data

    monkeypatch.setattr(site, 'snapshot', snapshot)

    def publish_site(*args):
        monkeypatch.setattr(sys, 'argv', ['publish.py', '--region', 'jamaica', '--output', str(output),
                                          '--offline', *args])
        publish.main()
        latest = json.loads((output / 'data/latest.json').read_bytes())
        return json.loads((output / latest['snapshot']).read_bytes())

    assert 'flight_links' not in publish_site()['events'][0]
    report = publish_site('--flight-groups', str(groups), '--flight-confirmations', str(checks))
    assert [item['status'] for item in report['events'][0]['flight_links']] == ['confirmed', 'unverified']
    assert not list(output.rglob('checks')) and not list(output.rglob('groups'))
