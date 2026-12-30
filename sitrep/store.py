import hashlib
import json
import math
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .regions import area_for, contains, https, identifier, map_area


WEEK = 7 * 86400
PUBLIC_SOURCE = ('id', 'name', 'url', 'license', 'interval', 'category', 'coverage', 'max_age')
TEXT = ('location', 'metric', 'unit', 'language', 'time_precision')
TRANSPORT = ('aviation', 'maritime')
DETAILS = ('identity', 'registration', 'operator', 'role', 'classification', 'basis', 'receiver')


def encode(data):
    return json.dumps(data, ensure_ascii=True, separators=(',', ':'), sort_keys=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(value).hexdigest()[:16]


def scope(region, category='aviation'):
    return digest(encode(area_for(region, category)['boundary']).encode())


def public_url(url):
    parsed = urlsplit(https(url))
    if re.search(r'[\s\\\x00-\x1f]', url) or any(
        re.search(r'token|secret|password|signature|api.?key|auth|^key$', key, re.I)
        for key, _ in parse_qsl(parsed.query, keep_blank_values=True)
    ):
        raise ValueError('Remove credentials from the link.')
    return url


def aircraft_fields(item):
    fields = {}
    for key in ('flight', 'description'):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            fields[key] = ' '.join(value.split())[:80]
    model = item.get('model')
    if isinstance(model, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9-]{0,7}', model):
        fields['model'] = model.upper()
    emitter = item.get('emitter')
    if isinstance(emitter, str) and re.fullmatch('[A-D][0-7]', emitter):
        fields['emitter'] = emitter
    for key in ('rotorcraft', 'government', 'ground'):
        if item.get(key) is True:
            fields[key] = True
    rate = item.get('vertical_fpm')
    if type(rate) in (float, int) and -30000 <= rate <= 30000:
        fields['vertical_fpm'] = round(rate)
    method = item.get('position_source')
    if isinstance(method, str) and re.fullmatch('[a-z0-9_]{1,32}', method):
        fields['position_source'] = method
    heading = item.get('heading')
    if type(heading) is int and 0 <= heading < 360:
        fields['heading'] = heading
    altitude = item.get('altitude_ft')
    if type(altitude) is int and -2000 <= altitude <= 100000:
        fields['altitude_ft'] = altitude
    speed = item.get('speed_kt')
    if type(speed) in (int, float) and 0 <= speed <= 2500:
        fields['speed_kt'] = speed
    return fields


def vessel_fields(item):
    fields = {}
    name = item.get('vessel_name')
    if isinstance(name, str) and name.strip():
        fields['vessel_name'] = ' '.join(name.split())[:80]
    flag = item.get('flag')
    if isinstance(flag, str) and re.fullmatch('[A-Z]{2}', flag):
        fields['flag'] = flag
    heading = item.get('heading')
    if type(heading) is int and 0 <= heading < 360:
        fields['heading'] = heading
    speed = item.get('speed_kt')
    if type(speed) in (float, int) and 0 <= speed < 102.3:
        fields['speed_kt'] = speed
    return fields


def event_record(item, source, region):
    when = int(item['time'])
    key = digest(str(item['id']).encode('utf-8'))
    row = dict(id=source['id'] + '-' + key, source=source['id'], category=source['category'],
               title=str(item['title'])[:512], time=when, url=public_url(item.get('url') or source['url']),
               precision=item.get('precision', 'unlocated'), status=item.get('status', 'reported'))
    fields = TEXT
    if row['category'] == 'news' and re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}', str(item.get('origin') or '')):
        row['origin'] = str(item['origin'])
    if source['id'] == 'ripestat' and item.get('metric') == 'bgp_routing':
        for field in ('bgp_counts', 'bgp_previous'):
            counts = item.get(field)
            if isinstance(counts, list) and len(counts) == 3 and all(type(n) is int and n >= 0 for n in counts):
                row[field] = counts
    if row['category'] in TRANSPORT:
        if item.get('metric') != 'transport' or not item.get('geometry') or row['precision'] != 'point':
            raise ValueError('Supply a position report.')
        fields += DETAILS
        if row['category'] == 'aviation':
            row.update(aircraft_fields(item))
        else:
            row.update(vessel_fields(item))
    for field in fields:
        if item.get(field):
            row[field] = str(item[field])[:120]
    if item.get('image'):
        row['image'] = public_url(item['image'])
    if item.get('published'):
        row['published'] = int(item['published'])
    if item.get('value') is not None:
        if not math.isfinite(item['value']):
            raise ValueError('Check the observation value.')
        row['value'] = item['value']
    geometry = item.get('geometry')
    if geometry and row['precision'] in ('point', 'area'):
        if geometry['type'] != 'Point' or not contains(area_for(region, row['category'])['boundary'], geometry['coordinates']):
            return None
        row['geometry'] = dict(type='Point', coordinates=geometry['coordinates'])
    return row


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, source TEXT, observed INTEGER, acquired INTEGER,
            changed INTEGER, revision INTEGER, record TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS by_time ON events(observed);
        CREATE TABLE IF NOT EXISTS history (id TEXT, changed INTEGER, record TEXT);
        CREATE TABLE IF NOT EXISTS checks (
            source TEXT PRIMARY KEY, checked INTEGER, success INTEGER, due INTEGER,
            failures INTEGER, error TEXT, count INTEGER);
        CREATE TABLE IF NOT EXISTS transport_checks (
            checked INTEGER, source TEXT, scope TEXT, payload TEXT NOT NULL,
            PRIMARY KEY(checked,source,scope)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS aircraft_samples (
            source TEXT PRIMARY KEY, area TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS aircraft_comparison (
            area TEXT PRIMARY KEY, compared INTEGER, missing TEXT);
        CREATE TABLE IF NOT EXISTS aircraft_last_seen (
            craft TEXT PRIMARY KEY, area TEXT, observed INTEGER, detected INTEGER, absent INTEGER, record TEXT);
        CREATE TABLE IF NOT EXISTS aishub_counts (
            area TEXT PRIMARY KEY, sampled INTEGER, total INTEGER, military INTEGER, law_enforcement INTEGER);
        CREATE TABLE IF NOT EXISTS positions (
            category TEXT, area TEXT, craft TEXT, observed INTEGER, lon REAL, lat REAL,
            PRIMARY KEY(category, area, craft, observed)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS aircraft_altitudes (
            area TEXT, craft TEXT, observed INTEGER, altitude_ft INTEGER NOT NULL,
            PRIMARY KEY(area, craft, observed)) WITHOUT ROWID;
        CREATE TRIGGER IF NOT EXISTS remove_altitude AFTER DELETE ON positions
        WHEN OLD.category='aviation' BEGIN
            DELETE FROM aircraft_altitudes WHERE area=OLD.area AND craft=OLD.craft AND observed=OLD.observed;
        END;
        CREATE TRIGGER IF NOT EXISTS reset_altitude AFTER INSERT ON positions
        WHEN NEW.category='aviation' BEGIN
            DELETE FROM aircraft_altitudes WHERE area=NEW.area AND craft=NEW.craft AND observed=NEW.observed;
        END;
        CREATE VIEW IF NOT EXISTS track_points AS
            SELECT p.*, a.altitude_ft FROM positions p LEFT JOIN aircraft_altitudes a
            ON p.category='aviation' AND p.area=a.area AND p.craft=a.craft AND p.observed=a.observed;
        CREATE TABLE IF NOT EXISTS reviews (
            id TEXT PRIMARY KEY, revision INTEGER, status TEXT, title TEXT, reviewed INTEGER);
    """)
    return db


def ingest(db, source, region, items, now):
    count = 0
    transport = source['category'] in TRANSPORT
    present = set()
    with db:
        for item in items:
            row = event_record(item, source, region)
            if row is None or (transport and row['time'] > now):
                continue
            if transport:
                present.add(row['id'])
            body = encode(row)
            count += 1
            prev = db.execute('SELECT * FROM events WHERE id=?', (row['id'],)).fetchone()
            if prev and (prev['record'] == body or (transport and prev['observed'] > row['time'])):
                continue
            if prev and not transport:
                db.execute('INSERT INTO history VALUES(?,?,?)', (row['id'], prev['changed'], prev['record']))
            db.execute('REPLACE INTO events VALUES(?,?,?,?,?,?,?)',
                       (row['id'], source['id'], row['time'], prev['acquired'] if prev else now,
                        now, prev['revision'] + 1 if prev else 1, body))
        if source['category'] == 'aviation':
            from .comparison import record_sample
            record_sample(db, source, region, items)
        if source['id'] == 'openwaters' and source['category'] == 'maritime':
            db.execute('DELETE FROM aishub_counts')
            counts = getattr(items, 'aishub', None)
            if region.get('aishub_counts') and counts:
                area = scope(region, 'maritime')
                db.execute('INSERT INTO aishub_counts VALUES(?,?,?,?,?)', (area, *counts))
        if transport:
            from .history import record_check
            record_check(db, region, source, now, count)
            old = db.execute('SELECT id FROM events WHERE source=?', (source['id'],)).fetchall()
            absent = [(r['id'],) for r in old if r['id'] not in present]
            db.executemany('DELETE FROM events WHERE id=?', absent)
            db.executemany("DELETE FROM reviews WHERE id=? AND status!='hidden'", absent)
        db.execute('REPLACE INTO checks VALUES(?,?,?,?,0,NULL,?)',
                   (source['id'], now, now, now + source['interval'], count))
    return count


def failure(db, source, now, reason, retry=0, region=None):
    prev = check(db, source['id'])
    failures = prev.get('failures', 0) + 1
    wait = max(retry, source['interval'], min(3600, 60 * 2 ** min(failures, 6)))
    with db:
        if region and source.get('category') in TRANSPORT:
            from .history import record_check
            record_check(db, region, source, now, None)
        if source.get('category') == 'aviation':
            db.execute('DELETE FROM aircraft_comparison')
            db.execute('UPDATE aircraft_last_seen SET absent=NULL WHERE absent IS NOT NULL')
        if source['id'] == 'openwaters':
            db.execute('DELETE FROM aishub_counts')
        db.execute('REPLACE INTO checks VALUES(?,?,?,?,?,?,?)',
                   (source['id'], now, prev.get('success'), now + wait, failures, reason, prev.get('count')))


def check(db, key):
    row = db.execute('SELECT * FROM checks WHERE source=?', (key,)).fetchone()
    return dict(row) if row else {}


def review(db, key, status, title=None, now=None):
    if status not in ('verified', 'corrected', 'hidden', 'reported'):
        raise ValueError('Check the review status.')
    if status == 'corrected' and not (title or '').strip():
        raise ValueError('Supply the corrected text.')
    if status == 'hidden' and key.startswith(('last-adsbfi-', 'last-adsblol-')):
        key = key.removeprefix('last-')
    row = db.execute('SELECT revision, record FROM events WHERE id=?', (key,)).fetchone()
    if not row and status == 'hidden' and key.startswith(('adsbfi-', 'adsblol-')):
        item = db.execute('SELECT record FROM aircraft_last_seen WHERE craft=?', (key.partition('-')[2],)).fetchone()
        if item:
            row = dict(record=item['record'], revision=json.loads(item['record'])['revision'])
    if not row:
        raise ValueError('The event does not exist.')
    with db:
        if status == 'hidden':
            from .tracks import discard_positions
            discard_positions(db, json.loads(row['record']))
            if key.startswith(('adsbfi-', 'adsblol-')):
                db.execute('DELETE FROM aircraft_last_seen WHERE craft=?', (key.partition('-')[2],))
        db.execute('REPLACE INTO reviews VALUES(?,?,?,?,?)',
                   (key, row['revision'], status, title, now or int(time.time())))


def canonical(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith('utm_') and k != 'fbclid']
    return urlunsplit(('https', parts.netloc.lower(), parts.path.rstrip('/'), urlencode(query), ''))


def timeline(db, region, sources, now, *, saved=None):
    available = {}
    overdue = set()
    retained = []
    for source in sources:
        if source['category'] in TRANSPORT:
            last = check(db, source['id'])
            if saved is not None and 0 < (last.get('success') or 0) <= now and last.get('count'):
                retained.append(source['id'])
            if last.get('error') or now - (last.get('success') or 0) > 2 * source['interval'] + 120:
                if source['id'] not in retained:
                    continue
                overdue.add(source['id'])
        available[source['id']] = source
    seen = set()
    news = {}
    cutoff = now - WEEK
    clause = 'e.observed BETWEEN ? AND ?'
    values = [cutoff, now]
    if retained:
        params = ','.join('?' for _ in retained)
        clause += f' OR (e.observed < ? AND e.source IN ({params}))'
        values.extend([cutoff, *retained])
    rows = db.execute(f"""
        SELECT e.*, r.status, r.title, r.reviewed FROM events e
        LEFT JOIN reviews r ON e.id=r.id AND (r.revision=e.revision OR r.status='hidden')
        WHERE {clause} ORDER BY e.observed DESC, e.changed DESC, e.id
    """, values)
    for record in rows:
        if record['source'] not in available or record['status'] == 'hidden':
            continue
        row = json.loads(record['record'])
        source = available[record['source']]
        if source['category'] != row['category']:
            continue
        limit = source.get('max_age')
        stale = row['time'] < cutoff or record['source'] in overdue or (limit and now - row['time'] > limit)
        if stale and record['source'] not in retained:
            continue
        area = area_for(region, row['category'])
        if 'geometry' in row and not contains(area['boundary'], row['geometry']['coordinates']):
            continue
        row.update(acquired=record['acquired'], revision=record['revision'],
                   changed=max(record['changed'], record['reviewed'] or 0))
        if record['status']:
            row['status'] = record['status']
            if record['title']:
                row['title'] = record['title']
        category = row['category']
        if category in TRANSPORT and row.get('metric') != 'transport':
            continue
        if stale:
            if (category in region['layers'] and row['status'] != 'hidden'
                    and row.get('geometry') and row['precision'] == 'point'):
                saved.append(row)
            continue
        if category == 'news':
            keys = [('url', canonical(row['url'])), ('title', row['time'] // 86400,
                    ' '.join(re.findall(r'\w+', row['title'].casefold())))]
            first = next((news[k] for k in keys if k in news), None)
            if first is not None:
                copies = first.setdefault('copies', [])
                if len(copies) < 24:
                    copies.append({k: row[k] for k in ('source', 'time', 'origin', 'title') if k in row})
                else:
                    first['more_copies'] = first.get('more_copies', 0) + 1
                continue
            news.update(dict.fromkeys(keys, row))
        elif category in ('imagery', 'internet') and row['status'] == 'measured':
            bucket = 86400 if category == 'imagery' else 3600
            keys = [(row['source'], row.get('metric'), encode(row.get('geometry')), row['time'] // bucket)]
        else:
            keys = []
        if not any(k in seen for k in keys):
            seen.update(keys)
            yield row


def current_reports(db, region, sources, now, *, saved=None):
    public_region = {k: region[k] for k in ('id', 'name', 'country', 'bbox', 'center', 'timezone',
                                              'boundary', 'layers', 'languages', 'view_bbox') if k in region}
    public_region['bbox'] = map_area(region)
    for key in ('show_saved_traffic', 'compact_controls'):
        if region.get(key) is True:
            public_region[key] = True
    public_sources = []
    for source in sources:
        identifier(source['id'])
        public_url(source['url'])
        status = check(db, source['id'])
        public = {key: source[key] for key in PUBLIC_SOURCE if key in source}
        public.update({key: status.get(key) for key in ('success', 'checked', 'error', 'count')})
        public_sources.append(public)
    report = dict(version=1, region=public_region, sources=public_sources,
                  events=list(timeline(db, region, sources, now, saved=saved)))
    if region.get('compare_aircraft'):
        from .comparison import combine
        combine(db, region, report, now)
    if region.get('include_ground') and 'aviation' in region['layers']:
        report['ground'] = [dict(r, category='ground') for r in report['events'] if r.get('ground')]
    report['events'] = [r for r in report['events'] if not r.get('ground')]
    return report


def add_saved_traffic(db, region, report, saved):
    from .comparison import samples_for
    from .layers import AIR_FEEDS

    def key(row):
        category = 'aviation' if row.get('ground') else row['category']
        identity = row.get('identity', '').strip().upper()
        return category, identity if identity and identity != 'UNKNOWN' else row['id']

    present = {key(r) for field in ('events', 'ground', 'last_seen') for r in report.get(field, [])
               if r.get('metric') == 'transport'}
    samples = samples_for(db, region)
    excluded = {code for sample in samples.values() for code in sample['excluded']}
    hidden = {r[0].partition('-')[2] for r in db.execute(
        "SELECT id FROM reviews WHERE status='hidden' AND (id LIKE 'adsbfi-%' OR id LIKE 'adsblol-%')")}
    for row in saved:
        identity = key(row)
        if identity in present:
            continue
        if row['source'] in AIR_FEEDS and row['category'] == 'aviation':
            if region.get('compare_aircraft') and row['source'] not in samples:
                continue
            if row['id'].partition('-')[2] in hidden or identity[1].removeprefix('ICAO ').lower() in excluded:
                continue
        present.add(identity)
        row['stale'] = True
        if row.get('ground'):
            if 'ground' in report:
                report['ground'].append(dict(row, category='ground'))
        else:
            report['events'].append(row)
    report['events'].sort(key=lambda row: row['time'], reverse=True)


def snapshot(db, region, sources, now):
    from .tracks import mark_turns
    saved = [] if region.get('show_saved_traffic') is True else None
    report = current_reports(db, region, sources, now, saved=saved)
    mark_turns(db, region, report['events'], now)
    if region.get('airspace') and any(s['id'] == 'adsbfi' for s in sources):
        from .comparison import samples_for
        quality = samples_for(db, region).get('adsbfi', {}).get('quality')
        if quality and 0 <= now - quality['time'] < 3600:
            report['position_quality'] = quality
    if region.get('publish_last_seen') and 'aviation' in region['layers']:
        from .last_seen import markers
        report['last_seen'] = markers(db, region, report, now)
    if region.get('aishub_counts') and 'maritime' in region['layers']:
        feed = next((s for s in report['sources'] if s['id'] == 'openwaters' and s['category'] == 'maritime'), None)
        area = scope(region, 'maritime')
        counts = db.execute('SELECT * FROM aishub_counts WHERE area=?', (area,)).fetchone()
        if feed and counts and not feed['error'] and feed['success']:
            stamp = counts['sampled']
            expires = stamp + 2 * feed['interval'] + 120
            if stamp <= feed['success'] <= now < expires:
                military, law = counts['military'], counts['law_enforcement']
                report['aishub'] = dict(time=stamp, expires=expires, total=counts['total'],
                                        government=military + law, military=military, law_enforcement=law)
    if saved:
        add_saved_traffic(db, region, report, saved)
    return report
