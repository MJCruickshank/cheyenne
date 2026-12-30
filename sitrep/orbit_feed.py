import gzip
import json
import os
import time
import urllib.request
import zlib
from http.client import HTTPException
from pathlib import Path

import common
from .collector import SecureRedirect, write_file
from .orbits import LIMIT, MAX_BYTES, parse_orbits
from .products import _read
from .regions import https
from .store import digest, encode


INTERVAL = 3 * 3600
GROUPS = ('visual', 'resource')
GP = 'https://celestrak.org/NORAD/elements/gp.php?GROUP={}&FORMAT=csv'


def _sources():
    if os.environ.get('CHEYENNE_ORBIT_SOURCE') == 'celestrak':
        return [(name, GP.format(name)) for name in GROUPS]
    url = os.environ.get('CHEYENNE_SSN_URL')
    return [('', url)] if url else []


def _download(url):
    opener = urllib.request.build_opener(SecureRedirect(False), urllib.request.HTTPSHandler(context=common.SSL_CTX))
    request = urllib.request.Request(https(url), headers={'User-Agent': common.USER_AGENT, 'Accept-Encoding': 'gzip'})
    with opener.open(request, timeout=15) as response:
        if response.status != 200:
            raise ValueError('Check the orbit source.')
        if response.headers.get('Content-Encoding', '').lower() == 'gzip':
            with gzip.GzipFile(fileobj=response) as stream:
                return stream.read(MAX_BYTES + 1)
        return response.read(MAX_BYTES + 1)


def _paths(sources):
    root = Path(common.CACHE) / 'sitrep' / 'orbits' / 'feeds'
    key = encode([(group, https(url)) for group, url in sources])
    file = root / ('groups-' + digest(key.encode('ascii')) + '.json')
    stamp = file.with_suffix('.checked')
    if any(p.is_symlink() for p in (root.parent.parent, root.parent, root, file, stamp)):
        raise ValueError('Remove the link from the orbit cache.')
    return file, stamp


def _groups(file):
    if not file.is_file():
        return {}
    data = json.loads(_read(file, MAX_BYTES))
    if not isinstance(data, dict) or set(data).difference(('', *GROUPS)):
        raise ValueError('Check the orbit groups.')
    return data


def _merge(groups):
    objects = {}
    for group, data in groups.items():
        if not isinstance(data, dict) or type(data.get('fetched')) is not int:
            raise ValueError('Check the orbit update time.')
        fetched = data['fetched']
        rows = parse_orbits(encode(data).encode('ascii'), '.json')
        for row in rows:
            key = row['norad']
            old = objects.get(key)
            if group:
                row.update(catalog=group, fetched=fetched)
            if old:
                if old['epoch'] >= row['epoch']:
                    row = old
                row['catalog'] = 'both'
            objects[key] = row
    if len(objects) > LIMIT:
        raise ValueError('Use at most 1024 satellites.')
    return sorted(objects.values(), key=lambda row: row['name'])


def cached_feed():
    sources = _sources()
    if not sources:
        return []
    file, _ = _paths(sources)
    return _merge(_groups(file))


def _parse(raw):
    if raw.lstrip().startswith((b'[', b'{')):
        kind = '.json'
    elif b'NORAD_CAT_ID' in raw[:1024].partition(b'\n')[0].split(b','):
        kind = '.csv'
    else:
        kind = '.tle'
    rows = parse_orbits(raw, kind)
    if not rows:
        raise ValueError('The orbit source has no records.')
    return dict(fetched=int(time.time()), sats=rows)


def _claim(stamp):
    now = time.time()
    if stamp.is_file() and now - stamp.stat().st_mtime < INTERVAL:
        return False
    guard = stamp.with_suffix('.pending')
    if guard.is_symlink():
        raise ValueError('Remove the link from the orbit cache.')
    try:
        guard.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        try:
            if now - guard.stat().st_mtime > INTERVAL:
                guard.rmdir()
        except FileNotFoundError:
            pass
        return False
    try:
        if stamp.is_file() and now - stamp.stat().st_mtime < INTERVAL:
            return False
        write_file(stamp, b'')
        return True
    finally:
        guard.rmdir()


def refresh_orbits():
    sources = _sources()
    if not sources:
        return
    file, stamp = _paths(sources)
    if not _claim(stamp):
        return
    groups = _groups(file)
    changed = False
    for group, url in sources:
        try:
            groups[group] = _parse(_download(url))
            changed = True
        except (ValueError, OSError, EOFError, zlib.error, HTTPException, RecursionError):
            common.log('Cannot update the orbit data. Use the last valid file.')
    if changed:
        try:
            _merge(groups)
            body = encode(groups).encode('ascii')
            if len(body) > MAX_BYTES:
                raise ValueError('Check the size of the orbit cache.')
            write_file(file, body)
        except (OSError, ValueError):
            common.log('Cannot save the orbit groups. Use the last valid file.')
