import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sitrep import publish
from sitrep.products import _read
from sitrep.regions import identifier
from sitrep.store import digest, public_url
from tools import prepare_world


SSH = 'ssh -T -oBatchMode=yes -oStrictHostKeyChecking=yes -oForwardAgent=no -oClearAllForwardings=yes'
IMAGE = r'(?:satellite\.jpg|product-[a-f0-9]{16}\.(?:jpg|png))'
LAYERS = {
    'infrared': {'clouds.png', 'clouds-flat.png', 'clouds.txt'},
    'satellite': {'earth.jpg'} | {f'earth-1-{x}-{y}.jpg' for x in (0, 1) for y in (0, 1)},
    'borders': {'borders.geojson'},
}


def check(valid):
    if not valid:
        raise ValueError('Select a complete Cheyenne world export without private files or links.')


def public_fields(row):
    for key, value in row.items():
        check(not re.search(r'password|token|secret|credential|api.?key|private.?key|authorization', key, re.I))
        if key in ('url', 'image') and isinstance(value, str) and value:
            public_url(value)
    return row


def stage(source, target):
    publish.check_output(source)
    check(source.absolute() == source.resolve(strict=True))
    for path in source.rglob('*'):
        check(not path.name.startswith('.') and not path.is_symlink())
        check(path.is_dir() or (path.is_file() and path.stat().st_nlink == 1))

    def copy(path, expected=None):
        check(path.resolve(strict=True) == path.absolute())
        body = _read(path, 64 * 1024 * 1024)
        if expected is not None:
            check(body == expected)
        dest = target / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        return body

    def document(path):
        return json.loads(copy(path), object_hook=public_fields)

    world = source / 'world-assets'
    assets = {path.name: path for path in prepare_world.assets()}
    allowed = set(assets).union({'land.geojson'}, *LAYERS.values())
    check(all(p.name in allowed and p.is_file() for p in world.iterdir()))
    for name, path in assets.items():
        copy(world / name, path.read_bytes())
    land = document(world / 'land.geojson')
    check(land['type'] == 'MultiPolygon' and isinstance(land['coordinates'], list))
    index = copy(source / 'index.html')
    tag = re.search(rb'id="map"[^>]*', index)
    check(tag)
    flags = [name for name in LAYERS if ('data-' + name).encode('ascii') in tag[0]]
    check('infrared' not in flags or 'satellite' in flags)
    for flag in flags:
        for name in LAYERS[flag]:
            if name == 'borders.geojson':
                borders = document(world / name)
                check(borders['type'] == 'FeatureCollection' and isinstance(borders['features'], list)
                      and isinstance(borders['labels'], list))
                continue
            image = copy(world / name)
            check(len(image) <= 8 * 1024 * 1024)
            if name == 'clouds.txt':
                check(re.fullmatch(rb'[0-9]{1,12}', image))
            elif name.endswith('.png'):
                check(image.startswith(b'\x89PNG\r\n\x1a\n') and image.endswith(b'IEND\xaeB`\x82'))
            else:
                check(image.startswith(b'\xff\xd8') and image.endswith(b'\xff\xd9'))
    for folder in source.iterdir():
        if folder in (world, source / 'index.html'):
            continue
        identifier(folder.name)
        check({p.name for p in folder.iterdir()} == {'index.html', 'manifest.webmanifest', 'sw.js', 'data', 'assets'})
        data = folder / 'data'
        check({p.name for p in data.iterdir()} == {'snapshots', 'latest.json'})
        latest = document(data / 'latest.json')
        check(set(latest) == {'version', 'snapshot', 'generated', 'assets'})
        check(all(re.fullmatch(r'[a-f0-9]{16}\.json', p.name) and p.is_file()
                  for p in (data / 'snapshots').iterdir()))
        check(re.fullmatch(r'data/snapshots/[a-f0-9]{16}\.json', latest['snapshot']))
        report = document(folder / latest['snapshot'])
        history = report.get('history', [])
        check(isinstance(history, list) and len(history) <= 73)
        previous = -1
        for row in history:
            check(isinstance(row, dict) and set(row) == {'time', 'snapshot'})
            stamp, name = row['time'], row['snapshot']
            check(type(stamp) is int and previous < stamp <= latest['generated'] <= stamp + 72 * 3600)
            check(isinstance(name, str) and re.fullmatch(r'data/snapshots/[a-f0-9]{16}\.json', name))
            body = copy(folder / name)
            check(digest(body) == Path(name).stem)
            frame = json.loads(body, object_hook=public_fields)
            check(frame['received'] == stamp and frame['region']['id'] == report['region']['id']
                  and 'history' not in frame)
            previous = stamp
        prefix = latest['assets']
        check(re.fullmatch(r'assets/[a-f0-9]{16}/', prefix))
        page = (publish.ROOT / 'viewer/index.html').read_bytes().replace(b'@ASSETS@', prefix.encode('ascii'))
        copy(folder / 'index.html', page.replace(b'@WORLD@', b''))
        copy(folder / 'sw.js', (publish.ROOT / 'viewer/sw.js').read_bytes())
        manifest = document(folder / 'manifest.webmanifest')
        check(manifest['short_name'] == report['region']['name'] and manifest['start_url'] == './')
        bundle = folder / prefix
        document(bundle / 'land.geojson')
        files = publish.assets({}, land=target / folder.name / prefix / 'land.geojson')
        for directory in (folder / 'assets').iterdir():
            check(re.fullmatch(r'[a-f0-9]{16}', directory.name))
            for path in directory.iterdir():
                check(path.is_file() and (path.name in files or re.fullmatch(IMAGE, path.name)))
        for product in report.get('products', []):
            name = product['file']
            check(re.fullmatch(IMAGE, name))
            files[name] = None
        if (bundle / 'satellite.jpg').is_file():
            files['satellite.jpg'] = None
        checksum = hashlib.sha256()
        for name in sorted(files):
            body = copy(bundle / name, files[name])
            if name.startswith('product-'):
                check(digest(body) == name[8:24])
            checksum.update(name.encode('ascii'))
            checksum.update(body)
        check(checksum.hexdigest()[:16] == bundle.name)
        check(prepare_world.report(target / folder.name))
    entries = prepare_world.reports(target)
    check(entries)
    page = prepare_world.render(entries)
    for flag in flags:
        page = page.replace('id="map"', 'id="map" data-' + flag)
    check(index == page.encode('ascii', errors='xmlcharrefreplace'))


def sync(source, host, path):
    if not re.fullmatch(r'(?:[A-Za-z0-9_][A-Za-z0-9_-]*@)?[A-Za-z0-9][A-Za-z0-9_.-]*', host):
        raise ValueError('Use an SSH host or user@host.')
    if not re.fullmatch(r'/?[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*/?', path):
        raise ValueError('Use a remote directory without spaces or special characters.')
    with TemporaryDirectory() as work:
        stage(source, Path(work))
        subprocess.run(['rsync', '--recursive', '--checksum', '--delay-updates', '--no-links',
                        '--rsh', SSH, '--', work + '/', host + ':' + path.rstrip('/') + '/'], check=True)


def main():
    parser = argparse.ArgumentParser(description='Send a static world map to an existing server over SSH.')
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--host', required=True)
    parser.add_argument('--path', required=True)
    args = parser.parse_args()
    try:
        sync(args.source, args.host, args.path)
    except subprocess.CalledProcessError:
        parser.error('The transfer failed. Check SSH and the remote directory.')
    except (OSError, ValueError, TypeError, KeyError):
        parser.error('Check the world export and the destination.')


if __name__ == '__main__':
    main()
