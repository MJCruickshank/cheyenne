import argparse
from collections import deque
from contextlib import closing
import fcntl
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

SLUGS = dict(cuba='cu', curacao='cw', taiwan='tw', sudan='sd', israel='il', ukraine='ua')
GEOGRAPHY = {
    'ne_10m_admin_0_boundary_lines_land.zip': '16ead035f539c8b6c23650c5845d86ad3556553e7456bdf9b4730210f26aacbe',
    'ne_10m_admin_0_countries.zip': 'ce1ac7036499a0edd641fbc093cd209a98f96a49d2eca8480aaacad35138a7f6',
    'ne_10m_lakes.zip': '0803a06f9c3cb4671d89b68c48b142aad9366ba40f665245e12a913fbc61722a',
    'ne_10m_land.zip': 'e547d749445eaa0964aba76738090ec88f5e63c4585122170f98c67a7ea922dc',
    'ne_10m_populated_places_simple.zip': '2963ee08f7743f13f37d5243acd77a2f7a510e26a36c7e04b920f1b381f2b251',
    'ne_10m_rivers_lake_centerlines.zip': 'ded71b01870855ccfe19b51f2ec14c9bb48fae23c0e9f3c11974d426433b5c38',
}


def prepare_files(folder, offline):
    from sitrep.collector import write_file
    for name, expected in GEOGRAPHY.items():
        path = folder / name
        if path.is_symlink():
            raise ValueError('Remove the link from the map cache.')
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f'Check the cached file {path}.')
            continue
        if offline:
            raise ValueError(f'Missing {path}. Run the world map online once.')
        group = 'cultural' if name.startswith(('ne_10m_admin_', 'ne_10m_populated_')) else 'physical'
        url = f'https://naturalearth.s3.amazonaws.com/10m_{group}/{name}'
        print('Get', name, flush=True)
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(16 * 1024 * 1024 + 1)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f'Check the Natural Earth version for {name}.')
        write_file(path, data)


def profiles(folder):
    from sitrep.collector import write_file
    from sitrep.regions import load_region
    for source in sorted((ROOT / 'regions').glob('*.json')):
        name = source.stem
        if name == 'jamaica':
            continue
        slug = SLUGS.get(name, name)
        path = folder / (slug + '.json')
        if not path.exists():
            region = json.loads(source.read_bytes())
            region.update(id=slug, aircraft_source='adsbfi', compare_aircraft=True, rotate_comparisons=True,
                          include_ground=True, publish_tracks=True, publish_last_seen=True, show_saved_traffic=True,
                          compact_controls=True, orbits=True, satellite=True, satellite_history=3,
                          aishub_counts='maritime' in region['layers'])
            if name in ('cuba', 'curacao', 'taiwan', 'sudan', 'israel', 'caracas', 'ukraine', 'redsea',
                        'greatlakes', 'myanmar'):
                region['bgp'] = True
                region['layers'].append('internet')
            if name == 'cuba':
                region['airspace'] = dict(states=['FL'], centers=['ZMA'], sections=['CU'])
                region['layers'].append('advisory')
            if name == 'area51':
                region['airspace'] = dict(states=['NV'], centers=['ZLA'])
            write_file(path, json.dumps(region, indent=2).encode('ascii'))
        if path.is_symlink():
            raise ValueError('Use a regular file for each region.')
        region = load_region(path)
        if region['id'] != slug:
            raise ValueError(f'Keep the region ID {slug} in {path}.')
        yield path, region


def login(state, reset):
    from tools import serve_world
    accounts = state / 'accounts.json'
    if reset or not accounts.exists():
        if not sys.stdout.isatty():
            raise ValueError('Use an interactive terminal to create the two passwords.')
        with tempfile.TemporaryDirectory(dir=state) as d:
            path = Path(d) / 'accounts.json'
            logins = serve_world.create_accounts(path)
            path.replace(accounts)
            print('Save these local logins. The program shows the passwords once.')
            for role, password in logins.items():
                print(role, password, flush=True)
    return serve_world.accounts(accounts)


def certificate(state):
    key, cert = state / 'localhost.key', state / 'localhost.crt'
    if not key.exists() or not cert.exists() or subprocess.run(
            ['openssl', 'x509', '-in', cert, '-noout', '-checkend', '86400'],
            stdout=subprocess.DEVNULL).returncode:
        with tempfile.TemporaryDirectory(dir=state) as d:
            k, c = Path(d) / 'key', Path(d) / 'cert'
            subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'ec',
                            '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '180',
                            '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1',
                            '-addext', 'extendedKeyUsage=serverAuth', '-addext', 'basicConstraints=critical,CA:FALSE',
                            '-keyout', k, '-out', c], check=True)
            k.replace(key)
            c.replace(cert)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, key)
    subprocess.run(['openssl', 'x509', '-in', cert, '-noout', '-sha256', '-fingerprint'], check=True)
    return tls


def export(region, world):
    from sitrep import publish, store
    from sitrep.collector import adapters
    slug = region['id']
    sources = [s for s, worker in adapters(region)]
    with closing(store.connect(world.parent / 'data/sitrep' / (slug + '.db'))) as db:
        publish.export(db, region, sources, world / slug, world=True, history=True, save_flights=True)


def globe(world, folder, offline, infrared=False):
    from tools import prepare_world
    land = folder / 'ne_10m_land.zip'
    tiles = ['earth.jpg'] + [f'earth-1-{x}-{y}.jpg' for x in range(2) for y in range(2)]
    images = not offline or all((folder / 'earth' / name).is_file() for name in tiles)
    try:
        prepare_world.build(world, land, borders=True, satellite=images, infrared=infrared)
    except (HTTPException, OSError, ValueError) as error:
        if not images:
            raise
        print('Use the outline map until the images are available.', type(error).__name__)
        prepare_world.build(world, land, borders=True)


def attempt(function, *args):
    try:
        function(*args)
    except Exception as error:
        print(function.__name__, type(error).__name__, 'Keep the last available data.', file=sys.stderr)


def updates(regions, world, folder, stamp):
    from tools import collect_regions, prepare_imagery
    from sitrep import airspace, orbit_feed
    next_pass = next_earth = 0
    queue = deque(regions)
    while True:
        time.sleep(2)
        if not collect_regions.active(stamp):
            next_pass = 0
            continue
        if time.monotonic() < next_pass:
            continue
        next_pass = time.monotonic() + 120
        for _ in range(len(queue)):
            if not collect_regions.active(stamp):
                break
            path, region = queue[0]
            attempt(collect_regions.run, [path], stamp)
            attempt(export, region, world)
            queue.rotate(-1)
        else:
            queue.rotate(-1)
        if collect_regions.active(stamp) and time.monotonic() >= next_earth:
            next_earth = time.monotonic() + 900
            attempt(globe, world, folder, False, True)
            if collect_regions.active(stamp):
                attempt(orbit_feed.refresh_orbits)
            for path, region in regions:
                if not collect_regions.active(stamp):
                    break
                if region.get('airspace'):
                    attempt(airspace.refresh_airspace, region)
                if region.get('satellite') and collect_regions.active(stamp):
                    attempt(prepare_imagery.refresh_imagery, region)
                attempt(export, region, world)


def private(folder):
    path = Path(folder).resolve() / 'cheyenne-world'
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError(f'Use a private directory with mode 0700 for {path}.')
    return path


def run(args):
    state = private(os.getenv('XDG_STATE_HOME') or Path.home() / '.local/state')
    cache = private(os.getenv('XDG_CACHE_HOME') or Path.home() / '.cache')
    os.environ.update(CHEYENNE_STATE=str(state), CHEYENNE_CACHE=str(cache))
    if not os.environ.get('CHEYENNE_SSN_URL'):
        os.environ.setdefault('CHEYENNE_ORBIT_SOURCE', 'celestrak')
    from tools import prepare_map, serve_world
    from sitrep import store
    from sitrep.collector import write_file
    from sitrep.regions import map_path
    world, folder, stamp = state / 'world', cache / 'sitrep', state / 'activity'
    with (state / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prepare_files(folder, args.offline)
        regions = list(profiles(state / 'profiles'))
        modified = max((folder / name).stat().st_mtime_ns for name in GEOGRAPHY)
        for path, region in regions:
            land = map_path(region['id'])
            if not land.exists() or land.stat().st_mtime_ns < max(modified, path.stat().st_mtime_ns):
                print('Prepare', region['name'], flush=True)
                write_file(land, store.encode(prepare_map.build(region, folder)).encode('ascii'))
            export(region, world)
        globe(world, folder, args.offline)
        tls = certificate(state)
        users = login(state, args.reset_logins)
        stamp.unlink(missing_ok=True)
        with serve_world.Server((args.bind, args.port), tls, world, users, activity=stamp, flights=True) as server:
            print(f'https://localhost:{args.port}/dynamic/world/', flush=True)
            if not args.offline:
                threading.Thread(target=updates, args=(regions, world, folder, stamp), daemon=True).start()
            server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Run the regional globe and flight log.')
    parser.add_argument('--offline', action='store_true', help='Use saved maps and reports only.')
    parser.add_argument('--port', type=int, default=9443)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--reset-logins', action='store_true', help='Replace both local passwords.')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Use a port from 1024 to 65535.')
    os.umask(0o077)
    try:
        run(args)
    except KeyboardInterrupt:
        pass
    except (HTTPException, OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
