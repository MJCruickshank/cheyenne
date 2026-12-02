"""
Open camera feeds for the GROUND layer: public traffic and road-weather cameras that
their operators publish without a key.

  caltrans   California DOT CCTV, 12 districts. Most have a live HLS video stream.
  tfl        Transport for London JamCams. A short video clip, replaced every few minutes.
  fintraffic Finnish road-weather cameras (Digitraffic). Stills every 10 minutes, several views.
  lta        Singapore LTA expressway cameras (data.gov.sg). Stills every minute.
  hktd       Hong Kong Transport Department. Stills every two minutes.

The browser plays the streams and loads the images directly from the operators (all of
them allow cross-origin use). This module only builds the list of cameras, keeps it for
a few hours and answers the details for one camera. It never proxies media.
"""

import gzip
import json
import os
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

AGENT = "Cheyenne/1.0 (open-source OSINT tracking board)"
KEEP = 12 * 3600                # rebuild the camera list after this long (in the background)
STALE_MAX = 7 * 86400           # an older saved list is not shown at all
VIDEO, CLIP, STILL = 0, 1, 2    # what a camera offers at best

SOURCES = {
    "caltrans": {"name": "CALTRANS", "region": "CALIFORNIA, US", "credit": "Caltrans (California Department of Transportation)",
                 "licence": "Public information", "home": "https://quickmap.dot.ca.gov/"},
    "tfl": {"name": "TFL JAMCAMS", "region": "LONDON, UK", "credit": "Powered by TfL Open Data",
            "licence": "TfL open data terms; contains OS data", "home": "https://tfl.gov.uk/traffic/status/"},
    "fintraffic": {"name": "FINTRAFFIC", "region": "FINLAND", "credit": "Fintraffic / digitraffic.fi",
                   "licence": "CC BY 4.0", "home": "https://www.digitraffic.fi/en/road-traffic/"},
    "lta": {"name": "LTA", "region": "SINGAPORE", "credit": "Land Transport Authority via data.gov.sg",
            "licence": "Singapore Open Data Licence", "home": "https://data.gov.sg/"},
    "hktd": {"name": "HK TRANSPORT", "region": "HONG KONG", "credit": "Transport Department, HKSAR Government (DATA.GOV.HK)",
             "licence": "DATA.GOV.HK terms of use", "home": "https://www.hkemobility.gov.hk/en/traffic-information/live/cctv"},
}
CALTRANS_DISTRICTS = range(1, 13)
FI_ROADS = {"vt": "HIGHWAY", "kt": "MAIN ROAD", "st": "REGIONAL ROAD", "yt": "CONNECTING ROAD", "mt": "ROAD"}


class CamError(Exception):
    pass


class Cams:
    def __init__(self, cache_dir, log, ssl_context=None):
        self.path = os.path.join(cache_dir, "cams.json")
        self.log = log
        self.ctx = ssl_context
        self.lock = threading.Lock()
        self.rebuilding = threading.Lock()   # held while a background rebuild runs
        self.built = 0
        self.records = {}          # id -> full record
        self.payload = None        # the compact list sent to the browser
        self.sg = (0, {})          # (fetched at, camera id -> image url): the image links change every minute
        self.fi_views = {}         # station id -> [(preset id, name)]
        self._load_disk()

    # ------------------------------------------------------------------ fetching

    def _get(self, url, timeout=40, headers=None):
        h = {"User-Agent": AGENT, "Accept-Encoding": "gzip"}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=timeout, context=self.ctx) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return body

    def _json(self, url, **kw):
        return json.loads(self._get(url, **kw).decode("utf-8"))

    # ------------------------------------------------------------------ the five feeds

    def _caltrans_district(self, d):
        data = self._json("https://cwwp2.dot.ca.gov/data/d%d/cctv/cctvStatusD%02d.json" % (d, d))
        out = []
        for item in data.get("data", []):
            c = item.get("cctv") or {}
            if c.get("inService") != "true":
                continue
            loc, img = c.get("location") or {}, c.get("imageData") or {}
            try:
                lat, lon = float(loc["latitude"]), float(loc["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            if not lat or not lon:
                continue
            still = (img.get("static") or {}).get("currentImageURL") or ""
            stream = img.get("streamingVideoURL") or ""
            if not stream.startswith("https://") and not still.startswith("https://"):
                continue
            try:
                every = max(60, int(float((img.get("static") or {}).get("currentImageUpdateFrequency") or 2) * 60))
            except ValueError:
                every = 120
            name = (loc.get("locationName") or "").strip()
            name = re.sub(r"\s*:\s*\(\d+\)\s*", " : ", name)
            place = loc.get("nearbyPlace") or ""       # (the county field is not always right)
            rec = {"id": "ct%d-%s" % (d, c.get("index")), "src": "caltrans", "lon": lon, "lat": lat,
                   "name": name.upper() or "CAMERA %s" % c.get("index"),
                   "sub": ("%s%sCALTRANS DISTRICT %d" % (place, ", " if place else "", d)).upper(),
                   "facing": (loc.get("direction") or "").upper()}
            if stream.startswith("https://"):
                rec["video"] = {"type": "hls", "url": stream}
            if still.startswith("https://"):
                rec["still"] = {"url": still, "every": every}
            out.append(rec)
        return out

    def _caltrans(self):
        out, errors = [], 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            for res in pool.map(self._safe(self._caltrans_district), CALTRANS_DISTRICTS):
                if res is None:
                    errors += 1
                else:
                    out.extend(res)
        if not out:
            raise CamError("no Caltrans district answered")
        return out

    def _tfl(self):
        out = []
        for p in self._json("https://api.tfl.gov.uk/Place/Type/JamCam", timeout=60):
            props = {a.get("key"): a.get("value") for a in p.get("additionalProperties") or []}
            if props.get("available") == "false" or not p.get("lat"):
                continue
            rec = {"id": "tfl-" + p["id"].split("_", 1)[-1], "src": "tfl", "lon": p["lon"], "lat": p["lat"],
                   "name": (p.get("commonName") or "").upper(), "sub": "LONDON", "facing": (props.get("view") or "").upper()}
            if (props.get("videoUrl") or "").startswith("https://"):
                rec["video"] = {"type": "mp4", "url": props["videoUrl"], "every": 300}
            if (props.get("imageUrl") or "").startswith("https://"):
                rec["still"] = {"url": props["imageUrl"], "every": 300}
            if "video" in rec or "still" in rec:
                out.append(rec)
        return out

    @staticmethod
    def _fi_name(raw):
        """'vt4_Helsinki_Tattarisuo' -> ('HELSINKI TATTARISUO', 'HIGHWAY 4')."""
        m = re.match(r"^([a-z]+)(\d+)_(.*)$", raw)
        if m and m.group(1) in FI_ROADS:
            return m.group(3).replace("_", " ").upper(), "%s %s" % (FI_ROADS[m.group(1)], m.group(2))
        return raw.replace("_", " ").upper(), ""

    def _fintraffic(self):
        data = self._json("https://tie.digitraffic.fi/api/weathercam/v1/stations", headers={"Digitraffic-User": AGENT})
        out = []
        for f in data.get("features", []):
            p = f.get("properties") or {}
            presets = [x["id"] for x in p.get("presets") or [] if x.get("inCollection")]
            if p.get("collectionStatus") != "GATHERING" or not presets:
                continue
            lon, lat = f["geometry"]["coordinates"][:2]
            name, road = self._fi_name(p.get("name") or p["id"])
            out.append({"id": "fi-" + p["id"], "src": "fintraffic", "lon": lon, "lat": lat, "name": name,
                        "sub": ", ".join(x for x in (road, "FINLAND") if x),
                        "still": {"url": "https://weathercam.digitraffic.fi/%s.jpg" % presets[0], "every": 600},
                        "presets": presets})
        return out

    def _lta_now(self):
        data = self._json("https://api.data.gov.sg/v1/transport/traffic-images", timeout=25)
        cams = (data.get("items") or [{}])[0].get("cameras") or []
        return cams

    def _lta(self):
        out, urls = [], {}
        for c in self._lta_now():
            loc = c.get("location") or {}
            if not loc.get("latitude"):
                continue
            cid = str(c.get("camera_id"))
            urls[cid] = c.get("image")
            out.append({"id": "sg-" + cid, "src": "lta", "lon": loc["longitude"], "lat": loc["latitude"],
                        "name": "EXPRESSWAY CAMERA %s" % cid, "sub": "SINGAPORE",
                        "still": {"url": c.get("image"), "every": 60, "fresh": True}})
        self.sg = (time.time(), urls)
        return out

    def _hktd(self):
        root = ET.fromstring(self._get("https://static.data.gov.hk/td/traffic-snapshot-images/code/Traffic_Camera_Locations_En.xml"))
        out = []
        for im in root.iter("image"):
            g = lambda k: (im.findtext(k) or "").strip()
            try:
                lat, lon = float(g("latitude")), float(g("longitude"))
            except ValueError:
                continue
            url = g("url")
            if not url.startswith("https://"):
                continue
            desc = re.sub(r"\s*\[[^\]]+\]\s*$", "", g("description"))
            out.append({"id": "hk-" + g("key"), "src": "hktd", "lon": lon, "lat": lat, "name": desc.upper(),
                        "sub": ", ".join(x for x in (g("district"), g("region")) if x).upper(),
                        "still": {"url": url, "every": 120}})
        return out

    def _safe(self, fn):
        def run(*a):
            try:
                return fn(*a)
            except Exception as e:  # one bad feed must not take the others down
                self.log("cams: %s failed: %r" % (getattr(fn, "__name__", "feed"), e))
                return None
        return run

    # ------------------------------------------------------------------ the list

    def _build(self):
        t0 = time.time()
        feeds = {"caltrans": self._caltrans, "tfl": self._tfl, "fintraffic": self._fintraffic, "lta": self._lta, "hktd": self._hktd}
        records, status = {}, {}
        with ThreadPoolExecutor(max_workers=5) as pool:
            jobs = {k: pool.submit(self._safe(fn)) for k, fn in feeds.items()}
            for k, job in jobs.items():
                res = job.result()
                if res is None:
                    old = [r for r in self.records.values() if r["src"] == k]       # keep what we had
                    status[k] = {"error": "feed did not answer", "kept": len(old)}
                    res = old
                for r in res:
                    records[r["id"]] = r
                status.setdefault(k, {})["count"] = len(res)
        if not records:
            raise CamError("NO CAMERA FEED ANSWERED")
        self.records = records
        self.built = time.time()
        self._compact(status)
        self.log("cams: %d cameras from %d feeds in %.1fs" % (len(records), sum(1 for s in status.values() if s.get("count")), time.time() - t0))
        try:
            tmp = self.path + ".part"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"built": self.built, "status": status, "records": list(records.values())}, f, separators=(",", ":"))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _compact(self, status):
        sources = []
        for k, s in SOURCES.items():
            st = status.get(k, {})
            sources.append(dict(s, id=k, count=st.get("count", 0), error=st.get("error")))
        cams = []
        for r in self.records.values():
            kind = VIDEO if (r.get("video") or {}).get("type") == "hls" else CLIP if r.get("video") else STILL
            cams.append([r["id"], round(r["lon"], 5), round(r["lat"], 5), r["name"], kind])
        self.payload = json.dumps({"built": int(self.built * 1000), "sources": sources, "cams": cams},
                                  separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    def _load_disk(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if time.time() - d["built"] < STALE_MAX:     # stale is fine: it is shown while a fresh list is built
                self.records = {r["id"]: r for r in d["records"]}
                self.built = d["built"]
                self._compact(d.get("status") or {})
        except (OSError, ValueError, KeyError):
            pass

    def _rebuild_in_background(self):
        try:
            with self.lock:
                self._build()
        except Exception as e:
            self.log("cams: background rebuild failed: %r" % e)
        finally:
            self.rebuilding.release()

    def catalogue(self):
        """The compact camera list. A saved list is returned at once, even when it is due for a
        rebuild; the rebuild then runs in the background. Only the very first list is waited for."""
        if self.payload:
            if time.time() - self.built > KEEP and self.rebuilding.acquire(blocking=False):
                threading.Thread(target=self._rebuild_in_background, name="cams-rebuild", daemon=True).start()
            return self.payload
        with self.lock:
            if not self.payload:
                self._build()
            return self.payload

    # ------------------------------------------------------------------ one camera

    def _fi_presets(self, station):
        hit = self.fi_views.get(station)
        if hit is not None:
            return hit
        try:
            d = self._json("https://tie.digitraffic.fi/api/weathercam/v1/stations/" + station, timeout=15,
                           headers={"Digitraffic-User": AGENT})
            views = [(p["id"], (p.get("presentationName") or "").upper()) for p in d["properties"]["presets"] if p.get("inCollection")]
        except Exception:
            views = []
        if len(self.fi_views) > 500:
            self.fi_views.clear()
        self.fi_views[station] = views
        return views

    def camera(self, cid):
        self.catalogue()
        r = self.records.get(cid)
        if not r:
            raise KeyError("no such camera")
        out = dict(r)
        src = SOURCES[r["src"]]
        out.update(source=src["name"], region=src["region"], credit=src["credit"], licence=src["licence"], home=src["home"])
        if r["src"] == "lta":
            fetched, urls = self.sg
            if time.time() - fetched > 50:
                try:
                    urls = {str(c.get("camera_id")): c.get("image") for c in self._lta_now()}
                    self.sg = (time.time(), urls)
                except Exception as e:
                    self.log("cams: LTA refresh failed: %r" % e)
            if urls.get(cid[3:]):
                out["still"] = dict(r["still"], url=urls[cid[3:]])
        if r["src"] == "fintraffic":
            names = dict(self._fi_presets(cid[3:]))
            out["views"] = [{"name": names.get(p) or "VIEW %d" % (i + 1), "url": "https://weathercam.digitraffic.fi/%s.jpg" % p}
                            for i, p in enumerate(r.get("presets") or [])]
            out.pop("presets", None)
        return json.dumps(out, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
