from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import stat

from .store import digest


KINDS = ('visual', 'false-color', 'infrared', 'radar', 'thermal', 'burns', 'change',
         'ndvi', 'water', 'moisture', 'lights', 'weather', 'release')
LIMIT = 8 * 1024 * 1024
TOTAL = 48 * 1024 * 1024


def _read(path, limit):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError('Use a regular scene file within the size limit.')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError('Check the scene file.')
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('The scene file is too large.')
    return data


def _render(raw, fmt):
    try:
        from PIL import Image
    except ImportError as error:
        raise ValueError('Install Pillow to prepare the scenes.') from error
    try:
        with Image.open(io.BytesIO(raw), formats=[fmt]) as image:
            if max(image.size) > 4096 or image.width * image.height > 8388608:
                raise ValueError('Use a smaller image for this scene.')
            if getattr(image, 'n_frames', 1) != 1 or image.getexif().get(274, 1) != 1:
                raise ValueError('Use a single image with north at the top.')
            pixels = image.convert('RGBA' if fmt == 'PNG' else 'RGB')
            pixels.info.clear()
            data = io.BytesIO()
            pixels.save(data, format=fmt, quality=94)
            if data.tell() > LIMIT:
                raise ValueError('The rendered image is too large.')
            return pixels.size, data.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError('Check the scene image and format.') from error


def _scene(row):
    if not isinstance(row, dict) or set(row) != {'file', 'kind', 'time', 'source'}:
        raise ValueError('Give the file, kind, time and source of each scene.')
    name, kind, stamp, source = (row[k] for k in ('file', 'kind', 'time', 'source'))
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}\.(?:png|jpg|jpeg)', name):
        raise ValueError('Use a local PNG or JPEG file name.')
    if kind not in KINDS:
        raise ValueError('Select a supported scene type.')
    if not isinstance(stamp, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', stamp):
        raise ValueError('Give the scene time in UTC.')
    if datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
        raise ValueError('Use a scene time in the past.')
    if not isinstance(source, str) or not source.strip() or not source.isprintable() or len(source) > 160:
        raise ValueError('Give a short source credit for each scene.')
    return name, kind, stamp, source.strip()


def add_products(files, directory, bbox, output, *, region=None):
    if directory is None:
        if 'satellite.jpg' not in files:
            return []
        meta = json.loads(files['land.geojson'])['imagery']
        latest = dict(file='satellite.jpg', kind='visual', time=meta['date'], source=meta['source'],
                      width=meta['width'], height=meta['height'], bbox=meta['bbox'])
        rows = [latest]
        if region and region.get('satellite') is True:
            from tools.prepare_imagery import previous_images
            for earlier, data in previous_images(region, meta['date']):
                if any(earlier[key] != meta[key] for key in ('bbox', 'width', 'height', 'source')):
                    continue
                asset = 'product-' + digest(data) + '.jpg'
                files[asset] = data
                rows.insert(0, dict(latest, file=asset, time=earlier['date']))
        return rows
    folder = Path(directory).absolute()
    target = Path(output).resolve()
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Select a local scene directory without a link.')
    folder = folder.resolve()
    if folder.is_relative_to(target) or target.is_relative_to(folder):
        raise ValueError('Keep the scenes and the output in separate directories.')
    manifest = json.loads(_read(folder / 'products.json', 65536))
    if not isinstance(manifest, dict) or set(manifest) != {'bbox', 'scenes'}:
        raise ValueError('Give the scene area and the list of scenes.')
    area, rows = manifest['bbox'], manifest['scenes']
    if (not isinstance(area, list) or len(area) != 4 or any(type(n) not in (int, float) for n in area)
            or not bbox[0] <= area[0] < area[2] <= bbox[2] or not bbox[1] <= area[1] < area[3] <= bbox[3]):
        raise ValueError('Select a scene area inside the region.')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 24:
        raise ValueError('Supply 1 to 24 scenes.')
    additions, sizes, result = {}, {}, []
    seen = set()
    remaining = TOTAL
    total = 0
    for row in rows:
        name, kind, stamp, source = _scene(row)
        if (kind, stamp) in seen:
            raise ValueError('Supply only one scene for each type and time.')
        seen.add((kind, stamp))
        raw = _read(folder / name, min(LIMIT, remaining))
        remaining -= len(raw)
        png = name.endswith('.png')
        size, data = _render(raw, 'PNG' if png else 'JPEG')
        total += len(data)
        if total > TOTAL or sizes.setdefault(kind, size) != size:
            raise ValueError('Check the scene sizes and the total size limit.')
        asset = 'product-' + digest(data) + ('.png' if png else '.jpg')
        additions[asset] = data
        result.append(dict(file=asset, kind=kind, time=stamp, source=source, width=size[0], height=size[1], bbox=area))
    files.update(additions)
    return sorted(result, key=lambda row: row['time'])
