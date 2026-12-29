import math
from collections import defaultdict

from .circling import _LIMITS, detect
from .store import digest, scope


WINDOW = {'aviation': 1800, 'maritime': 7200}
FRESH = {category: limits[0] for category, limits in _LIMITS.items()}


def _areas(region):
    return {category: scope(region, category) for category in WINDOW if category in region['layers']}


def _craft(row):
    return digest(row['identity'].strip().upper().encode())


def _active(events, category, now):
    rows = {}
    for row in events:
        if (row['category'] != category or row.get('metric') != 'transport' or row.get('status') == 'hidden'
                or (row.get('identity') or '').strip().lower() in ('', 'unknown')
                or not 0 <= now - row['time'] <= FRESH[category]):
            continue
        key = _craft(row)
        rows[key] = row if key not in rows else None
    return {key: row for key, row in rows.items() if row is not None}


def discard_positions(db, row):
    if row['category'] in WINDOW and row.get('identity'):
        db.execute('DELETE FROM positions WHERE category=? AND craft=?', (row['category'], _craft(row)))


def _segment(category, track):
    index = len(track) - 1
    speed = _LIMITS[category][-1]
    while index:
        stamp, lon, lat = track[index]
        previous, x, y = track[index - 1]
        elapsed = stamp - previous
        if not 0 < elapsed <= FRESH[category]:
            break
        a = math.sin(math.radians(lat - y) / 2) ** 2
        b = math.cos(math.radians(lat)) * math.cos(math.radians(y)) * math.sin(math.radians(lon - x) / 2) ** 2
        if a + b > math.sin(speed * elapsed / (2 * 6371000)) ** 2:
            break
        index -= 1
    return track[index:]


def save_positions(db, region, events, now):
    areas = _areas(region)
    with db:
        for category, window in WINDOW.items():
            db.execute('DELETE FROM positions WHERE category=? AND (area!=? OR observed<? OR observed>?)',
                       (category, areas.get(category, ''), now - window, now))
        for category, area in areas.items():
            active = _active(events, category, now)
            db.executemany('INSERT OR REPLACE INTO positions VALUES(?,?,?,?,?,?)', (
                (category, area, key, row['time'], *row['geometry']['coordinates'])
                for key, row in active.items()))
            if category == 'aviation':
                db.executemany('INSERT INTO aircraft_altitudes VALUES(?,?,?,?)', (
                    (area, key, row['time'], row['altitude_ft'])
                    for key, row in active.items() if row.get('altitude_ft') is not None and not row.get('ground')))


def track_points(row, samples, publish):
    track = [[p['observed'], p['lon'], p['lat']] for p in samples]
    if not track or track[-1] != [row['time'], *row['geometry']['coordinates']]:
        return []
    if not publish:
        return track
    track = _segment(row['category'], track)
    if len(track) >= 2:
        row['track'] = track
        if row['category'] == 'aviation':
            heights = [p['altitude_ft'] for p in samples[-len(track):]]
            if any(height is not None for height in heights):
                row['track_altitudes_ft'] = heights
    return track


def mark_turns(db, region, events, now):
    for category, area in _areas(region).items():
        active = _active(events, category, now)
        if not active:
            continue
        tracks = defaultdict(list)
        for point in db.execute(
                'SELECT craft, observed, lon, lat, altitude_ft FROM track_points WHERE category=? AND area=? '
                'AND observed BETWEEN ? AND ? ORDER BY craft, observed', (category, area, now - WINDOW[category], now)):
            if point['craft'] in active:
                tracks[point['craft']].append(point)
        for key, samples in tracks.items():
            row = active[key]
            track = track_points(row, samples, region.get('publish_tracks') is True)
            result = detect(category, track)
            if result:
                row['circling'] = dict(result, expires=row['time'] + FRESH[category])
