from collections import defaultdict, namedtuple
from itertools import groupby, product
from math import asin, atan2, copysign, cos, floor, hypot, isfinite, radians, sin
from statistics import median
from contextlib import closing
from pathlib import Path
import json
import re
import sqlite3
import time
import zlib

from .flight_links import unique_fields
from .products import _read


METHOD = 'route-1'
POINT_LIMIT = 10000
DAY = 86400
RADIUS = 3440.065
GAP = 600
MIN_TIME = 180
MIN_DISTANCE = 15
MIN_DAYS = 3
MIN_OFFSET = 20
MAX_OFFSET = 180
ALIGN = cos(radians(40))
CELL = (MAX_OFFSET + 750 * GAP / 3600) / RADIUS
NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))
Leg = namedtuple('Leg', 'flight identity day points')
Match = namedtuple('Match', 'offset leg index')


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _distance(a, b):
    return RADIUS * atan2(hypot(*_cross(a, b)), _dot(a, b))


def _normal(a, b):
    v = _cross(a, b)
    length = hypot(*v)
    return tuple(x / length for x in v)


def _cell(v):
    return tuple(floor(x / CELL) for x in v)


def _number(x):
    return type(x) in (float, int) and isfinite(x)


def _observation(row, stamp, airlines):
    flight = clean(row.get('flight'))
    if (
        not re.fullmatch('[A-Z0-9]{2,8}', flight)
        or flight in ('UNKNOWN', 'NONE', 'NA', 'NULL', 'NIL')
        or row.get('ground')
    ):
        return None
    _, flight = designators(flight, airlines)
    lon, lat = row.get('lon'), row.get('lat')
    if not (_number(lon) and _number(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    speed, altitude = row.get('speed_kt'), row.get('altitude_ft')
    if (_number(speed) and not 80 <= speed <= 750) or (_number(altitude) and altitude < 3000):
        return None
    x, y = radians(lon), radians(lat)
    return flight, (stamp, lon, lat, (cos(y) * cos(x), cos(y) * sin(x), sin(y)))


def _legs(rows, now, airlines):
    aircraft = defaultdict(dict)
    for row in rows:
        t, key = row.get('time'), row.get('identity')
        if not (_number(t) and now - 33 * DAY <= t <= now and isinstance(key, str) and key):
            continue
        value = _observation(row, int(t), airlines)
        times = aircraft[key]
        times[int(t)] = value if times.get(int(t), value) == value else None
    for identity, times in sorted(aircraft.items()):
        leg = None
        course = None
        for stamp, item in sorted(times.items()):
            if not item:
                leg = None
                continue
            flight, point = item
            if leg and flight == leg.flight:
                last = leg.points[-1]
                seconds = stamp - last[0]
                if seconds < 30:
                    continue
                speed = _distance(last[3], point[3]) * 3600 / seconds
                if seconds <= GAP and 80 <= speed <= 750:
                    heading = _normal(last[3], point[3])
                    if course is None or _dot(course, heading) >= 0:
                        leg.points.append(point)
                        course = heading
                        continue
            leg = Leg(flight, identity, stamp // DAY, [point])
            course = None
            yield leg


def _enough(points):
    return (
        len(points) >= 3
        and points[-1][0] - points[0][0] >= MIN_TIME
        and _distance(points[0][3], points[-1][3]) >= MIN_DISTANCE
    )


def _index(legs):
    cells = defaultdict(list)
    for leg in legs:
        for i, (start, end) in enumerate(zip(leg.points, leg.points[1:])):
            a, b = start[3], end[3]
            n = _normal(a, b)
            after = None
            if i + 2 < len(leg.points):
                nxt = _normal(b, leg.points[i + 2][3])
                after = (nxt, _cross(nxt, b))
            cells[leg.flight, _cell(a)].append((n, _cross(n, a), _cross(n, b), after, leg, i))
    return cells


def _matches(cells, flight, position, course):
    x, y, z = _cell(position)
    nearest = {}
    for u, v, w in NEIGHBORS:
        key = (flight, (x + u, y + v, z + w))
        for normal, start, end, after, leg, i in cells.get(key, ()):
            if _dot(course, normal) < ALIGN or _dot(position, start) < -1e-10:
                continue
            side = _dot(position, normal)
            if _dot(position, end) > 1e-10:
                if not after or _dot(course, after[0]) < ALIGN or _dot(position, after[1]) >= 0:
                    continue
                offset = copysign(_distance(position, leg.points[i + 1][3]), side)
            else:
                offset = RADIUS * asin(max(-1, min(1, side)))
            last = nearest.get(leg.day)
            if abs(offset) <= MAX_OFFSET and (not last or abs(offset) < abs(last.offset)):
                nearest[leg.day] = Match(offset, leg, i)
    return nearest


def _sample(points):
    last = len(points) - 1
    step = max(1, (last + 62) // 63)
    return [list(p[:3]) for p in points[:-1:step] + points[-1:]]


def _windows(matches):
    start = 0
    days = set()
    for i, row in enumerate(matches):
        shared = {
            d
            for d in days.intersection(row)
            if row[d].leg is matches[i - 1][d].leg and row[d].index >= matches[i - 1][d].index
        }
        if len(shared) < MIN_DAYS:
            if len(days) >= MIN_DAYS:
                yield start, i, days
            start, days = i, set(row)
        else:
            days = shared
    if len(days) >= MIN_DAYS:
        yield start, len(matches), days


def _score(row, days):
    offsets = [row[d].offset for d in days]
    center = median(offsets)
    threshold = max(MIN_OFFSET, 4.5 * median(abs(x - center) for x in offsets))
    direction = 1 if center > threshold else -1 if center < -threshold else 0
    return direction, center, threshold


def _comparison(leg, points, rows, days, scores):
    support = []
    reference = []

    def error(day):
        return sum(abs(row[day].offset - score[1]) for row, score in zip(rows, scores))

    for day in sorted(days, key=lambda d: (error(d), -d)):
        first, last = rows[0][day], rows[-1][day]
        section = first.leg.points[first.index : last.index + 2]
        support.append(
            dict(identity=first.leg.identity, flight=leg.flight, start=section[0][0], end=section[-1][0])
        )
        if not reference:
            reference = _sample(section)
    return dict(
        identity=leg.identity,
        flight=leg.flight,
        start=points[0][0],
        end=points[-1][0],
        offset_nm=round(abs(median(s[1] for s in scores)), 1),
        threshold_nm=round(median(s[2] for s in scores), 1),
        reference_days=len(days),
        sample_count=len(points),
        actual=_sample(points),
        reference=reference,
        support=support,
    )


def analyze(rows, now, airlines=None):
    split = now - 3 * DAY
    legs = list(_legs(rows, now, airlines))
    recent = [
        leg._replace(points=[p for p in leg.points if p[0] >= split]) for leg in legs if leg.points[-1][0] >= split
    ]
    recent.sort(key=lambda leg: leg.points[-1][0])
    calls = {leg.flight for leg in recent}
    history = [
        leg
        for leg in legs
        if leg.points[-1][0] < split and _enough(leg.points) and (not calls or leg.flight in calls)
    ]
    result = dict(
        status='insufficient',
        reason='No usable airborne report has a callsign in the last 72 hours.',
        window_hours=72,
        baseline_days=30,
        required_days=MIN_DAYS,
        history_days=len({leg.day for leg in history}),
        reference_days=0,
        recent_points=sum(len(leg.points) for leg in recent),
        compared_points=0,
        threshold_nm=MIN_OFFSET,
        offset_nm=None,
        start=None,
        end=None,
        identity='',
        flight='',
        actual=[],
        reference=[],
        support=[],
        events=[],
        event_count=0,
        min_seconds=MIN_TIME,
        min_distance_nm=MIN_DISTANCE,
        max_gap_seconds=GAP,
        max_offset_nm=MAX_OFFSET,
    )
    if not recent:
        return result
    eligible = [leg for leg in recent if _enough(leg.points)]
    last = (eligible or recent)[-1]
    result.update(
        identity=last.identity,
        flight=last.flight,
        start=last.points[0][0],
        end=last.points[-1][0],
        actual=_sample(last.points),
    )
    if not eligible:
        result['reason'] = 'The comparison needs three positions over at least 3 minutes and 15 NM.'
        return result
    if result['history_days'] < MIN_DAYS:
        result['reason'] = 'The comparison needs tracks from at least three earlier UTC days.'
        return result
    cells = _index(history)
    best = None
    for leg in eligible:
        points = leg.points
        rows = []
        for i, point in enumerate(points):
            edge = min(i, len(points) - 2)
            course = _normal(points[edge][3], points[edge + 1][3])
            rows.append(_matches(cells, leg.flight, point[3], course))
        result['reference_days'] = max(result['reference_days'], max(map(len, rows)))
        result['compared_points'] += sum(len(row) >= MIN_DAYS for row in rows)
        for start, stop, days in _windows(rows):
            scores = [_score(r, days) for r in rows[start:stop]]
            left = start
            for sign, group in groupby(scores, key=lambda s: s[0]):
                section = list(group)
                right = left + len(section)
                if _enough(points[left:right]):
                    info = _comparison(leg, points[left:right], rows[left:right], days, section)
                    if sign:
                        result['events'].append(
                            {k: v for k, v in info.items() if k not in ('actual', 'reference', 'support')}
                        )
                    rank = (bool(sign), info['offset_nm'] if sign else 0, info['end'])
                    if not best or rank > best[0]:
                        best = rank, info
                left = right
    if not best:
        result['reason'] = 'The earlier tracks in the same direction do not overlap enough.'
        return result
    result.update(best[1])
    result['events'].sort(key=lambda event: event['start'])
    result['event_count'] = len(result['events'])
    result['events'] = result['events'][-20:]
    if result['events']:
        result.update(status='deviation', reason='The track stays away from earlier tracks. The cause is unknown.')
    else:
        result.update(status='normal', reason='The comparison found no sustained deviation.')
    return result


def clean(value):
    if not isinstance(value, str) or not re.fullmatch('[a-zA-Z0-9 -]{1,32}', value):
        return ''
    return value.upper().strip().replace(' ', '').replace('-', '')


def airline_codes(archive):
    path = Path(archive).parent / 'airlines.json'
    if not path.exists() and not path.is_symlink():
        return {}
    codes = json.loads(_read(path, 65536).decode('ascii'), object_pairs_hook=unique_fields)
    if (
        not isinstance(codes, dict)
        or any(
            not re.fullmatch('[A-Z0-9]{2}', short)
            or not isinstance(long, str)
            or not re.fullmatch('[A-Z]{3}', long)
            for short, long in codes.items()
        )
        or len(set(codes.values())) != len(codes)
    ):
        raise ValueError('Use one distinct three-letter code for each two-character code.')
    return codes


def designators(value, airlines):
    if airlines:
        head, digits = value[:2], value[2:]
        if not (head in airlines and re.fullmatch('[0-9]{1,4}', digits)):
            head, digits = next((k for k, v in airlines.items() if v == value[:3]), None), value[3:]
        if head and re.fullmatch('[0-9]{1,4}', digits) and int(digits):
            number = str(int(digits))
            return head + number, airlines[head] + number
    return value, value


def code(kind, value, airlines=None):
    key = clean(value)
    if kind == 'hex':
        key = key.removeprefix('ICAO')
        valid = re.fullmatch('[A-F0-9]{6}', key)
    elif kind == 'flight':
        valid = re.fullmatch('[A-Z0-9]{2,8}', key)
        key, _ = designators(key, airlines)
    elif kind == 'tail':
        valid = re.fullmatch('[A-Z0-9]{3,12}', key)
    else:
        raise ValueError('Select a flight, registration, or ICAO address.')
    if not valid or key in ('UNKNOWN', 'NONE', 'NA', 'NULL', 'NIL', '000000', 'FFFFFF'):
        raise ValueError('Check the identifier.')
    return key


def aliases(kind, value, airlines=None):
    if kind == 'flight':
        short, long = designators(value, airlines)
        if short != long:
            digits = short[2:]
            return sorted(
                prefix + digits.zfill(width) for prefix in (short[:2], long[:3]) for width in range(len(digits), 5)
            )
    return [value]


def matching(row, kind, terms):
    def matches(source):
        if kind == 'hex':
            return clean(source.get('identity')).removeprefix('ICAO') in terms
        return clean(source.get('flight' if kind == 'flight' else 'registration')) in terms

    raw = row.get('source_reports') or []
    if kind == 'hex' or not raw:
        return row if matches(row) else None
    match = max(
        (r for r in raw if r.get('identity') == row['identity'] and matches(r)),
        key=lambda r: r['time'],
        default=None,
    )
    if match is None and matches(row) and all(r.get('source') != row.get('source') for r in raw):
        return row
    return match


def route_row(row, kind, terms):
    match = matching(row, kind, terms)
    if not match:
        return None
    point = {
        k: match.get(k)
        for k in ('identity', 'flight', 'registration', 'time', 'ground', 'lon', 'lat', 'altitude_ft', 'speed_kt')
    }
    return point


def assessment(rows, now, limited, airlines=None):
    result = analyze(rows, now, airlines)
    result['method'] = METHOD
    result['sample_limited'] = limited
    if limited:
        result['reason'] += ' The sample does not include all reports.'
    return result


def preview(archive, kind, value, now=None):
    now = int(time.time()) if now is None else now
    if type(now) is not int or not 0 <= now <= 253402300799:
        raise ValueError('Check the comparison time.')
    file = Path(archive).absolute()
    if not file.is_file() or file.resolve() != file or file.stat().st_nlink != 1:
        raise ValueError('Check the flight archive path.')
    airlines = airline_codes(file)
    value = code(kind, value, airlines)
    terms = aliases(kind, value, airlines)
    marks = ','.join('?' for _ in terms)
    points, recent = [], []
    flagged = 0
    with closing(sqlite3.connect(file.as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('BEGIN')
        query = (
            'SELECT DISTINCT item,observed FROM lookup '
            'WHERE term IN (' + marks + ') AND observed BETWEEN ? AND ? '
            'ORDER BY observed DESC,item DESC LIMIT ?'
        )
        items = db.execute(query, (*terms, now - 33 * DAY, now, POINT_LIMIT + 1)).fetchall()
        for item, _ in items[:POINT_LIMIT]:
            raw = db.execute('SELECT body FROM reports WHERE id=?', (item,)).fetchone()
            if not raw:
                continue
            row = json.loads(zlib.decompress(raw[0]))
            point = route_row(row, kind, terms)
            if point:
                points.append(point)
                flagged += bool(row.get('anomalies'))
                if len(recent) < 12:
                    recent.append(row)
    result = assessment(points, now, len(items) > POINT_LIMIT, airlines)
    watch = dict(
        id=0,
        kind=kind,
        value=value,
        active=False,
        aliases=terms,
        created=None,
        updated=None,
        first=min((p['time'] for p in points), default=None),
        last=max((p['time'] for p in points), default=None),
        positions=len(points),
        flagged=flagged,
        versions=0,
        saved_deviations=0,
        assessed_at=now,
        status=result['status'],
        reason=result['reason'],
    )
    return dict(
        preview=True,
        watch=watch,
        analysis=result,
        recent=recent,
        warning='',
        last_match=matching(recent[0], kind, terms) if recent else None,
        last_scan=None,
        saved_assessments=[],
    )


def compare(archive, kind, value, now=None):
    return preview(archive, kind, value, now)['analysis']
