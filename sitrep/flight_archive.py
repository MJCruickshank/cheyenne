from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import time
import zlib

import common
from .flight_links import address, tail
from .regions import identifier
from .store import encode


FEEDS = {'adsbfi': 'adsb.fi', 'adsblol': 'adsb.lol'}
MAX_TIME = 253402300799
FIELDS = ('source', 'time', 'identity', 'registration', 'flight', 'operator', 'model',
          'description', 'role', 'classification', 'basis', 'altitude_ft', 'speed_kt',
          'heading', 'vertical_fpm', 'position_source', 'emitter', 'ground', 'url',
          'government', 'rotorcraft', 'status', 'id', 'registration_conflict')
SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT, observed INTEGER NOT NULL,
    fingerprint BLOB NOT NULL, body BLOB NOT NULL, UNIQUE(observed, fingerprint)
);
CREATE INDEX IF NOT EXISTS by_observed ON reports(observed, id);
CREATE TABLE IF NOT EXISTS lookup (
    term TEXT NOT NULL, observed INTEGER NOT NULL,
    item INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    PRIMARY KEY(term, observed, item)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_item ON lookup(item);
CREATE TABLE IF NOT EXISTS report_links (
    item INTEGER PRIMARY KEY REFERENCES reports(id) ON DELETE CASCADE,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS limits (
    id INTEGER PRIMARY KEY, days INTEGER NOT NULL, capped INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS storage_limit (
    id INTEGER PRIMARY KEY, bytes INTEGER NOT NULL
);
"""


def directory():
    return Path(common.STATE) / 'data' / 'flight-archive'


def check_output(output):
    target = Path(output).resolve()
    store = directory().resolve()
    if store.is_relative_to(target) or target.is_relative_to(store):
        raise ValueError('Keep the flight archive and the site in separate directories.')


def _encode(value):
    return encode(value).encode('ascii')


def _database(directory):
    folder = Path(directory)
    if folder.is_symlink():
        raise ValueError('Use a directory without a link for the flight archive.')
    file = folder / 'flights.db'
    for suffix in ('', '-journal', '-wal', '-shm'):
        path = file.with_name(file.name + suffix)
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError('Use regular files without links for the flight archive.')
    return file


def _normal(value):
    return re.sub(r'[ -]', '', value.strip().upper().removeprefix('ICAO '))


def _terms(row):
    for item in [row, *row['source_reports']]:
        for key in ('identity', 'registration', 'flight'):
            text = _normal(item.get(key) or '')
            if text != 'UNKNOWN' and re.fullmatch('[A-Z0-9]{1,32}', text):
                yield text
    for area in row['regions']:
        yield '@' + area
    if row['anomalies']:
        yield '!'
        for area in row['flag_regions']:
            yield '!@' + area


def _fields(row):
    result = {k: row[k] for k in FIELDS if k in row}
    result['lon'], result['lat'] = row['geometry']['coordinates']
    result['ground'] = bool(row.get('ground'))
    return result


def _contributions(db, rows):
    pairs = {r['identity']: r for r in rows if len(r.get('feeds', [])) > 1}
    contributions = {}
    if pairs:
        for record, changed in db.execute(
                "SELECT e.record,e.changed FROM events e WHERE e.source IN ('adsbfi','adsblol') "
                "AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.id=e.id AND r.status='hidden')"):
            raw = json.loads(record)
            row = pairs.get(raw.get('identity'))
            if (not row or raw.get('source') not in row['feeds'] or raw.get('status') == 'hidden'
                    or not 0 <= row['time'] - raw['time'] <= 120):
                continue
            contributions.setdefault(row['identity'], []).append(dict(_fields(raw), detected=changed))
    return contributions


def _observation(row, slug, stamp, paired, backfill):
    item = _fields(row)
    item.update(region=slug, regions=[slug], backfill=bool(backfill or row.get('stale')),
                feeds=[s for s in row.get('feeds', [row['source']]) if s in FEEDS],
                detected=row.get('changed'), recorded_at=stamp, source_reports=paired,
                anomalies=[], flag_regions=[])

    def flag(reason, **details):
        item['anomalies'].append(reason)
        item.setdefault('flag_events', []).append(dict(reason=reason, region=slug, flagged_at=stamp,
                                                       feeds=item['feeds'], **details))

    if not row.get('last_seen') and row.get('classification', 'unknown') == 'unknown':
        flag('Unconfirmed classification', basis=row.get('basis'))
    missing = row.get('missing_feed')
    if missing in FEEDS and row.get('compared_at'):
        item.update(missing_feed=missing, compared_at=row['compared_at'])
        flag('Missing from ' + FEEDS[missing], missing_feed=missing, compared_at=row['compared_at'])
    if row.get('circling'):
        item['loitering'] = row['circling']
        flag('Possible loitering', loitering=row['circling'])
    if row.get('track') and (item['backfill'] or row.get('circling') or row.get('absent_at')):
        item['track'] = row['track'][-120:]
        if row.get('track_altitudes_ft'):
            item['track_altitudes_ft'] = row['track_altitudes_ft'][-120:]
    if row.get('absent_at'):
        item.update(absent_at=row['absent_at'], checked_feeds=row.get('checked_feeds', []))
        flag('No later report', absent_at=row['absent_at'], checked_feeds=item['checked_feeds'])
    if len(paired) == 2:
        for field in ('registration', 'flight', 'model'):
            values = {_normal(r.get(field) or '') for r in paired} - {'', 'UNKNOWN'}
            if len(values) > 1:
                flag('Feeds disagree on ' + field, values={r['source']: r[field] for r in paired})
    if item['anomalies']:
        item['flag_regions'].append(slug)
        item['flagged_at'] = stamp
    return item


def _merge(old, item):
    for key in ('regions', 'flag_regions', 'feeds'):
        old[key] = sorted(set(old[key] + item[key]))
    existing = {r['source'] for r in old['source_reports']}
    old['source_reports'].extend(r for r in item['source_reports'] if r['source'] not in existing)
    if item.get('flag_events'):
        if old['anomalies'] and 'flag_events' not in old:
            old['legacy_flags'] = True
        events = old.setdefault('flag_events', [])
        seen = {(e['reason'], e['region'], tuple(sorted(e['feeds']))) for e in events}
        for event in item['flag_events']:
            if (event['reason'], event['region'], tuple(sorted(event['feeds']))) not in seen:
                events.append(event)
    for label in item['anomalies']:
        if label not in old['anomalies']:
            old['anomalies'].append(label)
    for field in ('loitering', 'absent_at', 'checked_feeds', 'missing_feed', 'compared_at', 'flagged_at',
                  'track', 'track_altitudes_ft'):
        if field in item:
            old.setdefault(field, item[field])
    return old


def fingerprint(item):
    key = [item['identity'], item['source'], float(item['lon']), float(item['lat']),
           _normal(item.get('registration') or ''), _normal(item.get('flight') or '')]
    return sha256(_encode(key)).digest()[:16]


def _save(db, item, changes=None, links=None):
    token = fingerprint(item)
    when = item['time']
    previous = db.execute('SELECT id,body FROM reports WHERE observed=? AND fingerprint=?',
                          (when, token)).fetchone()
    if previous:
        ident, packed = previous
        original = zlib.decompress(packed)
        item = _merge(json.loads(original), item)
        value = _encode(item)
        if value == original:
            return 0
        db.execute('UPDATE reports SET body=? WHERE id=?', (zlib.compress(value, 1), ident))
    else:
        ident = db.execute('INSERT INTO reports(observed,fingerprint,body) VALUES(?,?,?)',
                           (when, token, zlib.compress(_encode(item), 1))).lastrowid
        if links and not item['backfill'] and not item.get('registration_conflict') and item['recorded_at'] - when <= 120:
            db.execute('INSERT INTO report_links VALUES(?,?)', (ident, encode(links)))
    terms = set(_terms(item))
    db.executemany('INSERT OR IGNORE INTO lookup VALUES(?,?,?)',
                   ((term, when, ident) for term in terms))
    if changes:
        for term in terms.intersection(changes):
            changes[term].append((ident, item))
    return int(previous is None)


def _trim(db, cutoff, pages, reserve):
    while True:
        used = db.execute('PRAGMA page_count').fetchone()[0] - db.execute('PRAGMA freelist_count').fetchone()[0]
        over = used + reserve > pages
        with db:
            if over:
                db.execute('UPDATE limits SET capped=1 WHERE id=1')
            removed = db.execute('DELETE FROM reports WHERE id IN (SELECT id FROM reports '
                                 'WHERE observed<? ORDER BY observed,id LIMIT 1024)',
                                 (MAX_TIME if over else cutoff,)).rowcount
        if not removed or (not over and removed < 1024):
            return


def record(directory, db, slug, data, stamp, *, backfill=False, days=180, max_bytes=2147483648):
    identifier(slug)
    if (type(days) is not int or not 1 <= days <= 3650 or type(max_bytes) is not int
            or max_bytes < 4 * 1024 * 1024 or type(stamp) is not int or not 0 <= stamp <= MAX_TIME):
        raise ValueError('Check the archive settings.')
    folder = Path(directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = _database(folder)
    cutoff = stamp - days * 86400
    rows = [r for key in ('events', 'ground', 'last_seen') for r in data.get(key, [])
            if r.get('source') in FEEDS and r.get('metric') == 'transport'
            and r.get('category') in ('aviation', 'ground', 'lastSeen') and r.get('status') != 'hidden'
            and re.fullmatch('ICAO [A-F0-9]{6}', r.get('identity', ''))
            and type(r.get('time')) is int and max(cutoff, 0) <= r['time'] <= stamp
            and r.get('geometry', {}).get('type') == 'Point']
    paired = _contributions(db, rows)
    watches = changes = None
    if (folder / 'watches' / 'preserved.db').exists():
        from .flight_watch import WatchStore
        watches = WatchStore.for_archive(folder)
        changes = watches.pending()
    added = 0
    if not file.exists():
        file.touch(mode=0o600, exist_ok=False)
    file.chmod(0o600)
    with closing(sqlite3.connect(file, timeout=3)) as store:
        store.execute('PRAGMA trusted_schema=OFF')
        store.execute('PRAGMA foreign_keys=ON')
        store.execute('PRAGMA secure_delete=FAST')
        store.executescript(SCHEMA)
        page = store.execute('PRAGMA page_size').fetchone()[0]
        pages = int(max_bytes // page)
        store.execute('PRAGMA max_page_count=' + str(pages))
        with store:
            store.execute('INSERT INTO limits VALUES(1,?,0) ON CONFLICT(id) DO UPDATE SET days=excluded.days',
                          (days,))
            store.execute('INSERT OR REPLACE INTO storage_limit VALUES(1,?)', (pages * page,))
        for start in range(0, max(1, len(rows)), 256):
            group = rows[start:start + 256]
            _trim(store, cutoff, pages, min(pages // 3, 32 + 2 * len(group)))
            with store:
                for row in group:
                    item = _observation(row, slug, stamp, paired.get(row['identity'], []), backfill)
                    added += _save(store, item, changes, row.get('flight_links'))
    if watches:
        watches.scan(stamp, changes=changes)
    return added


def search(directory, term='', *, start=0, end=None, anomalies=False, region='', limit=200, before=None):
    if end is None:
        end = int(time.time())
    if (any(type(n) is not int for n in (start, end, limit)) or not 0 <= start <= end <= MAX_TIME
            or not 1 <= limit <= 1000 or not isinstance(term, str) or not isinstance(region, str)
            or type(anomalies) is not bool):
        raise ValueError('Check the search parameters.')
    if region:
        identifier(region)
    if term and (not re.fullmatch('[a-zA-Z0-9 -]{1,48}', term) or not 1 <= len(_normal(term)) <= 32):
        raise ValueError('Check the registration, ICAO code, or callsign.')
    cursor = (MAX_TIME + 1, 0)
    if before is not None:
        if not isinstance(before, str) or not re.fullmatch('[0-9]{1,12}-[0-9]{1,18}', before):
            raise ValueError('Check the page cursor.')
        cursor = tuple(map(int, before.split('-')))
    tag = ('!' if anomalies else '') + ('@' + region if region else '')
    alias = _normal(term) or tag
    table = 'lookup s CROSS JOIN reports r ON r.id=s.item' if alias else 'reports s'
    item, body = ('s.item', 'r.body') if alias else ('s.id', 's.body')
    clauses = ['s.observed BETWEEN ? AND ?', f'(s.observed,{item}) < (?,?)']
    params = [start, end, *cursor]
    if alias:
        clauses.append('s.term=?')
        params.append(alias)
    if tag and term:
        clauses.append('EXISTS (SELECT 1 FROM lookup t WHERE t.term=? AND t.observed=s.observed AND t.item=s.item)')
        params.append(tag)
    sql = f"SELECT s.observed,{item},{body} FROM {table} WHERE {' AND '.join(clauses)} "
    sql += f'ORDER BY s.observed DESC,{item} DESC LIMIT ?'
    uri = _database(directory).absolute().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as reader:
        reader.execute('PRAGMA query_only=ON')
        reader.execute('PRAGMA trusted_schema=OFF')
        reader.execute('PRAGMA temp_store=MEMORY')
        deadline = time.monotonic() + 1.5
        reader.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
        reader.execute('BEGIN')
        days, capped = reader.execute('SELECT days,capped FROM limits WHERE id=1').fetchone()
        limit_bytes = None
        if reader.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='storage_limit'").fetchone():
            limit_bytes = reader.execute('SELECT max(bytes) FROM storage_limit').fetchone()[0]
        first = reader.execute('SELECT min(observed) FROM reports').fetchone()[0]
        last = reader.execute('SELECT max(observed) FROM reports').fetchone()[0]
        rows = reader.execute(sql, [*params, limit + 1]).fetchall()
    next_page = '%d-%d' % rows[limit - 1][:2] if len(rows) > limit else None
    return dict(start=start, end=end, records=[json.loads(zlib.decompress(row[2])) for row in rows[:limit]],
                next=next_page, retention_days=days, first=first, last=last,
                max_bytes=limit_bytes, capped=bool(capped), partial=True)


def case_export(directory, term, *, start, end, region=''):
    if not term or start is None or end is None:
        raise ValueError('Specify one registration or ICAO address and both times.')
    page = search(directory, term, start=start, end=end, region=region, limit=1000)
    if page['next']:
        raise ValueError('More than 1000 reports match. Use a shorter time range.')
    query = term.strip().upper()
    key = tail(query)
    requested_address = address(query.removeprefix('ICAO ').strip())
    explicit = query.startswith('ICAO ')
    records, reports = [], []
    identities, registrations = set(), set()
    for row in page['records']:
        identity = row['identity']
        code = address(identity.removeprefix('ICAO '))
        if not code:
            continue
        by_address = code == requested_address
        sources = row['source_reports'] if len(row['feeds']) > 1 else [row]
        matched = [item for item in sources if item['identity'] == identity and item['source'] in row['feeds']
                   and start <= item['time'] <= end
                   and (by_address or (key and not explicit and tail(item.get('registration')) == key))]
        if not matched:
            continue
        if row.get('registration_conflict') or 'Feeds disagree on registration' in row['anomalies']:
            raise ValueError('The sources give different registrations. Check the reports.')
        identities.add(identity)
        registrations.update(tail(item.get('registration')) for item in [row, *sources])
        records.append(row)
        reports.extend(matched)
    registrations.discard(None)
    if not reports:
        raise ValueError('No source reports this registration or ICAO address in the selected period.')
    if len(identities) != 1 or len(registrations) > 1:
        raise ValueError('Several aircraft identifiers match. Use one address and a shorter time range.')
    identity = identities.pop()
    registration = next((item['registration'].strip().upper() for item in reports
                         if tail(item.get('registration'))), None)
    evidence = dict(format='cheyenne-flight-log-1', exported_at=int(time.time()), time_unit='Unix seconds in UTC',
                    identity=identity, registration=registration, start=start, end=end, region=region,
                    sources={key: FEEDS[key] for row in records for key in row['feeds']},
                    archive={k: page[k] for k in ('first', 'last', 'retention_days', 'max_bytes', 'capped')},
                    partial=True, record_count=len(records), records=records,
                    note='Coverage can have gaps. Reports can combine sources. Flags do not prove a violation.')
    return dict(evidence=evidence, sha256=sha256(_encode(evidence)).hexdigest())
