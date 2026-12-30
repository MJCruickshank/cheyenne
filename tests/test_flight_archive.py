from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zlib

import pytest

import common
import publish
from sitrep import flight_archive as archive
from sitrep.store import connect
from tools import flight_log

NOW = 1798550000


def aircraft(**changes):
    item = dict(source='adsbfi', category='aviation', metric='transport', time=NOW - 30,
                changed=NOW - 25, title='Unused', identity='ICAO 12345A', registration='C-ABCD',
                geometry=dict(type='Point', coordinates=[-80.33, 23.88]), status='measured',
                altitude_ft=0, speed_kt=120.5, heading=0, operator='Name', model='TEST',
                classification='civilian', basis='Checked', flight='ABC123',
                url='https://adsb.fi')
    item.update(changes)
    return item


class Archive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name) / 'records'
        self.db = connect(Path(folder.name) / 'source.db')
        self.addCleanup(self.db.close)

    def save(self, *rows, area='aa', now=NOW, **options):
        return archive.record(self.directory, self.db, area, dict(events=rows), now, **options)

    def find(self, term='', **options):
        options.setdefault('end', NOW)
        return archive.search(self.directory, term, **options)

    def test_idle_overlap_refresh_and_exact_lookup(self):
        row = aircraft()
        self.assertEqual(self.save(row), 1)
        self.assertEqual(self.save(row, area='a-long_region'), 0)
        self.assertEqual(self.save(aircraft(stale=True), now=NOW + 4000), 0)
        self.assertEqual(self.save(), 0)
        for key in ('c-abcd', 'CaBcD', 'ABC123', '12345a', ' icao 12345A '):
            page = self.find(key)
            self.assertTrue(page['partial'])
            self.assertEqual(page['first'], row['time'])
            self.assertEqual(page['last'], row['time'])
            self.assertEqual(len(page['records']), 1)
            item = page['records'][0]
            self.assertEqual(item['regions'], ['a-long_region', 'aa'])
            self.assertEqual(item['detected'], NOW - 25)
            self.assertEqual(item['anomalies'], [])
            self.assertEqual(item['altitude_ft'], 0)
            self.assertFalse(item['backfill'])
        self.assertEqual(self.find('C-ABC')['records'], [])
        self.assertEqual(self.find(region='bb')['records'], [])
        self.assertEqual(self.find(anomalies=True)['records'], [])
        self.assertEqual(self.find(start=NOW - 29)['records'], [])
        self.assertEqual(self.find(end=NOW - 31)['records'], [])
        self.assertEqual(len(self.find(start=NOW - 30, end=NOW - 30)['records']), 1)

    def test_conflicting_registrations_do_not_relabel_a_sighting(self):
        self.save(aircraft())
        self.save(aircraft(registration='D-ABCD'), area='a-long_region')
        self.assertEqual(len(self.find('12345A')['records']), 2)
        self.assertEqual(self.find('DABCD')['records'][0]['regions'], ['a-long_region'])
        self.assertEqual(self.find('CABCD')['records'][0]['regions'], ['aa'])

    def test_history_and_source_provenance(self):
        report = aircraft(feeds=['adsbfi', 'adsblol'])
        for a in (aircraft(), aircraft(source='adsblol', registration='C-XYZ', time=NOW - 40,
                                       url='https://www.adsb.lol/')):
            self.db.execute('INSERT INTO events(id,source,record,changed) VALUES(?,?,?,?)',
                            (a['source'], a['source'], json.dumps(a), a['changed']))
        self.save(report)
        rows = self.find('CXYZ', anomalies=True)['records']
        self.assertEqual(len(rows), 1)
        self.assertIn('Feeds disagree on registration', rows[0]['anomalies'])
        event, = rows[0]['flag_events']
        self.assertEqual(event['values'], {'adsbfi': 'C-ABCD', 'adsblol': 'C-XYZ'})
        self.assertEqual(event['feeds'], ['adsbfi', 'adsblol'])
        self.assertEqual(rows[0]['feeds'], ['adsbfi', 'adsblol'])
        self.assertEqual({a['time'] for a in rows[0]['source_reports']}, {NOW - 30, NOW - 40})
        self.assertEqual(self.find('C-ABCD')['records'], rows)
        self.save(aircraft())
        self.assertEqual(self.find('C-XYZ')['records'], rows)
        with self.assertRaisesRegex(ValueError, 'different registrations'):
            archive.case_export(self.directory, '12345a', start=NOW - 60, end=NOW)

    def test_case_digest_and_scope(self):
        self.save(aircraft(time=NOW - 40, flight_links=[dict(label='private', status='unverified')],
                           title='private', notes='private', missing_feed='adsblol', compared_at=NOW - 34),
                  aircraft(time=NOW - 20, flight='SECOND'),
                  aircraft(time=NOW - 80),
                  aircraft(identity='ICAO 111111', registration='A-XYZ'))
        self.save(aircraft(time=NOW - 25), area='bb')
        for key in ('c-abcd', '12345a', 'ICAO 12345A'):
            result = archive.case_export(self.directory, key, start=NOW - 60, end=NOW, region='aa')
            evidence = result['evidence']
            self.assertTrue(evidence['partial'])
            self.assertEqual(evidence['record_count'], 2)
            self.assertEqual([r['time'] for r in evidence['records']], [NOW - 20, NOW - 40])
            self.assertEqual(evidence['records'][1]['anomalies'], ['Missing from adsb.lol'])
            self.assertEqual(evidence['sources'], {'adsbfi': 'adsb.fi'})
            self.assertNotIn('private', json.dumps(result))
            self.assertNotIn('A-XYZ', json.dumps(result))
            self.assertEqual(set(result), {'evidence', 'sha256'})
            self.assertEqual(evidence['identity'], 'ICAO 12345A')
            self.assertEqual(evidence['registration'], 'C-ABCD')
            self.assertEqual(evidence['time_unit'], 'Unix seconds in UTC')
            body = json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode('ascii')
            self.assertEqual(result['sha256'], sha256(body).hexdigest())
            self.assertNotEqual(result['sha256'], sha256(body + b' ').hexdigest())

    def test_only_direct_and_unambiguous_identifiers(self):
        self.save(aircraft(registration='unknown'))
        result = archive.case_export(self.directory, '12345A', start=NOW - 60, end=NOW)
        self.assertIsNone(result['evidence']['registration'])
        self.assertEqual(result['evidence']['identity'], 'ICAO 12345A')
        for term in ('', 'ABC123', 'UNKNOWN', 'CABCD'):
            with self.assertRaises(ValueError):
                archive.case_export(self.directory, term, start=NOW - 60, end=NOW)
        self.save(aircraft(), aircraft(identity='ICAO 12345B'))
        with self.assertRaisesRegex(ValueError, 'Several aircraft'):
            archive.case_export(self.directory, 'C-ABCD', start=NOW - 60, end=NOW)
        self.save(aircraft(registration='C-XYZ', time=NOW - 31))
        with self.assertRaisesRegex(ValueError, 'Several aircraft'):
            archive.case_export(self.directory, 'ICAO 12345A', start=NOW - 60, end=NOW)

    def test_no_case_from_a_partial_page(self):
        self.save(*(aircraft(time=NOW - i) for i in range(1001)))
        with self.assertRaisesRegex(ValueError, 'shorter time range'):
            archive.case_export(self.directory, 'CABCD', start=NOW - 1000, end=NOW)

    @unittest.skipIf(os.name == 'nt', 'This test uses POSIX file modes and links.')
    def test_private_modes_and_no_links(self):
        self.save(aircraft())
        file = self.directory / 'flights.db'
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        alias = self.directory.parent / 'alias'
        alias.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(ValueError):
            archive.search(alias)
        unsafe = self.directory / 'flights.db-journal'
        unsafe.symlink_to(file)
        with self.assertRaises(ValueError):
            self.save(aircraft())
        unsafe.unlink()
        os.link(file, self.directory / 'copy')
        with self.assertRaises(ValueError):
            self.find()
        with self.assertRaises(ValueError):
            self.save(aircraft())

    def test_hidden_source_is_excluded(self):
        for source, tail in [('adsbfi', 'C-ABCD'), ('adsblol', 'D-ABCD')]:
            row = aircraft(source=source, registration=tail)
            self.db.execute('INSERT INTO events(id,source,record,changed) VALUES(?,?,?,?)',
                            (source, source, json.dumps(row), row['changed']))
        self.db.execute("INSERT INTO reviews(id,status) VALUES('adsblol','hidden')")
        self.save(aircraft(feeds=['adsbfi', 'adsblol']))
        self.assertFalse(self.find('D-ABCD')['records'])
        raw = self.find()['records'][0]['source_reports']
        self.assertEqual([row['source'] for row in raw], ['adsbfi'])

    def test_later_notice_and_flags_survive(self):
        self.save(aircraft())
        flags = aircraft(missing_feed='adsblol', compared_at=NOW - 15,
                         track=[[NOW - 60, -80.34, 23.88], [NOW - 30, -80.33, 23.88]],
                         circling=dict(samples=8, start=NOW - 240, end=NOW - 30))
        self.save(flags, area='a-long_region')
        self.assertFalse(self.find(anomalies=True, region='aa')['records'])
        self.assertEqual(len(self.find('C-ABCD', anomalies=True, region='a-long_region')['records']), 1)
        self.save(aircraft(), now=NOW + 80)
        last = aircraft(last_seen=NOW - 30, absent_at=NOW + 250, checked_feeds=['adsbfi', 'adsblol'])
        archive.record(self.directory, self.db, 'aa', dict(last_seen=[last]), NOW + 270)
        item, = self.find('abc123', anomalies=True, region='aa')['records']
        self.assertEqual(item['anomalies'], ['Missing from adsb.lol', 'Possible loitering', 'No later report'])
        self.assertEqual(item['absent_at'], NOW + 250)
        self.assertEqual(item['compared_at'], NOW - 15)
        self.assertEqual(item['loitering']['samples'], 8)
        self.assertEqual(item['track'], flags['track'])
        self.assertEqual(item['flagged_at'], NOW)
        self.assertEqual(item['time'], NOW - 30)
        self.save(flags, area='a-long_region', now=NOW + 290)
        events = self.find('abc123')['records'][0]['flag_events']
        self.assertEqual([(e['reason'], e['region'], e['flagged_at']) for e in events], [
            ('Missing from adsb.lol', 'a-long_region', NOW), ('Possible loitering', 'a-long_region', NOW),
            ('No later report', 'aa', NOW + 270)])
        self.assertEqual(events[0]['compared_at'], NOW - 15)
        self.assertEqual(events[1]['loitering'], flags['circling'])
        self.assertEqual(events[2]['absent_at'], NOW + 250)
        self.assertEqual(events[2]['checked_feeds'], ['adsbfi', 'adsblol'])

    def test_legacy_rows_have_no_invented_flag_events(self):
        self.save(aircraft(classification='unknown'))
        with closing(sqlite3.connect(self.directory / 'flights.db')) as db, db:
            row = json.loads(zlib.decompress(db.execute('SELECT body FROM reports').fetchone()[0]))
            del row['flag_events']
            db.execute('UPDATE reports SET body=?', (zlib.compress(json.dumps(row).encode()),))
            db.execute('DROP TABLE storage_limit')
        page = self.find(anomalies=True)
        self.assertIsNone(page['max_bytes'])
        self.assertNotIn('flag_events', page['records'][0])
        self.save(aircraft(missing_feed='adsblol', compared_at=NOW + 45), area='bb', now=NOW + 60)
        record, = self.find(anomalies=True)['records']
        self.assertTrue(record['legacy_flags'])
        self.assertEqual(record['anomalies'], ['Unconfirmed classification', 'Missing from adsb.lol'])
        event, = record['flag_events']
        self.assertEqual((event['region'], event['flagged_at'], event['reason']), ('bb', NOW + 60, 'Missing from adsb.lol'))

    def test_only_real_reports(self):
        self.save(aircraft(status='hidden'), aircraft(metric='bogus'), aircraft(category='maritime'),
                  aircraft(source='test-dummy'), aircraft(identity='unknown'), aircraft(time=NOW + 10),
                  aircraft(time=NOW - 86400 * 181))
        self.assertIsNone(self.find()['first'])
        row = aircraft(classification='unknown', registration='unknown', ground=True, category='ground')
        archive.record(self.directory, self.db, 'aa', dict(ground=[row]), NOW, backfill=True)
        item, = self.find('12345A', anomalies=True)['records']
        self.assertTrue(item['ground'])
        self.assertTrue(item['backfill'])
        self.assertEqual(item['anomalies'], ['Unconfirmed classification'])
        self.assertFalse(self.find('unknown')['records'])
        self.assertEqual(self.find()['retention_days'], 180)

    def test_page_boundary_and_cutoff(self):
        self.save(*(aircraft(identity='ICAO %06X' % i, time=NOW - (i // 3)) for i in range(1, 21)))
        expected = self.find()['records']
        self.assertEqual(len(expected), 20)
        for key in ('', 'CABCD'):
            for area in ('', 'aa'):
                cursor = None
                found = []
                for i in range(10):
                    page = self.find(key, region=area, before=cursor, limit=3)
                    found.extend(page['records'])
                    cursor = page['next']
                    if cursor is None:
                        break
                self.assertEqual(found, expected)
        self.save(now=NOW + 86401, days=1)
        self.assertFalse(self.find('CABCD')['records'])
        with closing(sqlite3.connect(self.directory / 'flights.db')) as check:
            self.assertEqual(check.execute('SELECT count(*) FROM lookup').fetchone()[0], 0)

    def test_query_bounds(self):
        self.save(aircraft())
        for options in (dict(term='%'), dict(term="' OR 1=1"), dict(term='  '), dict(term='A'*49),
                        dict(limit=-1), dict(limit=1001), dict(limit=True), dict(start=-1),
                        dict(start=NOW + 1), dict(before='0;drop'), dict(region='../../'),
                        dict(anomalies='false')):
            with self.assertRaises(ValueError):
                self.find(**options)
        with self.assertRaises(sqlite3.OperationalError):
            archive.search(self.directory / 'bad')
        self.assertFalse((self.directory / 'bad').exists())

    def test_storage_cap(self):
        size = 4 * 1024 * 1024
        for batch in range(25):
            self.save(*(aircraft(identity='ICAO %06X' % (batch * 512 + i + 1),
                                 time=NOW - 25 + batch) for i in range(512)), max_bytes=size)
        self.assertLessEqual((self.directory / 'flights.db').stat().st_size, size)
        self.assertTrue(self.find()['capped'])
        self.assertEqual(self.find()['max_bytes'], size)
        self.assertEqual(self.find()['last'], NOW - 1)
        self.assertGreater(self.find()['first'], NOW - 25)
        self.assertEqual(len(self.find('CABCD', limit=10)['records']), 10)


def test_opt_in_and_output_separation(tmp_path, monkeypatch):
    state = tmp_path / 'state'
    site = tmp_path / 'site'
    monkeypatch.setattr(common, 'STATE', str(state))
    monkeypatch.setattr(publish, 'STATE', str(state))
    args = ['publish.py', '--region', 'jamaica', '--offline', '--output', str(site)]
    monkeypatch.setattr(sys, 'argv', args)
    publish.main()
    assert not archive.directory().exists()
    monkeypatch.setattr(sys, 'argv', args + ['--flight-archive'])
    publish.main()
    assert (archive.directory() / 'flights.db').is_file()
    assert not list(site.rglob('*.db'))
    for unsafe in (state, archive.directory(), archive.directory() / 'web'):
        with pytest.raises(ValueError):
            publish.check_output(unsafe)
    monkeypatch.setattr(sys, 'argv', ['publish.py', '--region', 'jamaica', '--offline', '--flight-archive'])
    with pytest.raises(SystemExit):
        publish.main()


def test_search_command(tmp_path, monkeypatch, capsys):
    with closing(connect(tmp_path / 'source.db')) as db:
        archive.record(tmp_path, db, 'test', dict(events=[aircraft(classification='unknown')]), NOW)
    monkeypatch.setattr(sys, 'argv', ['flight_log.py', 'CABCD', '--archive', str(tmp_path), '--anomalies',
                                     '--region', 'test', '--end', str(NOW)])
    flight_log.main()
    page = json.loads(capsys.readouterr().out)
    assert page['records'][0]['identity'] == 'ICAO 12345A'
    args = ['flight_log.py', 'C-ABCD', '--archive', str(tmp_path), '--start', str(NOW - 45), '--end', str(NOW)]
    monkeypatch.setattr(sys, 'argv', args + ['--case'])
    flight_log.main()
    result = json.loads(capsys.readouterr().out)
    assert result['evidence']['record_count'] == 1
    assert set(result) == {'evidence', 'sha256'}
    monkeypatch.setattr(sys, 'argv', args + ['--draft'])
    with pytest.raises(SystemExit) as exc:
        flight_log.main()
    assert exc.value.code == 2 and not capsys.readouterr().out
    for options in (['--case', '--anomalies'], ['--case', '--before', '1-1'], ['--case', '--limit', '10']):
        monkeypatch.setattr(sys, 'argv', args + options)
        with pytest.raises(SystemExit):
            flight_log.main()
