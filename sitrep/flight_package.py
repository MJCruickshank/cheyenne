from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sqlite3
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
import zlib

from . import flight_archive, flight_routes
from .products import _read
from .regions import identifier
from .store import digest, encode


LIMIT = 16 * 1024 * 1024
FIELDS = ('source', 'time', 'identity', 'registration', 'flight', 'operator', 'model', 'classification',
          'altitude_ft', 'speed_kt', 'heading', 'vertical_fpm', 'ground', 'lat', 'lon', 'detected', 'recorded_at')
FILES = {'reports.json', 'revisions.json', 'track.geojson', 'context.json', 'settings.json'}


def _fields(row, names):
    return {k: row[k] for k in names if k in row and type(row[k]) in (str, int, float, bool)}


def _selected(row, case):
    return (row.get('identity') == case['identity'] and row.get('source') in flight_archive.FEEDS
            and case['start'] <= row['time'] <= case['end'])


def _report(row, case):
    result = _fields(row, FIELDS)
    result['source_reports'] = [_fields(p, FIELDS) for p in row.get('source_reports', []) if _selected(p, case)]
    events = []
    for event in row.get('flag_events', []):
        if not isinstance(event, dict) or not isinstance(event.get('reason'), str):
            continue
        if case.get('region') and event.get('region') != case['region']:
            continue
        times = [event.get('flagged_at')] + [event[k] for k in ('compared_at', 'absent_at') if k in event]
        if all(type(t) is int and case['start'] <= t <= case['end'] for t in times):
            events.append(_fields(event, ('reason', 'region', 'flagged_at', 'missing_feed', 'compared_at', 'absent_at')))
    result['flag_events'] = events
    result['anomalies'] = list(dict.fromkeys(f['reason'] for f in events))
    return result


def _evidence(case):
    data = case['evidence']
    result = _fields(data, ('identity', 'registration', 'start', 'end', 'region', 'exported_at'))
    rows = [_report(row, data) for row in data['records'] if _selected(row, data)]
    if not rows or len(rows) != len(data['records']) or len(rows) > 1000:
        raise ValueError('Select one aircraft and up to 1000 reports.')
    sources = {point['source'] for row in rows for point in [row, *row['source_reports']]}
    result.update(records=sorted(rows, key=lambda row: row['time']),
                  sources={name: flight_archive.FEEDS[name] for name in sorted(sources)},
                  record_count=len(rows), partial=True, time_unit='Unix seconds in UTC',
                  note='Reported positions can have gaps. A flag does not show the cause.')
    return result


def _view(folder, path, limit):
    target = folder / path
    if target.resolve(strict=True) != target.absolute():
        raise ValueError('Use a regular site file without links.')
    return _read(target, limit)


def package_context(world_root, case):
    data = case['evidence']
    regions = {s for r in data['records'] for s in r.get('regions', [])}
    if data.get('region'):
        regions = {data['region']}
    start, end = data['start'], data['end']
    result = dict(coverage=[], notices=[], partial=True, skipped=0,
                  note='Regional notices can have limits and exceptions. Missing samples show unknown coverage.')
    remaining = 32 * 1024 * 1024
    seen = set()
    for slug in sorted(regions)[:4]:
        try:
            folder = Path(world_root) / identifier(slug)
            latest = json.loads(_view(folder, 'data/latest.json', 4096))
            pending = [(latest['generated'], latest['snapshot'])]
            while pending:
                stamp, path = pending.pop()
                if not re.fullmatch(r'data/snapshots/[a-f0-9]{16}\.json', path):
                    raise ValueError('Check the snapshot path.')
                body = _view(folder, path, min(remaining, 8 * 1024 * 1024))
                remaining -= len(body)
                if Path(path).stem != digest(body):
                    raise ValueError('Check the saved snapshot.')
                report = json.loads(body)
                if report['region']['id'] != slug:
                    raise ValueError('Check the region ID.')
                if path != latest['snapshot'] and (report.get('received') != stamp or 'history' in report):
                    raise ValueError('Check the time of the saved map.')
                if path == latest['snapshot'] and not pending and 'history' in report:
                    history = [(r['time'], r['snapshot']) for r in report['history']
                               if start <= r['time'] <= end and r['snapshot'] != path]
                    pending.extend(sorted(history)[-8:])
                    result['skipped'] += max(0, len(history) - 8)
                for sample in report.get('coverage', [])[:128]:
                    if (sample.get('source') in flight_archive.FEEDS and type(sample.get('time')) is int
                            and start <= sample['time'] <= end):
                        row = _fields(sample, ('source', 'time', 'count', 'status'))
                        for key, size in (('circles', 3), ('boxes', 4)):
                            if sample.get(key):
                                row[key] = [a for a in sample[key][:64] if isinstance(a, list) and len(a) == size
                                            and all(type(v) in (float, int) for v in a)]
                        key = (slug, encode(row))
                        if key not in seen:
                            seen.add(key)
                            result['coverage'].append(dict(row, region=slug))
                if not start <= stamp <= end:
                    continue
                for item in report.get('airspace', {}).get('notices', [])[:150]:
                    if (item.get('ends') or end) < start or (item.get('starts') or start) > end:
                        continue
                    row = _fields(item, ('id', 'number', 'title', 'source', 'status', 'starts', 'ends', 'altitude', 'fir'))
                    key = (slug, encode(row))
                    if key not in seen:
                        seen.add(key)
                        result['notices'].append(dict(row, region=slug, snapshot_time=stamp))
        except (OSError, KeyError, TypeError, ValueError, RecursionError, AttributeError):
            result['skipped'] += 1
    result['skipped'] += max(0, len(regions) - 4)
    result['gaps'] = [row for row in result['coverage'] if row.get('status') in ('failed', 'partial', 'idle')]
    return result


def _watch_rows(db, case, archive):
    airlines = flight_routes.airline_codes(Path(archive) / 'flights.db') if archive else {}
    clean = flight_routes.clean
    calls = {clean(point.get('flight')) for row in case['records'] for point in [row, *row['source_reports']]}
    address = clean(case['identity']).removeprefix('ICAO')
    tail = clean(case.get('registration'))
    for wid, kind, value in db.execute('SELECT id,kind,value FROM watches ORDER BY id LIMIT 128'):
        if not ((kind == 'hex' and clean(value) == address) or (kind == 'tail' and tail and clean(value) == tail)
                or (kind == 'flight' and calls.intersection(flight_routes.aliases(kind, value, airlines)))):
            continue
        rows = db.execute('SELECT captured,digest,body FROM evidence WHERE watch=? AND observed BETWEEN ? AND ? '
                          'AND item>0 ORDER BY seq DESC', (wid, case['start'], case['end']))
        yield from rows


def _same_aircraft(report, case):
    if (report.get('registration_conflict') or 'Feeds disagree on registration' in report.get('anomalies', [])
            or any(f.get('reason') == 'Feeds disagree on registration' for f in report.get('flag_events', []))):
        return False
    points = [report, *report.get('source_reports', [])]
    tails = {flight_archive.tail(p.get('registration')) for p in [case, *points]}
    return len(tails - {None}) <= 1 and all(p.get('identity') == case['identity'] for p in points)


def _revisions(directory, case, archive):
    if not directory:
        return []
    path = Path(directory).absolute() / 'preserved.db'
    if not path.exists():
        return []
    for suffix in ('', '-journal', '-wal', '-shm'):
        entry = path.with_name(path.name + suffix)
        if entry.resolve() != entry or (entry.exists() and (not entry.is_file() or entry.stat().st_nlink != 1)):
            raise ValueError('Use a regular watch file without links.')
    result, seen = [], set()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        remaining = 32 * 1024 * 1024
        for stamp, checksum, body in _watch_rows(db, case, archive):
            remaining -= len(body)
            if remaining < 0:
                raise ValueError('Use a shorter period to check saved reports.')
            if checksum in seen:
                continue
            seen.add(checksum)
            decoder = zlib.decompressobj()
            try:
                raw = decoder.decompress(body, 128 * 1024)
            except zlib.error as error:
                raise ValueError('Check the saved report.') from error
            if not decoder.eof or decoder.unused_data or sha256(raw).hexdigest() != checksum:
                raise ValueError('Check the saved report digest.')
            report = json.loads(raw)
            if (_selected(report, case) and _same_aircraft(report, case)
                    and (not case.get('region') or case['region'] in report.get('regions', []))):
                if len(result) >= 2000:
                    raise ValueError('Use a shorter period to include all revisions.')
                result.append(dict(captured=stamp, original_sha256=checksum, report=_report(report, case)))
    return result


def _tracks(evidence):
    features = []
    for source in flight_archive.FEEDS:
        points = {}
        for row in evidence['records']:
            for p in row['source_reports'] or [row]:
                if p['source'] == source:
                    coords = [p['lon'], p['lat']]
                    if points.setdefault(p['time'], coords) != coords:
                        points[p['time']] = None
        previous = None
        for stamp, coords in sorted(points.items()):
            if coords is None:
                previous = None
                continue
            if previous is None or stamp - previous > 600 or abs(coords[0] - points[previous][0]) > 180:
                times, segment = [], []
                features.append(dict(type='Feature', properties=dict(source=source, times=times),
                                     geometry=dict(type='LineString', coordinates=segment)))
            times.append(stamp)
            segment.append(coords)
            previous = stamp
    for feature in features:
        coords = feature['geometry']['coordinates']
        if len(coords) == 1:
            feature['geometry'] = dict(type='Point', coordinates=coords[0])
    return dict(type='FeatureCollection', features=features)


def package(case, *, archive=None, context=None, watch_directory=None):
    if archive and watch_directory is None:
        watch_directory = Path(archive) / 'watches'
    evidence = _evidence(case)
    files = {
        'reports.json': evidence,
        'track.geojson': _tracks(evidence),
        'revisions.json': _revisions(watch_directory, evidence, archive),
        'context.json': context or dict(coverage=[], notices=[], partial=True),
        'settings.json': dict(method=flight_routes.METHOD, comparison_hours=72, baseline_days=30,
                              minimum_days=flight_routes.MIN_DAYS, minimum_offset_nm=flight_routes.MIN_OFFSET,
                              track_gap_seconds=600),
    }
    output, hashes = io.BytesIO(), {}
    total = 0
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as z:
        for name, value in files.items():
            raw = encode(value).encode('ascii')
            total += len(raw)
            if total > LIMIT:
                raise ValueError('Use a shorter period for the package.')
            z.writestr(name, raw)
            hashes[name] = sha256(raw).hexdigest()
        z.writestr('manifest.json', encode(dict(format='cheyenne-case-1', sha256=hashes)))
    return output.getvalue()


def verify_package(raw):
    try:
        if len(raw) > LIMIT + 65536:
            raise ValueError('Check the package size.')
        with ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) != len(FILES) + 1 or set(z.namelist()) != FILES | {'manifest.json'}:
                raise ValueError('Check the package files.')
            if any(item.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or item.flag_bits & 1 for item in z.infolist()):
                raise ValueError('Check the package compression.')
            if sum(item.file_size for item in z.infolist()) > LIMIT + 4096 or z.getinfo('manifest.json').file_size > 4096:
                raise ValueError('Check the package size.')
            meta = json.loads(z.read('manifest.json'))
            if meta['format'] != 'cheyenne-case-1' or set(meta['sha256']) != FILES:
                raise ValueError('Check the package manifest.')
            for name in sorted(FILES):
                if sha256(z.read(name)).hexdigest() != meta['sha256'][name]:
                    raise ValueError('The digest does not match ' + name)
            return sorted(FILES)
    except (OSError, BadZipFile, RuntimeError, TypeError, KeyError, zlib.error, RecursionError) as error:
        raise ValueError('Check the package format.') from error


def _utc(stamp):
    instant = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=stamp)
    return instant.strftime('%Y-%m-%d %H:%M:%S UTC')


def _text_report(row):
    fields = [_utc(row['time']), flight_archive.FEEDS[row['source']]]
    for key in FIELDS:
        if key in row and key not in ('source', 'time', 'identity'):
            fields.append(key + '=' + encode(row[key]))
    return '  '.join(fields)


def records(case, fmt):
    data = _evidence(case)
    data['format'] = 'cheyenne-flight-records-1'
    if fmt == 'json':
        return (encode(data) + '\n').encode('ascii')
    if fmt != 'text':
        raise ValueError('Select text or JSON.')
    lines = ['Aircraft ' + encode(data['identity']), 'Registration ' + encode(data.get('registration')),
             'From ' + _utc(data['start']), 'Through ' + _utc(data['end']),
             'Reports ' + str(data['record_count']), data['note'],
             'Other time fields use Unix seconds in UTC. Positions use degrees.']
    if data.get('region'):
        lines.append('Region ' + encode(data['region']))
    if 'exported_at' in data:
        lines.append('Exported ' + _utc(data['exported_at']))
    for row in data['records']:
        lines.extend(('', _text_report(row)))
        lines.extend('  Source report  ' + _text_report(p) for p in row['source_reports'])
        lines.extend('  Flag  ' + encode(reason) for reason in row['anomalies'])
        for event in row['flag_events']:
            lines.append('  Flag report  ' + '  '.join(k + '=' + encode(v) for k, v in event.items()))
    return ('\n'.join(lines) + '\n').encode('ascii')
