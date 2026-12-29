from datetime import datetime, timezone
from io import BytesIO
from xml.etree import ElementTree

from PIL import Image

from sitrep.collector import write_file
from tools.prepare_imagery import LIMIT, request_gibs

LAYERS = ('GOES-West_ABI_Band13_Clean_Infrared', 'GOES-East_ABI_Band13_Clean_Infrared',
          'Himawari_AHI_Band13_Clean_Infrared')
FRAMES = ('clouds-flat.png', 'clouds.png', 'clouds.txt')
LIMIT_AGE = 3 * 3600


def available(raw):
    if b'<!ENTITY' in raw.upper():
        raise ValueError('Check the image times.')
    try:
        root = ElementTree.fromstring(raw.decode('utf-8'))
    except ElementTree.ParseError as error:
        raise ValueError('Check the image times.') from error
    dates = {row.findtext('Name'): row.find('Extent').get('default', '') for row in root.iter('Layer')
             if row.findtext('Name') in LAYERS and row.find('Extent') is not None}
    return min(datetime.strptime(dates.get(key, ''), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
               for key in LAYERS)


def clouds(code, observation):
    extent = 20037508.342789244
    bounds = (-180, -90, 180, 90) if code == '4326' else (-extent, -extent, extent, extent)
    w, h = (2048, 1024) if code == '4326' else (1536, 1536)
    data = request_gibs(code, 'GetMap', LAYERS=','.join(LAYERS), STYLES='', SRS='EPSG:' + code,
                        BBOX=','.join(map(str, bounds)), WIDTH=w, HEIGHT=h, FORMAT='image/png',
                        TRANSPARENT='TRUE', TIME=observation.strftime('%Y-%m-%dT%H:%M:%SZ'))
    with Image.open(BytesIO(data), formats=['PNG']) as image:
        if image.size != (w, h) or image.n_frames != 1:
            raise ValueError('Check the NASA frame size.')
        if image.convert('RGBA').getchannel('A').getextrema() != (0, 255):
            raise ValueError('No valid infrared coverage mask.')
    return data


def current(folder, now):
    if folder.is_symlink() or any((folder / f).is_symlink() for f in FRAMES):
        return False
    if not all((folder / f).is_file() and 0 < (folder / f).stat().st_size <= LIMIT for f in FRAMES):
        return False
    with (folder / 'clouds.txt').open('rb') as file:
        stamp = file.read(13)
    return len(stamp) <= 12 and stamp.isdigit() and 0 <= now - int(stamp) < LIMIT_AGE


def refresh(folder, now):
    if folder.is_symlink() or any((folder / f).is_symlink() for f in (*FRAMES, 'checked')):
        raise ValueError('Remove the link from the image cache.')
    folder.mkdir(exist_ok=True, parents=True)
    check = folder / 'checked'
    if check.is_file() and 0 <= now - check.stat().st_mtime < 900:
        return
    write_file(check, b'')
    stamp = min(available(request_gibs(code, 'GetCapabilities')) for code in ('4326', '3857'))
    if not 0 <= now - stamp.timestamp() < LIMIT_AGE:
        raise ValueError('No current infrared image.')
    meta = folder / FRAMES[-1]
    if current(folder, now) and int(meta.read_bytes()) >= int(stamp.timestamp()):
        return
    frames = [clouds(code, stamp) for code in ('4326', '3857')]
    for file, body in zip(FRAMES, frames + [str(int(stamp.timestamp())).encode('ascii')]):
        write_file(folder / file, body)
