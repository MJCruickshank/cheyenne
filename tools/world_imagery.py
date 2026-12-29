from io import BytesIO

from PIL import Image

from sitrep.collector import write_file
from sitrep.products import _read
from tools.prepare_imagery import LIMIT, request_gibs

layer = 'BlueMarble_ShadedRelief_Bathymetry'


def fetch(folder, name, epsg, box, width, height):
    file = folder / name
    if file.is_symlink():
        raise ValueError('Remove the link from the image cache.')
    if file.exists():
        data = _read(file, LIMIT)
    else:
        data = request_gibs(epsg, 'GetMap', LAYERS=layer, STYLES='', SRS='EPSG:' + epsg,
                            BBOX=','.join(map(str, box)), WIDTH=width, HEIGHT=height, FORMAT='image/jpeg')
    with Image.open(BytesIO(data), formats=['JPEG']) as image:
        if image.size != (width, height) or image.mode != 'RGB' or any(a == b for a, b in image.getextrema()):
            raise ValueError('Check the map size and image data.')
    if not file.exists():
        write_file(file, data)
    return data


def blue_marble(folder):
    if folder.is_symlink():
        raise ValueError('Remove the link from the image cache.')
    folder.mkdir(parents=True, exist_ok=True)
    yield 'earth.jpg', fetch(folder, 'earth.jpg', '4326', (-180, -90, 180, 90), 4096, 2048)
    extent = 20037508.342789244
    for x in (0, 1):
        for y in (0, 1):
            name = f'earth-1-{x}-{y}.jpg'
            bounds = ((x-1)*extent, -y*extent, x*extent, (1-y)*extent)
            yield name, fetch(folder, name, '3857', bounds, 1024, 1024)
