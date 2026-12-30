from datetime import datetime
import json
from statistics import median
from zoneinfo import ZoneInfo

from .store import TRANSPORT, WEEK, digest, encode, scope


def assess(category, start, count, history):
    n = len(history)
    row = dict(time=start, category=category, count=count, samples=n)
    if n:
        center = median(history)
        spread = median(abs(old - center) for old in history)
        row.update(range=[min(history), max(history)], median=center, mad=spread)
    if n < 4:
        row['status'] = 'limited'
    else:
        limit = max(3, 3 * spread)
        row['status'] = 'high' if count > center + limit else 'low' if count < center - limit else 'typical'
    return row


def checks(db, feeds, area, start):
    samples = {}
    for key, interval in sorted(feeds.items()):
        hours = set()
        shapes = set()
        for (body,) in db.execute('SELECT payload FROM transport_checks WHERE source=? AND scope=? '
                                  'AND checked>=? AND checked<?', (key, area, start, start + 3600)):
            row = json.loads(body)
            if row['status'] not in ('ok', 'empty', 'partial'):
                return None
            hours.add((row['time'] - start) // 900)
            shapes.add(encode(row.get('circles') or row.get('boxes')))
        if len(hours) < max(1, min(4, 3600 // max(1, interval))):
            return None
        samples[key] = [len(hours), digest(encode(sorted(shapes)).encode())]
    return encode(samples)


def compare(db, region, sources, data, now):
    zone = ZoneInfo(region['timezone'])
    current = datetime.fromtimestamp(now, zone).replace(minute=0, second=0, microsecond=0)
    start = int(current.timestamp()) - 3600
    slot = datetime.fromtimestamp(start, zone).strftime('%w-%H')
    result = []
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS activity_seen (area TEXT, hour INTEGER, craft TEXT, '
                   'PRIMARY KEY (area,hour,craft)) WITHOUT ROWID')
        db.execute('CREATE TABLE IF NOT EXISTS activity_hours (area TEXT, hour INTEGER, slot TEXT, '
                   'coverage TEXT, total INTEGER, PRIMARY KEY (area,hour)) WITHOUT ROWID')
        db.execute('DELETE FROM activity_seen WHERE hour<?', (start,))
        db.execute('DELETE FROM activity_hours WHERE hour<?', (start - 8 * WEEK - 3600,))
        for category in TRANSPORT:
            feeds = {s['id']: s['interval'] for s in sources if s['category'] == category}
            if not feeds:
                continue
            bounds = scope(region, category)
            area = digest(encode([region['id'], category, bounds, feeds]).encode())
            seen = set()
            for row in data['events']:
                key = (row.get('identity') or '').strip().upper()
                if (row['category'] != category or row.get('stale') or row.get('metric') != 'transport'
                        or key in ('', 'UNKNOWN') or not start <= row['time'] <= now):
                    continue
                hour = start if row['time'] < start + 3600 else start + 3600
                seen.add((area, hour, digest(key.encode())))
            db.executemany('INSERT OR IGNORE INTO activity_seen VALUES(?,?,?)', seen)
            total = db.execute('SELECT count(*) FROM activity_seen WHERE area=? AND hour=?',
                               (area, start)).fetchone()[0]
            samples = checks(db, feeds, bounds, start)
            db.execute('REPLACE INTO activity_hours VALUES(?,?,?,?,?)', (area, start, slot, samples, total))
            if not samples:
                result.append(dict(category=category, time=start, status='gap', count=total))
                continue
            previous = db.execute('SELECT total FROM activity_hours WHERE area=? AND hour<? AND slot=? '
                                  'AND coverage=? ORDER BY hour DESC LIMIT 8', (area, start, slot, samples))
            result.append(assess(category, start, total, [n for (n,) in previous]))
    return result
