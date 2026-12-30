import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import adsb
import common


ROOT = Path(__file__).resolve().parents[1]
LAYERS = ('news', 'power', 'internet', 'advisory', 'aviation', 'maritime', 'hazards', 'imagery')


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,62}', name):
        raise ValueError('Use a short identifier with lower-case letters, numbers, - or _.')
    return name


def map_path(region_id):
    return Path(common.CACHE) / 'sitrep' / 'maps' / (identifier(region_id) + '.geojson')


def https(url):
    target = urlsplit(url)
    if target.scheme != 'https' or not target.hostname or target.username is not None:
        raise ValueError('Use an HTTPS address without credentials.')
    return url


def point(coords):
    x, y = coords
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in coords):
        raise ValueError('Use numbers for the coordinates.')
    if not (-180 <= x <= 180 and -90 <= y <= 90):
        raise ValueError('Check the longitude and latitude.')
    return x, y


def rings(boundary):
    if boundary['type'] == 'Polygon':
        return [boundary['coordinates']]
    if boundary['type'] == 'MultiPolygon':
        return boundary['coordinates']
    raise ValueError('Use a Polygon or MultiPolygon for the boundary.')


def read_boundary(data):
    if data['type'] == 'FeatureCollection':
        polygons = [part for f in data['features'] for part in rings(f['geometry'])]
    else:
        polygons = rings(data.get('geometry', data))
    if not polygons or any(not p for p in polygons):
        raise ValueError('The boundary is empty.')
    for polygon in polygons:
        for ring in polygon:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError('Close each boundary ring.')
            for coord in ring:
                point(coord)
    return {'type': 'MultiPolygon', 'coordinates': polygons}


def distance_nm(lon, lat, x, y):
    a = math.sin(math.radians(lat - y) / 2) ** 2
    b = math.cos(math.radians(lat)) * math.cos(math.radians(y)) * math.sin(math.radians(lon - x) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(min(1, a + b))) / adsb.NM


def contains(boundary, coords):
    x, y = point(coords)
    if boundary['type'] == 'Circle':
        return distance_nm(x, y, *boundary['center']) <= boundary['radius_nm']

    def inside(ring):
        hit = False
        for (a, b), (c, d) in zip(ring, ring[1:]):
            if min(a, c) <= x <= max(a, c) and min(b, d) <= y <= max(b, d):
                if math.isclose((x - a) * (d - b), (y - b) * (c - a), abs_tol=1e-12):
                    return True
            if (b > y) != (d > y) and x < a + (y - b) * (c - a) / (d - b):
                hit = not hit
        return hit

    return any(inside(p[0]) and not any(inside(h) for h in p[1:]) for p in rings(boundary))


def _air_circle(lon, lat, radius):
    if type(radius) is not int or not 5 <= radius <= adsb.MAX_RADIUS_NM:
        raise ValueError('Use an aircraft radius from 5 to 250 nautical miles.')
    angle = radius * adsb.NM / 6371
    slope = math.radians(lat)
    if abs(lat) + math.degrees(angle) > 85:
        raise ValueError('Keep the aircraft search between 85 S and 85 N.')
    width = math.degrees(math.asin(math.sin(angle) / math.cos(slope)))
    if abs(lon) + width > 180:
        raise ValueError('Keep the aircraft search on one side of the date line.')
    bounds = [lon - width, lat - math.degrees(angle), lon + width, lat + math.degrees(angle)]
    return bounds, dict(type='Circle', center=[lon, lat], radius_nm=radius)


def area_for(region, category):
    if category == 'aviation' and 'aviation_radius_nm' in region:
        if 'aviation_bbox' in region:
            raise ValueError('Select an aircraft radius or an aircraft box.')
        radius = region['aviation_radius_nm']
        bounds, shape = _air_circle(*region['center'], radius)
        return dict(region, bbox=bounds, boundary=shape)
    field = category + '_bbox'
    if category not in ('aviation', 'maritime', 'view') or field not in region:
        return region
    bounds = region[field]
    if not isinstance(bounds, list) or len(bounds) != 4 or any(type(v) not in (int, float) for v in bounds):
        raise ValueError('Check the %s search area.' % category)
    w, s, e, n = bounds
    point([w, s])
    point([e, n])
    if w >= e or s >= n:
        raise ValueError('Check the %s search area.' % category)
    shape = {'type': 'Polygon', 'coordinates': [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
    return dict(region, bbox=[w, s, e, n], boundary=shape)


def map_area(region):
    bounds = region['bbox']
    for category in ('aviation', 'maritime'):
        if category in region['layers']:
            limits = zip(bounds, area_for(region, category)['bbox'])
            bounds = [min(pair) if i < 2 else max(pair) for i, pair in enumerate(limits)]
    if 'view_bbox' in region:
        w, s, e, n = area_for(region, 'view')['bbox']
        if w < bounds[0] or s < bounds[1] or e > bounds[2] or n > bounds[3]:
            raise ValueError('Keep the start area inside the map limits.')
    return bounds


def history_count(region):
    count = region.get('satellite_history', 1)
    if type(count) is not int or not 1 <= count <= 7:
        raise ValueError('Select 1 to 7 satellite images.')
    return count - 1


def load_region(name, boundary=None):
    path = Path(name) if str(name).endswith('.json') else ROOT / 'regions' / (identifier(name) + '.json')
    region = json.loads(path.read_text(encoding='utf-8'))
    identifier(region['id'])
    if not re.fullmatch('[A-Z]{2}', region['country']) or not region['name'].strip():
        raise ValueError('Set the region name and a two-letter country code.')
    ZoneInfo(region['timezone'])
    if not region['layers'] or set(region['layers']) - set(LAYERS):
        raise ValueError('Check the list of layers.')
    for feed in region.get('feeds', []):
        identifier(feed['id'])
        https(feed['url'])
    if boundary is not None:
        region['boundary'] = json.loads(Path(boundary).read_text(encoding='utf-8'))
    if 'boundary' in region:
        shape = read_boundary(region['boundary'])
        xs, ys = zip(*(xy for p in rings(shape) for xy in p[0]))
        region['bbox'] = [min(xs), min(ys), max(xs), max(ys)]
    else:
        w, s, e, n = region['bbox']
        shape = {'type': 'Polygon', 'coordinates': [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
    w, s, e, n = region['bbox']
    point([w, s])
    point([e, n])
    if w >= e or s >= n:
        raise ValueError('Use west, south, east and north for the limits.')
    region['center'] = region.get('center', [(w + e) / 2, (s + n) / 2]) if not boundary else [(w + e) / 2, (s + n) / 2]
    point(region['center'])
    region['boundary'] = shape
    if boundary is not None:
        region.pop('aviation_bbox', None)
        region.pop('aviation_radius_nm', None)
        region.pop('maritime_bbox', None)
        region.pop('view_bbox', None)
    for key in ('compare_aircraft', 'bgp', 'publish_tracks', 'publish_last_seen', 'aishub_counts',
                'include_ground', 'wide_traffic', 'rotate_comparisons', 'satellite', 'show_saved_traffic',
                'compact_controls', 'orbits'):
        if type(region.get(key, False)) is not bool:
            raise ValueError('Set %s to true or false.' % key)
    history_count(region)
    if region.get('airspace', False) is not False:
        from .airspace import settings
        settings(region)
        if not region['airspace']:
            raise ValueError('Use true or select the airspace sources.')
    if region.get('rotate_comparisons') and not region.get('compare_aircraft'):
        raise ValueError('Enable aircraft comparison before you select one area per check.')
    if region.get('aircraft_source', 'adsblol') not in ('adsblol', 'adsbfi'):
        raise ValueError('Select adsblol or adsbfi for aircraft.')
    area_for(region, 'aviation')
    area_for(region, 'maritime')
    map_area(region)
    return region


def in_region(region, x, y):
    boundary = region.get("boundary")
    return adsb.in_box(x, y, region["bbox"]) and (not boundary or contains(boundary, (x, y)))
