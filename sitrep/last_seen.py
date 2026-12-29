import json

import adsb

from .comparison import samples_for
from .layers import AIR_FEEDS, paired_at
from .rotation import covers
from .store import digest, encode, scope
from .tracks import WINDOW, _craft, _segment


LIFETIME = 15 * 60


def _feeds(region):
    return AIR_FEEDS if region.get('compare_aircraft') else (region.get('aircraft_source', 'adsblol'),)


def _area(region):
    return scope(region) + '-' + '-'.join(_feeds(region))


def _coverage(region, report, now):
    sources = {s['id']: s for s in report['sources'] if s['category'] == 'aviation'}
    until = now + LIFETIME
    for key in _feeds(region):
        source = sources.get(key)
        if not source or source.get('error') or not source.get('count') or not source.get('success'):
            return 0
        if source['success'] > now:
            return 0
        until = min(until, source['success'] + max(adsb.SHOW_FOR, source['interval'] + 60))
    return until


def save(db, region, report, now, checked):
    with db:
        if not region.get('publish_last_seen'):
            db.execute('DELETE FROM aircraft_last_seen')
            return
        feeds = _feeds(region)
        area = _area(region)
        db.execute('DELETE FROM aircraft_last_seen WHERE area!=? OR observed<=? OR detected>?',
                   (area, now - LIFETIME, now))
        samples = samples_for(db, region)
        fresh = {s['id'] for s in report['sources'] if s['id'] in checked and s['id'] in feeds
                 and not s.get('error') and s['id'] in samples}
        seen = {digest(key.encode()) for feed in fresh for field in ('seen', 'excluded') for key in samples[feed][field]}
        old = db.execute('SELECT craft FROM aircraft_last_seen').fetchall()
        db.executemany('DELETE FROM aircraft_last_seen WHERE craft=?', (
            (key,) for key, in old if key in seen))
        if _coverage(region, report, now) <= now:
            db.execute('UPDATE aircraft_last_seen SET absent=NULL WHERE absent IS NOT NULL')
        elif set(feeds) == fresh:
            first = min(samples[key]['stamp'] for key in feeds)
            last = max(samples[key]['end'] for key in feeds)
            complete = paired_at(report['sources'], now, samples) if len(feeds) == 2 else (
                now - adsb.SHOW_FOR <= first <= last < now + 1 and last - first <= 30)
            if complete and region.get('rotate_comparisons'):
                circle = samples['adsblol']['area']
                first = min(samples[key]['first'] for key in feeds)
                last = max(samples[key]['first'] for key in feeds)
                pending = db.execute('SELECT craft, record FROM aircraft_last_seen WHERE detected<? AND absent IS NULL',
                                     (first,)).fetchall()
                db.executemany('UPDATE aircraft_last_seen SET absent=? WHERE craft=?', (
                    (int(last), key) for key, record in pending if covers(circle, json.loads(record))))
            elif complete:
                db.execute('UPDATE aircraft_last_seen SET absent=? WHERE detected<? AND absent IS NULL',
                           (int(last), first))
            else:
                db.execute('UPDATE aircraft_last_seen SET absent=NULL WHERE absent IS NOT NULL')
        for row in report['events']:
            if row['source'] not in feeds or row['category'] != 'aviation' or row.get('metric') != 'transport':
                continue
            if not fresh.intersection(row.get('feeds', [row['source']])) or not 0 <= now - row['time'] <= adsb.SHOW_FOR:
                continue
            record = {k: v for k, v in row.items() if k not in ('missing_feed', 'comparison_feed', 'compared_at')}
            key = row['id'].partition('-')[2]
            db.execute('REPLACE INTO aircraft_last_seen VALUES(?,?,?,?,NULL,?)',
                       (key, area, row['time'], now, encode(record)))


def markers(db, region, report, now):
    until = _coverage(region, report, now)
    if until <= now:
        return []
    feeds = _feeds(region)
    samples = samples_for(db, region)
    if not set(feeds).issubset(samples):
        return []
    seen = {key for feed in feeds for field in ('seen', 'excluded') for key in samples[feed][field]}
    rows = db.execute('SELECT absent, record FROM aircraft_last_seen WHERE area=? AND absent<=? '
                      'AND observed>? AND observed<? ORDER BY observed DESC, craft',
                      (_area(region), now, now - LIFETIME, now - adsb.SHOW_FOR))
    pins = []
    for absent, record in rows:
        row = json.loads(record)
        if row['identity'].removeprefix('ICAO ').lower() in seen:
            continue
        row.update(id='last-' + row['id'], last_seen=row['time'], absent_at=absent,
                   expires=min(row['time'] + LIFETIME, until), checked_feeds=list(feeds))
        row.setdefault('feeds', [row['source']])
        if region.get('publish_tracks'):
            points = db.execute("SELECT observed, lon, lat FROM positions WHERE category='aviation' AND area=? "
                                "AND craft=? AND observed BETWEEN ? AND ? ORDER BY observed",
                                (scope(region), _craft(row), now - WINDOW['aviation'], row['time']))
            track = [list(p) for p in points]
            if track:
                track = _segment('aviation', track)
            if len(track) >= 2 and track[-1] == [row['time'], *row['geometry']['coordinates']]:
                row['track'] = track
        pins.append(row)
    return pins
