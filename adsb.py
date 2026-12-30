"""
CHEYENNE - ADS-B: live aircraft positions from free community receiver networks.

Feeds (polled only while a browser has the AIRCRAFT layer switched on):

  adsbfi   adsb.fi open data, opendata.adsb.fi. No key. At most one request a second.
           "Personal, non-commercial use only"; adsb.fi must be cited with a link.
  adsblol  adsb.lol, api.adsb.lol. No key, but 500 requests a day per address, so it is used
           only while adsb.fi is failing.

Both serve the readsb "v2" aircraft format. The board's view is covered with circles of at most
250 NM (one for most views, up to MAX_CIRCLES for wide ones), polled in turn with a gap between
requests. Every MIL_EVERY seconds the worldwide list of military aircraft is fetched as well,
so military aircraft stay on the map when the view is too wide to fetch everything.

Each aircraft keeps its latest report (a newer position is never overwritten by an older one)
and a trail of the last TRAIL_SECONDS. Nothing is written to disk.
"""

import gzip
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AGENT = "Cheyenne/1.0 (open-source earth-observation tracking board)"
CLIENT_TTL = 60                  # stop polling this long after the last browser request
MAX_RADIUS_NM = 250              # the feeds' largest circle
MAX_CIRCLES = 9                  # wider views show the military list only
REQ_GAP = 1.5                    # seconds between requests to one feed (adsb.fi allows 1/s)
PERIOD = 5.0                     # a view is refreshed at most this often
MIL_EVERY = 30.0
SHOW_FOR = 120                   # positions older than this are left off the map
FORGET_AFTER = 900
TRAIL_SECONDS = 1800
TRAIL_SEND_SECONDS = 600         # trails drawn for every aircraft cover the last ten minutes
TRAIL_GAP = 4.0
NM = 1.852
KM_PER_DEG = 111.32
STATIC = ("reg", "type", "desc", "op", "year")
SQUAWKS = {"7500": "HIJACK", "7600": "RADIO FAILURE", "7700": "EMERGENCY"}
# IATA airline code (as in flight numbers, "BA462") to ICAO code (as in radio callsigns, "BAW462").
# Many airlines fly some flights under callsigns that do not follow the flight number at all.
AIRLINES = dict(p.split(":") for p in (
    "AA:AAL AC:ACA AD:AZU AF:AFR AI:AIC AK:AXM AM:AMX AR:ARG AS:ASA AT:RAM AV:AVA AY:FIN AZ:ITY A3:AEE "
    "B6:JBU BA:BAW BG:BBC BR:EVA BT:BTI BY:TOM CA:CCA CI:CAL CM:CMP CX:CPA CZ:CSN DE:CFG DL:DAL EI:EIN "
    "EK:UAE EN:DLA ET:ETH EW:EWG EY:ETD FD:AIQ FJ:FJI FB:LZB FR:RYR FX:FDX FZ:FDB F9:FFT GA:GIA GF:GFA "
    "G3:GLO G4:AAY G9:ABY HA:HAL HU:CHH HV:TRA HX:CRK HY:UZB IB:IBE IX:AXB J2:AHY JL:JAL JQ:JST JU:ASL "
    "KC:KZR KE:KAL KL:KLM KQ:KQA KU:KAC LA:LAN LH:DLH LO:LOT LS:EXS LX:SWR LY:ELY ME:MEA MH:MAS MM:APJ "
    "MS:MSR MU:CES NH:ANA NK:NKS NZ:ANZ OS:AUA OU:CTN OZ:AAR PC:PGT PK:PIA PR:PAL PS:AUI QF:QFA QR:QTR "
    "QZ:AWQ RJ:RJA RO:ROT SA:SAA SG:SEJ SK:SAS SN:BEL SQ:SIA SU:AFL SV:SVA TG:THA TK:THY TO:TVF TP:TAP "
    "TR:TGW TW:TWB U2:EZY UA:UAL UL:ALK UO:HKE VA:VOZ VJ:VJC VN:HVN VS:VIR VY:VLG W6:WZZ WK:EDW WN:SWA "
    "WS:WJA WY:OMA X3:TUI Y4:VOI ZH:CSZ 3K:JSA 3U:CSC 5J:CEB 5X:UPS 6E:IGO 7C:JJA").split())
EMERGENCIES = {"general": "EMERGENCY", "lifeguard": "MEDICAL (LIFEGUARD)", "minfuel": "MINIMUM FUEL", "nordo": "RADIO FAILURE",
               "unlawful": "UNLAWFUL INTERFERENCE", "downed": "DOWNED AIRCRAFT"}


class FeedError(Exception):
    pass


class Feed:
    id = label = home = ""
    base = ""

    def __init__(self, ctx):
        self.ctx = ctx
        self.status, self.error, self.last, self.count = "STANDBY", None, 0.0, 0
        self.next_ok = 0.0           # earliest time of the next request (rate limit, back-off)
        self.fails = 0
        self.tried = 0.0
        self.gate = threading.Lock()

    def describe(self):
        return {"id": self.id, "label": self.label, "status": self.status, "error": self.error,
                "last": round(self.last) if self.last else None}

    def get(self, path):
        with self.gate:                  # the poller and searches share the rate limit
            wait = self.next_ok - time.time()
            if wait > 0:
                time.sleep(wait)
            self.tried = time.time()
            self.next_ok = time.time() + REQ_GAP
        req = urllib.request.Request(self.base + path, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20, context=self.ctx) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                self.after(r.headers)
        except urllib.error.HTTPError as e:
            self.fails += 1
            if e.code in (403, 429):
                self.next_ok = time.time() + 120
                self.status, self.error = "RATE LIMITED", "RATE LIMITED (HTTP %d), WAITING 2 MIN" % e.code
            else:
                self.status, self.error = "RETRYING", "HTTP %d" % e.code
            raise FeedError(self.error)
        except Exception as e:
            self.fails += 1
            self.status, self.error = "RETRYING", (str(getattr(e, "reason", "") or e) or e.__class__.__name__)[:120].upper()
            raise FeedError(self.error)
        try:
            data = json.loads(raw)
        except ValueError:
            self.fails += 1
            self.status, self.error = "RETRYING", "UNEXPECTED REPLY"
            raise FeedError(self.error)
        if not isinstance(data, dict) or not isinstance(data.get("ac", data.get("aircraft")), list):
            self.fails += 1
            self.status, self.error = "RETRYING", str(data.get("msg") or data.get("error") or "UNEXPECTED REPLY")[:120].upper() if isinstance(data, dict) else "UNEXPECTED REPLY"
            raise FeedError(self.error)
        self.fails, self.status, self.error, self.last = 0, "RECEIVING", None, time.time()
        self.count += 1
        return data

    def after(self, headers):
        pass

    def usable(self):
        return time.time() >= self.next_ok - REQ_GAP


class AdsbFi(Feed):
    id, label, home = "adsbfi", "ADSB.FI", "https://adsb.fi"
    base = "https://opendata.adsb.fi/api"

    def circle(self, lat, lon, nm):
        return self.get("/v3/lat/%.4f/lon/%.4f/dist/%d" % (lat, lon, nm))

    def military(self):
        return self.get("/v2/mil")

    def lookup(self, kind, values):
        """kind: callsign, registration or hex; values joined into one request."""
        return self.get("/v2/%s/%s" % (kind, ",".join(urllib.parse.quote(v, safe="-") for v in values)))


class AdsbLol(Feed):
    id, label, home = "adsblol", "ADSB.LOL", "https://adsb.lol"
    base = "https://api.adsb.lol"
    remaining = None

    def after(self, headers):
        v = (headers.get("x-ratelimit-remaining") or "").split(",")[0].strip()
        if v.isdigit():
            self.remaining = int(v)

    def usable(self):
        return super().usable() and (self.remaining is None or self.remaining > 40)

    def circle(self, lat, lon, nm):
        return self.get("/v2/point/%.4f/%.4f/%d" % (lat, lon, nm))

    def military(self):
        return self.get("/v2/mil")

    def lookup(self, kind, values):
        return self.get("/v2/%s/%s" % ({"registration": "reg"}.get(kind, kind), ",".join(urllib.parse.quote(v, safe="-") for v in values)))

    def describe(self):
        d = super().describe()
        if self.status == "STANDBY":
            d["status"] = "FALLBACK"
        if self.remaining is not None:
            d["remaining"] = self.remaining
        return d


def wrap(lon):
    return (lon + 180) % 360 - 180


def in_box(lon, lat, box):
    w, s, e, n = box
    if not s <= lat <= n:
        return False
    return w <= lon <= e if w <= e else (lon >= w or lon <= e)


def circles(view, *, max_circles=MAX_CIRCLES):
    """Circles (lat, lon, radius NM) covering the view, or None when it needs more than max_circles."""
    w, s, e, n = view
    if e < w:
        e += 360
    s, n = max(s, -85.0), min(n, 85.0)
    if e - w >= 359 or n <= s:
        return None
    widest = 0.0 if s <= 0 <= n else min(abs(s), abs(n))
    wkm = (e - w) * KM_PER_DEG * math.cos(math.radians(widest))
    hkm = (n - s) * KM_PER_DEG
    r_km = MAX_RADIUS_NM * NM
    half = math.hypot(wkm, hkm) / 2
    if half <= r_km:
        return [((s + n) / 2, wrap((w + e) / 2), max(5, min(MAX_RADIUS_NM, math.ceil(half / NM * 1.05))))]
    side = r_km * math.sqrt(2) * 0.97
    nx, ny = math.ceil(wkm / side), math.ceil(hkm / side)
    if nx * ny > max_circles and max_circles > MAX_CIRCLES:
        options = []
        for columns in range(1, max_circles + 1):
            for rows in range(1, max_circles // columns + 1):
                diagonal = math.hypot(wkm / columns, hkm / rows)
                if diagonal <= 2 * r_km * 0.99:
                    options.append((columns * rows, diagonal, columns, rows))
        if options:
            _, _, nx, ny = min(options)
    if nx * ny > max_circles:
        return None
    out = []
    for j in range(ny):
        for i in range(nx):
            la = s + (n - s) * (j + 0.5) / ny
            lo = w + (e - w) * (i + 0.5) / nx
            tw = (e - w) / nx * KM_PER_DEG * math.cos(math.radians(widest))
            th = (n - s) / ny * KM_PER_DEG
            out.append((la, wrap(lo), min(MAX_RADIUS_NM, math.ceil(math.hypot(tw, th) / 2 / NM * 1.05))))
    return out


def _num(v):
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def _text(v):
    return v.strip() if isinstance(v, str) and v.strip() else None


def normalise(a, now, feed):
    """One readsb v2 aircraft as the board's record, or None without a usable position."""
    hexid = _text(a.get("hex"))
    lat, lon = _num(a.get("lat")), _num(a.get("lon"))
    if not hexid or lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    alt = a.get("alt_baro")
    ground = alt == "ground"
    alt = 0 if ground else _num(alt)
    if alt is None:
        alt = _num(a.get("alt_geom"))
    seen = _num(a.get("seen_pos"))
    if seen is None:
        seen = _num(a.get("seen")) or 0
    trk = _num(a.get("track"))
    if trk is None:
        trk = _num(a.get("true_heading"))
    if trk is None:
        trk = _num(a.get("calc_track"))
    vr = _num(a.get("baro_rate"))
    if vr is None:
        vr = _num(a.get("geom_rate"))
    flags = a.get("dbFlags") if isinstance(a.get("dbFlags"), int) else 0
    return {
        # readsb marks characters it could not decode with "@"
        "hex": hexid.lower(), "flight": _text((a.get("flight") or "").replace("@", "") if isinstance(a.get("flight"), str) else None), "reg": _text(a.get("r")), "type": _text(a.get("t")),
        "desc": _text(a.get("desc")), "op": _text(a.get("ownOp")), "year": _text(a.get("year")),
        "lat": round(lat, 5), "lon": round(lon, 5), "alt": None if alt is None else int(alt), "ground": ground,
        "gs": _num(a.get("gs")), "trk": trk, "vr": vr, "sq": _text(a.get("squawk")), "cat": _text(a.get("category")),
        "emerg": _text(a.get("emergency")), "flags": flags, "src": _text(a.get("type")),
        "nacp": _num(a.get("nac_p")), "nic": _num(a.get("nic")), "t": now - seen, "feed": feed,
    }


def klass(r):
    """Display class: 0 military, 1 of interest, 2 airliner, 3 business/regional, 4 light, 5 helicopter, 6 drone/balloon, 7 other."""
    cat = r.get("cat") or ""
    if r["flags"] & 1:
        return 0
    if r["flags"] & 2:
        return 1
    if cat in ("A3", "A4", "A5"):
        return 2
    if cat in ("A2", "A6"):
        return 3
    if cat in ("A1", "B1", "B4"):
        return 4
    if cat == "A7":
        return 5
    if cat in ("B2", "B6"):
        return 6
    return 7


def alert(r):
    if r.get("sq") in SQUAWKS:
        return SQUAWKS[r["sq"]]
    if r.get("emerg") in EMERGENCIES:
        return EMERGENCIES[r["emerg"]]
    return None


def compact(r):
    """The board's short form of a record, as sent for every aircraft on the map."""
    return {"x": r["hex"], "n": r["flight"] or r["reg"] or r["hex"].upper(), "la": r["lat"], "lo": r["lon"],
            "a": r["alt"], "g": 1 if r["ground"] else 0, "s": r["gs"], "h": r["trk"], "t": round(r["t"], 1),
            "k": klass(r), "c": r["cat"], "ty": r["type"], "e": alert(r)}


def search_terms(q):
    """What to look up for a search: callsigns, registrations and ICAO addresses, and the flight
    number converted to a callsign when the airline is known."""
    raw = re.sub(r"[^A-Za-z0-9-]", "", q or "").upper()[:12]
    plain = raw.replace("-", "")
    if len(plain) < 2:
        raise ValueError("enter a callsign, flight number, registration or ICAO address")
    calls, regs, hexes, converted = [plain], [], [], None
    m = re.fullmatch(r"([A-Z0-9]{2})0*(\d{1,4})([A-Z]?)", plain)
    if m and m.group(1) in AIRLINES:                                  # "BA462", "BA0462" -> "BAW462"
        converted = AIRLINES[m.group(1)] + m.group(2) + m.group(3)
        calls.append(converted)
    m = re.fullmatch(r"([A-Z]{3})0+(\d+[A-Z]?)", plain)           # "BAW0462" -> "BAW462"
    if m:
        calls.append(m.group(1) + m.group(2))
    if "-" in raw:
        regs.append(raw)
    elif re.fullmatch(r"N[1-9][0-9A-Z]{0,4}", plain):
        regs.append(plain)
    if re.fullmatch(r"[0-9A-F]{6}", plain):
        hexes.append(plain.lower())
    return raw, list(dict.fromkeys(calls)), regs, hexes, converted


class ADSB:
    def __init__(self, log, ssl_context=None):
        self.log = log
        self.feeds = [AdsbFi(ssl_context), AdsbLol(ssl_context)]
        self.lock = threading.Lock()
        self.planes = {}             # hex -> latest record
        self.trails = {}             # hex -> list of [t, lat, lon, alt]
        self.client_seen, self.view = 0.0, None
        self.mode, self.mil_at, self.cycle_at = "STANDBY", 0.0, 0.0
        self._started = False

    # ------------------------------------------------------------------ lifecycle

    def watched(self):
        return time.time() - self.client_seen < CLIENT_TTL

    def touch(self, view=None):
        self.client_seen = time.time()
        if view:
            self.view = tuple(view)
        if not self._started:
            self._started = True
            threading.Thread(target=self._loop, daemon=True, name="adsb").start()

    def stop(self):
        self.client_seen = 0.0

    def _feed(self):
        """adsb.fi unless it has failed twice running (or is backing off) and adsb.lol can stand in.
        While adsb.lol stands in, adsb.fi is tried again once a minute."""
        fi, lol = self.feeds
        if (fi.fails < 2 and fi.usable()) or not lol.usable():
            return fi
        if fi.usable() and time.time() - fi.tried >= 60:
            return fi
        return lol

    def _loop(self):
        while True:
            if not self.watched():
                self.mode = "STANDBY"
                for f in self.feeds:
                    if f.status == "RECEIVING":
                        f.status = "STANDBY"
                time.sleep(1)
                continue
            start = time.time()
            # adsb.lol's daily allowance cannot take the military list every 30 s
            if start - self.mil_at >= (MIL_EVERY if self._feed() is self.feeds[0] else 300):
                self.mil_at = start
                self._fetch(lambda f: f.military())
            view = self.view
            todo = circles(view) if view else None
            self.mode = "VIEW" if todo else "WIDE"
            for lat, lon, nm in todo or []:
                if not self.watched():
                    break
                self._fetch(lambda f, a=(lat, lon, nm): f.circle(*a))
            self.cycle_at = time.time()
            self._prune()
            rest = PERIOD - (time.time() - start)
            if rest > 0:
                time.sleep(rest)

    def _fetch(self, call):
        feed = self._feed()
        try:
            data = call(feed)
        except FeedError as e:
            if feed.fails <= 3 or feed.fails % 20 == 0:
                self.log("adsb/%s: %s" % (feed.id, e))
            time.sleep(1)
            return
        now = (data.get("now") or time.time() * 1000) / 1000
        self.ingest(data.get("ac", data.get("aircraft")) or [], now, feed.id)

    # ------------------------------------------------------------------ store

    def ingest(self, rows, now, feed):
        with self.lock:
            for a in rows:
                if not isinstance(a, dict):
                    continue
                r = normalise(a, now, feed)
                if not r:
                    continue
                old = self.planes.get(r["hex"])
                if old and old["t"] >= r["t"]:
                    continue
                if old:
                    for k in STATIC:
                        if r[k] is None:
                            r[k] = old[k]
                self.planes[r["hex"]] = r
                tr = self.trails.setdefault(r["hex"], [])
                if not tr or (r["t"] - tr[-1][0] >= TRAIL_GAP and (abs(r["lat"] - tr[-1][1]) + abs(r["lon"] - tr[-1][2]) > 0.002)):
                    tr.append([r["t"], r["lat"], r["lon"], r["alt"]])

    def _prune(self):
        now = time.time()
        with self.lock:
            for k in [k for k, r in self.planes.items() if now - r["t"] > FORGET_AFTER]:
                del self.planes[k]
                self.trails.pop(k, None)
            for k, tr in self.trails.items():
                if tr and now - tr[0][0] > TRAIL_SECONDS:
                    self.trails[k] = [p for p in tr if now - p[0] <= TRAIL_SECONDS]

    # ------------------------------------------------------------------ API

    def meta(self):
        fi = self.feeds[0]
        receiving = any(f.status == "RECEIVING" for f in self.feeds)
        return {
            "status": "RECEIVING" if receiving else ("CONNECTING" if self.watched() else "STANDBY"),
            "mode": self.mode, "maxCircles": MAX_CIRCLES, "radiusNm": MAX_RADIUS_NM,
            "feeds": [f.describe() for f in self.feeds],
            "error": None if receiving else (fi.error or self.feeds[1].error),
            "attribution": [{"text": f.label.lower(), "href": f.home} for f in self.feeds if f.count],
            "tracked": len(self.planes),
        }

    def snapshot(self, view=None, trails=False):
        """Aircraft (with a recent position) in the view, compact, plus optional trails."""
        self.touch(view)
        now = time.time()
        out, lines, mil, alerts = [], [], 0, []
        with self.lock:
            for r in self.planes.values():
                if now - r["t"] > SHOW_FOR or (view and not in_box(r["lon"], r["lat"], view)):
                    continue
                row = compact(r)
                k, al = row["k"], row["e"]
                out.append(row)
                mil += k == 0
                if al:
                    alerts.append(r["hex"])
                if trails:
                    tr = [p for p in self.trails.get(r["hex"], ()) if now - p[0] <= TRAIL_SEND_SECONDS]
                    if len(tr) > 1:
                        step = max(1, len(tr) // 40)
                        pts = tr[::step]
                        if pts[-1] is not tr[-1]:
                            pts.append(tr[-1])
                        lines.append({"x": r["hex"], "k": k, "p": [[p[2], p[1]] for p in pts]})
        m = self.meta()
        m.update({"inView": len(out), "mil": mil, "alerts": len(alerts)})
        return {"meta": m, "ac": out, "trails": lines if trails else None, "now": round(now, 1)}

    def aircraft(self, hexid):
        hexid = (hexid or "").strip().lower()
        with self.lock:
            r = self.planes.get(hexid)
            if not r:
                raise ValueError("aircraft not tracked (it may have left coverage)")
            r = dict(r)
            trail = [list(p) for p in self.trails.get(hexid, ())]
        now = time.time()
        r.update({"klass": klass(r), "alert": alert(r), "age": round(now - r["t"], 1), "trail": trail, "now": round(now, 1)})
        return r

    def find(self, q):
        """Aircraft matching a callsign, flight number, registration or ICAO address: those this board
        already holds, then the feed's own lookups (at most three requests)."""
        raw, calls, regs, hexes, converted = search_terms(q)
        plain = raw.replace("-", "")
        self.touch()
        want_calls = set(calls)
        want_regs = {r.replace("-", "") for r in regs} | {plain}
        want_hex = set(hexes)
        nopos, errors = {}, []
        feed = self._feed()
        for kind, values in (("callsign", calls), ("registration", regs), ("hex", hexes)):
            if not values:
                continue
            try:
                data = feed.lookup(kind, values)
            except FeedError as e:
                errors.append(str(e))
                continue
            now = (data.get("now") or time.time() * 1000) / 1000
            rows = data.get("ac", data.get("aircraft")) or []
            self.ingest(rows, now, feed.id)
            for a in rows:                   # heard, but without a position (often military Mode S)
                if isinstance(a, dict) and (a.get("lat") is None or a.get("lon") is None) and a.get("hex"):
                    nopos[a["hex"]] = {"x": a["hex"], "n": _text((a.get("flight") or "").replace("@", "")) or _text(a.get("r")) or a["hex"].upper(),
                                       "reg": _text(a.get("r")), "ty": _text(a.get("t")), "mil": bool((a.get("dbFlags") or 0) & 1)}
        now = time.time()
        exact, near = [], []
        with self.lock:
            for r in self.planes.values():
                if now - r["t"] > FORGET_AFTER:
                    continue
                reg = (r["reg"] or "").replace("-", "").upper()
                if (r["flight"] or "").upper() in want_calls or (reg and reg in want_regs) or r["hex"] in want_hex:
                    exact.append(r)
                elif len(plain) >= 3 and ((r["flight"] or "").upper().startswith(plain) or (converted and (r["flight"] or "").upper().startswith(converted))):
                    near.append(r)
        exact.sort(key=lambda r: -r["t"])
        near.sort(key=lambda r: (r["flight"] or ""))
        def row(r):
            d = compact(r)
            d.update({"reg": r["reg"], "op": r["op"], "age": round(now - r["t"])})
            return d
        return {"query": raw, "tried": calls + regs + [h.upper() for h in hexes], "converted": converted,
                "results": [row(r) for r in exact], "similar": [row(r) for r in near[:20]],
                "noPosition": [v for k, v in nopos.items() if k not in {r["hex"] for r in exact}],
                "error": "; ".join(errors) or None}
