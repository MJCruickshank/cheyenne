"""
Intel: an offline gazetteer of GeoNames places in SQLite, built once in .cache/gazetteer, for turning
the place names in posts into coordinates. Standard library only.
"""

import csv
import hashlib
import io
import math
import os
import re
import sqlite3
import threading
import time
import unicodedata
import zipfile

KINDS = ["site", "settlement", "district", "region", "country", "sea"]   # how precisely a place is named

# Countries whose full GeoNames file is loaded (every village). Elsewhere only places over 500 people.
GAZ_COUNTRIES = ["UA", "RU", "BY", "MD", "IL", "PS", "LB", "SY", "IQ", "IR", "YE", "JO", "EG", "SA", "TR",
                 "KW", "QA", "AE", "BH", "OM",
                 "SD", "SS", "LY", "TD", "ML", "BF", "NE", "SO", "ET", "ER", "CD", "CF", "AF", "MM", "HT"]
GEONAMES = "https://download.geonames.org/export/dump/"
GAZ_VERSION = 2


def _dist_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742.0 * math.asin(min(1.0, math.sqrt(a)))


_KEEP_CODES = {
    "A": {"ADM1", "ADM2", "ADM3", "PCLI", "PCLD", "PCLS", "PCLF", "PCLIX", "TERR"},
    "S": {"AIRP", "AIRB", "AIRF", "PRT", "DAM", "PS", "PSH", "PSN", "BDG", "OILR", "INSM", "NVB", "RSTN"},
    "L": {"RGN", "MILB", "PRT", "OILF", "GASF"},
    "T": {"ISL", "ISLS", "PEN", "CAPE"},
    "H": {"SEA", "GULF", "STRT", "BAY", "RSV", "LK"},
}
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي", "ـ": None})
_SUFFIX = re.compile(
    r"\b(oblast|region|governorate|province|district|raion|rayon|municipality|city|town|village|"
    r"область|области|район|район[аі]|місто|город|село|селище|"
    r"محافظه|مدينه|قريه|بلده|قضاء|منطقه)\b")
_ARTICLE = re.compile(r"^(al|el|as|ash|an|ar|at|ad|az) ")


def norm(name):
    """Fold a place name to a comparison key (case, accents, apostrophes, hyphens, Arabic letter forms)."""
    s = unicodedata.normalize("NFKD", name.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.translate(_ARABIC).replace("ё", "е")
    s = re.sub(r"[ʼʻ’‘'`\"´]", "", s)
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE)
    return " ".join(s.split())


def name_keys(name):
    """Keys to try for one name, most literal first."""
    base = norm(name)
    if not base:
        return []
    keys = [base]
    bare = " ".join(_SUFFIX.sub(" ", base).split())
    if bare and bare != base:
        keys.append(bare)
    for k in list(keys):
        if _ARTICLE.match(k):
            keys.append(_ARTICLE.sub("", k))
        if k.startswith("ال") and len(k) > 4:
            keys.append(k[2:])
    return list(dict.fromkeys(keys))


class Gazetteer:
    def __init__(self, folder, http_get, log, countries=None):
        self.folder, self.http_get, self.log = folder, http_get, log
        if countries is None:
            countries = os.environ.get("CHEYENNE_GAZ_COUNTRIES", "").split(",")
        extra = sorted({c.strip().upper() for c in countries if c.strip()} - set(GAZ_COUNTRIES))
        if not all(re.fullmatch("[A-Z]{2}", c) for c in extra):
            raise ValueError("Use two letters for each country code.")
        self.countries = GAZ_COUNTRIES + extra
        suffix = "-" + hashlib.sha256(",".join(extra).encode()).hexdigest()[:16] if extra else ""
        self.path = os.path.join(folder, "geonames-v%d%s.db" % (GAZ_VERSION, suffix))
        self.ready, self.note, self.error = False, "NOT LOADED", None
        self._db, self._lock, self._building = None, threading.Lock(), False
        self._admin = {}
        self._estimates = {}              # (name key, country) -> first estimate, so repeat reports stack on one marker

    def ensure(self):
        """Open the gazetteer, building it in the background on first use."""
        if self._building or (self.ready and self._db_path == self.path):
            return
        if self.error and time.time() - self._failed < 900:      # do not retry a failed build on every request
            return
        if os.path.exists(self.path):
            return self._open(self.path)
        self._building = True
        # An older version keeps placing posts while the new one is built.
        older = [os.path.join(self.folder, "geonames-v%d.db" % v) for v in range(GAZ_VERSION - 1, 0, -1)]
        if self.countries != GAZ_COUNTRIES:
            older.insert(0, os.path.join(self.folder, "geonames-v%d.db" % GAZ_VERSION))
        older = next((p for p in older if os.path.exists(p)), None)
        if older and not self.ready:
            self._open(older)
        threading.Thread(target=self._build, daemon=True, name="gazetteer").start()

    _db_path = None
    _failed = 0.0

    def _open(self, path):
        db = sqlite3.connect(path, check_same_thread=False)
        admin = dict(db.execute("SELECT code, name FROM admin"))
        count = db.execute("SELECT COUNT(*) FROM place").fetchone()[0]
        with self._lock:
            old, self._db, self._admin, self._db_path = self._db, db, admin, path
        if old is not None:
            old.close()
        self.ready, self.note = True, "%d PLACES" % count

    def _download(self, name):
        path = os.path.join(self.folder, name)
        if not os.path.exists(path):
            data = self.http_get(GEONAMES + name, timeout=300)
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
        return path

    def _build(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            tmp = self.path + ".tmp"
            if os.path.exists(tmp):
                os.remove(tmp)
            db = sqlite3.connect(tmp)
            db.executescript(
                "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
                "CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL, fclass TEXT, fcode TEXT,"
                " cc TEXT, a1 TEXT, pop INTEGER);"
                "CREATE TABLE alias(key TEXT, id INTEGER, PRIMARY KEY(key, id)) WITHOUT ROWID;"
                "CREATE TABLE admin(code TEXT PRIMARY KEY, name TEXT);")
            busy = lambda text: None if self.ready else setattr(self, "note", text)   # keep the old count while it serves
            busy("DOWNLOADING GAZETTEER")
            with open(self._download("admin1CodesASCII.txt"), encoding="utf-8") as f:
                db.executemany("INSERT OR IGNORE INTO admin VALUES(?,?)",
                               [(r[0], r[1]) for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE) if len(r) > 1])
            files = [c + ".zip" for c in self.countries] + ["cities500.zip"]
            for i, name in enumerate(files):
                busy("BUILDING GAZETTEER %d/%d" % (i + 1, len(files)))
                self._load(db, self._download(name), full=name != "cities500.zip")
            db.commit()
            db.close()
            os.replace(tmp, self.path)
            for name in files:                        # the zips are no longer needed
                try:
                    os.remove(os.path.join(self.folder, name))
                except OSError:
                    pass
            self._open(self.path)
            for v in range(1, GAZ_VERSION):           # earlier versions are superseded
                try:
                    os.remove(os.path.join(self.folder, "geonames-v%d.db" % v))
                except OSError:
                    pass
            self.log("gazetteer ready:", self.note.lower())
        except Exception as e:
            self.error, self._failed = str(e), time.time()
            if not self.ready:
                self.note = "GAZETTEER UNAVAILABLE"
            self.log("gazetteer build failed:", repr(e))
        finally:
            self._building = False

    @staticmethod
    def _load(db, path, full):
        places, aliases = [], []
        with zipfile.ZipFile(path) as z:
            member = os.path.basename(path)[:-4] + ".txt"
            with z.open(member) as raw:
                for line in io.TextIOWrapper(raw, encoding="utf-8"):
                    r = line.rstrip("\n").split("\t")
                    if len(r) < 15:
                        continue
                    fclass, fcode = r[6], r[7]
                    if fclass != "P" and fcode not in _KEEP_CODES.get(fclass, ()):
                        continue
                    try:
                        gid, lat, lon, pop = int(r[0]), float(r[4]), float(r[5]), int(r[14] or 0)
                    except ValueError:
                        continue
                    places.append((gid, r[1], lat, lon, fclass, fcode, r[8], r[10], pop))
                    keys = {norm(r[1]), norm(r[2])}
                    if r[3]:
                        keys.update(norm(a) for a in r[3].split(","))
                    aliases.extend((k, gid) for k in keys if k and len(k) > 1)
                    if len(places) >= 50000:
                        db.executemany("INSERT OR IGNORE INTO place VALUES(?,?,?,?,?,?,?,?,?)", places)
                        db.executemany("INSERT OR IGNORE INTO alias VALUES(?,?)", aliases)
                        places, aliases = [], []
        db.executemany("INSERT OR IGNORE INTO place VALUES(?,?,?,?,?,?,?,?,?)", places)
        db.executemany("INSERT OR IGNORE INTO alias VALUES(?,?)", aliases)

    def _candidates(self, names):
        keys = []
        for n in names:
            keys.extend(name_keys(n))
        keys = list(dict.fromkeys(keys))[:12]
        if not keys:
            return []
        with self._lock:
            return self._db.execute(
                "SELECT DISTINCT p.id, p.name, p.lat, p.lon, p.fclass, p.fcode, p.cc, p.a1, p.pop FROM alias a "
                "JOIN place p ON p.id = a.id WHERE a.key IN (%s) LIMIT 400" % ",".join("?" * len(keys)), keys).fetchall()

    def _best(self, names, kind, cc, hint, limit=None):
        """Pick the gazetteer entry for a name. `hint` is the model's rough (lat, lon) or None."""
        best, best_score = None, None
        limit = limit or {"region": 700, "country": 3000, "sea": 1500}.get(kind, 150)
        for gid, name, lat, lon, fclass, fcode, pcc, a1, pop in self._candidates(names):
            if kind == "settlement":
                fit = 0 if fclass == "P" else 30 if fcode in ("ADM2", "ADM3") else 70
            elif kind == "site":
                fit = 0 if fclass in "SLTH" else 25
            elif kind == "district":
                fit = 0 if fcode in ("ADM2", "ADM3") else 40 if fclass == "P" else 80
            elif kind == "region":
                fit = 0 if fcode == "ADM1" else 15 if fcode == "RGN" else 60 if fcode in ("ADM2", "ADM3") else 200
            elif kind == "country":
                fit = 0 if fcode.startswith("PCL") else 5000
            else:
                fit = 0 if fclass == "H" else 300
            dist = _dist_km(hint[0], hint[1], lat, lon) if hint else 0
            if hint and dist > limit:
                continue
            score = dist + fit + (0 if not cc or pcc == cc else 120) - min(40.0, 6 * math.log10(pop + 1))
            if best_score is None or score < best_score:
                best, best_score = (gid, name, lat, lon, fclass, fcode, pcc, a1), score
        if best and not hint and cc and best[6] != cc:
            return None                                # no coordinates to check against: do not cross a border
        return best

    def resolve(self, place):
        """Turn one extracted place into {name, admin, cc, lat, lon, prec, approx} or None."""
        kind = place.get("kind") if place.get("kind") in KINDS else "settlement"
        cc = (place.get("country") or "").upper()[:2]
        lat, lon = place.get("lat"), place.get("lon")
        hint = None
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and abs(lat) <= 90 and abs(lon) <= 180 \
                and (abs(lat) > 0.01 or abs(lon) > 0.01):
            hint = (float(lat), float(lon))
        names = [n for n in (place.get("name"), place.get("native")) if n]
        label = (place.get("name") or place.get("native") or "").strip()
        prec = {"site": "site", "settlement": "settlement", "district": "district", "region": "region",
                "country": "country", "sea": "region"}[kind]

        hit = self._best(names, kind, cc, hint) if self.ready and names else None
        if not hit and kind == "site" and place.get("settlement") and self.ready:
            # Only accept the parent settlement when it sits where the model expects the site to be.
            hit = self._best([place["settlement"]], "settlement", cc, hint, limit=100) if hint else None
            if hit:
                prec, label = "settlement", "%s (%s)" % (label, hit[1])
        if hit:
            _gid, name, glat, glon, _fclass, fcode, pcc, a1 = hit
            admin = self._admin.get("%s.%s" % (pcc, a1), "") if fcode != "ADM1" and not fcode.startswith("PCL") else ""
            return {"name": label or name, "admin": admin, "cc": pcc, "lat": round(glat, 5), "lon": round(glon, 5),
                    "prec": prec, "approx": False}
        if hint:                                       # not in the gazetteer: fall back to the model's estimate
            if len(self._estimates) > 5000:
                self._estimates.clear()
            lat, lon = self._estimates.setdefault((norm(label), cc), (round(hint[0], 3), round(hint[1], 3)))
            return {"name": label, "admin": place.get("admin") or "", "cc": cc, "lat": lat, "lon": lon, "prec": prec, "approx": True}
        return None
