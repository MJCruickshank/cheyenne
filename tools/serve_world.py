import argparse
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import ssl
import stat
import sys
import threading
import zlib
from urllib.parse import parse_qsl

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sitrep import flight_archive, publish, regional_analysis
from sitrep.flight_links import unique_fields
from sitrep.flight_review import review
from sitrep.flight_watch import WatchStore
from sitrep.products import _read
from sitrep.regions import identifier
from sitrep.store import encode
from tools import prepare_world
from tools.sync_world import IMAGE, LAYERS


WORLD = '/dynamic/world/'
FLIGHTS = '/dynamic/flights/'
PAGES = {'': 'flights.html', 'flights.js': 'flights.js', 'flights.css': 'flights.css',
         'flight-review.js': 'flight-review.js', 'flight-review.css': 'flight-review.css'}
TYPES = {'.js': 'text/javascript', '.geojson': 'application/geo+json', '.webmanifest': 'application/manifest+json'}


def digest(password):
    return hashlib.sha256(password.encode('ascii')).hexdigest()


def create_accounts(path):
    users = {role: secrets.token_urlsafe(24) for role in ('reader', 'writer')}
    if users['reader'] == users['writer']:
        raise ValueError('Generate two different passwords.')
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
        json.dump({role: digest(password) for role, password in users.items()}, stream)
    return users


def accounts(path):
    if path.stat().st_mode & 0o077:
        raise ValueError('Permit only the owner to read the account file.')
    users = json.loads(_read(path, 512), object_pairs_hook=unique_fields)
    if (not isinstance(users, dict) or set(users) != {'reader', 'writer'} or users['reader'] == users['writer']
            or not all(isinstance(h, str) and re.fullmatch('[a-f0-9]{64}', h) for h in users.values())):
        raise ValueError('Create a separate password for each account.')
    return users


def allowed(parts, world, region):
    if parts == ['index.html']:
        return True
    if len(parts) == 2 and parts[0] == 'world-assets':
        return parts[1] in world
    if len(parts) < 2:
        return False
    identifier(parts[0])
    path = '/'.join(parts[1:])
    if path in ('index.html', 'manifest.webmanifest', 'data/latest.json'):
        return True
    if re.fullmatch(r'data/snapshots/[a-f0-9]{16}\.json', path):
        return True
    return (len(parts) == 4 and parts[1] == 'assets' and re.fullmatch('[a-f0-9]{16}', parts[2])
            and (parts[3] in region or re.fullmatch(IMAGE, parts[3])))


def load(root, parts):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for folder in parts[:-1]:
            child = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(file, 'rb') as stream:
        info = os.fstat(file)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 64 * 1024 * 1024:
            raise ValueError('Select a regular map file.')
        return stream.read(info.st_size)


class Server(ThreadingHTTPServer):
    def __init__(self, address, tls, root, users, activity=None, flights=False):
        publish.check_output(root)
        if root.resolve(strict=True) != root.absolute() or not (root / 'index.html').is_file():
            raise ValueError('Select a world export without links.')
        if activity and (activity.resolve().is_relative_to(root.resolve()) or activity.is_symlink()):
            raise ValueError('Keep the activity file outside the site.')
        self.root = root.resolve()
        self.world = {p.name for p in prepare_world.assets()}.union({'land.geojson'}, *LAYERS.values())
        self.region = set(publish.reader_assets()) | {'land.geojson'}
        self.tls = tls
        self.users = users
        self.slots = threading.BoundedSemaphore(16)
        self.queries = threading.BoundedSemaphore(3)
        self.activity = activity
        self.archive = flight_archive.directory() if flights else None
        self.watches = WatchStore.for_archive(self.archive) if flights else None
        super().__init__(address, Reader)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            request.settimeout(12)
            with self.tls.wrap_socket(request, server_side=True) as secure:
                self.finish_request(secure, address)
                secure.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        finally:
            request.close()
            self.slots.release()

    def mark_active(self):
        if not self.activity:
            return
        try:
            fd = os.open(self.activity, os.O_WRONLY | os.O_CREAT | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600)
            try:
                info = os.fstat(fd)
                if info.st_nlink == 1 and stat.S_ISREG(info.st_mode):
                    os.utime(fd)
            finally:
                os.close(fd)
        except OSError:
            print('Cannot update the activity file.', file=sys.stderr)


class Reader(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data=b'', kind='text/plain'):
        self.send_response_only(status)
        if status == 401:
            self.send_header('WWW-Authenticate', 'Basic realm="World"')
        if status == 303:
            self.send_header('Location', WORLD)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                         "object-src 'none'; form-action 'self'; img-src 'self' data: blob:; style-src 'self' "
                         "'unsafe-inline'; worker-src blob:; connect-src 'self' blob:")
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self.reply(code)

    def authorized(self):
        fields = self.headers.get_all('Authorization', [])
        if len(fields) != 1 or not fields[0].startswith('Basic '):
            return False
        try:
            user, password = base64.b64decode(fields[0][6:], validate=True).decode('ascii').split(':', 1)
        except ValueError:
            return False
        return user == 'reader' and secrets.compare_digest(digest(password), self.server.users['reader'])

    def parse_request(self):
        if not super().parse_request():
            return False
        if not self.authorized():
            self.reply(401)
            return False
        if self.command == 'POST':
            lengths = self.headers.get_all('Content-Length', [])
            self.body = None
            if (len(lengths) == 1 and re.fullmatch('[0-9]{1,4}', lengths[0])
                    and 'Transfer-Encoding' not in self.headers and 'Expect' not in self.headers):
                body = self.rfile.read(int(lengths[0]))
                if len(body) == int(lengths[0]):
                    self.body = body
        return True

    def file(self, path):
        if path in ('/', '/dynamic', '/dynamic/', WORLD[:-1]):
            return self.reply(303)
        if self.server.archive and path.startswith(FLIGHTS):
            name = PAGES.get(path[len(FLIGHTS):])
            if not name:
                return self.reply(404)
            data = (publish.ROOT / 'viewer' / name).read_bytes()
            if name == 'flights.html' and self.command == 'GET':
                self.server.mark_active()
        elif path.startswith(WORLD):
            parts = path[len(WORLD):].split('/')
            if not parts[-1]:
                parts[-1] = 'index.html'
            if not allowed(parts, self.server.world, self.server.region):
                return self.reply(404)
            name = parts[-1]
            data = load(self.server.root, parts)
            if name in ('index.html', 'latest.json') and self.command == 'GET':
                self.server.mark_active()
            if name == 'index.html':
                mode = b'data-dynamic'
                if self.server.archive:
                    mode += b' data-flights="' + FLIGHTS.encode('ascii') + b'"'
                    mode += b' data-areas="' + FLIGHTS.encode('ascii') + b'areas.json"'
                data = data.replace(b'<html ', b'<html ' + mode + b' ', 1)
                if self.server.archive:
                    data = data.replace(b'<nav id="regions"', b'<a class="flight-log" href="../flights/">Flight log</a><nav id="regions"', 1)
        else:
            return self.reply(404)
        kind = TYPES.get(Path(name).suffix) or mimetypes.guess_type(name)[0] or 'application/octet-stream'
        self.reply(200, data, kind)

    def area(self, args):
        slug = identifier(args.pop('region'))
        load(self.server.root, [slug, 'data', 'latest.json'])
        return slug

    def query(self, op, args):
        if op in ('search', 'case'):
            shared = dict(start=int(args['start']), end=int(args['end']), region=args.get('region', ''))
            if op == 'case':
                if args.keys() - {'op', 'q', 'start', 'end', 'region'}:
                    raise ValueError('Use the full interval for the case.')
                return flight_archive.case_export(self.server.archive, args['q'], **shared)
            return flight_archive.search(self.server.archive, args.get('q', ''), anomalies=args.get('flags') == '1',
                                         before=args.get('before'), limit=50, **shared)
        watches = self.server.watches
        if op == 'preview':
            return watches.preview(args['kind'], args['q'])
        if op == 'list':
            return watches.read(op)
        if op in ('detail', 'evidence'):
            through = int(args['through']) if 'through' in args else None
            return watches.read(op, int(args['id']), int(args.get('after', 0)), through)
        raise ValueError('Select a flight log action.')

    def do_GET(self):
        path, _, query = self.path.partition('?')
        try:
            if self.server.archive and path in (FLIGHTS + 'data.json', FLIGHTS + 'review.json', FLIGHTS + 'areas.json'):
                pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=10)
                args = unique_fields(pairs)
                if not self.server.queries.acquire(blocking=False):
                    return self.reply(503)
                try:
                    kind = 'application/json'
                    if path == FLIGHTS + 'review.json':
                        kind, data = review(self.server.archive, self.server.root, args)
                    elif path == FLIGHTS + 'areas.json':
                        if set(args) != {'region'}:
                            raise ValueError('Select one region.')
                        data = encode(regional_analysis.rules(self.area(args))).encode('ascii')
                    else:
                        data = encode(self.query(args['op'], args)).encode('ascii')
                finally:
                    self.server.queries.release()
                if self.command == 'GET':
                    self.server.mark_active()
                return self.reply(200, data, kind)
            self.file(path)
        except (KeyError, ValueError, OverflowError):
            self.reply(400)
        except (FileNotFoundError, NotADirectoryError):
            self.reply(404)
        except (OSError, sqlite3.Error, zlib.error):
            self.reply(503)

    do_HEAD = do_GET

    def do_POST(self):
        area = self.path == FLIGHTS + 'areas.json'
        if not self.server.archive or (not area and self.path != FLIGHTS + 'change.json'):
            return self.reply(404)
        host = self.headers.get_all('Host', [])
        if (len(host) != 1 or self.headers.get_all('Origin') != ['https://' + host[0]]
                or self.headers.get_all('Content-Type') != ['application/json'] or 'Transfer-Encoding' in self.headers):
            return self.reply(403)
        if area and self.headers.get_all('X-Cheyenne-Watch') != ['1']:
            return self.reply(403)
        if self.body is None or len(self.body) > (4096 if area else 1024):
            return self.reply(413)
        try:
            change = json.loads(self.body.decode('ascii'), object_pairs_hook=unique_fields)
            if not isinstance(change, dict):
                return self.reply(400)
            user = change.pop('user')
            password = change.pop('password')
            if (user != 'writer' or not isinstance(password, str)
                    or not secrets.compare_digest(digest(password), self.server.users['writer'])):
                return self.reply(403)
            if area:
                slug = self.area(change)
                result = regional_analysis.change(slug, change)
            else:
                result = {'id': self.server.watches.change(change)}
            self.server.mark_active()
            self.reply(200, encode(result).encode('ascii'), 'application/json')
        except FileNotFoundError:
            self.reply(404)
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            self.reply(400)
        except (OSError, sqlite3.Error, zlib.error):
            self.reply(503)


def main():
    parser = argparse.ArgumentParser(description='Serve a world export over HTTPS on a separate port.')
    parser.add_argument('--accounts', type=Path, required=True)
    parser.add_argument('--init-accounts', action='store_true', help='Create two passwords and show them once.')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--cert', type=Path)
    parser.add_argument('--key', type=Path)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--activity', type=Path)
    parser.add_argument('--flights', action='store_true', help='Give readers access to the private flight archive.')
    args = parser.parse_args()
    try:
        if args.init_accounts:
            for role, password in create_accounts(args.accounts).items():
                print(role, password)
            return
        if not all((args.root, args.cert, args.key)) or not 1024 <= args.port <= 65535:
            parser.error('Supply --root, --cert, --key, and a port from 1024 to 65535.')
        for path in (args.accounts, args.cert, args.key):
            if path.resolve().is_relative_to(args.root.resolve()):
                parser.error('Keep the accounts and TLS files outside the site.')
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.key)
        with Server((args.bind, args.port), context, args.root, accounts(args.accounts),
                    args.activity, args.flights) as server:
            server.serve_forever()
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    os.umask(0o077)
    main()
