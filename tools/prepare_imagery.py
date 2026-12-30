import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
from http.client import HTTPException
import io
import json
from pathlib import Path
import sys
import time
import urllib.request
from urllib.parse import urlencode

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common
from sitrep.collector import SecureRedirect, write_file
from sitrep.regions import history_count, identifier, load_region, map_area

SERVICE = 'https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi'
LAYER = 'VIIRS_NOAA20_CorrectedReflectance_TrueColor'
LIMIT = 8 * 1024 * 1024
SIZE = 2048


def cache_path(region):
    return Path(common.CACHE) / 'sitrep' / 'imagery' / (identifier(region['id']) + '.bin')


def frame(region):
    west, south, east, north = map_area(region)
    if not (-180 <= west < east <= 180 and -85 <= south < north <= 85):
        raise ValueError('Keep the satellite area between 85 S and 85 N.')
    scale = SIZE / max(east - west, north - south)
    return dict(bbox=[west, south, east, north], width=max(1, round((east - west) * scale)),
                height=max(1, round((north - south) * scale)))


def request_gibs(code, kind, **settings):
    query = urlencode(dict(SERVICE='WMS', VERSION='1.1.1', REQUEST=kind, **settings), safe=',:/')
    url = SERVICE.replace('epsg4326', 'epsg' + code) + '?' + query
    mime = settings.get('FORMAT')
    request = urllib.request.Request(url, headers={'User-Agent': common.USER_AGENT, 'Accept': mime or '*/*'})
    opener = urllib.request.build_opener(SecureRedirect(False), urllib.request.HTTPSHandler(context=common.SSL_CTX))
    with opener.open(request, timeout=30) as reply:
        if reply.status != 200 or (mime and reply.headers.get_content_type() != mime):
            expected = mime.split('/')[-1].upper() if mime else 'XML'
            raise ValueError('Check the NASA GIBS ' + expected + ' response.')
        data = reply.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError('The NASA GIBS response is too large.')
    return data


def request_image(area, day):
    return request_gibs('4326', 'GetMap', LAYERS=LAYER, STYLES='', SRS='EPSG:4326',
                        BBOX=','.join(map(str, area['bbox'])), WIDTH=area['width'],
                        HEIGHT=area['height'], FORMAT='image/jpeg', TIME=day)


def cached(region, *, path=None):
    if path is None:
        path = cache_path(region)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Remove the link from the satellite cache.')
    if not path.is_file():
        return None
    with path.open('rb') as stream:
        header = stream.readline(1024)
        data = stream.read(LIMIT + 1)
    if len(header) >= 1024 or len(data) > LIMIT or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
        raise ValueError('Check the satellite cache.')
    meta = json.loads(header)
    if not isinstance(meta, dict) or meta.get('digest') != hashlib.sha256(data).hexdigest():
        raise ValueError('Check the satellite image digest.')
    day = date.fromisoformat(str(meta.get('date')))
    if day > datetime.now(timezone.utc).date():
        raise ValueError('Check the image date.')
    area = frame(region)
    if meta.get('area') != area or meta.get('layer') != LAYER:
        return None
    return dict(area, date=day.isoformat(), source='NASA GIBS / NOAA-20 VIIRS'), data


def _history_paths(folder):
    if folder.is_symlink() or folder.parent.is_symlink() or not folder.is_dir():
        return
    for path in sorted(folder.glob('????-??-??.bin'), reverse=True):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if day.isoformat() == path.stem and not path.is_symlink() and path.is_file():
            yield path


def previous_images(region, current):
    count = history_count(region)
    if not count:
        return
    for path in _history_paths(cache_path(region).with_suffix('')):
        if path.stem >= current:
            continue
        try:
            saved = cached(region, path=path)
        except (ValueError, OSError, RecursionError):
            continue
        if saved and saved[0]['date'] == path.stem:
            yield saved
            count -= 1
            if count == 0:
                return


def _store(path, area, day, data):
    meta = dict(date=day, area=area, layer=LAYER, digest=hashlib.sha256(data).hexdigest())
    write_file(path, json.dumps(meta).encode('ascii') + b'\n' + data)


def _replace(region, area, day, data, saved):
    path = cache_path(region)
    count = history_count(region)
    folder = path.with_suffix('')
    if count and saved:
        previous = saved[0]['date']
        dest = folder / (previous + '.bin')
        if folder.is_symlink() or dest.is_symlink():
            raise ValueError('Remove the link from the satellite history.')
        _store(dest, area, previous, saved[1])
    _store(path, area, day, data)
    if 'satellite_history' in region:
        for older in _history_paths(folder):
            if count and older.stem != day:
                count -= 1
            else:
                older.unlink(missing_ok=True)


def prepare(region, day=None, offline=False):
    saved = cached(region)
    if saved and (saved[0]['date'] == day or (offline and day is None)):
        return saved[0]
    if offline:
        raise ValueError('No saved image matches the region and date.')
    today = datetime.now(timezone.utc).date()
    stamp = date.fromisoformat(day) if day else today - timedelta(days=1)
    if stamp > today:
        raise ValueError('Select today or an earlier date.')
    day = stamp.isoformat()
    if saved and saved[0]['date'] == day:
        return saved[0]
    from PIL import Image
    area = frame(region)
    raw = request_image(area, day)
    with Image.open(io.BytesIO(raw), formats=['JPEG']) as image:
        if image.size != (area['width'], area['height']):
            raise ValueError('Check the size of the NASA image.')
        rgb = image.convert('RGB')
        rgb.info.clear()
        if all(low == high for low, high in rgb.getextrema()):
            raise ValueError('No satellite detail for this area and date.')
        output = io.BytesIO()
        rgb.save(output, format='JPEG', quality=92)
    data = output.getvalue()
    if len(data) > LIMIT:
        raise ValueError('The satellite image is too large.')
    _replace(region, area, day, data, saved)
    return cached(region)[0]


def refresh_imagery(region, now=None):
    now = int(time.time()) if now is None else now
    day = (datetime.fromtimestamp(now, timezone.utc).date() - timedelta(days=1)).isoformat()
    path = cache_path(region).with_suffix('.check')
    saved = cached(region)
    if saved and saved[0]['date'] >= day:
        return
    if path.is_symlink():
        raise ValueError('Remove the link from the image check file.')
    scope = dict(day=day, area=frame(region))
    if path.is_file():
        previous = json.loads(path.read_bytes())
        if previous.get('scope') == scope and 0 <= now - previous['time'] < 3600:
            return
    write_file(path, json.dumps(dict(scope=scope, time=now)).encode('ascii'))
    try:
        prepare(region, day)
    except (ImportError, OSError, HTTPException, ValueError, SyntaxError):
        print('Cannot update the satellite image. Check Pillow and NASA GIBS.', file=sys.stderr)


def add_imagery(files, region):
    land = json.loads(files['land.geojson'])
    old = 'imagery' in land
    land.pop('imagery', None)
    if region.get('satellite') is True:
        saved = cached(region)
        if saved:
            land['imagery'], files['satellite.jpg'] = saved
    if old or 'imagery' in land:
        files['land.geojson'] = json.dumps(land, separators=(',', ':'), allow_nan=False).encode('ascii')


def main():
    parser = argparse.ArgumentParser(description='Prepare one satellite image for a regional map.')
    parser.add_argument('--region', required=True)
    parser.add_argument('--date', help='Image date in UTC, YYYY-MM-DD. The default is yesterday.')
    parser.add_argument('--offline', action='store_true', help='Check the saved image without a source request.')
    args = parser.parse_args()
    region = load_region(args.region)
    meta = prepare(region, args.date, args.offline)
    print(meta['source'], meta['date'], meta['bbox'], cache_path(region))


if __name__ == '__main__':
    try:
        main()
    except ImportError:
        sys.exit('Install Pillow to prepare a satellite image.')
    except (OSError, HTTPException, ValueError, KeyError) as error:
        sys.exit('Cannot prepare the satellite image. ' + str(error))
