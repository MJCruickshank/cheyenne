import csv
import io
import json
import math
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import adsb
import ais

from .aircraft import classify, merge_aircraft
from .regions import area_for, in_region
from .rotation import INTERVAL, aircraft_circles, covers
from .store import aircraft_fields, vessel_fields


_ODBL = "Open Database License 1.0 (https://opendatacommons.org/licenses/odbl/1-0/)"
AIR_FEEDS = ("adsbfi", "adsblol")
_VOLUNTEERS = {"station", "udp", "mmsi", "peer"}
_OPEN_WATERS = "Open Waters AIS (https://openwaters.io/ais/)"
_AISHUB = _OPEN_WATERS + ". AISHub (https://www.aishub.net)"
_AGENT = "CheyenneSitrep/1.0 (https://github.com/MJCruickshank/cheyenne)"
_USGS = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_week.geojson"
_FIRMS = "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_24h.csv"
_GIBS = "https://gibs.earthdata.nasa.gov"
_GOES = "GOES-East_ABI_GeoColor"
_VIIRS = "VIIRS_NOAA20_CorrectedReflectance_TrueColor"


def sources(region):
    west, south, east, north = region["bbox"]
    wide = region.get("wide_traffic") is True
    circles = aircraft_circles(region)
    w, s, e, n = area_for(region, "maritime")["bbox"]
    area = (e - w if e >= w else e - w + 360) * (n - s)
    limited = area > (800 if wide else 100)
    sea = "Central area only." if limited else "Full search area."
    goes = -128 <= west < east <= -25 and -52 <= south < north <= 52
    result = [
        dict(id="adsblol", name="adsb.lol", category="aviation", url="https://www.adsb.lol/",
             interval=max(600, len(circles or []) * 360), license="adsb.lol. " + _ODBL, _circles=circles,
             coverage="Airborne aircraft only. Receiver coverage can change." if circles else "Select a smaller area."),
        dict(id="openwaters", name="Open Waters AIS", category="maritime", url="https://openwaters.io/ais/",
             interval=60, max_age=1800, license="Contains information from the Open Waters AIS volunteer database. " + _ODBL,
             coverage=sea + " Only volunteer receivers supply these samples.", _limited=limited),
        dict(id="usgs", name="USGS earthquakes", category="hazards",
             url="https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php",
             interval=300, license="US Geological Survey. Public domain.", coverage="Earthquakes in the last seven days."),
        dict(id="firms", name="NASA FIRMS NOAA-20", category="hazards", url="https://firms.modaps.eosdis.nasa.gov/",
             interval=1200, license="NASA FIRMS. NOAA-20 VIIRS near real-time data.",
             coverage="Heat detections in the last 24 hours. Low confidence detections are excluded."),
        dict(id="gibs", name="NASA GIBS", category="imagery", url="https://worldview.earthdata.nasa.gov/",
             interval=600 if goes else 3600, license="NASA GIBS and NOAA.", _layer=_GOES if goes else _VIIRS,
             coverage="GOES-East weather images." if goes else "NOAA-20 daily images.")
    ]
    if region.get("compare_aircraft") is True:
        result.insert(1, dict(result[0], max_age=adsb.SHOW_FOR))
    if region.get("aircraft_source") == "adsbfi" or region.get("compare_aircraft") is True:
        result[0].update(id="adsbfi", name="adsb.fi", url="https://adsb.fi", interval=30,
                         max_age=adsb.SHOW_FOR, license="adsb.fi. Personal, non-commercial use only.")
    if region.get("include_ground"):
        for source in result:
            if source["category"] == "aviation" and source["_circles"]:
                source.update(max_age=adsb.SHOW_FOR, coverage="Aircraft in flight and on the ground.")
    if region.get("rotate_comparisons") and region.get("compare_aircraft") and circles:
        result[1].update(interval=INTERVAL, coverage="One search circle per comparison. The area changes after each sample.")
    return [s for s in result if s["category"] in region["layers"]]


def _point(x, y):
    return {"type": "Point", "coordinates": [x, y]}


def _boxes(box):
    w, s, e, n = box
    return [box] if w <= e else [(w, s, 180, n), (-180, s, e, n)]


def _features(data):
    doc = data if isinstance(data, dict) else json.loads(data)
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise ValueError("Invalid GeoJSON data.")
    for row in doc["features"]:
        if not isinstance(row, dict):
            continue
        p, g = row.get("properties"), row.get("geometry")
        if not isinstance(p, dict) or not isinstance(g, dict) or g.get("type") != "Point":
            continue
        xy = g.get("coordinates")
        if isinstance(xy, list) and len(xy) >= 2 and all(type(a) in (float, int) for a in xy[:2]):
            x, y = xy[:2]
            if -180 <= x <= 180 and -90 <= y <= 90:
                yield row.get("id"), p, x, y


def _label(value):
    return " ".join(value.split())[:80] if isinstance(value, str) else ""


def _transport(source, key, stamp, x, y, **details):
    return dict(id=key, time=int(stamp), precision="point", geometry=_point(x, y),
                metric="transport", status="measured", url=source["url"], **details)


def _aircraft_details(a, source):
    flight = _label(a["flight"]).upper()
    category = _label(a["cat"])
    registration = _label(a["reg"])
    identity = "ICAO " + a["hex"].upper()
    name = flight or registration
    title = f"Aircraft {name} ({identity})" if name else f"Aircraft {identity}"
    track = a["trk"]
    heading = round(track) % 360 if type(track) in (int, float) and 0 <= track < 360 else None
    fields = aircraft_fields(dict(model=a["type"], flight=flight, emitter=category, description=_label(a["desc"]),
                                  rotorcraft=category == "A7", heading=heading,
                                  altitude_ft=None if a["ground"] else a["alt"], speed_kt=a["gs"],
                                  ground=a["ground"], vertical_fpm=a["vr"], position_source=a["src"]))
    fields.update(title=title, identity=identity, registration=registration or "unknown",
                  operator=_label(a["op"]) or "unknown", receiver="unknown")
    classify(fields, source["name"] if a["flags"] & 1 else None)
    return fields


def position_quality(positions, excluded, region, stamp):
    assessed = low = 0
    for key, row in positions.items():
        if key in excluded or row["ground"] or not in_region(region, row["lon"], row["lat"]):
            continue
        accuracy, integrity = row.get("nacp"), row.get("nic")
        if not (type(accuracy) is int and type(integrity) is int and 0 <= accuracy <= 11 and 0 <= integrity <= 11):
            continue
        assessed += 1
        low += int(accuracy < 7 or integrity < 6)
    return dict(time=int(stamp), assessed=assessed, low=low)


class AircraftSample(list):
    def __init__(self, rows, stamp, end, seen, excluded):
        super().__init__(rows)
        self.stamp = stamp
        self.end = end
        self.seen = seen - excluded
        self.excluded = excluded


def _aviation(source, region, fetch, now):
    if not source["_circles"]:
        raise ValueError("Select a smaller area for aircraft data.")
    positions = {}
    military = set()
    excluded = set()
    seen = set()
    times = []
    region = area_for(region, "aviation")
    primary = source["id"] == "adsbfi"
    area = source.get("_area")
    if not primary and region.get("rotate_comparisons") and (not area or len(source["_circles"]) != 1):
        raise ValueError("Select one comparison area.")
    selected = set()
    path = (adsb.AdsbFi.base + "/v3/lat/%.4f/lon/%.4f/dist/%d" if primary
            else adsb.AdsbLol.base + "/v2/point/%.4f/%.4f/%d")
    count = len(source["_circles"])
    gap = min(adsb.REQ_GAP, 27 / max(1, count - 1))
    next_request = 0
    for circle in source["_circles"]:
        if primary or count > adsb.MAX_CIRCLES:
            wait = next_request - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            next_request = time.monotonic() + gap
        data = json.loads(fetch(path % circle))
        if not isinstance(data, dict) or not isinstance(data.get("ac"), list):
            raise ValueError("Invalid aircraft data.")
        if type(data.get("now")) not in (int, float):
            raise ValueError("No aircraft data time.")
        stamp = data["now"] / 1000
        if not now - adsb.SHOW_FOR <= stamp <= now + 60:
            raise ValueError("Check the aircraft data time.")
        times.append(stamp)
        for item in data["ac"]:
            if not isinstance(item, dict):
                continue
            key = _label(item.get("hex")).lower()
            if not re.fullmatch(r"[0-9a-f]{6}", key) or key in ("000000", "ffffff"):
                continue
            flags = item.get("dbFlags", 0)
            if (type(flags) is not int or flags not in (0, 1)
                    or str(item.get("squawk", "")).strip() in adsb.SQUAWKS
                    or _label(item.get("emergency")).lower() not in ("", "none")):
                excluded.add(key)
                continue
            seen.add(key)
            if flags & 1:
                military.add(key)
            age = item.get("seen_pos", item.get("seen"))
            if type(age) not in (int, float) or not 0 <= age <= adsb.SHOW_FOR:
                continue
            for field in ("alt_baro", "alt_geom"):
                if isinstance(item.get(field), bool):
                    del item[field]
            a = adsb.normalise(item, stamp, source["id"])
            if not a or adsb.alert(a):
                continue
            if now - adsb.SHOW_FOR <= a["t"] <= stamp:
                if area and len(times) == 1:
                    selected.add(key)
                if key not in positions or a["t"] > positions[key]["t"]:
                    positions[key] = a
    for key in military.intersection(positions):
        positions[key]["flags"] |= 1
    rows = [_transport(source, key, a["t"], a["lon"], a["lat"], **_aircraft_details(a, source))
            for key, a in sorted(positions.items())
            if key not in excluded and (not a["ground"] or region.get("include_ground"))
            and in_region(region, a["lon"], a["lat"])]
    sample = AircraftSample(rows, min(times), max(times), seen, excluded)
    if primary and region.get("airspace"):
        sample.quality = position_quality(positions, excluded, region, max(times))
    if area:
        sample.area = area
        sample.selected = sorted(selected - excluded)
        sample.first = times[0]
    return sample


def _active_air_feeds(sources, now):
    return {s["id"] for s in sources if s["id"] in AIR_FEEDS and not s.get("error")
            and s.get("success") and 0 <= now - s["success"] <= adsb.SHOW_FOR}


def paired_at(sources, now, samples):
    if len(_active_air_feeds(sources, now)) < 2:
        return None
    areas = [(samples.get(key) or {}).get("area") for key in AIR_FEEDS]
    if areas[0] != areas[1]:
        return None
    bounds = []
    for key in AIR_FEEDS:
        sample = samples.get(key) or {}
        start, end = sample.get("stamp"), sample.get("end")
        if areas[0]:
            if not sample.get("selected"):
                return None
            start = end = sample.get("first")
        if type(start) not in (int, float) or type(end) not in (int, float):
            return None
        if not now - adsb.SHOW_FOR <= start <= end < now + 1:
            return None
        bounds.extend((start, end))
    return int(max(bounds)) if max(bounds) - min(bounds) <= 30 else None


def compare_aircraft(events, sources, now, samples, *, check_missing=True):
    if not set(AIR_FEEDS).issubset(s["id"] for s in sources):
        return list(events)
    active = _active_air_feeds(sources, now)
    paired = paired_at(sources, now, samples) if check_missing else None
    area = (samples.get("adsblol") or {}).get("area") if paired is not None else None
    selected = {k: set(samples[k]["selected"]) for k in AIR_FEEDS} if area else {}
    excluded = set()
    seen = {}
    for key in AIR_FEEDS:
        sample = samples.get(key) or {}
        excluded.update(sample.get("excluded", ()))
        seen[key] = set(sample.get("seen", ()))
    rows = []
    aircraft = {}
    for row in events:
        source = row["source"]
        if source not in AIR_FEEDS or row["category"] != "aviation":
            rows.append(row)
            continue
        if source not in active or not 0 <= now - row["time"] <= adsb.SHOW_FOR:
            continue
        key = row["identity"].removeprefix("ICAO ").lower()
        if key in excluded:
            continue
        reports = aircraft.setdefault(key, {})
        if source not in reports or reports[source]["time"] < row["time"]:
            reports[source] = row
    for key, reports in aircraft.items():
        latest = max(reports.values(), key=lambda r: (r["time"], r["source"] == "adsbfi"))
        row = dict(latest, feeds=[feed for feed in AIR_FEEDS if feed in reports])
        other = "adsblol" if latest["source"] == "adsbfi" else "adsbfi"
        if other in reports:
            merge_aircraft(row, reports[other])
        if area and (not covers(area, row) or any(key not in selected[feed] for feed in reports)):
            rows.append(row)
            continue
        if paired is not None:
            row["compared_at"] = paired
            if other not in reports and key not in seen[other]:
                row["missing_feed"] = other
        rows.append(row)
    return sorted(rows, key=lambda row: row["time"], reverse=True)


_SHIP_TYPES = {
    30: "Fishing", 31: "Towing", 32: "Large tow", 33: "Dredging or underwater work",
    34: "Diving operations", 35: "Military operations", 36: "Sailing", 37: "Pleasure craft",
    50: "Pilot vessel", 51: "Search and rescue", 52: "Tug", 53: "Port tender",
    54: "Pollution control", 55: "Law enforcement", 58: "Medical transport", 59: "Noncombatant",
}


def _ship_details(key, p, origin):
    code = p.get("type")
    role = "unknown"
    classification = "unknown"
    basis = "No AIS vessel type reported."
    if code:
        basis = f"Reported AIS type {code}."
        role = _SHIP_TYPES.get(code) or {
            2: "Wing in ground", 4: "High-speed craft", 6: "Passenger",
            7: "Cargo", 8: "Tanker", 9: "Other",
        }.get(code // 10, f"AIS type {code}")
        if code == 35:
            classification = "military"
        elif code in (30, 36, 37) or 60 <= code <= 89:
            classification = "civilian"
            basis += " Civilian use inferred from the reported vessel type."
        else:
            basis += " This type alone does not establish military or civilian use."
    identity = "MMSI " + key
    name = _label(p.get("name")).replace("@", " ").strip()
    title = f"Ship {name} ({identity})" if name else f"Ship {identity}"
    direction = p.get("heading")
    if type(direction) not in (int, float) or not 0 <= direction < 360:
        direction = p.get("cog")
    heading = round(direction) % 360 if type(direction) in (int, float) and 0 <= direction < 360 else None
    fields = vessel_fields(dict(vessel_name=name, flag=_label(p.get("flag")).upper(),
                                heading=heading, speed_kt=p.get("sog")))
    return dict(title=title, identity=identity, registration="unknown", operator=_label(p.get("operator")) or "unknown",
                role=role, classification=classification, basis=basis, receiver=origin, **fields)


class MaritimeSample(list):
    def __init__(self, rows, counts):
        super().__init__(rows)
        self.aishub = counts


def _sea_areas(box, limited):
    if limited:
        return [ais.capped_box(box, max_sq_deg=95)[0]]
    west, south, east, north = box
    area = (east - west) * (north - south)
    if area <= 100:
        return [_boxes(box)]
    columns = max(2, math.ceil(area / 200))
    edges = [west + (east - west) * i / columns for i in range(columns)] + [east]
    y = (north + south) / 2
    return [[(w, s, e, n)] for w, e in zip(edges, edges[1:])
            for s, n in ((south, y), (y, north))]


def _vessels(boxes, fetch):
    if sum((e - w) * (n - s) for w, s, e, n in boxes) > 100:
        raise ValueError("Select a smaller area for ship data.")
    query = [("bbox", f"{s},{w},{n},{e}") for w, s, e, n in boxes]
    url = "https://ais.openwaters.io/v1/vessels?" + urlencode(query, safe=",") + "&max_age=30m&kind=vessel"
    data = json.loads(fetch(url, headers={"User-Agent": _AGENT}))
    if not isinstance(data, dict) or data.get("truncated"):
        raise ValueError("Incomplete ship data.")
    return data


def _maritime(source, region, fetch, now):
    region = area_for(region, "maritime")
    areas = _sea_areas(region["bbox"], source["_limited"])
    positions = {}
    excluded = set()
    statistics = region.get("aishub_counts") is True and not source["_limited"]
    hub, distress = {}, set()
    for boxes in areas:
        data = _vessels(boxes, fetch)
        credits = data.get("attribution")
        credited_hub = isinstance(credits, dict) and credits.get("aishub") == _AISHUB
        for key, p, x, y in _features(data):
            origin = str(p.get("source", "")).partition(":")[0]
            if origin == "aishub" and not credited_hub:
                statistics = False
            if not any(adsb.in_box(x, y, b) for b in boxes):
                continue
            if p.get("kind") != "vessel":
                continue
            if origin == "aishub":
                if not statistics or "license" in p:
                    continue
            elif origin in _VOLUNTEERS:
                credited = isinstance(credits, dict) and credits.get(origin) == _OPEN_WATERS
                if p.get("license") != "CC0-1.0" and ("license" in p or not credited):
                    continue
            else:
                continue
            key = str(key)
            if not re.fullmatch(r"[1-9][0-9]{8}", key) or str(p.get("mmsi", key)) != key:
                continue
            if p.get("nav_status") in (14, "14"):
                (distress if origin == "aishub" else excluded).add(key)
                continue
            code = p.get("type")
            if code is not None and (type(code) is not int or not 0 <= code <= 99):
                continue
            try:
                value = p["position_at"].replace("Z", "+00:00")
                value = re.sub(r"[.]([0-9]+)(?=[+-])", lambda m: "." + m[1][:6].ljust(6, "0"), value)
                position_time = datetime.fromisoformat(value)
                if position_time.tzinfo is None:
                    continue
                stamp = position_time.timestamp()
            except (KeyError, AttributeError, ValueError, OverflowError):
                continue
            if origin == "aishub":
                if now - 1800 <= stamp <= now and (key not in hub or stamp > hub[key][0]):
                    hub[key] = stamp, code, in_region(region, x, y)
            elif now - 1800 <= stamp <= now + 60 and (key not in positions or stamp > positions[key][0]):
                positions[key] = stamp, x, y, p, origin
    rows = [_transport(source, key, stamp, x, y, **_ship_details(key, p, origin))
            for key, (stamp, x, y, p, origin) in sorted(positions.items())
            if key not in excluded and in_region(region, x, y)]
    types = {key: code for key, (_, code, inside) in hub.items()
             if inside and key not in distress and key not in excluded}
    if not statistics or not types:
        return rows
    for row in rows:
        types.pop(row["id"], None)
    roles = list(types.values())
    return MaritimeSample(rows, (now, len(roles), roles.count(35), roles.count(55)))


def _quakes(box, fetch):
    out = []
    for key, p, x, y in _features(fetch(_USGS)):
        if not adsb.in_box(x, y, box) or p.get("type") != "earthquake" or p.get("status") == "deleted":
            continue
        mag = p.get("mag")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            continue
        if type(mag) not in (int, float) or not math.isfinite(mag) or type(p.get("time")) is not int:
            continue
        out.append(dict(id=key, title=f"Earthquake of magnitude {mag:g}", time=p["time"] // 1000,
                        value=mag, metric="magnitude", status="measured", geometry=_point(x, y), precision="point",
                        location=p.get("place") or "", url="https://earthquake.usgs.gov/earthquakes/eventpage/" + key))
    return out


def _fires(source, box, fetch, now):
    rows = csv.DictReader(io.StringIO(fetch(_FIRMS).decode("utf-8-sig")))
    if not {"longitude", "latitude", "acq_date", "acq_time", "frp", "confidence"}.issubset(rows.fieldnames or []):
        raise ValueError("Invalid FIRMS data.")
    out = []
    for row in rows:
        try:
            x, y = float(row["longitude"]), float(row["latitude"])
            if not adsb.in_box(x, y, box) or row["confidence"] not in ("nominal", "high", "n", "h"):
                continue
            date = row["acq_date"] + " " + row["acq_time"].zfill(4)
            stamp = int(datetime.strptime(date, "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc).timestamp())
            power = float(row["frp"])
        except (TypeError, ValueError, AttributeError):
            continue
        if now - 86400 <= stamp <= now and math.isfinite(power) and power >= 0:
            out.append(dict(id=f"{stamp}_{x:.5f}_{y:.5f}", time=stamp, title="VIIRS heat detection",
                            metric="fire_power", value=power, unit="MW", precision="point",
                            geometry=_point(x, y), status="measured", url=source["url"]))
    return out


def _imagery(source, box, fetch, now):
    layer = source["_layer"]
    level = 7 if layer == _GOES else 9
    url = (_GIBS + "/wmts/epsg3857/best/wmts.cgi?SERVICE=WMTS&REQUEST=DescribeDomains&VERSION=1.0.0"
           + f"&LAYER={layer}&TILEMATRIXSET=GoogleMapsCompatible_Level{level}")
    times = re.findall(rb"(\d{4}-\d\d-\d\d(?:T\d\d:\d\d:\d\dZ)?)/(\d{4}-\d\d-\d\d(?:T\d\d:\d\d:\d\dZ)?)/P",
                       fetch(url)[-2048:])
    if not times:
        raise ValueError("No image time in the NASA data.")
    first, last = times[-1]
    date = last.decode("ascii")
    stamp = int(datetime.fromisoformat(date.rstrip("Z")).replace(tzinfo=timezone.utc).timestamp())
    if stamp > now + 60:
        raise ValueError("Check the satellite image time.")
    if layer == _VIIRS and first != last and stamp >= now - now % 86400:
        stamp -= 86400
        date = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
    title = "GOES-East satellite image" if layer == _GOES else "NOAA-20 daily satellite image"
    out = []
    for index, (w, s, e, n) in enumerate(_boxes(box)):
        scale = 768 / max(e - w, n - s)
        query = urlencode(dict(SERVICE="WMS", VERSION="1.1.1", REQUEST="GetMap", LAYERS=layer, STYLES="",
                               SRS="EPSG:4326", BBOX=f"{w},{s},{e},{n}", WIDTH=max(1, round((e - w) * scale)),
                               HEIGHT=max(1, round((n - s) * scale)), FORMAT="image/jpeg", TIME=date), safe=",:/")
        image = _GIBS + "/wms/epsg4326/best/wms.cgi?" + query
        out.append(dict(id=f"{stamp}_{index}", title=title, time=stamp, status="measured", precision="area",
                        time_precision="minute" if layer == _GOES else "day",
                        geometry=_point((w + e) / 2, (s + n) / 2), image=image, url=image))
    return out


def collect(source, region, fetch, now):
    box = region["bbox"]
    key = source["id"]
    if key in ("adsblol", "adsbfi"):
        return _aviation(source, region, fetch, now)
    if key == "openwaters":
        return _maritime(source, region, fetch, now)
    if key == "usgs":
        return _quakes(box, fetch)
    if key == "firms":
        return _fires(source, box, fetch, now)
    if key == "gibs":
        return _imagery(source, box, fetch, now)
    raise ValueError("Unknown source.")
