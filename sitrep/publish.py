import functools
import hashlib
import json
import re
import struct
import time
import zlib
from pathlib import Path

import common
from . import flight_archive
from .collector import write_file
from .regions import ROOT, identifier, map_path, point
from .places import mark_references
from .flight_links import attach
from .products import add_products
from .trends import load_trends
from .store import WEEK, digest, encode, snapshot


@functools.lru_cache(maxsize=3)
def icon(size):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    pixels = bytearray()
    for row in range(size):
        pixels.append(0)
        for column in range(size):
            x = (column + 0.5) / size - 0.5
            y = (row + 0.5) / size - 0.5
            r = x * x + y * y
            u, v = 0.88 * x + 0.475 * y, -0.475 * x + 0.88 * y
            pen = (12, 24, 35)
            if 0.071 < r < 0.088:
                pen = (57, 199, 186)
            if abs(u) * 2.9 + abs(v) < 0.354:
                pen = (244, 249, 246) if v < 0 else (57, 199, 186)
            if r < 0.0025:
                pen = (12, 24, 35)
            pixels.extend(pen)
    head = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', head) + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')


def reader_assets():
    names = ('perspective.js', 'trends.js', 'trends.css',
            'orbits.js', 'orbits.css',
            'products.js', 'products.css',
            'notebook.js', 'notebook.css',
            'board.js', 'board.css', 'map-tools.js', 'map-tools.css',
            'airspace.js', 'airspace.css', 'regional.js', 'regional.css', 'replay.js', 'replay.css', 'airspace-map.js', 'imagery.js', 'app.js', 'app.css', 'map.js', 'simple-map.js', 'traffic.js', 'offline.js', 'i18n.js',
             'track.js', 'inspect.js', 'inspect.css', 'nearby.js', 'nearby.css')
    files = {name: (ROOT / 'viewer' / name).read_bytes() for name in names}
    files['maritime-registration.js'] = (ROOT / 'web' / 'js' / 'maritime-registration.js').read_bytes()
    vendor = ROOT / 'web' / 'vendor'
    for name in ('maplibre-gl.js', 'maplibre-gl.css', 'fonts/IBMPlexMono-500.woff2',
                 'satellite.min.js', 'licenses/satellite-js.txt', 'licenses/maplibre-gl-js.txt', 'licenses/ibm-plex-mono-OFL.txt'):
        files[Path(name).name] = (vendor / name).read_bytes()
    for size in (180, 192, 512):
        files['icon-%d.png' % size] = icon(size)
    return files


def assets(region, *, land=None):
    files = reader_assets()
    cartography = Path(land) if land is not None else map_path(region['id'])
    if land is None and cartography.is_symlink():
        raise ValueError('Remove the link from the map cache.')
    if land is not None or cartography.is_file():
        raw = cartography.read_bytes()
        doc = json.loads(raw)
        if not isinstance(doc, dict) or doc.get('type') != 'FeatureCollection' or not isinstance(doc.get('features'), list):
            raise ValueError('Use a prepared GeoJSON map file.')
        files['land.geojson'] = raw
    else:
        files['land.geojson'] = b'{"type":"FeatureCollection","features":[]}'
    if region.get('satellite') is True:
        from tools.prepare_imagery import add_imagery
        add_imagery(files, region)
    return files


def install(path, data):
    if path.is_symlink():
        raise ValueError('Remove the link from the output directory.')
    if not path.is_file() or path.read_bytes() != data:
        write_file(path, data)
    path.chmod(0o644)


def locations(region, bounds):
    rows = []
    seen = set()
    west, south, east, north = bounds
    places = region.get('locations', [])
    if not isinstance(places, list):
        raise ValueError('Use a list of map locations.')
    for place in places:
        if not isinstance(place, dict):
            raise ValueError('Check the map location.')
        key = identifier(place.get('id'))
        if key in seen:
            raise ValueError('Use a different identifier for each map location.')
        seen.add(key)
        category = place.get('category')
        if category not in ('bases', 'airports', 'ports', 'navaids', 'sites'):
            raise ValueError('Select bases, airports, ports, navaids or sites.')
        xy = place.get('coordinates')
        if not isinstance(xy, list) or len(xy) != 2 or any(type(v) not in (int, float) for v in xy):
            raise ValueError('Use longitude and latitude for each map location.')
        x, y = point(xy)
        for field in ('name', 'source'):
            text = place.get(field)
            if not isinstance(text, str) or not text.strip() or len(text) > 160:
                raise ValueError('Give the name and source of each map location.')
        if west <= x <= east and south <= y <= north:
            rows.append(dict(id='site-' + region['id'] + '-' + key, category=category, metric='location',
                             title=place['name'].strip(), source=place['source'].strip(), precision='point',
                             geometry=dict(type='Point', coordinates=xy)))
    return rows


def check_output(output):
    output = Path(output)
    target = output.resolve()
    flight_archive.check_output(target)
    cache = Path(common.CACHE).resolve()
    if target.is_relative_to(cache) or cache.is_relative_to(target):
        raise ValueError('Keep the cache and the output in separate directories.')
    if output.is_symlink() or target in (ROOT, ROOT / 'web', ROOT / 'viewer'):
        raise ValueError('Use a separate output directory.')
    for parent in ('assets', 'data', 'data/snapshots'):
        if (output / parent).is_symlink():
            raise ValueError('Remove the link from the output directory.')


def export(db, region, sources, output, now=None, *, world=False, land=None, products_dir=None, trends_dir=None,
           detections=None, flight_groups=None, flight_confirmations=None,
           save_flights=False, backfill=False, history=False):
    now = int(time.time()) if now is None else now
    output = Path(output)
    check_output(output)
    if world:
        flight_archive.check_output(output.parent)
    data = snapshot(db, region, sources, now)
    attach(data, output.parent if world else output, flight_groups, flight_confirmations)
    if save_flights:
        flight_archive.record(flight_archive.directory(), db, region['id'], data, now, backfill=backfill)
    if detections is not None:
        from .detections import load_detections
        data['detections'] = load_detections(detections, data['region']['bbox'], output)
    if trends_dir is not None:
        data['trends'] = load_trends(trends_dir, output)
    if region.get('orbits') is True:
        from .orbits import read_orbits
        data['orbits'] = read_orbits(region)
    if region.get('airspace'):
        from .airspace import read_airspace
        data['airspace'] = read_airspace(region, now)
    if 'locations' in region:
        data['locations'] = locations(region, data['region']['bbox'])
    if history:
        from .regional_analysis import update
        from .history import enrich
        update(db, region, data, now)
        enrich(db, region, sources, data, now)
    files = assets(region, land=land)
    products = add_products(files, products_dir, data['region']['bbox'], output, region=region)
    if products:
        data['products'] = products
    mark_references(data, files['land.geojson'], region.get('aliases', {}))
    manifest = hashlib.sha256()
    for name in sorted(files):
        manifest.update(name.encode())
        manifest.update(files[name])
    base = 'assets/' + manifest.hexdigest()[:16] + '/'
    if (output / base).is_symlink():
        raise ValueError('Remove the link from the asset directory.')
    for name, content in files.items():
        install(output / base / name, content)
    page = (ROOT / 'viewer' / 'index.html').read_text(encoding='ascii').replace('@ASSETS@', base)
    page = page.replace('@WORLD@', '' if world else 'hidden')
    app = dict(id='./', name='Cheyenne - ' + region['name'], short_name=region['name'], scope='./',
               start_url='./', display='standalone', theme_color='#0c1823', background_color='#0c1823',
               icons=[dict(src=base + 'icon-%d.png' % n, sizes='%dx%d' % (n, n),
                           type='image/png', purpose='any maskable') for n in (192, 512)])
    worker = (ROOT / 'viewer' / 'sw.js').read_bytes()
    if history:
        from .history import frames
        data['history'] = frames(db, region, sources, data, now, output, install)
    body = encode(data).encode()
    name = 'data/snapshots/' + digest(body) + '.json'
    latest = output / 'data/latest.json'
    install(output / name, body)
    install(output / 'manifest.webmanifest', encode(app).encode())
    install(output / 'sw.js', worker)
    install(output / 'index.html', page.encode())
    if latest.is_symlink():
        raise ValueError('Remove the link from the output directory.')
    previous = json.loads(latest.read_bytes()) if latest.exists() else {}
    if previous.get('snapshot') != name or previous.get('assets') != base:
        install(latest, encode(dict(version=1, snapshot=name, generated=now, assets=base)).encode())
    for path in (output / 'data/snapshots').glob('????????????????.json'):
        if not re.fullmatch('[a-f0-9]{16}[.]json', path.name) or path.is_symlink() or not path.is_file():
            continue
        if path != output / name and path.stat().st_mtime < now - WEEK:
            path.unlink()
    return len(data['events'])
