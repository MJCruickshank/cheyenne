"""
CHEYENNE - NISAR geocoded SLC (GSLC) windows for coherent change detection.

NISAR GSLC products are HDF5 files of 12-13 GB on NASA Earthdata, behind a (free) Earthdata
login. Products from the same track and frame share one geocoded grid, and their phase is
referenced to the terrain, so the coherence of two dates can be computed by multiplying
co-located pixels directly. This module reads just the HDF5 chunks covering an area of interest
over HTTP range requests (see h5lite.py) and returns them to the browser, which computes the
coherence.

Access needs an Earthdata bearer token in EARTHDATA_TOKEN (generate one at
urs.earthdata.nasa.gov, under "Generate Token"). Requests to the ASF distribution endpoint are
redirected to a short-lived signed URL, which is cached per file.

    /api/nisar/status                       whether a token is configured
    /api/nisar/window?url=&bbox=&pol=       a window (binary: 4-byte header length, JSON header, data)
    /api/nisar/window?url=&grid=x0,y0,nx,ny&epsg=&pol=   the same grid window in another file
    /api/nisar/inspect?url=                 the file's tree, for troubleshooting
"""

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import h5lite

HOST = "nisar.asf.earthdatacloud.nasa.gov"
BLOCK = 1 << 18                      # metadata is read in 256 KB blocks
MAX_PIXELS = 36_000_000              # largest window returned (about 290 MB of complex64)
AGENT = "Cheyenne/1.0 (open-source earth-observation tracking board)"


class NisarError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class Remote:
    """Byte ranges of one remote file, through the Earthdata redirect, with a block cache."""

    def __init__(self, url, token, ssl_context, log):
        self.url, self.token, self.ctx, self.log = url, token, ssl_context, log
        self.signed, self.signed_at = None, 0
        self.blocks = OrderedDict()
        self.lock = threading.Lock()
        self.bytes = 0

    def _sign(self):
        if self.signed and time.time() - self.signed_at < 1800:
            return self.signed
        opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=self.ctx))
        req = urllib.request.Request(self.url, headers={"Authorization": "Bearer " + self.token, "Range": "bytes=0-0", "User-Agent": AGENT})
        try:
            with opener.open(req, timeout=60):
                # served directly (no redirect): use the URL itself, with the token
                self.signed, self.signed_at = None, time.time()
                return None
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code in (301, 302, 303, 307, 308) and loc:
                if "urs.earthdata.nasa.gov" in loc:
                    raise NisarError("EARTHDATA REFUSED THE TOKEN: GENERATE A NEW ONE AT URS.EARTHDATA.NASA.GOV AND RESTART THE SERVER")
                self.signed, self.signed_at = loc, time.time()
                return loc
            if e.code in (401, 403):
                raise NisarError("EARTHDATA REFUSED ACCESS (HTTP %d). CHECK THE TOKEN, AND THAT YOU HAVE LOGGED IN ONCE AT SEARCH.ASF.ALASKA.EDU TO APPROVE ASF" % e.code)
            if e.code == 404:
                raise NisarError("FILE NOT FOUND AT ASF")
            raise NisarError("ASF ANSWERED HTTP %d" % e.code)

    def _get(self, start, length, retry=True):
        if length <= 0:
            return b""
        signed = self._sign()
        headers = {"Range": "bytes=%d-%d" % (start, start + length - 1), "User-Agent": AGENT}
        url = signed or self.url
        if not signed:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=120, context=self.ctx) as r:
                    if r.status != 206:
                        raise NisarError("The server did not return the requested byte range.")
                    data = r.read(length)
                    self.bytes += len(data)
                    return data
            except urllib.error.HTTPError as e:
                if e.code == 403 and retry and signed:                  # signed URL expired
                    self.signed = None
                    return self._get(start, length, retry=False)
                if e.code in (500, 502, 503, 504) and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise NisarError("READING THE FILE FAILED: HTTP %d" % e.code)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise NisarError("READING THE FILE FAILED: %s" % e)

    def read(self, off, n):
        """Small reads go through 256 KB cached blocks; big ones straight to the network."""
        if n > BLOCK:
            return self._get(off, n)
        out = bytearray()
        pos = off
        while pos < off + n:
            b = pos // BLOCK
            with self.lock:
                data = self.blocks.get(b)
                if data is not None:
                    self.blocks.move_to_end(b)
            if data is None:
                data = self._get(b * BLOCK, BLOCK)
                with self.lock:
                    self.blocks[b] = data
                    while len(self.blocks) > 256:
                        self.blocks.popitem(last=False)
            lo = pos - b * BLOCK
            take = min(len(data) - lo, off + n - pos)
            if take <= 0:
                break
            out += data[lo:lo + take]
            pos += take
        return bytes(out)

    def read_many(self, spans):
        spans = list(spans)
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda s: self._get(s[0], s[1]), spans))
        return dict(zip(spans, got))


# --------------------------------------------------------------------------- UTM (WGS84)

_A, _F = 6378137.0, 1 / 298.257223563
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_K0 = 0.9996


def _utm_zone(epsg):
    if 32601 <= epsg <= 32660:
        return epsg - 32600, False
    if 32701 <= epsg <= 32760:
        return epsg - 32700, True
    raise NisarError("THIS PRODUCT USES EPSG:%d; ONLY UTM GRIDS ARE SUPPORTED" % epsg)


def to_utm(lon, lat, epsg):
    zone, south = _utm_zone(epsg)
    lon0 = math.radians(zone * 6 - 183)
    phi, lam = math.radians(lat), math.radians(lon)
    n = _A / math.sqrt(1 - _E2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = _EP2 * math.cos(phi) ** 2
    a = math.cos(phi) * (lam - lon0)
    m = _A * ((1 - _E2 / 4 - 3 * _E2 ** 2 / 64 - 5 * _E2 ** 3 / 256) * phi
              - (3 * _E2 / 8 + 3 * _E2 ** 2 / 32 + 45 * _E2 ** 3 / 1024) * math.sin(2 * phi)
              + (15 * _E2 ** 2 / 256 + 45 * _E2 ** 3 / 1024) * math.sin(4 * phi)
              - (35 * _E2 ** 3 / 3072) * math.sin(6 * phi))
    x = _K0 * n * (a + (1 - t + c) * a ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * _EP2) * a ** 5 / 120) + 500000.0
    y = _K0 * (m + n * math.tan(phi) * (a * a / 2 + (5 - t + 9 * c + 4 * c * c) * a ** 4 / 24
                                          + (61 - 58 * t + t * t + 600 * c - 330 * _EP2) * a ** 6 / 720))
    return x, y + (10000000.0 if south else 0.0)


def from_utm(x, y, epsg):
    zone, south = _utm_zone(epsg)
    lon0 = math.radians(zone * 6 - 183)
    x -= 500000.0
    if south:
        y -= 10000000.0
    m = y / _K0
    mu = m / (_A * (1 - _E2 / 4 - 3 * _E2 ** 2 / 64 - 5 * _E2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - _E2)) / (1 + math.sqrt(1 - _E2))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    n1 = _A / math.sqrt(1 - _E2 * math.sin(phi1) ** 2)
    t1 = math.tan(phi1) ** 2
    c1 = _EP2 * math.cos(phi1) ** 2
    r1 = _A * (1 - _E2) / (1 - _E2 * math.sin(phi1) ** 2) ** 1.5
    d = x / (n1 * _K0)
    lat = phi1 - (n1 * math.tan(phi1) / r1) * (d * d / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * _EP2) * d ** 4 / 24
                                              + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * _EP2 - 3 * c1 * c1) * d ** 6 / 720)
    lon = lon0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * _EP2 + 24 * t1 * t1) * d ** 5 / 120) / math.cos(phi1)
    return math.degrees(lon), math.degrees(lat)


# --------------------------------------------------------------------------- GSLC files

class Product:
    """One GSLC file: its grid and the complex dataset for a polarisation."""

    def __init__(self, h5):
        self.h5 = h5
        self.grid = None

    def find_grid(self, freq="A"):
        tried = []
        for root in ("/science/LSAR/GSLC/grids/frequency" + freq, "/science/LSAR/GSLC/grids/frequency" + freq.lower()):
            try:
                g = self.h5.get(root)
                return root, g
            except (KeyError, h5lite.H5Error) as e:
                tried.append(str(e)[:200])
        # fall back to searching the file for a group with coordinates
        for path, what in self.h5.walk(3000):
            if path.endswith("/xCoordinates") and ("frequency" + freq) in path:
                root = path.rsplit("/", 1)[0]
                return root, self.h5.get(root)
        raise NisarError("NO GSLC GRID FOR FREQUENCY %s IN THIS FILE (%s)" % (freq, "; ".join(tried)))

    def load_grid(self, pol, freq="A"):
        if self.grid and self.grid["pol"] == pol:
            return self.grid
        root, g = self.find_grid(freq)
        names = g.keys()
        if pol not in names:
            raise NisarError("POLARISATION %s IS NOT IN THIS PRODUCT (IT HAS %s)" % (pol, ", ".join(n for n in names if len(n) == 2 and n.isupper()) or "NONE"))
        xs = _floats(self.h5.get(root + "/xCoordinates"))
        ys = _floats(self.h5.get(root + "/yCoordinates"))
        epsg = None
        if "projection" in names:
            pj = self.h5.get(root + "/projection")
            for key in ("epsg_code", "epsg"):
                if isinstance(pj.attrs.get(key), int):
                    epsg = pj.attrs[key]
            if epsg is None and pj.dtype and pj.dtype.cls == 0:
                epsg = int.from_bytes(pj.read_all(), "little")
        if not epsg:
            raise NisarError("THE PRODUCT DOES NOT SAY WHICH PROJECTION IT USES")
        ds = self.h5.get(root + "/" + pol)
        if len(ds.shape) != 2:
            raise NisarError("UNEXPECTED SHAPE %s FOR %s" % (ds.shape, pol))
        dt = ds.dtype
        if dt.cls == 6 and len(dt.members) == 2 and all(m[2].cls == 1 for m in dt.members):
            kind = {4: "c8", 2: "c4"}.get(dt.members[0][2].size)
        else:
            kind = None
        if not kind:
            raise NisarError("UNSUPPORTED DATA TYPE %s" % dt.describe())
        self.grid = {"pol": pol, "root": root, "x0": xs[0], "dx": xs[1] - xs[0], "y0": ys[0], "dy": ys[1] - ys[0],
                     "nx": len(xs), "ny": len(ys), "epsg": epsg, "ds": ds, "kind": kind}
        return self.grid


def _floats(ds):
    import array
    a = array.array("d" if ds.dtype.size == 8 else "f")
    a.frombytes(ds.read_all())
    return list(a)


class Nisar:
    def __init__(self, ssl_context, log):
        self.ctx, self.log = ssl_context, log
        self.files = OrderedDict()
        self.lock = threading.Lock()

    @property
    def token(self):
        return os.environ.get("EARTHDATA_TOKEN", "").strip()

    def status(self):
        return {"token": bool(self.token)}

    def _product(self, url):
        u = urllib.parse.urlparse(url)
        if u.scheme != "https" or u.hostname != HOST or not u.path.endswith(".h5") or ".." in u.path:
            raise ValueError("only NISAR products from %s can be read" % HOST)
        if not self.token:
            raise NisarError("NO EARTHDATA TOKEN: SET EARTHDATA_TOKEN AND RESTART THE SERVER (SEE README)")
        with self.lock:
            p = self.files.get(url)
            if p:
                self.files.move_to_end(url)
                return p
        remote = Remote(url, self.token, self.ctx, self.log)
        p = Product(h5lite.H5(remote.read, remote.read_many))
        p.remote = remote
        with self.lock:
            self.files[url] = p
            while len(self.files) > 6:
                self.files.popitem(last=False)
        return p

    def inspect(self, url):
        p = self._product(url)
        return {"tree": [[path, what] for path, what in p.h5.walk(1500)]}

    def window(self, url, pol, bbox=None, grid=None, epsg=None):
        """The complex window covering bbox (lon/lat), or the grid window grid=(x0, y0, nx, ny) in projection epsg."""
        t0 = time.time()
        p = self._product(url)
        g = p.load_grid(pol)
        if grid:
            if epsg and int(epsg) != g["epsg"]:
                raise NisarError("THE TWO PRODUCTS USE DIFFERENT PROJECTIONS (EPSG:%s AND EPSG:%d)" % (epsg, g["epsg"]))
            gx0, gy0, nx, ny = grid
            c0 = (gx0 - g["x0"]) / g["dx"]
            r0 = (gy0 - g["y0"]) / g["dy"]
            if abs(c0 - round(c0)) > 0.01 or abs(r0 - round(r0)) > 0.01:
                raise NisarError("THE TWO PRODUCTS ARE ON DIFFERENT GRIDS: PICK SCENES FROM THE SAME TRACK AND FRAME")
            c0, r0 = int(round(c0)), int(round(r0))
            c1, r1 = c0 + int(nx), r0 + int(ny)
        else:
            w, s, e, n = bbox
            pts = [to_utm(lon, lat, g["epsg"]) for lon in (w, (w + e) / 2, e) for lat in (s, (s + n) / 2, n)]
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            cs = sorted(((min(xs) - g["x0"]) / g["dx"], (max(xs) - g["x0"]) / g["dx"]))
            rs = sorted(((min(ys) - g["y0"]) / g["dy"], (max(ys) - g["y0"]) / g["dy"]))
            c0, c1 = math.floor(cs[0]), math.ceil(cs[1])
            r0, r1 = math.floor(rs[0]), math.ceil(rs[1])
        c0, r0 = max(0, c0), max(0, r0)
        c1, r1 = min(g["nx"], c1), min(g["ny"], r1)
        if c1 <= c0 or r1 <= r0:
            raise NisarError("THE AREA IS OUTSIDE THIS PRODUCT")
        if (c1 - c0) * (r1 - r0) > MAX_PIXELS:
            raise NisarError("THE AREA IS TOO LARGE FOR THIS PRODUCT'S RESOLUTION: AT MOST %d MILLION PIXELS (%d X %d REQUESTED)" % (MAX_PIXELS // 1_000_000, c1 - c0, r1 - r0))
        data = g["ds"].read_window(r0, r1, c0, c1)
        wx0, wy0 = g["x0"] + c0 * g["dx"], g["y0"] + r0 * g["dy"]
        # corners of the window's outer pixel edges, for drawing it on the globe
        ex = [wx0 - g["dx"] / 2, wx0 + (c1 - c0 - 0.5) * g["dx"]]
        ey = [wy0 - g["dy"] / 2, wy0 + (r1 - r0 - 0.5) * g["dy"]]
        corners = [from_utm(ex[0], ey[0], g["epsg"]), from_utm(ex[1], ey[0], g["epsg"]), from_utm(ex[1], ey[1], g["epsg"]), from_utm(ex[0], ey[1], g["epsg"])]
        header = {"cols": c1 - c0, "rows": r1 - r0, "kind": g["kind"], "epsg": g["epsg"], "x0": wx0, "y0": wy0, "dx": g["dx"], "dy": g["dy"],
                  "corners": [[round(lo, 7), round(la, 7)] for lo, la in corners], "pol": pol, "seconds": round(time.time() - t0, 1),
                  "fetched": p.remote.bytes}
        self.log("nisar: %dx%d window of %s in %.1fs (%.0f MB fetched so far)" % (c1 - c0, r1 - r0, url.rsplit("/", 1)[-1][:60], time.time() - t0, p.remote.bytes / 1e6))
        h = json.dumps(header).encode()
        return len(h).to_bytes(4, "little") + h + data
