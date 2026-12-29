from datetime import date, datetime, timezone
import json
from pathlib import Path
import re

from .products import _read
from .store import digest, encode


LIMIT = 4 * 1024 * 1024
TITLES = {
    'DARK CANDIDATE': 'No AIS match',
    'NEAR SHORE': 'Near shore',
    'NOT COMPARED': 'Radar only',
    'PERSISTENT': 'Repeated radar return',
    'AIS MATCH': 'AIS match',
    'AIS, NO RADAR RETURN': 'AIS only',
}


def _number(value, low, high, whole=False):
    if type(value) not in (int, float) or not low <= value <= high or (whole and type(value) is not int):
        raise ValueError('Check the values in the ship detection file.')
    return value


def _dates(values):
    if not isinstance(values, list) or len(values) > 2:
        raise ValueError('Check the dates of the other radar passes.')
    for day in values:
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError('Check the date of the radar pass.')
    return values


def _scene(meta):
    if not isinstance(meta, dict) or type(meta.get('aisCompared')) is not bool:
        raise ValueError('Check the AIS comparison status.')
    scene, stamp = meta.get('scene'), meta.get('time')
    if not isinstance(scene, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,159}', scene):
        raise ValueError('Check the radar scene name.')
    pattern = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?Z'
    if not isinstance(stamp, str) or not re.fullmatch(pattern, stamp):
        raise ValueError('Give the radar scene time in UTC.')
    when = datetime.fromisoformat(stamp[:-1] + '+00:00')
    if when.year < 2014 or when > datetime.now(timezone.utc):
        raise ValueError('Check the time of the Sentinel-1 scene.')
    if meta.get('sensitivity', 'normal') not in ('low', 'normal', 'high'):
        raise ValueError('Check the radar sensitivity.')
    _dates(meta.get('earlierPasses', []))
    credits = meta.get('aisCredits', [])
    if (not isinstance(credits, list) or len(credits) > 8 or (meta['aisCompared'] and not credits)
            or any(not isinstance(s, str) or not s.strip() or not s.isprintable() or len(s) > 240
                   or re.search(r'[<>@]|javascript:|[?&][^ ]*=', s, re.I) for s in credits)
            or len(' / '.join(credits)) > 768):
        raise ValueError('Give the AIS source credits as plain text.')
    source = ' / '.join(['Copernicus Sentinel-1 SAR', scene] + [s.strip() for s in credits])
    return int(when.timestamp()), source


def _report(props, meta):
    if not isinstance(props, dict) or not isinstance(props.get('class'), str) or props['class'] not in TITLES:
        raise ValueError('Check the ship detection class.')
    label = props['class']
    compared = meta['aisCompared']
    if (label in ('DARK CANDIDATE', 'AIS MATCH', 'AIS, NO RADAR RETURN') and not compared
            or label == 'NOT COMPARED' and compared):
        raise ValueError('The detection class does not agree with the AIS comparison.')
    if label == 'AIS, NO RADAR RETURN':
        if props.get('length_m') is not None:
            _number(props['length_m'], 0, 2000)
        if props.get('sog') is not None:
            _number(props['sog'], 0, 150)
        return 'AIS report without a radar return. A small vessel can be below the detection limit.'
    length = _number(props.get('length_m'), 1, 100000, True)
    width = _number(props.get('width_m'), 1, length, True)
    pixels = _number(props.get('pixels'), 2, 8000, True)
    db = _number(props.get('db_above_sea'), 0, 200)
    seen = _dates(props.get('also_seen_on', []))
    if any(day not in meta.get('earlierPasses', []) for day in seen):
        raise ValueError('Check the dates of the repeated radar return.')
    info = f'Radar return about {length} x {width} m. {pixels} pixels. Peak {db:g} dB above the sea.'
    if label == 'AIS MATCH':
        distance = _number(props.get('ais_distance_m'), 0, 4000, True)
        info += f' AIS match at {distance} m. Proximity does not confirm identity.'
    else:
        if props.get('ais_distance_m') is not None:
            raise ValueError('Check the AIS match distance.')
        info += ' No AIS match.' if compared else ' No AIS comparison.'
    if label == 'NEAR SHORE':
        info += ' The return can be a pier or buoy.'
    if label == 'PERSISTENT':
        info += ' The return can be a fixed structure or an anchored vessel.'
    if label == 'DARK CANDIDATE':
        info += ' A gap in AIS coverage can cause this result.'
    if seen:
        info += ' Also seen on ' + ', '.join(seen) + '.'
    return info


def load_detections(path, bbox, output):
    if path is None:
        return []
    path = Path(path)
    if path.resolve().is_relative_to(Path(output).resolve()):
        raise ValueError('Keep the ship detection file outside the site.')
    try:
        data = json.loads(_read(path, LIMIT))
    except (ValueError, RecursionError) as error:
        raise ValueError('Use a regular ship detection file up to 4 MiB.') from error
    if not isinstance(data, dict) or data.get('type') != 'FeatureCollection':
        raise ValueError('Use the GeoJSON file from Cheyenne ship detection.')
    features = data.get('features')
    if not isinstance(features, list) or len(features) > 5000:
        raise ValueError('Use at most 5000 ship detection points.')
    meta = data.get('properties')
    stamp, source = _scene(meta)
    west, south, east, north = bbox
    rows = {}
    for feature in features:
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            raise ValueError('Check each ship detection feature.')
        geo = feature.get('geometry')
        if not isinstance(geo, dict) or geo.get('type') != 'Point':
            raise ValueError('Use only ship detection points.')
        coords = geo.get('coordinates')
        if not isinstance(coords, list) or len(coords) != 2:
            raise ValueError('Give longitude and latitude for each detection.')
        x, y = _number(coords[0], -180, 180), _number(coords[1], -90, 90)
        props = feature.get('properties')
        info = _report(props, meta)
        if west <= x <= east and south <= y <= north:
            key = 'detection-' + digest(encode([meta['scene'], stamp, x, y, props['class']]).encode())
            rows[key] = dict(id=key, category='detections', metric='location', precision='point',
                             title=TITLES[props['class']], time=stamp, source=source, info=info,
                             geometry=dict(type='Point', coordinates=[x, y]))
    return list(rows.values())
