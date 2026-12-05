"""
CHEYENNE - an optional AIS logger: a separate, always-on service that records every report from the
free AIS feeds and answers questions about the past (see "Using an AIS logger" in the README).

Set AIS_LOGGER_URL (for example http://127.0.0.1:8650, reached through an SSH tunnel) to use one.
With it unset, none of this runs and the board works from its own feeds and recordings exactly as
before. With it set, the board's own answers are merged with the logger's. If the logger cannot be
reached, the board's own answer is used and says why: the logger never fails a request on its own.

Standard library only.
"""

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_SQ_DEG = 25          # the largest box the logger's /v1/at takes
MAX_TILES = 8            # a bigger area is asked for in up to this many boxes
AT_TIMEOUT, TIMEOUT = 25, 10
HEALTH_TTL = 60          # seconds a health answer is reused
PAUSE = 30               # after the logger fails to answer, do not try again for this long
LOG_EVERY = 300          # the same failure is logged at most this often


class LoggerError(Exception):
    """The logger could not answer. The message says why, in words fit for the board."""


def from_env(log):
    """A Logger for AIS_LOGGER_URL, or None when it is not set."""
    url = os.environ.get("AIS_LOGGER_URL", "").strip()
    return Logger(url, log) if url else None


# --------------------------------------------------------------------------- pure helpers

def tiles(box, max_sq_deg=MAX_SQ_DEG * 0.96, limit=MAX_TILES):
    """Split (west, south, east, north) into boxes the logger accepts. West > east crosses 180°."""
    w, s, e, n = box
    if e < w:
        e += 360
    width, height = e - w, n - s
    if width <= 0 or height <= 0:
        raise LoggerError("EMPTY AREA")
    if width * height <= max_sq_deg:
        return [tuple(box)]
    # The fewest columns times rows whose boxes each fit.
    cols, rows = min(((c, math.ceil(height * (width / c) / max_sq_deg)) for c in range(1, limit + 1)), key=lambda cr: (cr[0] * cr[1], cr[0]))
    if cols * rows > limit:
        raise LoggerError("AREA TOO LARGE FOR THE LOGGER: AT MOST ABOUT %d SQUARE DEGREES" % (limit * MAX_SQ_DEG))
    wrap = lambda x: round(x - 360 if x > 180 else x, 6)
    dw, dh = width / cols, height / rows
    return [(wrap(w + i * dw), round(s + j * dh, 6), wrap(w + (i + 1) * dw), round(s + (j + 1) * dh, 6))
            for i in range(cols) for j in range(rows)]


def _union(a, b):
    return list(a) + [x for x in b if x not in a]


def merge_tiles(answers):
    """One /v1/at answer from the answers for several boxes."""
    if len(answers) == 1:
        return answers[0]
    ships, feeds = {}, {}
    out = dict(answers[0], areas=[], attribution=[], recorded=False, areaShips=0, truncated=False)
    for a in answers:
        for s in a.get("ships") or []:
            old = ships.get(s["mmsi"])
            if old is None or s["dt"] < old["dt"]:
                ships[s["mmsi"]] = s
        out["areas"] = _union(out["areas"], a.get("areas") or [])
        out["attribution"] = _union(out["attribution"], a.get("attribution") or [])
        out["recorded"] = out["recorded"] or bool(a.get("recorded"))
        out["areaShips"] += a.get("areaShips") or 0
        out["truncated"] = out["truncated"] or bool(a.get("truncated"))
        for name, f in (a.get("feeds") or {}).items():
            g = feeds.setdefault(name, {"recording": False, "reports": 0})
            g["recording"] = g["recording"] or bool(f.get("recording"))
            g["reports"] += f.get("reports") or 0
    out["ships"] = list(ships.values())
    out["heard"] = sum(1 for s in out["ships"] if s["dt"] <= 900)
    out["feeds"] = feeds
    return out


def merge_at(local, remote):
    """The board's own /api/ais/at answer, with the logger's merged in. The closer report wins."""
    if not remote or not isinstance(remote.get("ships"), list):
        return local
    ships = {s["mmsi"]: s for s in remote["ships"]}
    for s in local["ships"]:
        r = ships.get(s["mmsi"])
        if r is None or s["dt"] < r["dt"]:
            ships[s["mmsi"]] = s
    ships = list(ships.values())
    out = dict(local, ships=ships,
               recorded=bool(local["recorded"] or remote.get("recorded")),
               areas=_union(local["areas"], remote.get("areas") or []),
               areaShips=max(local["areaShips"], remote.get("areaShips") or 0),
               heard=sum(1 for s in ships if s["dt"] <= 900),
               attribution=remote.get("attribution") or [],
               logger=True)
    for key in ("loggerFrom", "truncated"):
        if remote.get(key):
            out[key] = remote[key]
    return out


def merge_ship(local, remote):
    """
    The board's own /api/ais/ship answer and the logger's, as one. Either may be None. The newer
    report gives the latest position; the logger gives the longer track (with any newer points the
    board has heard added on), and the ship's past identities and voyages.
    """
    if not remote:
        return dict(local, trackSource="board") if local else None
    if not local:
        return dict(remote, trackSource="logger" if remote.get("track") else "board", fromLogger=True)
    newer, older = (local, remote) if local.get("t", 0) >= remote.get("t", 0) else (remote, local)
    out = dict(older)
    out.update({k: v for k, v in newer.items() if v not in (None, "", [])})
    out["sources"] = sorted((local.get("sources") or []) + (remote.get("sources") or []), key=lambda x: x.get("ago", 0))
    rtrack, ltrack = remote.get("track") or [], local.get("track") or []
    if rtrack:
        last = rtrack[-1][0]
        out["track"] = rtrack + [p for p in ltrack if p[0] > last]
        out["trackSource"] = "logger"
    else:
        out["track"], out["trackSource"] = ltrack, "board"
    for key in ("identities", "voyages", "trackFrom", "trackTo"):
        if remote.get(key) is not None:
            out[key] = remote[key]
    return out


# --------------------------------------------------------------------------- the client

class Logger:
    def __init__(self, url, log):
        self.url = url.rstrip("/")
        self.log = log
        self.disabled = None             # why the logger is not used, when it is configured but switched off
        self.error = None                # the last failure, while it lasts
        self.paused_until = 0.0
        self._health, self._health_t = None, 0.0
        self._refreshing = threading.Lock()
        self._logged = {}                # failure text -> when it was last logged
        # Never through a proxy: the logger is on this machine (or at the end of a tunnel to it).
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if urllib.parse.urlparse(self.url).scheme not in ("http", "https"):
            self.disabled = "AIS_LOGGER_URL MUST START WITH http:// OR https://"

    def disable(self, why):
        self.disabled = why

    @property
    def usable(self):
        return not self.disabled

    def _fail(self, text, pause=True):
        if pause:                        # an outage: report it, and stop asking for a while
            self.error = text
            self.paused_until = time.time() + PAUSE
        now = time.time()
        if now - self._logged.get(text, 0) > LOG_EVERY:
            self._logged[text] = now
            self.log("ais logger:", text.lower())
        raise LoggerError(text)

    def _get(self, path, params, timeout):
        """Parsed JSON from the logger, None for a 404, or LoggerError."""
        if self.disabled:
            raise LoggerError(self.disabled)
        if time.time() < self.paused_until:
            raise LoggerError(self.error or "LOGGER UNREACHABLE")
        url = "%s%s?%s" % (self.url, path, urllib.parse.urlencode(params))
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                self.error = None
                return None
            try:
                why = json.loads(e.read(500)).get("error") or ""
            except ValueError:
                why = ""
            # A refused question is not an outage, so it does not pause the logger.
            self._fail(("LOGGER ANSWERED %d%s" % (e.code, ": " + why if why else "")).upper()[:160], pause=e.code >= 500 and e.code != 503)
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", None) or e
            self._fail(("LOGGER UNREACHABLE: %s" % reason).upper()[:160])
        except ValueError:
            self._fail("LOGGER SENT SOMETHING THAT IS NOT JSON")
        self.error = None
        return data

    # ------------------------------------------------------------------ questions

    def at(self, t, box, win=1800):
        """Where ships were at time t (seconds) inside box, as /v1/at answers it."""
        parts = tiles(box)
        answers = []
        for b in parts:
            a = self._get("/v1/at", {"t": round(t * 1000), "bbox": ",".join("%g" % v for v in b), "win": int(win)}, AT_TIMEOUT)
            if not a or not isinstance(a.get("ships"), list):
                raise LoggerError("LOGGER SENT AN UNEXPECTED ANSWER")
            answers.append(a)
        out = merge_tiles(answers)
        h = self._health
        if h and h.get("oldest") and t * 1000 < h["oldest"]:
            out["loggerFrom"] = h["oldest"]          # the time asked about is before the logger's records
        return out

    def ship(self, mmsi, hours=None):
        """A ship's identity, last position and track, or None if the logger has never heard it."""
        params = {"mmsi": int(mmsi)}
        if hours:
            params["hours"] = hours
        return self._get("/v1/ship", params, TIMEOUT)

    def health(self):
        """The logger's /v1/health, at most HEALTH_TTL seconds old, or None. Never blocks for long."""
        if self.disabled:
            return None
        if time.time() - self._health_t > HEALTH_TTL and self._refreshing.acquire(blocking=False):
            threading.Thread(target=self._refresh, daemon=True, name="ais-logger-health").start()
        return self._health

    def _refresh(self):
        try:
            self._health = self._get("/v1/health", {}, TIMEOUT)
        except LoggerError:
            self._health = None
        finally:
            self._health_t = time.time()
            self._refreshing.release()

    def status(self):
        """For the AIS panel: whether the logger is in use, and what it holds."""
        if self.disabled:
            return {"state": "off", "error": self.disabled}
        h = self.health()
        if self.error or (h is None and self._health_t):
            return {"state": "down", "error": self.error or "LOGGER UNREACHABLE"}
        if h is None:
            return {"state": "checking"}
        feeds = sorted(k for k, f in (h.get("feeds") or {}).items() if f.get("receiving"))
        return {"state": "ok" if h.get("ok") else "idle", "since": h.get("recordingSince"), "oldest": h.get("oldest"),
                "newest": h.get("newest"), "feeds": feeds}
