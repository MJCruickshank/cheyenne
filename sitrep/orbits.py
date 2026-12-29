import calendar
import json
import re
from datetime import datetime, timedelta, timezone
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
    if len(files) != 1 or not files[0].is_file():
        raise ValueError('Use one orbit file for each region.')
    path = files[0]
    with path.open('rb') as stream:
        return parse_orbits(stream.read(MAX_BYTES + 1), path.suffix)
