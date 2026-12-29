import calendar
import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import common
from .regions import identifier

LIMIT = 1024
MAX_BYTES = 1024 * 1024
ALPHA5 = '0123456789ABCDEFGHJKLMNPQRSTUVWXYZ'


def _records(raw):
    lines = iter(line.rstrip() for line in raw.splitlines() if line.strip())
    for line in lines:
        if line.startswith('1 '):
            name, first = 'NORAD ' + line[2:7], line
        else:
            name, first = line.removeprefix('0 ').strip(), next(lines, '')
        yield dict(name=name, l1=first, l2=next(lines, ''))


def _checksum(line):
    return str(sum(int(c) if c.isdigit() else int(c == '-') for c in line) % 10)


def _line(line, number):
    if not isinstance(line, str) or not re.fullmatch(number + r' [A-HJ-NP-Z0-9][0-9]{4}[A-Z0-9 .+-]{61}[0-9]', line):
        raise ValueError('Check the length and format of each element line.')
    if _checksum(line[:-1]) != line[-1]:
        raise ValueError('Check the element checksum.')
    return line


def _read(row):
    if not isinstance(row, dict):
        raise ValueError('Check the satellite record.')
    name = row.get('name')
    if not isinstance(name, str) or not re.fullmatch(r'[ -~]{1,80}', name) or not name.strip():
        raise ValueError('Use a short satellite name in ASCII.')
    a = _line(row.get('l1'), '1')
    b = _line(row.get('l2'), '2')
    if a[2:7] != b[2:7]:
        raise ValueError('Use the same catalog number in each line.')
    if not re.fullmatch(r'[0-9]{5}\.[0-9]{8}', a[18:32]):
        raise ValueError('Check the element epoch.')
    year = int(a[18:20])
    year += 1900 if year >= 57 else 2000
    day = float(a[20:32])
    if not 1 <= day < 366 + calendar.isleap(year):
        raise ValueError('Check the day of the year.')
    epoch = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp() + (day - 1) * 86400
    if not re.fullmatch(r' [0-9 ]{3}\.[0-9]{4} [0-9 ]{3}\.[0-9]{4} [0-9]{7}'
                        r' [0-9 ]{3}\.[0-9]{4} [0-9 ]{3}\.[0-9]{4} [0-9 ]{2}\.[0-9]{8}[0-9 ]{5}', b[7:68]):
        raise ValueError('Check the orbital elements.')
    if not (0 <= float(b[8:16]) <= 180 and 0 < float(b[52:63]) <= 20 and
            all(0 <= float(b[i:i+8]) < 360 for i in (17, 34, 43))):
        raise ValueError('Check the orbital angles and mean motion.')
    if not re.fullmatch(r' [ +\-]\.[0-9]{8}( [ +\-][0-9]{5}[+\-][0-9]){2} [0-9] [0-9 ]{4}', a[32:68]):
        raise ValueError('Check the orbit rate and drag terms.')
    return dict(name=name.strip(), norad=a[2:7], epoch=round(epoch, 3), l1=a, l2=b)


def _gp(row):
    if not isinstance(row, dict):
        raise ValueError('Check the satellite record.')
    rec = _read(dict(name=row.get('OBJECT_NAME'), l1=row.get('TLE_LINE1'), l2=row.get('TLE_LINE2')))
    code = rec['norad']
    prefix = ALPHA5.index(code[0])
    number = prefix * 10000 + int(code[1:])
    catalog = row.get('NORAD_CAT_ID')
    if type(catalog) is int:
        catalog = str(catalog)
    if not number or catalog not in (code, str(number)):
        raise ValueError('Use the catalog number in the element lines.')
    return rec


def _epoch(text):
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z?', text):
        raise ValueError('Use a UTC orbit epoch.')
    date = datetime.fromisoformat(text.removesuffix('Z'))
    if not 1957 <= date.year <= 2056:
        raise ValueError('Use an epoch from 1957 through 2056.')
    seconds = (date.hour * 60 + date.minute) * 60 + date.second
    fraction = round((seconds * 1000000 + date.microsecond) / 864)
    if fraction == 100000000:
        date += timedelta(days=1)
        fraction = 0
    if date.year > 2056:
        raise ValueError('Use an epoch from 1957 through 2056.')
    return f'{date:%y%j}.{fraction:08d}'


def _number(text):
    if len(text) > 32 or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d{1,2})?', text):
        raise ValueError('Check the numeric orbit fields.')
    return Decimal(text)


def _compact(value):
    if not value:
        return ' 00000-0'
    digits, exponent = f'{value: .4E}'.split('E')
    exponent = int(exponent) + 1
    if abs(exponent) > 9:
        raise ValueError('Check the exponent in the orbit data.')
    return digits.replace('.', '') + f'{exponent:+d}'


def _omm(row):
    if None in row or None in row.values():
        raise ValueError('Check the number of CSV fields.')
    for key, width in [('NORAD_CAT_ID', 6), ('ELEMENT_SET_NO', 4), ('REV_AT_EPOCH', 5), ('EPHEMERIS_TYPE', 1)]:
        if not 1 <= len(row[key]) <= width or not row[key].isdigit():
            raise ValueError('Check the integer orbit fields.')
    number = int(row['NORAD_CAT_ID'])
    if not 1 <= number <= 339999:
        raise ValueError('Use a catalog number from 1 through 339999.')
    code = ALPHA5[number // 10000] + f'{number % 10000:04d}'
    designator = row['OBJECT_ID']
    if designator and not re.fullmatch(r'\d{4}-\d{3}[A-Z]{0,3}', designator):
        raise ValueError('Check the international designator.')
    if not re.fullmatch('[A-Z]', row['CLASSIFICATION_TYPE']):
        raise ValueError('Check the orbit classification.')
    epoch = _epoch(row['EPOCH'])
    rate = _number(row['MEAN_MOTION_DOT'])
    drag = _compact(_number(row['BSTAR']))
    accel = _compact(_number(row['MEAN_MOTION_DDOT']))
    motion = _number(row['MEAN_MOTION'])
    ecc = _number(row['ECCENTRICITY'])
    inc = _number(row['INCLINATION'])
    angles = [_number(row[key]) for key in ('RA_OF_ASC_NODE', 'ARG_OF_PERICENTER', 'MEAN_ANOMALY')]
    if not (abs(rate) < 1 and 0 < motion <= 20 and 0 <= ecc < 1 and 0 <= inc <= 180 and
            all(0 <= angle < 360 for angle in angles)):
        raise ValueError('Check the orbit values.')
    node, arg, anomaly = (round(angle, 4) % 360 for angle in angles)
    designator = designator[2:4] + designator[5:]
    first = (f"1 {code}{row['CLASSIFICATION_TYPE']} {designator:<8} {epoch} "
             f"{format(rate, ' .8f').replace('0.', '.', 1)} {accel} {drag} "
             f"{row['EPHEMERIS_TYPE']} {row['ELEMENT_SET_NO']:>4}")
    second = (f"2 {code} {inc:8.4f} {node:8.4f} {round(ecc * 10000000):07d} "
              f"{arg:8.4f} {anomaly:8.4f} {motion:11.8f}{row['REV_AT_EPOCH']:>5}")
    return _read(dict(name=row['OBJECT_NAME'], l1=first + _checksum(first), l2=second + _checksum(second)))


def _csv(raw):
    try:
        table = csv.DictReader(io.StringIO(raw.decode('ascii'), newline=''), strict=True)
        names = table.fieldnames
        if not names or len(set(names)) != len(names) or 'NORAD_CAT_ID' not in names:
            raise ValueError('Check the CSV header.')
        for row in table:
            yield _omm(row)
    except (csv.Error, KeyError) as exc:
        raise ValueError('Check the GP CSV file.') from exc


def parse_orbits(raw, suffix):
    if len(raw) > MAX_BYTES:
        raise ValueError('Use an orbit file of at most 1 MiB.')
    if suffix == '.json':
        data = json.loads(raw)
        if isinstance(data, list):
            rows = map(_gp, data)
        elif isinstance(data, dict) and isinstance(data.get('sats'), list):
            rows = map(_read, data['sats'])
        else:
            raise ValueError('Use a Cheyenne or GP satellite list.')
    elif suffix == '.tle':
        rows = map(_read, _records(raw.decode('ascii')))
    elif suffix == '.csv':
        rows = _csv(raw)
    else:
        raise ValueError('Use a CSV, JSON, or TLE file.')
    records = {}
    for rec in rows:
        if rec['norad'] in records:
            raise ValueError('Use one record for each satellite.')
        records[rec['norad']] = rec
        if len(records) > LIMIT:
            raise ValueError('Use at most 1024 satellites.')
    return sorted(records.values(), key=lambda row: row['name'])


def read_orbits(region):
    root = Path(common.CACHE) / 'sitrep' / 'orbits'
    if root.is_symlink() or root.parent.is_symlink():
        raise ValueError('Remove the link from the orbit cache.')
    paths = [root / (identifier(region['id']) + ext) for ext in ('.tle', '.json', '.csv')]
    if any(p.is_symlink() for p in paths):
        raise ValueError('Remove the link from the orbit file.')
    files = [p for p in paths if p.exists()]
    if not files:
        from .orbit_feed import cached_feed
        return cached_feed()
    if len(files) != 1 or not files[0].is_file():
        raise ValueError('Use one orbit file for each region.')
    path = files[0]
    with path.open('rb') as stream:
        return parse_orbits(stream.read(MAX_BYTES + 1), path.suffix)
