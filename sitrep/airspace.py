import hashlib
import html
import json
import math
from pathlib import Path
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.request import HTTPSHandler, Request, build_opener

import common
from .collector import SecureRedirect, write_file
from .feeds import FAA, _faa, _link
from .products import _read
from .regions import identifier, rings

TFR = 'https://tfr.faa.gov/'
LIST = TFR + 'tfrapi/getTfrList'
SHAPES = (TFR + 'geoserver/TFR/ows?service=WFS&version=1.1.0&request=GetFeature'
          '&typeName=TFR:V_TFR_LOC&maxFeatures=300&outputFormat=application/json&srsname=EPSG:3857')
ROUTES = 'https://www.fly.faa.gov/current_reroutes/index'
DETAIL = TFR + 'tfrapi/getWebText?notamId='
SIZE = 4 * 1024 * 1024
DATE = r'[A-Za-z]+ \d{1,2}, \d{4}'
TIME = DATE + r' at \d{4} UTC'
NUMBER = r'[0-9]/[0-9]{4}'
FIR_FILE = '[A-Z][A-Z][A-Z][A-Z].geojson'
FIR_CODE = re.compile(r'\bFLIGHT INFORMATION REGION \(([A-Z]{4})\)')
KICZ = re.compile(r'\bKICZ\s+(?:NOTAM\s+)?(A[0-9]{4}/[0-9]{2})\b')
PROHIBITION = 'PROHIBITION AGAINST CERTAIN FLIGHTS'


def text(body):
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', body)).split())


def epoch(value, pattern):
    return int(datetime.strptime(value, pattern).replace(tzinfo=timezone.utc).timestamp())


def date_time(value):
    return epoch(value, '%B %d, %Y at %H%M UTC')


def status(row, now):
    if row.get('status') == 'cancelled':
        return 'cancelled'
    periods = row.get('windows') or [row]
    if any(w.get('starts') is None or
           (w.get('ends') is None and not w.get('permanent')) or
           (w.get('ends') is not None and w['ends'] <= w['starts']) for w in periods):
        return 'unknown'
    if any(w['starts'] <= now and (w.get('permanent') or now < w['ends']) for w in periods):
        return 'active'
    return 'scheduled' if any(now < w['starts'] for w in periods) else 'expired'


def schedule(body):
    start = re.search(r'Beginning Date and Time\s*:\s*(' + TIME + '|' + DATE + r' UTC|Effective Immediately)', body)
    end = re.search(r'Ending Date and Time\s*:\s*(' + TIME + '|' + DATE + r' UTC|Permanent)', body)
    if not start or not end:
        return {}
    first, last = start[1], end[1]
    if first == 'Effective Immediately':
        issue = re.search(r'Issue Date\s*:\s*(' + TIME + ')', body)
        if not issue:
            return {}
        first = issue[1]
    sections = re.findall(r'Effective Date\(s\):\s*(.*?)(?=In Local|ENDSECTION|Airspace Definition:|Operating Restrictions|$)', body)
    windows = set()
    for part in sections:
        if 'Daily starting' in part:
            daily = re.fullmatch(r'In UTC: (\d{4}) to (\d{4}) UTC Daily starting (\w+ \d+) and ending (\w+ \d+)\.?', part.strip())
            if not daily:
                return {}
            day = datetime.strptime(first, '%B %d, %Y UTC')
            stop = datetime.strptime(last, '%B %d, %Y UTC')
            if (day.strftime('%m-%d') != datetime.strptime(daily[3] + ' 2000', '%B %d %Y').strftime('%m-%d') or
                    stop.strftime('%m-%d') != datetime.strptime(daily[4] + ' 2000', '%B %d %Y').strftime('%m-%d')):
                return {}
            if not 0 <= (stop - day).days <= 90:
                return {}
            begin = datetime.strptime(daily[1], '%H%M')
            finish = datetime.strptime(daily[2], '%H%M')
            while day <= stop:
                a = day.replace(hour=begin.hour, minute=begin.minute, tzinfo=timezone.utc)
                b = day.replace(hour=finish.hour, minute=finish.minute, tzinfo=timezone.utc)
                if b <= a:
                    b += timedelta(days=1)
                if b.date() <= stop.date():
                    windows.add((int(a.timestamp()), int(b.timestamp())))
                day += timedelta(days=1)
        else:
            periods = re.findall(r'From (' + TIME + r')(?: \([^)]*\))? To (' + TIME + ')', part)
            if not periods or len(periods) != part.count('From '):
                return {}
            windows.update((date_time(a), date_time(b)) for a, b in periods)
    if not sections and 'Effective Date' not in body and ' at ' in first:
        if last == 'Permanent':
            return dict(starts=date_time(first), ends=None, permanent=True)
        if ' at ' in last:
            windows.add((date_time(first), date_time(last)))
    if not windows or any(a >= b for a, b in windows):
        return {}
    return dict(starts=min(a for a, b in windows), ends=max(b for a, b in windows),
                windows=[dict(starts=a, ends=b) for a, b in sorted(windows)])


def decode_shapes(payload):
    data = json.loads(payload)
    features = data['features']
    if data['type'] != 'FeatureCollection' or not features or len(features) >= 300:
        raise ValueError('Check the FAA map response.')
    if any(data.get(field, len(features)) != len(features)
           for field in ('totalFeatures', 'numberMatched', 'numberReturned')):
        raise ValueError('The FAA map is incomplete.')
    if 'crs' in data:
        crs = data['crs']
        props = crs.get('properties') if isinstance(crs, dict) else None
        if not isinstance(props, dict) or props.get('name') not in ('EPSG:3857', 'urn:ogc:def:crs:EPSG::3857'):
            raise ValueError('Check the FAA map coordinate system.')
    result = {}
    for item in features:
        key = item['properties']['NOTAM_KEY'].split('-')[0]
        if not re.fullmatch(NUMBER, key):
            raise ValueError('Check the FAA map number.')
        geo = item.get('geometry')
        if not geo or geo.get('type') not in ('Polygon', 'MultiPolygon'):
            continue
        parts = geo['coordinates'] if geo['type'] == 'MultiPolygon' else [geo['coordinates']]
        for part in parts:
            polygon = []
            for ring in part:
                points = []
                for x, y in ring:
                    if not (abs(x) <= 20037509 and abs(y) <= 20037509):
                        raise ValueError('Invalid map coordinate.')
                    lon = math.degrees(x / 6378137)
                    lat = math.degrees(math.atan(math.sinh(y / 6378137)))
                    points.append([round(lon, 6), round(lat, 6)])
                if len(points) < 4 or points[0] != points[-1]:
                    raise ValueError('Invalid FAA boundary.')
                polygon.append(points)
            if polygon:
                result.setdefault(key, []).append(polygon)
    return result


def _terms(body, number):
    fields = {}
    if re.search(r'\b' + re.escape(number) + r'\s+(?:IS\s+)?(?:CANCELLED|CANCELED|CNL)\b', body, re.I):
        fields['status'] = 'cancelled'
    match = re.search(r'\b(?:EXCEPT(?:IONS?)?|EXEMPTIONS?)\b.{0,320}', body, re.I)
    if match:
        fields['exceptions'] = match[0].partition(' ENDSECTION')[0]
    return fields


def detail(item, polygons, fetch):
    number = item['notam_id']
    row = dict(id='fdc-' + number.replace('/', '-'), number='FDC ' + number, kind='tfr',
               url=TFR + 'tfr3/?page=detail_' + number.replace('/', '_'), source='faa-tfr',
               title=item['description'][:240], routine=item['type'] == 'VIP')
    if polygons:
        row['geometry'] = dict(type='MultiPolygon', coordinates=polygons)
    doc = json.loads(fetch(DETAIL + number))[0]
    body = text(doc['text'])
    if doc['notam_id'] != number or not re.search(r'FDC\s+' + number + r'\b', body):
        raise ValueError('Check the FAA notice number.')
    reason = re.search(r'Reason for NOTAM\s*:\s*(.*?) Type\s*:', body)
    row['summary'] = reason[1][:260] if reason else item['type']
    heights = re.findall(r'Altitude:\s*(.{1,190}?)(?= Effective Date| ENDSECTION| Airspace Definition| Area [A-Z] )', body)
    row['altitude'] = ' / '.join(dict.fromkeys(heights))[:350]
    row.update(schedule(body))
    row.update(_terms(body, row['number']))
    return row


def restrictions(config, fetch):
    rows = json.loads(fetch(LIST))
    if not isinstance(rows, list) or not rows or len(rows) > 400:
        raise ValueError('Check the FAA list.')
    shapes = decode_shapes(fetch(SHAPES))
    selected = {}
    for item in rows:
        number = item['notam_id']
        if not re.fullmatch(NUMBER, number):
            raise ValueError('Invalid notice number.')
        if item['state'] in config['states']:
            selected[number] = item
    if len(selected) > 50:
        raise ValueError('Select fewer states.')
    output = []
    for key, item in selected.items():
        try:
            row = detail(item, shapes.get(key), fetch)
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            row = dict(id='fdc-' + key.replace('/', '-'), number='FDC ' + key, kind='tfr',
                       url=TFR + 'tfr3/?page=detail_' + key.replace('/', '_'), source='faa-tfr',
                       title=item['description'][:240], summary='Check the original notice for effective times.')
        output.append(row)
    return output


def pdf_text(body):
    if not body.startswith(b'%PDF-'):
        return ''
    try:
        result = subprocess.run(['pdftotext', '-f', '1', '-l', '3', '-layout', '-', '-'],
                                input=body, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=6, check=True, env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
    except (OSError, subprocess.SubprocessError):
        return ''
    return ' '.join(result.stdout[:100000].decode('utf-8', 'replace').split())


PDF = re.compile(re.escape(FAA.rsplit('/', 1)[0]) + r'/(?:us_restrictions/(?:doc/)?|media/)[A-Za-z0-9_-]+[.]pdf', re.I)


def security_period(doc, number):
    if not re.search(r'\bKICZ\s+(?:NOTAM\s+)?' + re.escape(number) + r'\b', doc):
        return {}
    terms = _terms(doc, 'KICZ ' + number)
    stamp = r'\d{1,2} [A-Z]{3} \d\d:?\d\d (?:UTC )?\d{4}'
    match = re.search(r'(SFC|FL ?\d+)\s*[-\u2013\u2014]\s*(UNL|FL ?\d+)[:;,]? (' + stamp + ') UNTIL (' + stamp + '|PERM)' + r'(?=[. ]|$)', doc)
    if not match:
        return terms

    def parse(value):
        return epoch(value.replace(':', '').replace(' UTC ', ' '), '%d %b %H%M %Y')

    permanent = match[4] == 'PERM'
    result = dict(altitude=match[1] + ' - ' + match[2], starts=parse(match[3]),
                  ends=None if permanent else parse(match[4]), permanent=permanent,
                  summary='Check the FAA notice for applicability and exceptions.')
    scope = re.search(r'ARE PROHIBITED FROM OPERATING AT ALL ALTITUDES IN THE '
                      r'[A-Z -]{2,60} FLIGHT INFORMATION REGION \(([A-Z]{4})\) DUE TO ', doc)
    if (scope and match.group(1, 2) == ('SFC', 'UNL') and PROHIBITION in doc
            and set(KICZ.findall(doc)) == {number} and set(FIR_CODE.findall(doc)) == {scope[1]}):
        result['whole_fir'] = scope[1]
    return dict(result, **terms)


def security(region, fetch):
    rows = []
    body = fetch(FAA)
    sections = settings(region)['sections'] or [region['country']]
    items = {}
    for section in sections:
        links = _faa({'country': section}, body)
        if not links:
            raise ValueError('Check the FAA section code.')
        for item in links:
            items[item['id']] = item
    for item in items.values():
        link, title = item['url'], item['title'].removeprefix('FAA index. ')
        row = dict(id='index-' + item['id'], title=title, kind='index', url=link, source='faa-index')
        heading = title.upper()
        number = KICZ.search(heading)
        if number:
            row.update(number='KICZ ' + number[1], kind='notam')
            codes = set(FIR_CODE.findall(heading))
            if len(codes) == 1:
                row['fir'] = codes.pop()
        if number and PDF.fullmatch(link):
            try:
                doc = pdf_text(fetch(link)).upper()
            except (OSError, ValueError):
                doc = ''
            row.update(security_period(doc, number[1]))
            if (row.get('whole_fir') != row.get('fir') or PROHIBITION not in heading
                    or len(set(KICZ.findall(heading))) != 1):
                row.pop('whole_fir', None)
        rows.append(row)
    return rows


def route_time(ref, value):
    day, hour, minute = int(value[:2]), int(value[2:4]), int(value[4:6])
    matches = []
    for i in range(-10, 32):
        date = ref + timedelta(days=i)
        if date.day == day:
            matches.append(date.replace(hour=hour, minute=minute))
    if not matches:
        raise ValueError('Unknown advisory date.')
    return min(matches, key=lambda dt: abs(dt - ref))


def reroutes(config, fetch):
    body = text(fetch(ROUTES).decode('utf-8', 'replace'))
    if 'Current Reroutes' not in body:
        raise ValueError('Check the FAA route list.')
    parts = re.split(r'ATCSCC ADVZY ', body)[1:]
    if not parts and 'no current' not in body.lower():
        raise ValueError('Check the route list format.')
    result = {}
    for part in parts:
        area = re.search(r'CONSTRAINED AREA:\s*([A-Z0-9/]+)', part)
        if not area:
            raise ValueError('Check the route area.')
        if not set(area[1].split('/')).intersection(config['centers']):
            continue
        header = re.match(r'(\d{1,4}) DCC (\d{2}/\d{2}/\d{4}) (.*?) NAME:\s*(.*?) CONSTRAINED AREA:', part)
        if not header:
            raise ValueError('Check the route number.')
        num, day, category, route = header.groups()
        day = datetime.strptime(day, '%m/%d/%Y').replace(tzinfo=timezone.utc)
        link = 'https://www.fly.faa.gov/adv/adv_otherdis?adv_date=' + day.strftime('%m%d%Y') + '&advn=' + str(int(num))
        key = 'route-' + day.strftime('%Y%m%d') + '-' + num
        row = dict(id=key, source='faa-route', kind='route', number='ATCSCC ' + num, url=link,
                   title=route.replace('_', ' ')[:140], summary=category[:100] + ' / ' + area[1], routine=True)
        valid = re.search(r'VALID: .*?FROM (\d{6}) TO (\d{6})\b', part)
        if valid:
            row.update(starts=int(route_time(day, valid[1]).timestamp()), ends=int(route_time(day, valid[2]).timestamp()))
        result[key] = row
    return list(result.values())


def settings(region):
    options = region.get('airspace', {})
    if options is True:
        options = {}
    if not isinstance(options, dict) or set(options) - {'states', 'centers', 'sections'}:
        raise ValueError('Check the airspace settings.')
    config = {}
    for key, pattern in [('states', '[A-Z]{2}'), ('centers', '[A-Z0-9]{3,4}'), ('sections', '[A-Z]{2}')]:
        items = options.get(key, [])
        if (not isinstance(items, list) or len(items) > 24 or
                any(not isinstance(value, str) or not re.fullmatch(pattern, value) for value in items)):
            raise ValueError('Check the airspace ' + key + '.')
        config[key] = sorted(set(items))
    return config


def cache_dir(region):
    return Path(common.CACHE) / 'sitrep' / 'airspace' / identifier(region['id'])


def download(url):
    opener = build_opener(SecureRedirect(False), HTTPSHandler(context=common.SSL_CTX))
    request = Request(url, headers={'User-Agent': common.USER_AGENT})
    with opener.open(request, timeout=12) as response:
        body = response.read(SIZE + 1)
        length = response.headers.get('Content-Length')
        if length is not None and int(length) != len(body):
            raise ValueError('The FAA response is incomplete.')
    if not body or len(body) > SIZE:
        raise ValueError('Check the FAA response size.')
    return body


def feeds(region):
    config = settings(region)
    if config['sections'] or not config['states'] or region['country'] != 'US':
        yield 'faa-index', 'FAA country notices', FAA, 3600, security, region
    if config['states']:
        yield 'faa-tfr', 'FAA temporary restrictions', TFR + 'tfr3/', 900, restrictions, config
    if config['centers']:
        yield 'faa-route', 'FAA current reroutes', ROUTES, 600, reroutes, config


def metadata(region):
    scope = json.dumps([region['country'], settings(region)], sort_keys=True).encode()
    return hashlib.sha256(scope).hexdigest()


def saved(region, key):
    path = cache_dir(region) / (key + '.json')
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) and data.get('scope') == metadata(region) else {}
    except (OSError, ValueError):
        return {}


def refresh_airspace(region, now=None, fetch=download):
    now = int(time.time()) if now is None else now
    folder = cache_dir(region)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ValueError('Remove the link from the airspace cache.')
    for key, name, url, interval, parse, config in feeds(region):
        old = saved(region, key)
        if 0 <= now - old.get('checked', -interval) < interval:
            continue
        def get(address):
            if address not in (LIST, SHAPES, ROUTES, FAA) and not (
                    re.fullmatch(re.escape(DETAIL) + NUMBER, address) or
                    PDF.fullmatch(address)):
                raise ValueError('Check the FAA data address.')
            body = fetch(address)
            if not body or len(body) > SIZE:
                raise ValueError('Invalid FAA response size.')
            file = hashlib.sha256(address.encode('ascii')).hexdigest() + '.bin'
            write_file(folder / file, body)
            return body

        data = dict(scope=metadata(region), checked=now, success=old.get('success'), error=None)
        try:
            rows = parse(config, get)
            if len(rows) > 150:
                raise ValueError('Too many FAA notices.')
            data.update(notices=rows, success=now)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError,
                HTTPException, OverflowError, RecursionError):
            data.update(error='Cannot verify this source.', notices=old.get('notices', []))
        write_file(folder / (key + '.json'), json.dumps(data, allow_nan=False).encode())


def fir_boundary(path):
    try:
        item = json.loads(_read(path, 256000))
        fields, shape = item['properties'], item['geometry']
        if item['type'] != 'Feature' or fields['code'] != path.stem or not re.fullmatch('[A-Z]{4}', path.stem):
            return None
        if not all(isinstance(fields[key], str) and fields[key].isprintable()
                   and fields[key].strip() and len(fields[key]) <= 180
                   for key in ('name', 'attribution')) or not _link(fields['url']):
            return None
        kind, coords = shape['type'], shape['coordinates']
        polygons = rings(shape)
        if not isinstance(polygons, list) or not polygons:
            return None
        for polygon in polygons:
            if not isinstance(polygon, list) or not polygon:
                return None
            for ring in polygon:
                if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                    return None
                for point in ring:
                    if not isinstance(point, list) or len(point) != 2:
                        return None
                    x, y = point
                    if (type(x) not in (int, float) or type(y) not in (int, float) or
                            not (-180 <= x <= 180 and -90 <= y <= 90)):
                        return None
                if any(abs(a[0] - b[0]) > 180 for a, b in zip(ring, ring[1:])):
                    return None
                area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))
                if not area:
                    return None
        return dict(code=path.stem, name=fields['name'], attribution=fields['attribution'],
                    url=fields['url'], geometry=dict(type=kind, coordinates=coords))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def read_airspace(region, now):
    sources, rows = [], []
    complete = True
    for key, name, url, interval, _, _ in feeds(region):
        data = saved(region, key)
        success = data.get('success')
        fresh = success is not None and 0 <= now - success <= 2 * interval + 120 and not data.get('error')
        sources.append(dict(id=key, name=name, url=url, checked=data.get('checked'), success=success,
                            interval=interval, error=data.get('error') or (None if fresh else 'No recent check.')))
        if not fresh and key != 'faa-route':
            complete = False
        for row in data.get('notices', []):
            value = status(row, now) if fresh else 'unknown'
            if value == 'unknown' and row['kind'] in ('tfr', 'notam'):
                complete = False
            rows.append(dict(row, status=value))
    folder = cache_dir(region)
    files = [] if folder.is_symlink() else sorted(folder.glob(FIR_FILE))[:12]
    regions = [item for path in files if (item := fir_boundary(path))]
    return dict(sources=sources, notices=rows, complete=complete, firs=regions)
