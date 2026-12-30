import json
import re

from .regions import area_for
from .store import PUBLIC_SOURCE, TRANSPORT, digest, encode, scope


DAY = 86400


def record_check(db, region, source, now, count):
    category = source['category']
    area = area_for(region, category)
    if 'bbox' not in area or 'boundary' not in area:
        return
    row = dict(source=source['id'], time=now, count=count, category=category)
    circles = source.get('_circles')
    partial = source.get('_limited') or ((source.get('_area') or {}).get('total', 0) > len(circles or []))
    row['status'] = 'failed' if count is None else 'partial' if partial else 'ok' if count else 'empty'
    if circles:
        row['circles'] = sorted(circles)
    elif category == 'maritime':
        from .layers import _sea_areas
        row['boxes'] = [box for group in _sea_areas(area['bbox'], source.get('_limited')) for box in group]
    else:
        row['boxes'] = [area['bbox']]
    db.execute('DELETE FROM transport_checks WHERE checked<?', (now - DAY,))
    db.execute('INSERT OR REPLACE INTO transport_checks VALUES(?,?,?,?)',
               (now, source['id'], scope(region, category), encode(row)))


def coverage(db, region, sources, now):
    current = {s['id']: s for s in sources if s['category'] in TRANSPORT}
    result = []
    for key, source in current.items():
        area = scope(region, source['category'])
        rows = db.execute('SELECT payload FROM transport_checks WHERE source=? AND scope=? '
                          'AND checked BETWEEN ? AND ? ORDER BY checked DESC LIMIT 96',
                          (key, area, now - DAY, now))
        seen = set()
        for (payload,) in rows:
            row = json.loads(payload)
            if row['category'] != source['category']:
                continue
            signature = encode(row.get('circles') or row.get('boxes'))
            if signature in seen:
                continue
            seen.add(signature)
            if now - row['time'] > 2 * source['interval'] + 120:
                row['last_status'] = row['status']
                row['status'] = 'idle'
            result.append(row)
            if len(seen) >= max(1, 128 // len(current)):
                break
        if not seen:
            result.append(dict(source=key, category=source['category'], time=None, count=None, status='unknown'))
    return result[:128]


def enrich(db, region, sources, data, now):
    from .baselines import compare
    data['coverage'] = coverage(db, region, sources, now)
    data['baselines'] = compare(db, region, sources, data, now)


def visibility(db, region, sources, data):
    feeds = [{k: s[k] for k in PUBLIC_SOURCE if k in s} for s in sources]
    hidden = [key for (key,) in db.execute("SELECT id FROM reviews WHERE status='hidden' ORDER BY id")]
    options = [region, feeds, hidden, data.get('flight_layers'), 'detections' in data]
    return digest(encode(options).encode())


def frames(db, region, sources, data, now, output, install):
    db.execute('CREATE TABLE IF NOT EXISTS replay_frames (hour INTEGER PRIMARY KEY, '
               'received INTEGER, visibility TEXT, file TEXT)')
    policy = visibility(db, region, sources, data)
    hour = now // 3600
    history = []
    with db:
        rows = db.execute('SELECT * FROM replay_frames ORDER BY hour').fetchall()
        for bucket, received, access, name in rows:
            valid = re.fullmatch('data/snapshots/[a-f0-9]{16}[.]json', name)
            path = output / name
            if (not valid or path.is_symlink() or not path.is_file() or access != policy
                    or not now - 3 * DAY <= received <= now):
                db.execute('DELETE FROM replay_frames WHERE hour=?', (bucket,))
                if valid and not path.is_symlink() and path.is_file():
                    path.unlink()
                continue
            history.append(dict(time=received, snapshot=name))
        if not history or history[-1]['time'] // 3600 < hour:
            omit = {'history', 'products', 'trends', 'orbits'}
            frame = {k: v for k, v in data.items() if k not in omit}
            frame['received'] = now
            body = encode(frame).encode()
            name = 'data/snapshots/' + digest(body) + '.json'
            install(output / name, body)
            db.execute('INSERT INTO replay_frames VALUES(?,?,?,?)', (hour, now, policy, name))
            history.append(dict(time=now, snapshot=name))
    return history
