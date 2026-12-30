from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import time

from .flight_routes import DAY, POINT_LIMIT, airline_codes, aliases, assessment, code, matching, preview, route_row


LIMIT = 2 * 1024**3
MAX_WATCHES = 128
SCHEMA = """
CREATE TABLE IF NOT EXISTS watches(
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, value TEXT NOT NULL, active INTEGER NOT NULL,
    created INTEGER NOT NULL, updated INTEGER NOT NULL, UNIQUE(kind, value)
);
"""


class WatchStore:
    @classmethod
    def for_archive(cls, folder):
        folder = Path(folder)
        return cls(folder / 'watches', folder / 'flights.db')

    def __init__(self, directory, archive, limit=LIMIT):
        if type(limit) is not int or limit < 65536:
            raise ValueError('Check the limit for preserved reports.')
        self.limit = limit
        root = Path(directory).absolute()
        self.archive = Path(archive).absolute()
        if root.resolve() != root or self.archive.resolve() != self.archive:
            raise ValueError('Use paths without links for the watchlist and the archive.')
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == 'posix' and root.stat().st_mode & 0o077:
            raise ValueError('Use a private directory for the watchlist.')
        self.path = root / 'preserved.db'
        if not self.path.exists() and not self.path.is_symlink():
            self.path.touch(mode=0o600)
        with self.connect(write=True) as db:
            self.path.chmod(0o600)
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self, write=False):
        for suffix in ('', '-journal', '-wal', '-shm'):
            path = self.path.with_name(self.path.name + suffix)
            if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
                raise ValueError('Use regular files without links for the watchlist.')
        uri = self.path.as_uri() + ('?mode=rw' if write else '?mode=ro')
        with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA temp_store=MEMORY')
            if write:
                pages = self.limit // db.execute('PRAGMA page_size').fetchone()[0]
                db.execute('PRAGMA max_page_count=' + str(pages))
            else:
                db.execute('PRAGMA query_only=ON')
            with db:
                yield db

    def change(self, request, now=None):
        now = int(time.time()) if now is None else now
        if not isinstance(request, dict) or type(now) is not int or not 0 <= now <= 253402300799:
            raise ValueError('Check the watch change.')
        wid = self._change(request, now)
        return wid

    def _change(self, request, now):
        action = request.get('action')
        with self.connect(write=True) as db:
            db.execute('BEGIN IMMEDIATE')
            if action == 'add' and set(request) == {'action', 'kind', 'value'}:
                kind = request['kind']
                value = code(kind, request['value'], airline_codes(self.archive))
                prev = db.execute('SELECT id FROM watches WHERE kind=? AND value=?', (kind, value)).fetchone()
                if not prev:
                    if db.execute('SELECT count(*) FROM watches').fetchone()[0] >= MAX_WATCHES:
                        raise ValueError('The watchlist is full.')
                    return db.execute(
                        'INSERT INTO watches(kind,value,active,created,updated) VALUES(?,?,1,?,?)',
                        (kind, value, now, now),
                    ).lastrowid
                ident = prev[0]
                active = True
            elif action in ('resume', 'pause') and set(request) == {'action', 'id'} and type(request['id']) is int:
                ident = request['id']
                active = action == 'resume'
            else:
                raise ValueError('Check the watch change.')
            if (
                not 1 <= ident <= MAX_WATCHES
                or not db.execute('SELECT 1 FROM watches WHERE id=?', (ident,)).fetchone()
            ):
                raise ValueError('The watch does not exist.')
            changed = db.execute(
                'UPDATE watches SET active=?,updated=? WHERE id=? AND active!=?', (active, now, ident, active)
            )
            return ident

    def preview(self, kind, value, now=None):
        return preview(self.archive, kind, value, now)

    def descriptor(self, row, airlines):
        return dict(row, active=bool(row['active']), aliases=aliases(row['kind'], row['value'], airlines))

