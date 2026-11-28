"""
CHEYENNE - AIS recording areas: a short archive of ship positions, so that a satellite image can
be compared with where ships said they were when it was taken.

Free AIS feeds are live only; satellite images reach the archives hours later. While at least one
recording area is defined, the AIS feeds keep running with no browser open, and every position
report inside an area is saved here (at most one point per ship per minute, unless it moved), with
each ship's identity. Points are kept for RETAIN_DAYS. The times at which recording was actually
receiving are logged as sessions, so a query can tell "nothing was broadcasting" from "nothing was
being recorded".

Stored in data/ais-archive.db (SQLite).
"""

import json
import math
import os
import sqlite3
import threading
import time

RETAIN_DAYS = 7
MIN_GAP = 60                     # seconds between stored points per ship...
MIN_MOVE_DEG = 0.001             # ...unless it moved roughly this far (about 100 m)
MAX_AREAS = 12
MAX_AREA_SQ_DEG = 30             # about 600 x 550 km at the equator
SESSION_SLACK = 120              # a gap shorter than this does not end a recording session
COVER_WINDOW = 1800              # an area counts as covered at a time if...
COVER_SHIPS = 2                  # ...at least this many ships reported in it within COVER_WINDOW


class Archive:
    def __init__(self, root, log):
        self.log = log
        self.path = os.path.join(root, "data", "ais-archive.db")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS areas (id INTEGER PRIMARY KEY, name TEXT, w REAL, s REAL, e REAL, n REAL, created REAL);
            CREATE TABLE IF NOT EXISTS pos (mmsi INTEGER, t REAL, lat REAL, lon REAL, sog REAL, cog REAL);
            CREATE INDEX IF NOT EXISTS pos_t ON pos (t);
            CREATE INDEX IF NOT EXISTS pos_m ON pos (mmsi, t);
            CREATE TABLE IF NOT EXISTS ships (mmsi INTEGER PRIMARY KEY, name TEXT, type INTEGER, length REAL, beam REAL,
                                              imo INTEGER, call TEXT, t REAL);
            CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, start REAL, end REAL);
        """)
        try:
            self.db.execute("ALTER TABLE areas ADD COLUMN poly TEXT")        # polygon areas, added later
        except sqlite3.OperationalError:
            pass
        self.areas = []
        for r in self.db.execute("SELECT id, name, w, s, e, n, created, poly FROM areas ORDER BY id"):
            a = dict(zip(("id", "name", "w", "s", "e", "n", "created"), r[:7]))
            a["poly"] = json.loads(r[7]) if r[7] else None
            self.areas.append(a)
        self.pending, self.statics = [], {}
        self.last = {}                   # mmsi -> (t, lat, lon) of the last stored point
        self.seen = set()                # ships with a stored point, whose identity is worth keeping
        self.session = None              # [id, start, end] while receiving
        self.last_prune = 0.0

    # ------------------------------------------------------------------ areas

    def recording(self):
        return bool(self.areas)

    def union_box(self):
        if not self.areas:
            return None
        return (min(a["w"] for a in self.areas), min(a["s"] for a in self.areas),
                max(a["e"] for a in self.areas), max(a["n"] for a in self.areas))

    def add_area(self, name, box=None, poly=None):
        if poly is not None:
            if not isinstance(poly, list) or not 4 <= len(poly) <= 200:
                raise ValueError("polygon must have 3 to 199 corners")
            poly = [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in poly]
            box = [min(p[0] for p in poly), min(p[1] for p in poly), max(p[0] for p in poly), max(p[1] for p in poly)]
        if box is None:
            raise ValueError("an area needs a bbox or a polygon")
        w, s, e, n = [float(v) for v in box]
        if not all(math.isfinite(v) for v in (w, s, e, n)) or not (-180 <= w < e <= 180 and -85 <= s < n <= 85):
            raise ValueError("area must be west,south,east,north within one hemisphere of longitude")
        if (e - w) * (n - s) > MAX_AREA_SQ_DEG:
            raise ValueError("area too large: zoom in (at most %d square degrees)" % MAX_AREA_SQ_DEG)
        if len(self.areas) >= MAX_AREAS:
            raise ValueError("at most %d recording areas" % MAX_AREAS)
        name = (str(name or "").strip() or "AREA")[:40].upper()
        with self.lock:
            cur = self.db.execute("INSERT INTO areas (name, w, s, e, n, created, poly) VALUES (?,?,?,?,?,?,?)",
                                  (name, w, s, e, n, time.time(), json.dumps(poly) if poly else None))
            self.db.commit()
            self.areas.append({"id": cur.lastrowid, "name": name, "w": w, "s": s, "e": e, "n": n, "created": time.time(), "poly": poly})
        self.log("ais: recording area added -", name, [round(v, 3) for v in (w, s, e, n)])

    def remove_area(self, area_id):
        with self.lock:
            self.db.execute("DELETE FROM areas WHERE id = ?", (int(area_id),))
            self.db.commit()
            self.areas = [a for a in self.areas if a["id"] != int(area_id)]

    def _inside(self, lat, lon):
        for a in self.areas:
            if a["s"] <= lat <= a["n"] and a["w"] <= lon <= a["e"] and (not a["poly"] or in_ring(lon, lat, a["poly"])):
                return True
        return False

    # ------------------------------------------------------------------ ingest (called from the feeds' threads)

    def offer(self, mmsi, t, lat, lon, sog, cog):
        if not self.areas or not self._inside(lat, lon):
            return
        prev = self.last.get(mmsi)
        if prev and t - prev[0] < MIN_GAP and abs(lat - prev[1]) + abs(lon - prev[2]) < MIN_MOVE_DEG:
            return
        self.last[mmsi] = (t, lat, lon)
        self.seen.add(mmsi)
        self.pending.append((mmsi, t, lat, lon, sog, cog))

    def offer_static(self, mmsi, ship):
        if mmsi in self.seen:
            self.statics[mmsi] = dict(ship)

    def swap(self):
        """Take the points and identities waiting to be written (the caller holds the feeds' lock)."""
        rows, self.pending = self.pending, []
        statics, self.statics = self.statics, {}
        return rows, statics

    def tick(self, rows, statics, receiving, now):
        """Called every few seconds: write points, log the recording session, prune old data."""
        with self.lock:
            if rows:
                self.db.executemany("INSERT INTO pos VALUES (?,?,?,?,?,?)", rows)
            for mmsi, s in statics.items():
                self.db.execute("INSERT OR REPLACE INTO ships VALUES (?,?,?,?,?,?,?,?)",
                                (mmsi, s.get("name"), s.get("type"), s.get("length"), s.get("beam"), s.get("imo"), s.get("call"), now))
            if receiving and self.areas:
                if self.session and now - self.session[2] <= SESSION_SLACK:
                    self.session[2] = now
                    self.db.execute("UPDATE sessions SET end = ? WHERE id = ?", (now, self.session[0]))
                else:
                    cur = self.db.execute("INSERT INTO sessions (start, end) VALUES (?, ?)", (now, now))
                    self.session = [cur.lastrowid, now, now]
            if now - self.last_prune > 3600:
                self.last_prune = now
                cut = now - RETAIN_DAYS * 86400
                self.db.execute("DELETE FROM pos WHERE t < ?", (cut,))
                self.db.execute("DELETE FROM sessions WHERE end < ?", (cut,))
                if len(self.last) > 200000:
                    self.last = {k: v for k, v in self.last.items() if now - v[0] < 3600}
            self.db.commit()

    # ------------------------------------------------------------------ queries

    def summary(self):
        now = time.time()
        with self.lock:
            n, first = self.db.execute("SELECT COUNT(*), MIN(t) FROM pos").fetchone()
            ships = self.db.execute("SELECT COUNT(DISTINCT mmsi) FROM pos").fetchone()[0]
            sessions = self.db.execute("SELECT start, end FROM sessions WHERE end > ? ORDER BY start", (now - RETAIN_DAYS * 86400,)).fetchall()
        hours = sum(e - s for s, e in sessions) / 3600
        try:
            size = os.path.getsize(self.path) + (os.path.getsize(self.path + "-wal") if os.path.exists(self.path + "-wal") else 0)
        except OSError:
            size = 0
        areas = []
        for a in self.areas:
            with self.lock:
                ships, last = self.db.execute("SELECT COUNT(DISTINCT mmsi), MAX(t) FROM pos WHERE t > ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                                              (now - 3600, a["s"], a["n"], a["w"], a["e"])).fetchone()
            areas.append({**a, "created": round(a["created"] * 1000), "shipsHour": ships, "last": round(last * 1000) if last else None})
        return {
            "areas": areas,
            "points": n, "ships": ships, "since": round(first * 1000) if first else None,
            "hours": round(hours, 1), "bytes": size, "retainDays": RETAIN_DAYS,
            "receiving": bool(self.session and now - self.session[2] < 30),
            "maxAreas": MAX_AREAS, "maxSqDeg": MAX_AREA_SQ_DEG,
        }

    def covered(self, t, box):
        """
        Recording areas around the middle of `box`, and whether they really had AIS at time t: the
        recording was running, and at least COVER_SHIPS ships reported inside the area within
        COVER_WINDOW. (The feeds may be running without covering this part of the world.)
        """
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        areas = [a for a in self.areas if a["w"] <= cx <= a["e"] and a["s"] <= cy <= a["n"] and a["created"] <= t + 60
                 and (not a["poly"] or in_ring(cx, cy, a["poly"]))]
        if not areas:
            return [], False, 0
        ships = 0
        with self.lock:
            hit = self.db.execute("SELECT 1 FROM sessions WHERE start - ? <= ? AND end + ? >= ? LIMIT 1",
                                  (SESSION_SLACK, t, SESSION_SLACK, t)).fetchone()
            for a in areas:
                rows = self.db.execute("SELECT mmsi, lat, lon FROM pos WHERE t BETWEEN ? AND ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                                       (t - COVER_WINDOW, t + COVER_WINDOW, a["s"], a["n"], a["w"], a["e"])).fetchall()
                ships = max(ships, len({m for m, la, lo in rows if not a["poly"] or in_ring(lo, la, a["poly"])}))
        return [a["name"] for a in areas], bool(hit) and ships >= COVER_SHIPS, ships

    def points(self, t0, t1, box):
        w, s, e, n = box
        with self.lock:
            rows = self.db.execute("SELECT mmsi, t, lat, lon, sog, cog FROM pos WHERE t BETWEEN ? AND ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                                   (t0, t1, s, n, w, e)).fetchall()
            ids = {r[0] for r in rows}
            statics = {}
            for i in range(0, len(ids), 500):
                chunk = list(ids)[i:i + 500]
                for r in self.db.execute("SELECT mmsi, name, type, length, beam, imo, call FROM ships WHERE mmsi IN (%s)" % ",".join("?" * len(chunk)), chunk):
                    statics[r[0]] = dict(zip(("name", "type", "length", "beam", "imo", "call"), r[1:]))
        return rows, statics


def in_ring(lon, lat, ring):
    """Even-odd test: is (lon, lat) inside the closed ring of [lon, lat] points?"""
    inside = False
    for i in range(len(ring) - 1):
        (x1, y1), (x2, y2) = ring[i], ring[i + 1]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside
