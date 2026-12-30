from pathlib import Path
import sqlite3
import tempfile
import zlib
import json
import unittest
from unittest.mock import patch

from sitrep.flight_routes import analyze, DAY, compare, preview


NOW = 21000 * DAY + 43200
CODES = {'KL': 'KLM'}


def trip(day, north=0, step=-0.25, count=10, start=-64, stamp=None, **extra):
    first = NOW - day * DAY - 2000 if stamp is None else stamp
    return [
        dict(
            dict(
                time=first + i * 120,
                identity='ICAO %06X' % (day + 100),
                lon=(start + step * i + 180) % 360 - 180,
                lat=14 + north,
                speed_kt=425,
                altitude_ft=32000,
                flight='KLM733',
            ),
            **extra,
        )
        for i in range(count)
    ]


def history(**options):
    return [r for day in (5, 6, 7) for r in trip(day, **options)]


class Routes(unittest.TestCase):
    def run_case(self, rows):
        result = analyze(reversed(rows), NOW, CODES)
        json.dumps(result, allow_nan=False)
        return result

    def test_archive_uses_exact_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'flights.db'
            db = sqlite3.connect(path)
            db.execute('CREATE TABLE lookup(term TEXT,observed INTEGER,item INTEGER)')
            db.execute('CREATE TABLE reports(id INTEGER PRIMARY KEY,body BLOB)')
            rows = history() + trip(0, 0.75) + trip(1, flight='KLM733A')
            for n, row in enumerate(rows):
                db.execute('INSERT INTO lookup VALUES(?,?,?)', ('KLM733', row['time'], n))
                db.execute('INSERT INTO reports VALUES(?,?)', (n, zlib.compress(json.dumps(row).encode())))
            db.commit()
            db.close()
            self.assertEqual(compare(path, 'flight', 'KL733', NOW)['recent_points'], 0)
            codes = path.with_name('airlines.json')
            codes.write_text(json.dumps(CODES), encoding='ascii')
            result = compare(path, 'flight', 'KL733', NOW)
            self.assertEqual(result['status'], 'deviation')
            self.assertEqual(result['recent_points'], 10)
            self.assertEqual(compare(path, 'tail', 'KLM733', NOW)['recent_points'], 0)
            with patch('sitrep.flight_routes.POINT_LIMIT', 8):
                limited = preview(path, 'flight', 'KL733', NOW)
            self.assertTrue(limited['analysis']['sample_limited'])
            self.assertLessEqual(len(limited['recent']), 8)
            self.assertTrue(limited['preview'])
            codes.write_text('{"XX":"XXX","ZZ":"XXX"}', encoding='ascii')
            with self.assertRaises(ValueError):
                compare(path, 'flight', 'KL733', NOW)

    def test_no_invented_history(self):
        for rows in (
            [],
            trip(0),
            trip(0) + trip(5) + trip(6),
            trip(0) + trip(1) + trip(2),
            trip(0) + trip(33) + trip(34) + trip(35),
        ):
            result = self.run_case(rows)
            self.assertEqual(result['status'], 'insufficient')
            self.assertEqual(result['reference'], [])
            self.assertIsNone(result['offset_nm'])
            self.assertIn('reason', result)

    def test_kl733_alias_sustained(self):
        now = trip(0, north=0.75, count=8, start=-64.25, flight='KL733')
        rows = history() + now
        result = self.run_case(rows + rows)
        self.assertEqual(result['status'], 'deviation')
        self.assertEqual(result['flight'], 'KLM733')
        self.assertEqual(result['reference_days'], 3)
        self.assertEqual(result['compared_points'], 8)
        self.assertEqual(result['recent_points'], 8)
        self.assertAlmostEqual(result['offset_nm'], 45, delta=0.2)
        self.assertEqual(result['threshold_nm'], 20)
        self.assertEqual(result['events'][0]['start'], now[0]['time'])
        self.assertEqual(result['events'][0]['end'], now[-1]['time'])
        self.assertEqual(result['support'][0]['start'], result['reference'][0][0])
        self.assertEqual(result['support'][0]['end'], result['reference'][-1][0])
        observed = {(row['time'], row['lon'], row['lat']) for row in rows}
        self.assertTrue(all(tuple(p) in observed for p in result['reference'] + result['actual']))

    def test_only_the_operator_can_enable_flight_aliases(self):
        rows = history() + trip(0, 0.75, flight='KL733')
        self.assertEqual(analyze(rows, NOW)['status'], 'insufficient')
        self.assertEqual(analyze(rows, NOW, {'XX': 'XXX'})['status'], 'insufficient')
        self.assertEqual(analyze(rows, NOW, CODES)['status'], 'deviation')

    def test_normal_and_historical_outlier(self):
        self.assertEqual(self.run_case(history() + trip(0))['status'], 'normal')
        rows = trip(5) + trip(6) + trip(7, 1.1) + trip(0, 0.04)
        result = self.run_case(rows)
        self.assertEqual(result['status'], 'normal')
        self.assertEqual(result['events'], [])
        self.assertEqual(result['threshold_nm'], 20)

    def test_interior_vertices_and_no_extension_beyond_endpoints(self):
        baseline = history(north=1.1)
        outside = trip(0, north=0.1)
        result = self.run_case(baseline + outside)
        self.assertEqual(result['status'], 'deviation')
        self.assertGreaterEqual(result['compared_points'], 8)
        self.assertEqual(self.run_case(baseline + trip(0, start=-66.5))['compared_points'], 0)

    def test_identical_day_cannot_supply_extra_votes(self):
        same = trip(5, identity='ICAO 000001')
        recent = trip(0, north=0.75)
        two = trip(5) + same + trip(6) + recent
        self.assertEqual(self.run_case(two)['history_days'], 2)
        full = two + trip(7)
        self.assertEqual(self.run_case(full), analyze(full, NOW))
        chosen = self.run_case(full)['support']
        self.assertEqual(len(chosen), 3)
        self.assertIn('ICAO 000001', {r['identity'] for r in chosen})

    def test_flight_normalization_and_terminal_samples(self):
        for alias in ('klm0733', ' KL 733 ', 'KL-0733'):
            self.assertEqual(self.run_case(history() + trip(0, 0.75, flight=alias))['status'], 'deviation')
        for changes in (
            dict(altitude_ft=1900),
            dict(speed_kt=41),
            dict(ground=True),
            dict(flight='KL733B'),
            dict(flight='UNKNOWN'),
        ):
            self.assertEqual(self.run_case(history() + trip(0, 0.75, **changes))['status'], 'insufficient')

    def test_variable_baseline(self):
        rows = trip(5, -0.28) + trip(6) + trip(7, 0.28) + trip(0, 0.7)
        result = self.run_case(rows)
        self.assertEqual(result['status'], 'normal')
        self.assertGreater(result['threshold_nm'], result['offset_nm'])

    def test_sparse_or_irrelevant_does_not_count(self):
        for extra in (
            trip(7, count=2),
            trip(7, flight='KLM734'),
            trip(7, ground=True),
            trip(7, speed_kt=10),
            trip(7, altitude_ft=900),
            trip(7, step=0.25, start=-66.25),
            trip(7, start=-68),
            trip(7, north=6),
            trip(7, stamp=NOW + 20),
            trip(5, identity='ICAO 000001'),
        ):
            result = self.run_case(trip(0, 0.75) + trip(5) + trip(6) + extra)
            self.assertEqual(result['status'], 'insufficient')

    def test_gaps_duplicates_turns_and_bad_points(self):
        current = trip(0, north=0.75, count=5)
        for changes in (
            dict(ground=True),
            dict(altitude_ft=10),
            dict(lat=89),
            dict(lat=float('nan')),
            dict(flight='KLM734'),
            dict(speed_kt=5),
        ):
            segment = current[:2] + [dict(current[2], **changes)] + current[3:]
            self.assertEqual(self.run_case(history() + segment)['events'], [])
        jumped = current[:2] + [dict(row, time=row['time'] + 900) for row in current[3:]]
        self.assertEqual(self.run_case(history() + jumped)['status'], 'insufficient')
        switched = current[:2] + [dict(row, identity='ICAO 001234') for row in current[2:4]]
        self.assertEqual(self.run_case(history() + switched)['status'], 'insufficient')
        self.assertEqual(self.run_case(history() + current + [dict(current[2], lat=19)])['events'], [])
        self.assertEqual(self.run_case(history() + current[:1] * 9)['recent_points'], 1)

    def test_dateline_and_direction(self):
        base = history(start=-179.25)
        current = trip(0, north=0.75, start=-179.5, count=8)
        self.assertEqual(self.run_case(base + current)['status'], 'deviation')
        opposite = trip(0, north=0.75, start=178.5, step=0.25)
        self.assertEqual(self.run_case(base + opposite)['status'], 'insufficient')

    def test_window_boundary_and_multiple_identifiers(self):
        across = trip(3, stamp=NOW - 3 * DAY - 480)
        result = self.run_case(across + trip(5) + trip(6) + trip(0, 0.75))
        self.assertEqual(result['history_days'], 2)
        self.assertEqual(result['status'], 'insufficient')
        rows = history() + trip(1, 0.7) + trip(0) + trip(0, 1.0, flight='KLM734')
        result = self.run_case(rows)
        self.assertEqual(len(result['events']), 1)
        self.assertEqual(result['identity'], trip(1)[0]['identity'])

    def test_bounded_display(self):
        rows = history(count=100) + trip(0, 0.75, count=98, start=-64.25, stamp=NOW - 13000)
        result = self.run_case(rows)
        self.assertEqual(result['status'], 'deviation')
        self.assertLessEqual(len(result['actual']), 64)
        self.assertLessEqual(len(result['reference']), 64)


if __name__ == '__main__':
    unittest.main()
