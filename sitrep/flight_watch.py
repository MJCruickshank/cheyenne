from contextlib import closing, contextmanager
from hashlib import sha256
from itertools import chain
import json
import os
from pathlib import Path
import sqlite3
import time
import zlib

from .flight_routes import DAY, POINT_LIMIT, airline_codes, aliases, assessment, code, matching, preview, route_row
from .store import encode


LIMIT = 2 * 1024**3
MAX_WATCHES = 128
SCHEMA = """
CREATE TABLE IF NOT EXISTS watches(
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, value TEXT NOT NULL, active INTEGER NOT NULL,
    created INTEGER NOT NULL, updated INTEGER NOT NULL, UNIQUE(kind, value)
);
CREATE TABLE IF NOT EXISTS evidence(
    seq INTEGER PRIMARY KEY, watch INTEGER NOT NULL REFERENCES watches(id),
    item INTEGER NOT NULL, observed INTEGER NOT NULL, captured INTEGER NOT NULL,
    digest TEXT NOT NULL, body BLOB NOT NULL, flagged INTEGER NOT NULL,
    UNIQUE(watch,item,digest)
);
CREATE INDEX IF NOT EXISTS by_watch ON evidence(watch,seq);
CREATE TABLE IF NOT EXISTS latest(
    watch INTEGER NOT NULL, item INTEGER NOT NULL, seq INTEGER NOT NULL REFERENCES evidence(seq),
    observed INTEGER NOT NULL, flagged INTEGER NOT NULL, PRIMARY KEY(watch,item)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS recent ON latest(watch,observed DESC,seq DESC);
CREATE TABLE IF NOT EXISTS analysis(
    watch INTEGER PRIMARY KEY, checked INTEGER NOT NULL, body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS progress(
    watch INTEGER PRIMARY KEY, refreshed INTEGER NOT NULL, terms TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scans(
    id INTEGER PRIMARY KEY, checked INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS keep_versions BEFORE UPDATE ON evidence
BEGIN SELECT RAISE(ABORT,'Preserve original reports.'); END;
CREATE TRIGGER IF NOT EXISTS keep_reports BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT,'Preserve original reports.'); END;
"""


def append(db, wid, item, observed, captured, value, flagged):
    raw = encode(value).encode('ascii')
    digest = sha256(raw).hexdigest()
    cur = db.execute(
        'INSERT OR IGNORE INTO evidence(watch,item,observed,captured,digest,body,flagged) VALUES(?,?,?,?,?,?,?)',
        (wid, item, observed, captured, digest, zlib.compress(raw), flagged),
    )
    if not cur.rowcount:
        return False
    if item:
        db.execute(
            'INSERT OR REPLACE INTO latest VALUES(?,?,?,?,?)', (wid, item, cur.lastrowid, observed, flagged)
        )
    return True


def canonical(row):
    raw = zlib.decompress(row['body'])
    if sha256(raw).hexdigest() != row['digest']:
        raise ValueError('Check the preserved evidence.')
    return raw.decode('ascii')


def unpack(row):
    return json.loads(canonical(row))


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
        if request['action'] != 'pause' and self.archive.is_file() and self.archive.stat().st_size:
            self.scan(now, selected=wid)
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
            if changed.rowcount:
                db.execute('DELETE FROM progress WHERE watch=?', (ident,))
            return ident

    def preview(self, kind, value, now=None):
        return preview(self.archive, kind, value, now)

    def descriptor(self, row, airlines):
        return dict(row, active=bool(row['active']), aliases=aliases(row['kind'], row['value'], airlines))

    def pending(self):
        airlines = airline_codes(self.archive)
        with self.connect() as db:
            watches = db.execute('SELECT kind,value FROM watches WHERE active=1')
            return {term: [] for kind, value in watches for term in aliases(kind, value, airlines)}

    def scan(self, now=None, *, changes=None, selected=None):
        now = int(time.time()) if now is None else now
        if type(now) is not int or not 0 <= now <= 253402300799:
            raise ValueError('Check the scan time.')
        if (
            not self.archive.is_file()
            or self.archive.resolve() != self.archive
            or self.archive.stat().st_nlink != 1
        ):
            raise ValueError('Check the flight archive path.')
        airlines = airline_codes(self.archive)
        with self.connect() as db:
            watches = db.execute(
                'SELECT id FROM watches WHERE active=1 AND (? IS NULL OR id=?) ORDER BY id', (selected, selected)
            ).fetchall()
        with closing(sqlite3.connect(self.archive.as_uri() + '?mode=ro', uri=True, timeout=3)) as source:
            source.execute('PRAGMA trusted_schema=OFF')
            source.execute('PRAGMA query_only=ON')
            for (wid,) in watches:
                with self.connect(write=True) as db:
                    db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT * FROM watches WHERE id=? AND active=1', (wid,)).fetchone()
                    if row:
                        self.capture(db, source, self.descriptor(row, airlines), airlines, now, changes)
        if selected is None:
            with self.connect(write=True) as db:
                db.execute('INSERT OR REPLACE INTO scans VALUES(1,?)', (now,))

    def capture(self, db, source, watch, airlines, now, changes):
        wid, kind, terms = watch['id'], watch['kind'], watch['aliases']
        last = db.execute('SELECT refreshed,terms FROM progress WHERE watch=?', (wid,)).fetchone()
        refresh = changes is None or not last or not 0 <= now - last[0] < 3600 or last[1] != encode(terms)
        changed = False
        for term in terms:
            records = (changes or {}).get(term, ())
            if refresh:
                rows = source.execute(
                    'SELECT l.item,r.body FROM lookup l JOIN reports r ON r.id=l.item '
                    'WHERE l.term=? AND l.observed<=? ORDER BY l.observed,l.item',
                    (term, now),
                )
                records = chain(records, ((item, json.loads(zlib.decompress(packed))) for item, packed in rows))
            for item, row in records:
                match = matching(row, kind, terms)
                if match:
                    changed |= append(db, wid, item, match['time'], now, row, bool(row.get('anomalies')))
        if refresh:
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?,?)', (wid, now, encode(terms)))
        prior = db.execute('SELECT checked FROM analysis WHERE watch=?', (wid,)).fetchone()
        if not changed and not refresh and prior and 0 <= now - prior[0] < 300:
            return
        reports = db.execute(
            'SELECT e.* FROM latest l JOIN evidence e ON e.seq=l.seq '
            'WHERE l.watch=? AND l.observed BETWEEN ? AND ? '
            'ORDER BY l.observed DESC,l.seq DESC LIMIT ?',
            (wid, now - 33 * DAY, now, POINT_LIMIT + 1),
        )
        points = []
        limited = False
        for i, record in enumerate(reports):
            if i >= POINT_LIMIT:
                limited = True
                break
            point = route_row(unpack(record), kind, terms)
            if point:
                points.append(point)
        result = assessment(points, now, limited, airlines)
        db.execute(
            'INSERT OR REPLACE INTO analysis VALUES(?,?,?)',
            (wid, now, zlib.compress(encode(result).encode('ascii'))),
        )
        if result['status'] == 'deviation':
            append(db, wid, 0, result['end'], now, result, True)

    def summary(self, db, row, airlines):
        wid = row['id']
        result = self.descriptor(row, airlines)
        counts = db.execute(
            'SELECT count(*) AS positions,coalesce(sum(flagged),0) AS flagged,'
            'min(observed) AS first,max(observed) AS last FROM latest WHERE watch=?',
            (wid,),
        ).fetchone()
        result.update(counts)
        result['versions'] = db.execute(
            'SELECT count(*) FROM evidence WHERE watch=? AND item>0', (wid,)
        ).fetchone()[0]
        result['saved_deviations'] = db.execute(
            'SELECT count(*) FROM evidence WHERE watch=? AND item=0', (wid,)
        ).fetchone()[0]
        data = db.execute('SELECT checked,body FROM analysis WHERE watch=?', (wid,)).fetchone()
        analysis = json.loads(zlib.decompress(data['body'])) if data else assessment([], int(time.time()), False)
        result.update(
            status=analysis['status'], reason=analysis['reason'], assessed_at=data['checked'] if data else None
        )
        return result, analysis

    def read(self, op, wid=None, after=0, through=None):
        airlines = airline_codes(self.archive)
        with self.connect() as db:
            db.execute('BEGIN')
            last = db.execute('SELECT checked FROM scans WHERE id=1').fetchone()
            state = dict(last_scan=last[0] if last else None, warning='')
            if op == 'list':
                watches = db.execute('SELECT * FROM watches ORDER BY active DESC,id').fetchall()
                return dict(state, watches=[self.summary(db, w, airlines)[0] for w in watches])
            if type(wid) is not int or not 1 <= wid <= MAX_WATCHES:
                raise ValueError('Select an existing watch.')
            row = db.execute('SELECT * FROM watches WHERE id=?', (wid,)).fetchone()
            if not row:
                raise ValueError('Select an existing watch.')
            watch, analysis = self.summary(db, row, airlines)
            if op == 'detail':
                records = db.execute(
                    'SELECT e.* FROM latest l JOIN evidence e ON e.seq=l.seq WHERE l.watch=? '
                    'ORDER BY l.observed DESC,l.seq DESC LIMIT 12',
                    (wid,),
                ).fetchall()
                recent = [dict(unpack(r), captured_at=r['captured'], sha256=r['digest']) for r in records]
                prior = db.execute(
                    'SELECT * FROM evidence WHERE watch=? AND item=0 ORDER BY seq DESC LIMIT 2', (wid,)
                )
                saved = [dict(analysis=unpack(r), captured_at=r['captured'], sha256=r['digest']) for r in prior]
                last = matching(recent[0], watch['kind'], watch['aliases']) if recent else None
                return dict(
                    state, watch=watch, analysis=analysis, recent=recent, saved_assessments=saved, last_match=last
                )
            if op != 'evidence':
                raise ValueError('Check the request.')
            maximum = db.execute('SELECT coalesce(max(seq),0) FROM evidence WHERE watch=?', (wid,)).fetchone()[0]
            through = maximum if through is None else through
            if type(after) is not int or type(through) is not int or not 0 <= after <= through <= maximum:
                raise ValueError('Check the evidence range.')
            data = db.execute(
                'SELECT * FROM evidence WHERE watch=? AND seq>? AND seq<=? ORDER BY seq LIMIT 101',
                (wid, after, through),
            )
            page = []
            size = 0
            cursor = None
            for r in data:
                entry = dict(sequence=r['seq'], captured_at=r['captured'], sha256=r['digest'])
                entry['canonical'] = canonical(r)
                entry['report' if r['item'] else 'analysis'] = json.loads(entry['canonical'])
                size += len(encode(entry))
                if page and (len(page) >= 100 or size > 1024 * 1024):
                    cursor = page[-1]['sequence']
                    break
                page.append(entry)
            return dict(
                state,
                format='cheyenne-watch-1',
                exported_at=int(time.time()),
                watch=watch,
                through=through,
                after=after,
                records=page,
                next=cursor,
                analysis=analysis,
                integrity='Check the SHA-256 digest of the ASCII bytes in each canonical field.',
                coverage='Reports can have gaps. An alert does not show the cause.',
            )
