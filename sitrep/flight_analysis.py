from bisect import bisect_left, bisect_right
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import base64
import json
import re
import struct
import sqlite3

import common
from meteo import CYCLE, STEP
from . import flight_archive
from .products import _read
from .regions import distance_nm
from .flight_links import observed_day, tail
from .flight_package import package, package_context, records, verify_package


__all__ = ['identity_history', 'route_weather', 'package', 'package_context', 'verify_package',
           'paired_tracks', 'approaches', 'records']


def _links(records, archive):
    if archive is None:
        return {}
    uri = flight_archive._database(archive).absolute().as_uri() + '?mode=ro'
    result = {}
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_links'").fetchone():
            return result
        remaining, count = 2 * 1024 * 1024, 0
        for row in records:
            copies = max(1, len(reports(row)))
            match = db.execute('SELECT CASE WHEN length(CAST(l.body AS BLOB)) <= ? THEN l.body END '
                               'FROM reports r JOIN report_links l ON l.item=r.id '
                               'WHERE r.observed=? AND r.fingerprint=?',
                               (remaining // copies, row['time'], flight_archive.fingerprint(row))).fetchone()
            if match:
                if match[0] is None:
                    raise ValueError('Use a shorter period to list aircraft links.')
                remaining -= copies * len(match[0].encode('utf-8'))
                items = json.loads(match[0])
                count += copies * len(items)
                if count > 2000:
                    raise ValueError('Use a shorter period to list aircraft links.')
                result[id(row)] = items
    return result


def reports(row):
    return [s for s in row.get('source_reports') or [row]
            if s.get('source') in flight_archive.FEEDS and s.get('identity') == row['identity']]


def identity_history(page, *, archive=None):
    records = page['records']
    links = _links(records, archive)
    start, end = page.get('start', 0), page.get('end', flight_archive.MAX_TIME)
    fields = ('identity', 'source', 'registration', 'flight', 'operator')
    periods, current, seen = [], {}, set()
    for row in sorted(records, key=lambda r: r['time']):
        for source in reports(row):
            details = {key: source.get(key) for key in fields}
            stamp = source['time']
            sample = (stamp, *details.values())
            if not start <= stamp <= end or sample in seen:
                continue
            seen.add(sample)
            details.update(confirmed=[], unverified=[])
            if tail(source.get('registration')) == tail(row.get('registration')) and not row.get('registration_conflict'):
                day = observed_day(source)
                for link in links.get(id(row), ()):
                    if link['status'] == 'unverified':
                        details['unverified'].append(link)
                    elif (day and link['status'] == 'confirmed' and link['from'] <= day <= link['through']
                          and link['date'] <= day and tail(source.get('registration'))):
                        details['confirmed'].append(link)
                owners = {item['label'] for item in details['confirmed'] if item.get('relationship') == 'owner'}
                if len(owners) == 1:
                    details['owner'] = owners.pop()
            key = source['identity'], source['source']
            prior = current.get(key)
            if (not prior or not 0 <= stamp - prior['last'] <= 600
                    or any(prior.get(k) != v for k, v in details.items())):
                prior = dict(details, first=stamp, last=stamp, count=0)
                periods.append(prior)
                current[key] = prior
            prior.update(last=stamp, count=prior['count'] + 1)
    return dict(periods=sorted(periods, key=lambda r: r['last'], reverse=True),
                partial=bool(page.get('partial')), next=page.get('next'))


def _grid(path, field, run, valid):
    grid = json.loads(_read(path, 512 * 1024))
    if (grid['field'] != field or grid['units'] != 'm/s' or grid['run'] != run or grid['valid'] != valid
            or (grid['nx'], grid['ny'], grid['lat0'], grid['lon0'], grid['d'], grid['scale'])
            != (360, 181, 90, 0, 1, 0.1)):
        raise ValueError('Check the model grid and date.')
    arrays = [base64.b64decode(grid[key], validate=True) for key in ('u', 'v')]
    if any(len(raw) != 2 * 360 * 181 for raw in arrays):
        raise ValueError('Check the model field size.')
    return arrays


def route_weather(analysis, cache=None, field='wind250'):
    if field not in ('wind10', 'wind250'):
        raise ValueError('Select wind10 or wind250.')
    folder = Path(cache) if cache is not None else Path(common.CACHE) / 'meteo'
    points = []
    level = '10 m' if field == 'wind10' else '250 hPa'
    result = dict(source='NOAA GFS model', level=level, units='m/s')
    for key in ('actual', 'reference'):
        result[key] = [dict(time=t, lon=x, lat=y) for t, x, y in analysis.get(key, [])]
        points.extend(result[key])
    choices = {}
    if points and folder.is_dir() and folder.absolute() == folder.resolve():
        for index, path in enumerate(folder.glob(field + '_*_f???.json')):
            if index >= 80:
                break
            match = re.fullmatch(field + r'_([0-9]{10})_f([0-9]{3})\.json', path.name)
            if not match:
                continue
            try:
                at = datetime.strptime(match[1], '%Y%m%d%H').replace(tzinfo=timezone.utc)
                run = int(at.timestamp())
                valid = run + 3600 * int(match[2])
                if run % CYCLE or valid % STEP:
                    continue
                candidates = [i for i, p in enumerate(points)
                              if run <= p['time'] and abs(valid - p['time']) <= STEP // 2]
                if not candidates:
                    continue
                arrays = _grid(path, field, at.strftime('%Y-%m-%dT%H:%M:%SZ'),
                               datetime.fromtimestamp(valid, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
                for i in candidates:
                    point = points[i]
                    score = (abs(valid - point['time']), -run, valid)
                    if i in choices and choices[i] <= score:
                        continue
                    cell = round(90 - point['lat']) * 360 + round(point['lon']) % 360
                    u, v = (struct.unpack_from('<h', array, cell * 2)[0] for array in arrays)
                    if max(abs(u), abs(v)) <= 2000:
                        choices[i] = score
                        point.update(run=run, valid=valid, level=level, u=u/10, v=v/10)
            except (OSError, OverflowError, TypeError, ValueError, KeyError, RecursionError):
                continue
    result['missing'] = len(points) - len(choices)
    return result


def _samples(case):
    data = case['evidence']
    tracks = {name: {} for name in flight_archive.FEEDS}
    for record in data['records']:
        if record['identity'] != data['identity']:
            raise ValueError('Select one aircraft.')
        for row in reports(record):
            t = row['time']
            if not data['start'] <= t <= data['end']:
                continue
            points = tracks[row['source']]
            point = {key: row.get(key) for key in ('time', 'lon', 'lat', 'source', 'altitude_ft', 'flight', 'ground')}
            if t in points and point != points[t]:
                point = dict(time=t, conflict=True)
            points[t] = point
    return {name: [points[t] for t in sorted(points)] for name, points in tracks.items()}


def paired_tracks(case):
    tolerance = 15
    tracks = _samples(case)
    left, right = tracks['adsbfi'], tracks['adsblol']
    times = [point['time'] for point in right]
    options = []
    for i, a in enumerate(left):
        if a.get('conflict'):
            continue
        t = a['time']
        for j in range(bisect_left(times, t - tolerance), bisect_right(times, t + tolerance)):
            if not right[j].get('conflict'):
                options.append((abs(times[j] - t), i, j))
    used_left, used_right, pairs = set(), set(), []
    for seconds, i, j in sorted(options):
        if i in used_left or j in used_right:
            continue
        a, b = left[i], right[j]
        used_left.add(i)
        used_right.add(j)
        distance = _distance(a, b)
        x, y = a['altitude_ft'], b['altitude_ft']
        altitude = None if x is None or y is None else abs(x - y)
        pairs.append(dict(time=max(a['time'], b['time']), seconds=seconds, distance_nm=round(distance, 3),
                          altitude_ft=altitude, left=a, right=b))
    return dict(pairs=sorted(pairs, key=lambda p: p['time']), tolerance_seconds=tolerance,
                unpaired=len(left) + len(right) - 2 * len(pairs))


def _distance(a, b):
    return distance_nm(a['lon'], a['lat'], b['lon'], b['lat'])


def _runs(points):
    run = []
    for p in points:
        height = p.get('altitude_ft')
        if run:
            last = run[-1]
            dt = p['time'] - last['time']
            if (dt > 180 or p.get('conflict') or p['flight'] != last['flight']
                    or _distance(last, p) > 1 + dt / 8):
                yield run, False
                run = []
        if p.get('ground') or type(height) not in (int, float) or height <= 0:
            if run:
                yield run, bool(p.get('ground'))
                run = []
            continue
        if run and abs(height - run[-1]['altitude_ft']) > 150 + 125 * dt:
            yield run, False
            run = []
        run.append(p)
    if run:
        yield run, False


def _approach_candidates(run, landed):
    heights = [p['altitude_ft'] for p in run]
    skip = 0
    for i in range(2, len(run)):
        low = heights[i]
        if (i < skip or not 100 <= low <= 3500 or not heights[i-2] > heights[i-1] > low
                or (i+1 < len(run) and heights[i+1] < low)):
            continue
        start = i - 2
        while start and heights[start-1] >= heights[start] and run[i]['time'] - run[start-1]['time'] <= 360:
            start -= 1
        if heights[start] - low < 700 or run[i]['time'] - run[start]['time'] < 30:
            continue
        status, peak, end = 'inconclusive', i, i
        for j in range(i+1, len(run)):
            if run[j]['time'] - run[i]['time'] > 1800 or heights[j] < 100:
                break
            end = j
            if heights[j] > heights[peak]:
                peak = j
            if (peak >= i+2 and heights[peak] - low >= 700 and j >= peak+2
                    and heights[j-2] > heights[j-1] > heights[j] and heights[j] <= 3500
                    and heights[peak] - heights[j] >= 700 and run[j]['time'] - run[i]['time'] >= 90
                    and _distance(run[i], run[j]) <= 8):
                status = 'possible'
                break
        if landed and heights[peak] - low < 700:
            continue
        skip = end + 1
        yield dict(start=run[start]['time'], end=run[end]['time'], low_ft=low, peak_ft=heights[peak], status=status,
                   source=run[i]['source'], flight=run[i]['flight'],
                   track=[[p['time'], p['lon'], p['lat'], p['altitude_ft']] for p in run[start:end+1]])


def approaches(case):
    candidates = []
    for points in _samples(case).values():
        for run, landed in _runs(points):
            candidates.extend(_approach_candidates(run, landed))
    events = []
    for row in sorted(candidates, key=lambda a: (a['status'] != 'possible', a['start'])):
        if not any(r['source'] != row['source'] and r['flight'] == row['flight']
                   and max(r['start'], row['start']) <= min(r['end'], row['end']) for r in events):
            events.append(row)
    status = events[0]['status'] if events else 'none'
    return dict(events=sorted(events, key=lambda r: r['start']), status=status,
                note='Reported altitude can differ from height above ground. A low pass can give the same result.')
