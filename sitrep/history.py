import json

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
    data['coverage'] = coverage(db, region, sources, now)
