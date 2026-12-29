import argparse
from html import escape
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sitrep.publish import check_output, install
from sitrep.regions import identifier, point
from sitrep.store import digest, encode


def report(folder):
    slug = identifier(folder.name)
    if any((folder / name).is_symlink() for name in
           ('index.html', 'data', 'data/latest.json', 'data/snapshots')):
        return
    if not (folder / 'index.html').is_file() or not (folder / 'data/latest.json').is_file():
        return
    latest = json.loads((folder / 'data/latest.json').read_bytes())
    path = latest['snapshot']
    if latest['version'] != 1 or not re.fullmatch(r'data/snapshots/[a-f0-9]{16}\.json', path):
        return
    if (folder / path).is_symlink() or not (folder / path).is_file():
        return
    body = (folder / path).read_bytes()
    if digest(body) != Path(path).stem:
        return
    data = json.loads(body)
    if data['version'] != 1 or not all(isinstance(data[k], list) for k in ('events', 'sources')):
        return
    region = data['region']
    name, country = region['name'], region['country']
    if not isinstance(name, str) or not name.strip() or not re.fullmatch('[A-Z]{2}', country):
        return
    lon, lat = point(region['center'])
    return name.strip(), slug, country, lon, lat


def reports(output):
    entries = []
    for folder in output.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            entry = report(folder)
        except (KeyError, OSError, TypeError, ValueError, OverflowError):
            continue
        if entry:
            entries.append(entry)
    return sorted(entries, key=lambda row: (row[0].casefold(), row[1]))


def coastline(land):
    import shapefile
    from shapely import get_parts, union_all
    from shapely.geometry import shape

    if not land.is_file():
        raise ValueError('Select the local Natural Earth land file.')
    parts = []
    with shapefile.Reader(str(land)) as reader:
        for record in reader.iterShapes():
            parts.append(shape(record.__geo_interface__).simplify(0.25, preserve_topology=False))
    shapes = []
    for polygon in get_parts(union_all(parts)):
        if polygon.geom_type != 'Polygon' or polygon.area < 0.1:
            continue
        shape_rings = []
        for ring in (polygon.exterior, *polygon.interiors):
            shape_rings.append([[round(x, 4), round(y, 4)] for x, y in ring.coords])
        shapes.append(shape_rings)
    if not shapes:
        raise ValueError('The land file has no coastlines.')
    return dict(type='MultiPolygon', coordinates=shapes)


def render(entries):
    links = []
    for name, slug, country, lon, lat in entries:
        title = escape(name)
        links.append(f'<a href="./{slug}/" data-lon="{lon}" data-lat="{lat}" '
                     f'data-code="{country}"><span class="tag">{country}</span> {title}</a>')
    template = (ROOT / 'viewer/world.html').read_text(encoding='ascii')
    return template.format(links='\n'.join(links), count=len(entries))


def assets():
    board = ROOT / 'web'
    vendor = board / 'vendor'
    for name in ('globe', 'basemap', 'state', 'meteo', 'schedule', 'util', 'maritime-registration'):
        yield board / 'js' / (name + '.js')
    for name in ('world.css', 'world.js', 'world-area.js', 'world-clouds.js', 'world-imagery.js', 'world-borders.js', 'perspective.js', 'traffic.js', 'i18n.js', 'track.js', 'inspect.js', 'inspect.css',
                 'nearby.js', 'nearby.css', 'orbits.js', 'orbits.css'):
        yield ROOT / 'viewer' / name
    yield board / 'css/board.css'
    for name in ('maplibre-gl.js', 'maplibre-gl.css', 'licenses/maplibre-gl-js.txt',
                 'satellite.min.js', 'licenses/satellite-js.txt',
                 'licenses/ibm-plex-mono-OFL.txt', 'licenses/share-tech-mono-OFL.txt'):
        yield vendor / name
    yield vendor / 'fonts/fonts.css'
    yield from (vendor / 'fonts').glob('*.woff2')


def build(output, land, borders=False, satellite=False, infrared=False):
    check_output(output)
    index = output / 'index.html'
    if index.is_symlink() or (index.exists() and b'content="Cheyenne world"' not in index.read_bytes()):
        raise ValueError('Use a directory without an existing site.')
    entries = reports(output)
    if not entries:
        raise ValueError('Publish at least one region in the world directory.')
    folder = output / 'world-assets'
    if folder.is_symlink() or (folder / 'index.html').exists():
        raise ValueError('Use a separate directory for the world assets.')
    page = render(entries)
    if infrared:
        import common
        import time
        from tools.world_clouds import FRAMES, current, refresh
        cache = Path(common.CACHE) / 'sitrep/earth'
        satellite = True
        try:
            refresh(cache, time.time())
        except (OSError, ValueError, HTTPException, LookupError) as error:
            print('Cannot update the infrared map.', type(error).__name__, file=sys.stderr)
        if current(cache, time.time()):
            for name in FRAMES:
                install(folder / name, (cache / name).read_bytes())
            page = page.replace('id="map"', 'id="map" data-infrared')
    if satellite:
        import common
        from tools.world_imagery import blue_marble
        for name, data in blue_marble(Path(common.CACHE) / 'sitrep/earth'):
            install(folder / name, data)
        page = page.replace('id="map"', 'id="map" data-satellite')
    if borders:
        from tools.world_borders import political_map
        install(folder / 'borders.geojson', encode(political_map(land.parent)).encode('ascii'))
        page = page.replace('id="map"', 'id="map" data-borders')
    install(folder / 'land.geojson', encode(coastline(land)).encode('ascii'))
    for path in assets():
        install(folder / path.name, path.read_bytes())
    install(index, page.encode('ascii', errors='xmlcharrefreplace'))
    return index


def main():
    parser = argparse.ArgumentParser(description='Show the published reports on the Cheyenne globe.')
    parser.add_argument('--output', type=Path, required=True, help='Use the parent of the regional sites.')
    parser.add_argument('--land', type=Path, required=True, help='Use the local ne_10m_land.zip file.')
    parser.add_argument('--borders', action='store_true')
    parser.add_argument('--satellite', action='store_true')
    parser.add_argument('--infrared', action='store_true')
    args = parser.parse_args()
    try:
        print(build(args.output, args.land, args.borders, args.satellite, args.infrared))
    except ImportError:
        parser.error('Install pyshp and Shapely. Install Pillow for images.')
    except (OSError, ValueError, HTTPException) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
