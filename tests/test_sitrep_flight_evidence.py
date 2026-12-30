from pathlib import Path
from hashlib import sha256
import json
import sqlite3
import tempfile
import unittest

from sitrep import flight_archive as archive
from sitrep.flight_routes import matching
from sitrep.store import connect
from sitrep.flight_watch import WatchStore

NOW = 1798596000
DAY = 86400


def point(stamp, idx, changed=0, **extra):
    result = dict(
        source='adsbfi',
        category='aviation',
        metric='transport',
        time=stamp,
        changed=stamp,
        identity='ICAO 12345A',
        registration='C-ABCD',
        flight='KLM733',
        operator='Test',
        geometry=dict(type='Point', coordinates=[-64 - idx * 0.25, 14.0 + changed]),
        altitude_ft=32500,
        speed_kt=425,
        classification='civilian',
    )
    result.update(extra)
    return result


class Evidence(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = connect(self.root / 'source.db')
        self.addCleanup(self.source.close)
        self.save([])
        (self.root / 'reports/airlines.json').write_text('{"KL": "KLM"}', encoding='ascii')
        self.store = self.open()

    def save(self, rows, region='sample', now=NOW, days=180):
        archive.record(self.root / 'reports', self.source, region, dict(events=rows), now, days=days)

    def open(self):
        return WatchStore.for_archive(self.root / 'reports')

    def add(self, kind='flight', value='KL733'):
        return self.store.change(dict(action='add', kind=kind, value=value), NOW)

    def test_exact_backfill_and_duplicates(self):
        self.save([point(NOW - 45, 0), point(NOW - 30, 1, flight='KLM733A'), point(NOW - 15, 2, flight='KL7330')])
        self.assertEqual(self.store.read('list')['watches'], [])
        preview = self.store.preview('flight', 'KLM0733', NOW)
        self.assertEqual(preview['watch']['positions'], 1)
        self.assertEqual(self.store.read('list')['watches'], [])
        wid = self.add()
        self.assertEqual(self.store.read('detail', wid)['watch']['positions'], 1)
        self.assertEqual(wid, self.add('flight', 'klm0733'))
        other = self.add('tail', 'C-ABCD')
        hexid = self.add('hex', 'icao 12345a')
        self.store.scan(NOW)
        self.store.scan(NOW)
        detail = self.store.read('detail', wid)
        self.assertEqual(detail['watch']['positions'], 1)
        self.assertEqual(detail['watch']['versions'], 1)
        self.assertEqual(detail['analysis']['status'], 'insufficient')
        self.assertEqual(len(detail['analysis']['actual']), 1)
        self.assertEqual(self.store.read('detail', other)['watch']['positions'], 3)
        self.assertEqual(self.store.read('detail', hexid)['watch']['positions'], 3)
        self.assertEqual(self.store.read('detail', wid)['recent'][0]['flight'], 'KLM733')

    def test_same_id_later_flags_retained_and_no_eviction(self):
        row = point(NOW - 40, 0)
        self.save([row])
        wid = self.add()
        self.store.scan(NOW)
        self.save([dict(row, missing_feed='adsblol', compared_at=NOW)], region='nearby', now=NOW + 10)
        evidence = self.store.read('evidence', wid)
        self.assertEqual(len(evidence['records']), 2)
        self.assertEqual(evidence['watch']['positions'], 1)
        self.assertEqual(evidence['watch']['flagged'], 1)
        for record in evidence['records']:
            self.assertEqual(record['sha256'], sha256(record['canonical'].encode('ascii')).hexdigest())
            self.assertEqual(json.loads(record['canonical']), record['report'])
        self.assertEqual(evidence['records'][0]['report']['anomalies'], [])
        self.assertEqual(evidence['records'][1]['report']['flag_events'][0]['region'], 'nearby')
        self.save([], now=NOW + 3 * DAY, days=1)
        self.assertFalse(archive.search(self.root / 'reports', 'KLM733', end=NOW + 4 * DAY)['records'])
        resumed = self.open()
        resumed.scan(NOW + 4 * DAY)
        self.assertEqual(resumed.read('evidence', wid)['records'], evidence['records'])
        with self.assertRaises(sqlite3.IntegrityError), resumed.connect(write=True) as db:
            db.execute('DELETE FROM evidence')

    def test_pause_resume_late_arrivals_and_bound(self):
        wid = self.add()
        self.save([point(NOW - 5000 + i, 1) for i in range(120)])
        first = self.store.read('evidence', wid)
        self.assertEqual(len(first['records']), 100)
        self.store.change(dict(action='pause', id=wid), NOW + 1)
        self.save([point(NOW - 6000, 2)], now=NOW + 3)
        self.assertEqual(self.store.read('detail', wid)['watch']['positions'], 120)
        self.store.change(dict(action='resume', id=wid), NOW + 4)
        self.assertEqual(self.store.read('detail', wid)['watch']['positions'], 121)
        self.save([], now=NOW + 5)
        more = self.store.read('evidence', wid, first['next'], first['through'])
        self.assertEqual(len(more['records']), 20)
        self.assertIsNone(more['next'])
        self.assertEqual(len(self.store.read('evidence', wid, first['next'])['records']), 21)

    def test_deviation_saved_after_window_rolls(self):
        wid = self.add()
        rows = []
        for day in [5, 6, 7, 0]:
            start = NOW - day * DAY - 2000
            rows.extend(
                point(
                    start + i * 120,
                    i,
                    0 if day else 0.75,
                    identity='ICAO %06X' % (200 + day),
                    flight='KL733' if not day else 'KLM733',
                )
                for i in range(10)
            )
        self.save(rows)
        detail = self.store.read('detail', wid)
        self.assertEqual(detail['analysis']['status'], 'deviation')
        self.assertEqual(detail['watch']['saved_deviations'], 1)
        self.assertEqual(len(detail['analysis']['support']), 3)
        self.store.scan(NOW + 400)
        self.assertEqual(self.store.read('detail', wid)['watch']['saved_deviations'], 1)
        self.save([], now=NOW + 5 * DAY)
        later = self.store.read('detail', wid)
        self.assertEqual(later['analysis']['status'], 'insufficient')
        self.assertEqual(later['saved_assessments'][0]['analysis']['status'], 'deviation')
        self.assertEqual(later['watch']['positions'], 40)
        self.assertEqual(len(self.store.read('evidence', wid)['records']), 41)

    def test_typed_lookup_and_source_provenance(self):
        self.save([point(NOW - 1, 2, flight='CABCD', registration='ABC123')])
        wrong = self.add('tail', 'CABCD')
        self.store.scan(NOW)
        self.assertEqual(self.store.read('detail', wrong)['watch']['positions'], 0)
        row = dict(
            flight='KLM733',
            identity='ICAO 123456',
            source_reports=[
                dict(flight='KLM733', identity='ICAO 123456', time=1, source='adsblol'),
                dict(flight='KLM074', identity='ICAO 123456', time=2, source='adsbfi'),
            ],
        )
        self.assertEqual(matching(row, 'flight', ['KLM733'])['source'], 'adsblol')
        self.assertIsNone(matching(row, 'flight', ['KLM7']))
        row['source'] = 'adsblol'
        row['source_reports'].pop(0)
        self.assertIs(matching(row, 'flight', ['KLM733']), row)
        row['source'] = 'adsbfi'
        self.assertIsNone(matching(row, 'flight', ['KLM733']))

    def test_disputed_identifiers_use_the_matching_source(self):
        first = point(NOW - 30, 1)
        other = point(NOW - 45, 2, source='adsblol', registration='C-XYZ', flight='ABC123')
        for row in (first, other):
            self.source.execute(
                'INSERT INTO events(id,source,record,changed) VALUES(?,?,?,?)',
                (row['source'], row['source'], json.dumps(row), row['changed']),
            )
        wid = self.add('tail', 'C-XYZ')
        self.save([dict(first, feeds=['adsbfi', 'adsblol'])])
        detail = self.store.read('detail', wid)
        self.assertEqual(detail['last_match']['source'], 'adsblol')
        self.assertEqual(detail['watch']['last'], other['time'])
        self.assertEqual(detail['analysis']['flight'], 'ABC123')
        self.assertEqual(detail['watch']['flagged'], 1)
        self.assertIn('Feeds disagree on registration', detail['recent'][0]['anomalies'])
        self.assertEqual(detail['recent'][0]['registration'], 'C-ABCD')
        self.assertEqual(len(detail['recent'][0]['source_reports']), 2)

    def test_late_reports_and_changes_between_full_scans(self):
        wid = self.add()
        self.save([point(NOW - 20, 1)])
        late = point(NOW - 5000, 2)
        self.save([late], now=NOW + 1)
        self.save([dict(late, missing_feed='adsblol', compared_at=NOW + 2)], now=NOW + 2)
        detail = self.store.read('detail', wid)
        self.assertEqual(detail['watch']['positions'], 2)
        self.assertEqual(detail['watch']['versions'], 3)
        self.assertEqual(detail['watch']['flagged'], 1)
        self.assertEqual(detail['last_scan'], NOW + 2)
        self.assertEqual(detail['last_match']['time'], NOW - 20)
        self.assertEqual(self.open().read('list')['last_scan'], NOW + 2)

    def test_bad_cursor_and_corrupt_version(self):
        wid = self.add()
        self.save([point(NOW - 50, 1)])
        for after, through in ((1, 0), (0, 10), (-1, None), (True, 1)):
            with self.assertRaises(ValueError):
                self.store.read('evidence', wid, after, through)
        with self.store.connect(write=True) as db:
            db.execute('DROP TRIGGER keep_versions')
            db.execute("UPDATE evidence SET digest='damaged'")
        with self.assertRaisesRegex(ValueError, 'preserved evidence'):
            self.store.read('evidence', wid)

    def test_archive_alone_does_not_create_watches(self):
        folder = self.root / 'archive-only'
        archive.record(folder, self.source, 'sample', dict(events=[point(NOW - 1, 2)]), NOW)
        self.assertFalse((folder / 'watches').exists())
