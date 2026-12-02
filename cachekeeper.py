"""
Keeps the download cache (.cache) from growing without limit.

Everything in it can be fetched again, but some of it grows over time: a new acquisition plan
every few days, and FIRMS files for windows no longer viewed. A sweep at start-up and every six
hours:

  - deletes acquisition plans 30 days after the end time in their file name
  - deletes FIRMS files not refreshed for 3 days (they refresh every 20 minutes while in use)
  - deletes half-written files (.tmp, .part) left by an interrupted download
  - then, if the files that can be fetched again exceed the size cap, deletes the oldest of them

The gazetteer (slow to build) and the session secret are never touched. Standard library only.
"""

import calendar
import os
import re
import threading
import time

KEEP_FOREVER = {"gazetteer", "session-token"}           # top-level names the sweep leaves alone
PLAN_END = re.compile(r"_(\d{8})t(\d{6})\.json$", re.I)   # the last timestamp in a plan's name is its end
PLAN_KEEP = 30 * 86400
FIRMS_UNUSED = 3 * 86400
PARTIAL_AGE = 3600
RECENT = 600                                             # never delete a file written in the last ten minutes
EVERY = 6 * 3600


def _plan_end(name):
    m = PLAN_END.search(name)
    if not m:
        return None
    d, t = m.groups()
    try:
        return calendar.timegm(time.strptime(d + t, "%Y%m%d%H%M%S"))
    except ValueError:
        return None


class CacheKeeper:
    def __init__(self, root, log, max_mb=1024):
        self.root = root
        self.log = log
        self.max_bytes = int(max_mb * 1024 * 1024)
        self.lock = threading.Lock()
        self.last = {"removed": 0, "freed": 0, "total": 0, "at": None}

    def _files(self):
        """(path, top-level name, size, mtime) for every file in the cache."""
        out = []
        for top in sorted(os.listdir(self.root)) if os.path.isdir(self.root) else []:
            base = os.path.join(self.root, top)
            walk = [(base, [], [top])] if os.path.isfile(base) else os.walk(base)
            for folder, _dirs, names in walk:
                for name in names:
                    path = base if os.path.isfile(base) else os.path.join(folder, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    out.append((path, top, st.st_size, st.st_mtime))
        return out

    def _remove(self, path, size, why, tally):
        try:
            os.remove(path)
        except OSError:
            return False
        tally["removed"] += 1
        tally["freed"] += size
        tally["why"][why] = tally["why"].get(why, 0) + 1
        return True

    def sweep(self, now=None):
        """One pass of the rules above. Returns {removed, freed, total} (bytes)."""
        now = time.time() if now is None else now
        with self.lock:
            tally = {"removed": 0, "freed": 0, "why": {}}
            kept = []
            for path, top, size, mtime in self._files():
                name = os.path.basename(path)
                if top in KEEP_FOREVER or now - mtime < RECENT:
                    kept.append((path, top, size, mtime))
                    continue
                if name.endswith((".tmp", ".part")) and now - mtime > PARTIAL_AGE:
                    self._remove(path, size, "unfinished", tally)
                    continue
                if top == "plans":
                    end = _plan_end(name)
                    if end is not None and now - end > PLAN_KEEP:
                        self._remove(path, size, "expired plans", tally)
                        continue
                if top == "firms" and now - mtime > FIRMS_UNUSED:
                    self._remove(path, size, "unused FIRMS files", tally)
                    continue
                kept.append((path, top, size, mtime))
            # Size cap over what can be fetched again: oldest first.
            spare = sorted((f for f in kept if f[1] not in KEEP_FOREVER and now - f[3] >= RECENT), key=lambda f: f[3])
            over = sum(f[2] for f in kept if f[1] not in KEEP_FOREVER) - self.max_bytes
            gone = set()
            for path, _top, size, _mtime in spare:
                if over <= 0:
                    break
                if self._remove(path, size, "over the size cap", tally):
                    over -= size
                    gone.add(path)
            total = sum(f[2] for f in kept if f[0] not in gone)
            self.last = {"removed": tally["removed"], "freed": tally["freed"], "total": total, "at": now}
        if tally["removed"]:
            self.log("cache: removed %d file(s), %.1f MB (%s); %.0f MB in use" % (
                tally["removed"], tally["freed"] / 1e6, ", ".join("%d %s" % (n, w) for w, n in tally["why"].items()), total / 1e6))
        return self.last

    def start(self):
        """Sweep now and every six hours, on a background thread."""
        def loop():
            while True:
                try:
                    self.sweep()
                except Exception as e:                     # a sweep must never take the server down
                    self.log("cache sweep failed: %r" % e)
                time.sleep(EVERY)
        threading.Thread(target=loop, name="cache-keeper", daemon=True).start()
