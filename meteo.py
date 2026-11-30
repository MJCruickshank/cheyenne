"""
Global weather-model fields for the METEO view: surface wind, jet-stream wind and
2 m temperature from NOAA's GFS at 1 degree, read from the NOAA Open Data
Dissemination bucket on AWS (public, no key).

Only the GRIB2 messages that are needed are fetched, using the byte offsets in
each file's .idx, and decoded here (grid template 3.0, complex packing with
spatial differencing, template 5.3, which is what GFS uses). The board asks for a
time; the newest model run at or before that time supplies the nearest 3-hourly
step, so past times show the analysis of the day and the present shows the
latest forecast for now.
"""

import array
import base64
import json
import os
import re
import struct
import sys
import threading
import time
import urllib.error
import urllib.request

BUCKET = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
FIELDS = {
    "wind10": {"label": "SURFACE WIND (10 M)", "units": "m/s",
               "msgs": [("UGRD", "10 m above ground"), ("VGRD", "10 m above ground")]},
    "wind250": {"label": "JET STREAM (250 HPA)", "units": "m/s",
                "msgs": [("UGRD", "250 mb"), ("VGRD", "250 mb")]},
    "t2m": {"label": "TEMPERATURE (2 M)", "units": "degC",
            "msgs": [("TMP", "2 m above ground")]},
}
CYCLE = 6 * 3600
STEP = 3 * 3600                 # the 1 degree files are 3-hourly
READY_AFTER = 3.3 * 3600        # a run is rarely complete on the bucket sooner than this
OLDEST = 30 * 86400
KEEP_ON_DISK = 80


class MeteoError(Exception):
    pass


# --------------------------------------------------------------------------- GRIB2

def _signed(raw):
    """GRIB2 sign-and-magnitude integer."""
    n = int.from_bytes(raw, "big")
    top = 1 << (len(raw) * 8 - 1)
    return -(n & (top - 1)) if n & top else n


def _unpack(buf, pos, count, width):
    """`count` unsigned integers of `width` bits from bit offset `pos`."""
    if width == 0:
        return [0] * count, pos
    out = [0] * count
    mask = (1 << width) - 1
    for i in range(count):
        byte, off = pos >> 3, pos & 7
        n = (off + width + 7) >> 3
        out[i] = (int.from_bytes(buf[byte:byte + n], "big") >> (n * 8 - off - width)) & mask
        pos += width
    return out, pos


def decode_grib2(msg):
    """Decode one GRIB2 message on a regular lat/lon grid. Returns (ni, nj, lat1, lon1, values north-to-south)."""
    if msg[:4] != b"GRIB" or msg[7] != 2:
        raise MeteoError("not a GRIB2 message")
    p, grid, drs, data, bitmap = 16, None, None, None, 255
    while p < len(msg) - 4 and msg[p:p + 4] != b"7777":
        length, num = struct.unpack(">IB", msg[p:p + 5])
        sec = msg[p:p + length]
        if num == 3:
            if struct.unpack(">H", sec[12:14])[0] != 0:
                raise MeteoError("unsupported grid")
            ni, nj = struct.unpack(">II", sec[30:38])
            grid = (ni, nj, _signed(sec[46:50]) / 1e6, _signed(sec[50:54]) / 1e6, sec[71])
        elif num == 5:
            drs = sec
        elif num == 6:
            bitmap = sec[5]
        elif num == 7:
            data = sec[5:] + b"\0" * 8
        p += length
    if not grid or drs is None or data is None:
        raise MeteoError("incomplete GRIB2 message")
    if bitmap != 255:
        raise MeteoError("bitmapped fields are not supported")
    npts = struct.unpack(">I", drs[5:9])[0]
    template = struct.unpack(">H", drs[9:11])[0]
    ref = struct.unpack(">f", drs[11:15])[0]
    bscale = 2.0 ** _signed(drs[15:17])
    dscale = 10.0 ** -_signed(drs[17:19])
    nbits = drs[19]
    if template == 0:                                   # simple packing
        ints, _ = _unpack(data, 0, npts, nbits)
    elif template in (2, 3):                            # complex packing, optionally with spatial differencing
        if drs[22] != 0:
            raise MeteoError("fields with missing values are not supported")
        ng = struct.unpack(">I", drs[31:35])[0]
        ref_w, bits_w = drs[35], drs[36]
        ref_l, incr_l = struct.unpack(">I", drs[37:41])[0], drs[41]
        last_l, bits_l = struct.unpack(">I", drs[42:46])[0], drs[46]
        order = drs[47] if template == 3 else 0
        octets = drs[48] if template == 3 else 0
        pos = 0
        first = []
        for _ in range(order):
            first.append(_signed(data[pos:pos + octets]))
            pos += octets
        minsd = 0
        if order:
            minsd = _signed(data[pos:pos + octets])
            pos += octets
        bit = pos * 8
        refs, bit = _unpack(data, bit, ng, nbits)
        bit = (bit + 7) & ~7
        widths, bit = _unpack(data, bit, ng, bits_w)
        bit = (bit + 7) & ~7
        lens, bit = _unpack(data, bit, ng, bits_l)
        bit = (bit + 7) & ~7
        ints = []
        for g in range(ng):
            n = last_l if g == ng - 1 else ref_l + lens[g] * incr_l
            w = widths[g] + ref_w
            r = refs[g]
            if w == 0:
                ints.extend([r] * n)
            else:
                vals, bit = _unpack(data, bit, n, w)
                ints.extend(r + v for v in vals)
        if len(ints) != npts:
            raise MeteoError("GRIB2 data length mismatch")
        if order == 1:
            ints[0] = first[0]
            for i in range(1, npts):
                ints[i] = ints[i] + minsd + ints[i - 1]
        elif order == 2:
            ints[0], ints[1] = first[0], first[1]
            for i in range(2, npts):
                ints[i] = ints[i] + minsd + 2 * ints[i - 1] - ints[i - 2]
    else:
        raise MeteoError("unsupported GRIB2 packing (template 5.%d)" % template)

    ni, nj, lat1, lon1, scan = grid
    values = [(ref + v * bscale) * dscale for v in ints]
    if scan & 0x40:                                    # rows run south to north: flip to north first
        values = [v for j in range(nj - 1, -1, -1) for v in values[j * ni:(j + 1) * ni]]
        lat1 = -lat1
    return ni, nj, lat1, lon1, values


# --------------------------------------------------------------------------- GFS on AWS

class Meteo:
    def __init__(self, cache_dir, log, ssl_context=None):
        self.dir = os.path.join(cache_dir, "meteo")
        os.makedirs(self.dir, exist_ok=True)
        self.log = log
        self.ctx = ssl_context
        self.lock = threading.Lock()
        self.busy = {}                 # cache key -> Lock, so one download serves concurrent requests
        self.idx = {}                  # (cycle, fhour) -> (fetched at, index text or None)
        self.mem = {}                  # cache key -> payload bytes

    def _get(self, url, rng=None, timeout=45):
        headers = {"User-Agent": "Cheyenne/1.0 (local earth-observation tracking board)"}
        if rng:
            headers["Range"] = "bytes=%d-%d" % rng
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=self.ctx) as r:
            return r.read()

    @staticmethod
    def _path(cycle, fhour):
        t = time.gmtime(cycle)
        return "gfs.%04d%02d%02d/%02d/atmos/gfs.t%02dz.pgrb2.1p00.f%03d" % (t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_hour, fhour)

    def _index(self, cycle, fhour):
        key = (cycle, fhour)
        hit = self.idx.get(key)
        if hit and (hit[1] is not None or time.time() - hit[0] < 600):
            return hit[1]
        try:
            text = self._get("%s/%s.idx" % (BUCKET, self._path(cycle, fhour)), timeout=20).decode("ascii", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            text = None
        if len(self.idx) > 400:
            self.idx.clear()
        self.idx[key] = (time.time(), text)
        return text

    def _pick(self, when):
        """The run and forecast step that best show the atmosphere at `when` (epoch seconds)."""
        now = time.time()
        when = min(when, now)
        cycle = int(min(when, now - READY_AFTER) // CYCLE) * CYCLE
        for _ in range(6):
            fhour = max(0, round((when - cycle) / STEP)) * 3
            if self._index(cycle, fhour):
                return cycle, fhour
            cycle -= CYCLE
        raise MeteoError("NO GFS RUN AVAILABLE FOR THIS TIME")

    def field(self, name, when=None):
        if name not in FIELDS:
            raise ValueError("field must be one of %s" % ", ".join(FIELDS))
        now = time.time()
        when = now if when is None else when
        if when < now - OLDEST:
            raise MeteoError("MODEL FIELDS GO BACK %d DAYS" % (OLDEST // 86400))
        cycle, fhour = self._pick(when)
        key = "%s_%s_f%03d" % (name, time.strftime("%Y%m%d%H", time.gmtime(cycle)), fhour)
        with self.lock:
            if key in self.mem:
                return self.mem[key]
            gate = self.busy.setdefault(key, threading.Lock())
        with gate:
            if key in self.mem:
                return self.mem[key]
            path = os.path.join(self.dir, key + ".json")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    body = f.read()
            else:
                body = self._build(name, cycle, fhour)
                tmp = path + ".part"
                with open(tmp, "wb") as f:
                    f.write(body)
                os.replace(tmp, path)
                self._prune()
            with self.lock:
                if len(self.mem) > 24:
                    self.mem.clear()
                self.mem[key] = body
                self.busy.pop(key, None)
            return body

    def _build(self, name, cycle, fhour):
        spec = FIELDS[name]
        lines = self._index(cycle, fhour).splitlines()
        url = "%s/%s" % (BUCKET, self._path(cycle, fhour))
        arrays, grid = [], None
        t0 = time.time()
        for var, level in spec["msgs"]:
            want = ":%s:%s:" % (var, level)
            for i, line in enumerate(lines):
                if want in line:
                    start = int(line.split(":")[1])
                    end = int(lines[i + 1].split(":")[1]) - 1 if i + 1 < len(lines) else None
                    break
            else:
                raise MeteoError("%s %s IS NOT IN THIS GFS FILE" % (var, level))
            msg = self._get(url, (start, end) if end else None) if end else self._get(url)
            ni, nj, lat1, lon1, values = decode_grib2(msg)
            grid = grid or (ni, nj, lat1, lon1)
            offset = -273.15 if var == "TMP" else 0.0
            packed = array.array("h", (max(-32767, min(32767, round((v + offset) * 10))) for v in values))
            if sys.byteorder == "big":
                packed.byteswap()
            arrays.append(base64.b64encode(packed.tobytes()).decode("ascii"))
        ni, nj, lat1, lon1 = grid
        valid = cycle + fhour * 3600
        out = {
            "field": name, "label": spec["label"], "units": "degC" if name == "t2m" else spec["units"],
            "run": _iso(cycle), "step": fhour, "valid": _iso(valid),
            "nx": ni, "ny": nj, "lat0": lat1, "lon0": lon1, "d": 360.0 / ni, "scale": 0.1,
            "source": "NOAA GFS 1.0 DEG",
        }
        if len(arrays) == 2:
            out["u"], out["v"] = arrays
        else:
            out["t"] = arrays[0]
        self.log("meteo: %s run %s +%dh in %.1fs" % (name, out["run"], fhour, time.time() - t0))
        return json.dumps(out, separators=(",", ":")).encode()

    def _prune(self):
        try:
            files = sorted((os.path.getmtime(os.path.join(self.dir, f)), f) for f in os.listdir(self.dir) if f.endswith(".json"))
            for _, f in files[:-KEEP_ON_DISK]:
                os.remove(os.path.join(self.dir, f))
        except OSError:
            pass


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
