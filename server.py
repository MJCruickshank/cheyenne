#!/usr/bin/env python3
"""
CHEYENNE - OSINT tracking board. Local server.

Standard library only (Python 3.9+). Serves the static front end in ./web and a
small JSON API that does the things a browser cannot do politely or at all:

  /api/status     health and cache state
  /api/tle        orbital elements for the catalogue (CelesTrak, cached on disk)
  /api/plans      ESA Sentinel-1 / Sentinel-2 acquisition plans as GeoJSON
  /api/download   stream one asset of an open scene to disk with a real filename
  /api/export     stream a rendered PNG of a scene in the chosen visualisation
  /api/firms      NASA FIRMS active-fire detections as GeoJSON (add meta=1 for counts)
  /api/geo        timestamps of the newest geostationary weather-satellite frames
  /api/meteo      global wind and temperature fields from NOAA GFS (see meteo.py)
  /api/cams       open traffic and road-weather cameras for the Ground layer (see ground.py)
  /api/intel      Telegram channel monitor: posts placed on the map (see intel.py)
  /api/ais        live ship positions from several free AIS feeds (see ais.py)
  /api/adsb       live aircraft positions from free ADS-B feeds (see adsb.py)
  /api/opendata   open high-resolution imagery releases over an area (see opendata.py)
  /api/nisar      windows of NISAR geocoded SLCs for coherent change detection (see nisar.py)

Every /api/ request must come from the board itself: the Host must be one this server answers to
(localhost, an IP address, or a name given with --allow-host), the browser must not mark the request
as cross-site, and it must carry the session cookie that the board's pages set. Requests that fetch,
decode or stream upstream data share a small pool of slots, so they cannot pile up without limit.

An optional AIS logger (AIS_LOGGER_URL, see aislog.py) adds AIS history to /api/ais/at and
/api/ais/ship. It is used only while the board is bound to this machine, unless --share-ais-logger.

Run:  python3 server.py [--port 8642] [--host 127.0.0.1] [--allow-host NAME]
"""

import argparse
import gzip
import hmac
import ipaddress
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import access
from common import CACHE, SSL_CTX, STATE, WEB, http_get, http_open, log
from feeds import PC, PC_COLLECTIONS, SAFE_ID, _iso, firms_query, geo_times, plans_geojson, signed_asset, tle_payload
import adsb
import ais
import aislog
import cachekeeper
import ground
import nisar
import intel
import meteo
import opendata

# set in main()
INTEL = None            # intel.Intel, created in main()
AIS = None              # ais.AIS, created in main()
ADSB = None             # adsb.ADSB, created in main()
NISAR = None            # nisar.Nisar, created in main()
OPENDATA = None         # opendata.OpenData, created in main()
METEO = None            # meteo.Meteo, created in main()
CAMS = None             # ground.Cams, created in main()
KEEPER = None           # cachekeeper.CacheKeeper, created in main()


def h5lite_errors():
    import h5lite
    return (h5lite.H5Error, KeyError)


# --------------------------------------------------------------------------- handler

class Handler(SimpleHTTPRequestHandler):
    server_version = "Cheyenne/1.0"
    protocol_version = "HTTP/1.1"

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, fmt, *args):
        if "/api/" in (str(args[0]) if args else ""):
            log(self.address_string(), fmt % args)

    def end_headers(self):
        if not getattr(self, "path", "/api/").startswith("/api/"):     # errors on a bad request line come before path and headers
            self.send_header("Cache-Control", "no-cache")
            headers = getattr(self, "headers", None)
            if headers is not None and access.host_allowed(headers.get("Host")):
                # The board's pages hand the browser the session cookie its API requests must carry.
                self.send_header("Set-Cookie", "%s=%s; Path=/; HttpOnly; SameSite=Strict" % (self.cookie_name(), access.SESSION))
        super().end_headers()

    def cookie_name(self):
        return "cheyenne_%d" % self.server.server_address[1]     # cookies are shared across ports

    def send_json(self, obj, status=200):
        self.send_bytes(json.dumps(obj, separators=(",", ":")).encode(), "application/json", status)

    def send_bytes(self, body, content_type, status=200):
        encoded = len(body) > 4096 and "gzip" in self.headers.get("Accept-Encoding", "")
        if encoded:
            body = gzip.compress(body, 1)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if encoded:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def stream(self, url, filename, content_type=None):
        try:
            upstream = http_open(url, timeout=120)
        except urllib.error.HTTPError as e:
            return self.send_json({"error": "upstream %s" % e.code, "detail": e.read(300).decode("utf-8", "replace")}, 502)
        with upstream:
            self.send_response(200)
            self.send_header("Content-Type", content_type or upstream.headers.get("Content-Type", "application/octet-stream"))
            length = upstream.headers.get("Content-Length")
            if length:
                self.send_header("Content-Length", length)
            else:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
            self.end_headers()
            try:
                while True:
                    chunk = upstream.read(262144)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True      # the user cancelled the download

    def refused(self, write=False):
        """Why this request must be turned away, or None. Every API request must come from the board."""
        host = self.headers.get("Host", "")
        if not access.host_allowed(host):
            return 421, "this server does not answer to that host name (start it with --allow-host NAME)"
        if not self.path.startswith("/") or self.path.startswith("//"):
            return 400, "bad request"        # keeps the path checked here the same as the one served
        if not self.path.startswith("/api/"):
            return None
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none"):
            return 403, "forbidden"
        origin = self.headers.get("Origin")
        if origin and origin.lower() not in ("http://" + host.lower(), "https://" + host.lower()):
            return 403, "forbidden"
        if write and not origin:
            return 403, "forbidden"
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            jar = {}
        sent = jar[self.cookie_name()].value if self.cookie_name() in jar else ""
        if not hmac.compare_digest(sent.encode(), access.SESSION.encode()):
            return 403, "forbidden: reload the page"
        return None

    def refuse(self, status, message):
        if status == 421:
            log("refused a request for host", repr(self.headers.get("Host", ""))[:80])
        if self.path.startswith("/api/"):
            return self.send_json({"error": message}, status)
        return self.send_bytes((message + "\n").encode(), "text/plain; charset=utf-8", status)

    def do_HEAD(self):
        why = self.refused()
        if why:
            return self.refuse(*why)
        if self.path.startswith("/api/"):
            return self.send_json({"error": "method not allowed"}, 405)
        return super().do_HEAD()

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        try:
            why = self.refused(write=True)
            if why:
                return self.refuse(*why)
            if url.path not in ("/api/intel", "/api/ais", "/api/adsb"):
                return self.send_json({"error": "not found"}, 404)
            if "application/json" not in self.headers.get("Content-Type", ""):
                return self.send_json({"error": "forbidden"}, 403)
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length < 16384:
                raise ValueError("bad request")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("bad request")
            if url.path == "/api/adsb":
                if body.get("action") != "stop":
                    raise ValueError("unknown action")
                ADSB.stop()
                return self.send_json({"ok": True})
            if url.path == "/api/ais":
                if body.get("action") == "stop":
                    AIS.stop()
                    return self.send_json({"ok": True})
                return self.send_json(AIS.area_command(body))
            return self.send_json(INTEL.command(body))
        except (ValueError, KeyError, TypeError) as e:
            return self.send_json({"error": str(e) or "bad request"}, 400)
        except Exception as e:
            log("API error on", url.path, "-", repr(e))
            return self.send_json({"error": str(e) or e.__class__.__name__}, 502)

    def do_GET(self):
        why = self.refused()
        if why:
            return self.refuse(*why)
        url = urllib.parse.urlparse(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        if url.path in access.STREAM_ROUTES:
            slot, wait = access.STREAMS, access.STREAM_WAIT
        elif url.path.startswith(access.HEAVY_ROUTES):
            slot, wait = access.HEAVY, access.HEAVY_WAIT
        else:
            return self.api_get(url)
        if not slot.acquire(timeout=wait):
            return self.send_json({"error": "the server is busy: try again shortly"}, 503)
        try:
            return self.api_get(url)
        finally:
            slot.release()

    def api_get(self, url):
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path.startswith("/api/intel"):
                if url.path == "/api/intel/post":
                    return self.send_json(INTEL.post_text(q.get("k", "")))
                if url.path == "/api/intel/groups":
                    return self.send_json(INTEL.groups_info())
                return self.send_json(INTEL.snapshot(int(q.get("since", "0")), watching=not q.get("peek")))
            if url.path.startswith("/api/ais"):
                if url.path == "/api/ais/ship":
                    hours = min(744, max(1, int(q["hours"]))) if q.get("hours") else None
                    return self.send_json(AIS.ship(int(q.get("mmsi", "0")), hours))
                if url.path == "/api/ais/coverage":
                    return self.send_json(AIS.coverage())
                if url.path == "/api/ais/areas":
                    return self.send_json(AIS.areas())
                box = view = None
                for name in ("bbox", "view"):
                    if name in q:
                        vals = [float(v) for v in q[name].split(",")]
                        if len(vals) != 4 or not all(math.isfinite(v) for v in vals):
                            raise ValueError("%s must be west,south,east,north" % name)
                        if name == "bbox":
                            box = vals
                        else:
                            view = vals
                if url.path == "/api/ais/at":
                    if not box:
                        raise ValueError("bbox is required")
                    return self.send_json(AIS.at(float(q.get("t", "0")) / 1000, box, min(3600, max(300, int(q.get("win", "1800"))))))
                if q.get("meta"):
                    return self.send_json(AIS.meta(box, view))
                return self.send_bytes(AIS.geojson(box, view), "application/geo+json")
            if url.path.startswith("/api/adsb"):
                if url.path == "/api/adsb/aircraft":
                    return self.send_json(ADSB.aircraft(q.get("hex", "")))
                if url.path == "/api/adsb/find":
                    return self.send_json(ADSB.find(q.get("q", "")))
                view = None
                if "view" in q:
                    view = [float(v) for v in q["view"].split(",")]
                    if len(view) != 4 or not all(math.isfinite(v) for v in view) or not (-90 <= view[1] < view[3] <= 90):
                        raise ValueError("view must be west,south,east,north")
                    view[0], view[2] = [v if -180 <= v <= 180 else adsb.wrap(v) for v in (view[0], view[2])]
                return self.send_json(ADSB.snapshot(view, trails=q.get("trails") == "1"))
            if url.path.startswith("/api/nisar/"):
                try:
                    if url.path == "/api/nisar/status":
                        return self.send_json(NISAR.status())
                    if url.path == "/api/nisar/inspect":
                        return self.send_json(NISAR.inspect(q.get("url", "")))
                    if url.path == "/api/nisar/window":
                        pol = q.get("pol", "HH")
                        if pol not in ("HH", "HV", "VH", "VV"):
                            raise ValueError("pol must be HH, HV, VH or VV")
                        if "grid" in q:
                            g = [float(v) for v in q["grid"].split(",")]
                            if len(g) != 4:
                                raise ValueError("grid must be x0,y0,cols,rows")
                            body = NISAR.window(q.get("url", ""), pol, grid=g, epsg=q.get("epsg"))
                        else:
                            b = [float(v) for v in q.get("bbox", "").split(",")]
                            if len(b) != 4 or not all(math.isfinite(v) for v in b):
                                raise ValueError("bbox must be west,south,east,north")
                            body = NISAR.window(q.get("url", ""), pol, bbox=b)
                        return self.send_bytes(body, "application/octet-stream")
                except nisar.NisarError as e:
                    return self.send_json({"error": str(e)}, 502)
                except (h5lite_errors()) as e:
                    return self.send_json({"error": "CANNOT READ THIS PRODUCT: %s" % e}, 502)
                return self.send_json({"error": "not found"}, 404)
            if url.path == "/api/status":
                tle = os.path.join(CACHE, "tle-active.txt")
                return self.send_json({
                    "ok": True, "time": _iso(time.time()),
                    "tleAgeSec": round(time.time() - os.path.getmtime(tle)) if os.path.exists(tle) else None,
                    "cacheMB": round(KEEPER.last["total"] / 1e6, 1) if KEEPER else None,
                })
            if url.path == "/api/tle":
                return self.send_json(tle_payload())
            if url.path == "/api/plans":
                now = time.time()
                start = float(q["start"]) if "start" in q else now
                end = float(q["end"]) if "end" in q else now + 7 * 86400
                box = None
                if "bbox" in q:
                    box = [float(v) for v in q["bbox"].split(",")]
                    if len(box) != 4 or not all(math.isfinite(v) for v in box):
                        raise ValueError("bbox must be west,south,east,north")
                elif "lon" in q and "lat" in q:
                    lon, lat = float(q["lon"]), float(q["lat"])
                    box = [lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01]
                return self.send_json(plans_geojson(q.get("mission", ""), start, end, box))
            if url.path == "/api/firms":
                box = None
                if "bbox" in q:
                    box = [float(v) for v in q["bbox"].split(",")]
                    if len(box) != 4 or not all(math.isfinite(v) for v in box):
                        raise ValueError("bbox must be west,south,east,north")
                meta, body = firms_query(q.get("win", "24h"), q.get("src", "all"), box)
                if q.get("meta"):
                    return self.send_json(meta)
                return self.send_bytes(body, "application/geo+json")
            if url.path == "/api/geo":
                return self.send_json(geo_times())
            if url.path == "/api/meteo":
                when = float(q["t"]) / 1000 if q.get("t") else None
                if when is not None and not math.isfinite(when):
                    raise ValueError("t must be a time in milliseconds")
                try:
                    return self.send_bytes(METEO.field(q.get("field", ""), when), "application/json")
                except meteo.MeteoError as e:
                    return self.send_json({"error": str(e)}, 502)
            if url.path == "/api/cams":
                try:
                    return self.send_bytes(CAMS.catalogue(), "application/json")
                except ground.CamError as e:
                    return self.send_json({"error": str(e)}, 502)
            if url.path == "/api/cams/cam":
                try:
                    return self.send_bytes(CAMS.camera(q.get("id", "")), "application/json")
                except KeyError:
                    return self.send_json({"error": "no such camera"}, 404)
            if url.path == "/api/opendata":
                box = None
                if "bbox" in q:
                    box = [float(v) for v in q["bbox"].split(",")]
                    if len(box) != 4 or not all(math.isfinite(v) for v in box):
                        raise ValueError("bbox must be west,south,east,north")
                return self.send_json(OPENDATA.query([v for v in q.get("src", "").split(",") if v], box))
            if url.path == "/api/download":
                signed, filename = signed_asset(q.get("collection", ""), q.get("item", ""), q.get("asset", ""))
                return self.stream(signed, filename)
            if url.path == "/api/export":
                collection, item = q.get("collection", ""), q.get("item", "")
                if collection not in PC_COLLECTIONS or not SAFE_ID.match(item):
                    raise ValueError("bad request")
                size = max(256, min(4096, int(q.get("size", "2048"))))
                viz = q.get("viz", "")
                if len(viz) > 600 or not re.match(r"^[A-Za-z0-9_=&%+.,;:()*/|\-]*$", viz):
                    raise ValueError("bad visualisation")
                target = "%s/data/v1/item/preview.png?collection=%s&item=%s&%s&max_size=%d" % (PC, collection, item, viz, size)
                name = re.sub(r"[^A-Za-z0-9_\-]", "", q.get("name", "render"))[:40] or "render"
                return self.stream(target, "%s_%s.png" % (item, name), "image/png")
            return self.send_json({"error": "not found"}, 404)
        except (ValueError, KeyError) as e:
            return self.send_json({"error": str(e) or "bad request"}, 400)
        except Exception as e:                    # upstream outage, parse failure...
            log("API error on", url.path, "-", repr(e))
            return self.send_json({"error": str(e) or e.__class__.__name__}, 502)


def local_only(host):
    """True if binding to `host` keeps the board reachable from this machine only."""
    host = (host or "").strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main():
    ap = argparse.ArgumentParser(description="Cheyenne OSINT tracking board")
    ap.add_argument("--host", default="127.0.0.1", help="interface to bind (default: local only)")
    ap.add_argument("--port", type=int, default=8642)
    ap.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="also answer to this host name, e.g. mybox.local (repeatable). "
                         "localhost and IP addresses are always accepted")
    ap.add_argument("--cache-max-mb", type=float, default=1024, metavar="MB",
                    help="size cap for downloads kept in .cache, not counting the gazetteer (default: 1024)")
    ap.add_argument("--intel-budget", type=float, default=0.65, metavar="USD",
                    help="default daily spending cap for Intel place extraction (default: 0.65)")
    ap.add_argument("--share-ais-logger", action="store_true",
                    help="use the AIS logger (AIS_LOGGER_URL) even when --host lets other machines reach this board. "
                         "Check your AIS feeds' terms first: Pelyr's forbid passing its data to anyone else")
    args = ap.parse_args()
    for name in args.allow_host + [args.host]:
        name = name.strip().strip("[]").lower().rstrip(".")
        if name and access.HOST_HEADER.match(name):
            access.ALLOWED_HOSTS.add(name)
    global INTEL, AIS, ADSB, OPENDATA, NISAR, METEO, CAMS, KEEPER
    KEEPER = cachekeeper.CacheKeeper(CACHE, log, max_mb=args.cache_max_mb)
    KEEPER.start()
    INTEL = intel.Intel(STATE, CACHE, http_get, log, ssl_context=SSL_CTX, daily_budget=args.intel_budget)
    logger = aislog.from_env(log)
    if logger and not args.share_ais_logger and not local_only(args.host):
        logger.disable("NOT USED: THIS BOARD IS OPEN TO OTHER MACHINES (START IT WITH --share-ais-logger TO USE IT ANYWAY)")
        log("ais logger: not used, because --host %s lets other machines reach this board and the logger's data "
            "is for your use only. Start with --share-ais-logger to use it anyway." % args.host)
    elif logger and logger.usable:
        log("ais logger: using", logger.url)
    AIS = ais.AIS(STATE, log, ssl_context=SSL_CTX, logger=logger)
    ADSB = adsb.ADSB(log, ssl_context=SSL_CTX)
    NISAR = nisar.Nisar(SSL_CTX, log)
    OPENDATA = opendata.OpenData(CACHE, http_get, log)
    METEO = meteo.Meteo(CACHE, log, ssl_context=SSL_CTX)
    CAMS = ground.Cams(CACHE, log, ssl_context=SSL_CTX)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    print("CHEYENNE tracking board  ->  http://%s:%d/   (Ctrl-C to stand down)" % (
        "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host, args.port), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstanding down")


if __name__ == "__main__":
    main()
