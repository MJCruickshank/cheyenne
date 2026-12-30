from datetime import datetime, timezone
import json
from pathlib import Path
import re
from threading import Lock

import common
from .collector import write_file
from .history import visibility
from .products import _read
from .regions import contains, identifier, point
from .store import WEEK, digest, encode
from .trends import CLEAR_LIGHTS


LOCK = Lock()
PORTS = ('anchorage', 'berth')
KINDS = ('aviation', 'maritime', 'both') + PORTS
EVENTS = ('entry', 'exit', 'dwell')
GAP = {'aviation': 300, 'maritime': 900}


def _path(slug):
    folder = Path(common.STATE).absolute() / 'data' / 'region-rules'
    if folder.resolve() != folder:
        raise ValueError('Keep area rules in a directory without links.')
    return folder / (identifier(slug) + '.json')


def _line(a, b, p):
    return (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])


def _touch(a, b, p):
    return (abs(_line(a, b, p)) < 1e-12
            and all(min(x, y) <= z <= max(x, y) for x, y, z in zip(a, b, p)))


def _rule(row):
    if not isinstance(row, dict) or set(row) != {'name', 'points', 'kind', 'dwell', 'events'}:
        raise ValueError('Check the area fields.')
    name, events = row['name'], row['events']
    if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}', name)
            or name != name.strip() or row['kind'] not in KINDS or type(row['dwell']) is not int
            or not 1 <= row['dwell'] <= 1440 or not isinstance(events, list) or not 1 <= len(events) <= 3
            or any(v not in EVENTS for v in events) or len(events) != len(set(events))):
        raise ValueError('Check the name, craft type, minutes, and alerts.')
    points = row['points']
    if not isinstance(points, list) or not 3 <= len(points) <= 65:
        raise ValueError('Use 3 to 64 points.')
    for pair in points:
        if not isinstance(pair, list) or len(pair) != 2 or any(type(v) not in (int, float) or abs(v) > 180 for v in pair):
            raise ValueError('Check each point.')
        point(pair)
    if points[0] == points[-1]:
        points = points[:-1]
    xs = [p[0] for p in points]
    if (not 3 <= len(points) <= 64 or len(set(map(tuple, points))) != len(points)
            or max(xs) - min(xs) >= 180):
        raise ValueError('Use distinct points on one side of the date line.')
    edges = list(zip(points, points[1:] + points[:1]))
    for i, (a, b) in enumerate(edges):
        if abs(_line(a, b, points[i-1])) < 1e-12:
            raise ValueError('Remove points on the same line.')
        for c, d in edges[i+2:]:
            if a == d:
                continue
            if (_line(a, b, c) * _line(a, b, d) <= 0 and _line(c, d, a) * _line(c, d, b) <= 0
                    and all(max(min(x, y), min(u, v)) <= min(max(x, y), max(u, v))
                            for x, y, u, v in zip(a, b, c, d))):
                raise ValueError('Use a polygon without crossings.')
    return dict(row, points=points)


def rules(slug):
    try:
        rows = json.loads(_read(_path(slug), 65536))
    except FileNotFoundError:
        rows = []
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError('Use up to 12 areas.')
    result = [_rule(row) for row in rows]
    if len(set(r['name'] for r in result)) != len(rows):
        raise ValueError('Use a different name for each area.')
    return {'rules': result}


def change(slug, request):
    if not isinstance(request, dict):
        raise ValueError('Check the area request.')
    with LOCK:
        areas = rules(slug)['rules']
        keep = [r for r in areas if r['name'] != request.get('name')]
        if request.get('action') == 'save':
            keep.append(_rule({k: v for k, v in request.items() if k != 'action'}))
        elif request.get('action') != 'remove' or set(request) != {'action', 'name'} or len(keep) == len(areas):
            raise ValueError('Select an existing area.')
        raw = encode(keep).encode('ascii')
        if len(keep) > 12 or len(raw) > 65536:
            raise ValueError('Reduce the number or size of the areas.')
        write_file(_path(slug), raw)
        return {'rules': keep}


def _advance(state, inside, report, rule):
    prev = state.get('last')
    if prev and report['time'] <= prev['time']:
        return
    state['last'] = report
    if inside != state.get('side'):
        state.update(side=inside, first=report, before=prev, dwell=False)
        return
    stable = state.get('stable')
    state['stable'] = inside
    if stable is not None and stable != inside:
        return 'entry' if inside else 'exit'
    if inside and not state['dwell'] and report['time'] - state['first']['time'] >= rule['dwell'] * 60:
        state['dwell'] = True
        return 'dwell'


def _visit(state, rule, row, event, calls):
    if event == 'exit' and 'visit' in state:
        calls.append(dict(state.pop('visit'), status='Exit observed', checked=state['first']['time']))
    if not state['side'] or not state.get('stable'):
        return
    if 'visit' not in state:
        state['visit'] = dict(name=rule['name'], kind=rule['kind'], identity=row['identity'],
                              start=state['first'], entry=event == 'entry')
    state['visit']['end'] = state['last']


def _areas(db, region, data, now, result):
    slug = region['id']
    db.execute('CREATE TABLE IF NOT EXISTS area_state (region TEXT, rule TEXT, stamp INTEGER, body TEXT, '
               'PRIMARY KEY(region, rule))')
    saved = dict(db.execute('SELECT rule,body FROM area_state WHERE region=? AND stamp BETWEEN ? AND ?',
                            (slug, now - WEEK, now)))
    db.execute('DELETE FROM area_state WHERE region=?', (slug,))
    configured = rules(slug)['rules']
    if not configured:
        return
    sources = data.get('sources', [])
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reviews'").fetchone():
        policy = visibility(db, region, sources, data)
    else:
        policy = digest(encode([region, sorted(s['id'] for s in sources)]).encode())
    samples = {}
    failed = {s['id'] for s in sources if s.get('error')}
    for row in data['events']:
        kind, identity = row.get('category'), row.get('identity')
        if (kind not in GAP or row.get('metric') != 'transport' or not identity or identity.strip().lower() in ('', 'unknown')
                or row.get('stale') or row.get('last_seen') or row.get('status') == 'hidden'
                or row['source'] in failed or not 0 <= now - row['time'] <= GAP[kind]):
            continue
        key = kind + '/' + identity.strip().upper()
        if row.get('geometry', {}).get('type') == 'Point':
            samples[key] = row if key not in samples else None
    alerts, visits = [], []
    for rule in configured:
        key = digest(encode([policy, rule]).encode('ascii'))
        record = json.loads(saved.get(key, '{}'))
        previous = record.get('tracks', {})
        tracks = {}
        port = rule['kind'] in PORTS
        kind = 'maritime' if port else rule['kind']
        calls = [c for c in record.get('calls', []) if now - WEEK <= c['end']['time'] <= now]
        log = [e for e in record.get('log', []) if now - WEEK <= e['time'] <= now]
        ring = rule['points'] + rule['points'][:1]
        shape = dict(type='Polygon', coordinates=[ring])
        lon, lat = zip(*ring)
        left, right, bottom, top = min(lon), max(lon), min(lat), max(lat)
        for craft, row in samples.items():
            if not row or kind not in ('both', row['category']):
                continue
            state = previous.get(craft, {})
            xy = row['geometry']['coordinates']
            near = left <= xy[0] <= right and bottom <= xy[1] <= top
            if near and any(_touch(a, b, xy) for a, b in zip(ring, ring[1:])):
                continue
            report = dict(time=row['time'], source=row['source'], point=xy)
            if report['time'] - state.get('last', report)['time'] > GAP[row['category']]:
                state = {}
            event = _advance(state, near and contains(shape, xy), report, rule)
            if port:
                _visit(state, rule, row, event, calls)
            if event in rule['events']:
                start = state['first'] if event == 'dwell' else state['before']
                log.append(dict(name=rule['name'], identity=row['identity'], event=event,
                                time=report['time'], start=start, end=report))
            tracks[craft] = state
        if port:
            for craft, prev in previous.items():
                if 'visit' in prev and prev is not tracks.get(craft):
                    calls.append(dict(prev['visit'], status='AIS gap', checked=now))
            calls = sorted(calls, key=lambda c: c['end']['time'])[-48:]
            visits.extend(calls)
            visits.extend(dict(s['visit'], status='In area') for s in tracks.values() if 'visit' in s)
        log = sorted(log, key=lambda a: a['time'])[-48:]
        alerts.extend(log)
        db.execute('INSERT INTO area_state VALUES(?,?,?,?)', (slug, key, now, encode(dict(tracks=tracks, log=log, calls=calls))))
    if any(r['kind'] in PORTS for r in configured):
        result['calls'] = sorted(visits, key=lambda c: -c['end']['time'])[:48]
    result['alerts'] = sorted(alerts, key=lambda a: -a['time'])[:48]
    result['areas'] = [r['name'] for r in configured]


def _revisions(db, slug, airspace, now, result):
    db.execute('CREATE TABLE IF NOT EXISTS notice_state (region TEXT PRIMARY KEY, body TEXT)')
    row = db.execute('SELECT body FROM notice_state WHERE region=?', (slug,)).fetchone()
    old = json.loads(row[0]) if row else {}
    versions = {k: v for k, v in old.get('versions', {}).items() if now - WEEK <= v['time'] <= now}
    revisions = [r for r in old.get('log', []) if now - WEEK <= r['time'] <= now]
    checked = {s['id']: s['success'] for s in airspace.get('sources', [])
               if not s.get('error') and s.get('success') and now - WEEK <= s['success'] <= now}
    fields = ('starts', 'ends', 'permanent', 'altitude', 'exceptions', 'whole_fir', 'title', 'summary')
    for notice in airspace.get('notices', [])[:512]:
        source, number = notice.get('source'), notice.get('number')
        if (source not in checked or not number or notice['kind'] not in ('notam', 'tfr')
                or notice.get('status') == 'unknown'):
            continue
        key = source + '/' + number
        previous = versions.get(key)
        stamp = checked[source]
        if previous and stamp <= previous['time']:
            continue
        cancelled = notice.get('status') == 'cancelled'
        values = {k: notice[k] for k in fields if k in notice}
        windows = notice.get('windows', [])
        if len(windows) > 1:
            values['windows'] = [[w['starts'], w['ends']] for w in windows[:24]]
        if cancelled and previous:
            values = {**previous['values'], **values}
        values['cancelled'] = cancelled
        if previous:
            before = previous['values']
            changes = [[k, before.get(k), values.get(k)] for k in sorted(set(before) | set(values))
                       if before.get(k) != values.get(k)]
            if changes:
                revisions.append(dict(number=number, source=source, time=stamp,
                                      earlier=previous['time'], changes=changes))
        versions[key] = dict(time=stamp, values=values)
    versions = dict(sorted(versions.items(), key=lambda pair: pair[1]['time'])[-512:])
    result['revisions'] = sorted(revisions, key=lambda r: -r['time'])[:32]
    db.execute('INSERT OR REPLACE INTO notice_state VALUES(?,?)',
               (slug, encode(dict(versions=versions, log=result['revisions']))))


def _news(data, result):
    groups = {}
    unknown = omitted = 0
    for row in data['events']:
        if row.get('category') != 'news' or row.get('status') == 'hidden':
            continue
        omitted += row.get('more_copies', 0)
        for report in [row, *row.get('copies', [])]:
            origin = report.get('origin')
            if not origin:
                unknown += 1
                continue
            group = groups.setdefault(origin, dict(origin=origin, count=0, items=[]))
            group['count'] += 1
            if len(group['items']) < 5:
                group['items'].append(dict(source=report['source'], time=report['time'], title=report['title'][:140]))
    if groups or unknown:
        ordered = sorted(groups.values(), key=lambda g: -g['count'])
        result['news'] = dict(groups=ordered[:24], origins=len(groups), unknown=unknown,
                              reports=sum(g['count'] for g in ordered) + unknown + omitted, omitted=omitted)


def _outages(data, now, result):
    def day(stamp):
        return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()

    dates = {day(now - i * 86400): {} for i in range(7)}
    for row in data['events']:
        category = row.get('category')
        if category not in ('internet', 'power') or row.get('status') == 'hidden' or row['time'] > now:
            continue
        date = day(row['time'])
        if date not in dates:
            continue
        metric = row.get('metric')
        if category == 'power':
            key = 'Power'
        elif metric in ('bgp_routing', 'bgp_change'):
            key = 'BGP changes' if metric == 'bgp_change' else 'BGP'
        else:
            key = 'Reachability' if metric == 'reachability_change' else 'Internet'
        record = dict(title=row['title'][:240], source=row['source'])
        if row.get('time_precision') not in ('day', 'date'):
            record['time'] = row['time']
        if row.get('value') is not None:
            record['value'] = str(row['value']) + ' ' + row.get('unit', '')
        dates[date].setdefault(key, []).append(record)
    for series in data.get('trends', []):
        if series.get('kind') != 'lights':
            continue
        for row in series['rows']:
            if row[0] not in dates:
                continue
            if series.get('columns') != CLEAR_LIGHTS:
                label = 'No cloud mask. See Satellite graphs.'
            elif min(float(row[2]), float(row[4])) < 80:
                label = 'Insufficient coverage / ' + row[2] + '% with data / ' + row[4] + '% cloud free'
            else:
                label = row[1] + ' nW/cm2/sr / ' + row[4] + '% cloud free / ' + row[2] + '% with data'
            dates[row[0]].setdefault('Night lights', []).append(dict(source=series.get('center') or 'Local CSV', title=label))
    if not any(dates.values()):
        return
    days = []
    for date, channels in dates.items():
        rows = []
        for label, items in channels.items():
            items.sort(key=lambda i: -i.get('time', 0))
            rows.append(dict(label=label, samples=items[:3], count=len(items)))
        days.append(dict(date=date, rows=rows))
    result['outages'] = days


def update(db, region, data, now):
    slug = identifier(region['id'])
    result = {}
    data.pop('analysis', None)
    with db:
        _areas(db, region, data, now, result)
        if data.get('airspace'):
            _revisions(db, slug, data['airspace'], now, result)
    _news(data, result)
    _outages(data, now, result)
    if result:
        data['analysis'] = result
