from datetime import date, datetime, timezone
from itertools import chain
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from .products import _read


def address(value):
    if isinstance(value, str) and re.fullmatch('[0-9a-fA-F]{6}', value):
        key = value.lower()
        if key not in ('000000', 'ffffff'):
            return key


def tail(value):
    if not isinstance(value, str) or not value.isascii():
        return None
    key = re.sub('[- ]', '', value.upper())
    if re.fullmatch('[A-Z0-9]{3,12}', key) and key not in ('UNKNOWN', 'NONE', 'NULL', 'NIL'):
        return key


def label(value):
    return isinstance(value, str) and 0 < len(value) <= 120 and value.isprintable() and value == value.strip()


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('Use each field only once.')
    return fields


def load(path, root, kind):
    path = Path(path)
    if path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Keep aircraft link files outside the site.')
    try:
        data = json.loads(_read(path, 2 * 1024 * 1024), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as error:
        raise ValueError('Use a regular JSON file up to 2 MiB for aircraft links.') from error
    if not isinstance(data, kind) or len(data) > 5000:
        raise ValueError('Check the aircraft link list.')
    return data


def citation(value):
    if not isinstance(value, str) or not re.fullmatch(r'https://[!-~]{1,1016}', value):
        return False
    try:
        url = urlsplit(value)
        host = url.hostname or ''
    except ValueError:
        return False
    return (len(host) <= 253 and url.netloc.lower() == host and not url.query and not url.fragment and '\\' not in value
            and re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?[.])+[a-z]{2,63}', host)
            and host != 'widelyreported.org' and not host.endswith('.widelyreported.org'))


def reviewed(records):
    today = datetime.now(timezone.utc).date()
    for item in records:
        if not isinstance(item, dict) or item.get('reviewed') is not True:
            continue
        if (item.get('status', 'confirmed') != 'confirmed' or item.get('confirmed', True) is not True
                or item.get('rumored') or item.get('rumoured') or item.get('unverified')):
            continue
        key = address(item.get('icao'))
        reg = tail(item.get('tail'))
        if not key or not reg or not citation(item.get('url')):
            continue
        if not all(label(item.get(k)) for k in ('label', 'source', 'from', 'through', 'date')):
            continue
        dates = [item[k] for k in ('from', 'through', 'date')]
        try:
            start, end, checked = map(date.fromisoformat, dates)
        except ValueError:
            continue
        if start > end or checked > today or dates != [d.isoformat() for d in (start, end, checked)]:
            continue
        link = {k: item[k] for k in ('label', 'source', 'url', 'date', 'from', 'through')}
        if item.get('relationship') == 'owner':
            link['relationship'] = 'owner'
        yield key, reg, dict(link, status='confirmed')


def observed_day(row):
    stamp = row.get('time')
    if type(stamp) not in (int, float) or not 0 < stamp < 253402300800:
        return None
    try:
        return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def attach(report, root, groups=None, confirmations=None):
    rows = {}
    report.pop('flight_layers', None)
    for row in chain.from_iterable(report.get(k, []) for k in ('events', 'ground', 'last_seen')):
        row.pop('flight_links', None)
        if row.get('metric') != 'transport' or row.get('category') not in ('aviation', 'ground', 'lastSeen'):
            continue
        identity = row.get('identity')
        if isinstance(identity, str) and identity.startswith('ICAO '):
            key = address(identity[5:])
            if key:
                rows.setdefault(key, []).append(row)
    if groups is None and confirmations is None:
        return

    report['flight_layers'] = [status for status, path in (('confirmed', confirmations), ('unverified', groups))
                               if path is not None]
    size = 0

    def add(row, link):
        nonlocal size
        links = row.setdefault('flight_links', [])
        if link in links:
            return
        size += len(json.dumps(link))
        if len(links) >= 80 or size > 4 * 1024 * 1024:
            raise ValueError('Use fewer aircraft links.')
        links.append(link)

    if confirmations is not None:
        for key, reg, link in reviewed(load(confirmations, root, list)):
            for row in rows.get(key, ()):
                if row.get('registration_conflict') or reg != tail(row.get('registration')):
                    continue
                day = observed_day(row)
                if day and link['from'] <= day <= link['through']:
                    add(row, link)
    if groups is not None:
        for name, members in load(groups, root, dict).items():
            if not label(name) or not isinstance(members, list):
                continue
            url = 'https://widelyreported.org/adsb?group=' + quote(name, safe='')
            link = dict(label=name, status='unverified', source='Widely Reported', url=url)
            for key in {address(member) for member in members}:
                for row in rows.get(key, ()):
                    if not any(item['label'].casefold() == name.casefold() for item in row.get('flight_links', ())):
                        add(row, link)
