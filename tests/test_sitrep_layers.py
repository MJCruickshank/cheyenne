import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from sitrep.layers import collect, sources
from sitrep.regions import load_region
from test_regions import sample_region


NOW = int(datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc).timestamp())


def _source(key, region):
    return next(s for s in sources(region) if s["id"] == key)


def _run(key, data, region=None):
    region = region or sample_region()
    calls = []

    def fetch(url, headers=None):
        calls.append((url, headers))
        return data if isinstance(data, bytes) else json.dumps(data).encode("ascii")

    events = collect(_source(key, region), region, fetch, NOW)
    return events, calls


def _feature(key, x, y, **properties):
    return dict(id=key, type="Feature", properties=properties, geometry=dict(type="Point", coordinates=[x, y]))


def _geo(*features):
    return dict(type="FeatureCollection", features=list(features))


def test_sources_and_limits():
    total = 0
    for region in (sample_region(), load_region("jamaica")):
        assert {s["id"] for s in sources(region)} == {"adsblol", "openwaters", "usgs", "firms", "gibs"}
        for s in sources(region):
            assert s["url"].startswith("https://") and s["license"] and s["coverage"] and s["interval"] > 0
            if s["category"] in ("maritime", "aviation"):
                assert "https://opendatacommons.org/licenses/odbl/1-0/" in s["license"]
        air = _source("adsblol", region)
        total += len(air["_circles"]) * (86400 // air["interval"])
        region["layers"] = ["hazards"]
        assert {s["id"] for s in sources(region)} == {"usgs", "firms"}
    assert 0 < total < 500


def test_aircraft_samples():
    plane = dict(hex="aaaa01", flight="AAL555", category="A3", lat=22.13, lon=-79.12, seen_pos=2.5)
    rows = [dict(plane, hex="AAAA01", seen_pos=2.8, lon=-79.2, flight="OLD01"),
            dict(plane, r="TEST-1", t="T001", ownOp="Example Air"),
            dict(plane, hex="aaaa02", dbFlags=1, desc="Example model"),
            dict(plane, hex="aaaa03", category="A7", flight=""),
            dict(plane, hex="aaaa04", flight="ACX042"), dict(plane, seen_pos=10, flight="OLD02")]
    events, calls = _run("adsblol", dict(now=NOW * 1000, ac=rows))
    assert len(calls) == 4
    assert all(url.startswith("https://api.adsb.lol/v2/point/") and int(url.split("/")[-1]) <= 250 for url, _ in calls)
    assert [r["id"] for r in events] == ["aaaa01", "aaaa02", "aaaa03", "aaaa04"]
    airliner, military, rotorcraft, other = events
    for event in events:
        assert event["metric"] == "transport" and event["status"] == "measured"
        assert event["precision"] == "point" and event["time"] == NOW - 3 and type(event["time"]) is int
        assert event["geometry"] == {"type": "Point", "coordinates": [-79.12, 22.13]}
        assert event["url"] == "https://www.adsb.lol/" and event["receiver"] == "unknown"
        assert "value" not in event and "track" not in event
    assert airliner["identity"] == "ICAO AAAA01" and "AAL555" in airliner["title"]
    assert airliner["registration"] == "TEST-1" and airliner["operator"] == "Example Air"
    assert airliner["classification"] == "civilian" and "inferred" in airliner["basis"]
    assert "T001" in airliner["role"] and "Airline" in airliner["role"]
    assert military["classification"] == "military" and "military flag" in military["basis"]
    assert "Example model" in military["role"] and military["operator"] == "unknown"
    assert rotorcraft["classification"] == "unknown" and rotorcraft["role"] == "Rotorcraft"
    assert other["classification"] == other["operator"] == other["registration"] == "unknown"
    assert "OLD" not in json.dumps(events)


def test_aircraft_labels():
    plane = dict(hex="aaaa01", lat=22, lon=-79, seen_pos=2)
    rows = [dict(plane, category="A7", dbFlags=1, t="T001", track=359.8, alt_baro=0, gs=0),
            dict(plane, hex="aaaa02", true_heading=91.6, alt_geom=1250, gs=84.2),
            dict(plane, hex="aaaa03", desc="Rotorcraft"),
            dict(plane, hex="aaaa04", t="Long description", track=-1, alt_baro=True, gs=-1)]
    events, _ = _run("adsblol", dict(now=NOW * 1000, ac=rows))
    rotor, other, missing, invalid = events
    assert rotor["rotorcraft"] is True and rotor["model"] == "T001"
    assert rotor["classification"] == "military" and "A7" in rotor["basis"]
    assert rotor["heading"] == rotor["altitude_ft"] == rotor["speed_kt"] == 0
    assert other["heading"] == 92 and other["altitude_ft"] == 1250 and other["speed_kt"] == 84.2
    assert "rotorcraft" not in other
    for event in (missing, invalid):
        assert not {"model", "rotorcraft", "heading", "altitude_ft", "speed_kt"}.intersection(event)


@pytest.mark.parametrize("changes", [
    dict(dbFlags=2), dict(dbFlags=4), dict(dbFlags=8), dict(dbFlags=9), dict(dbFlags="1"),
    dict(dbFlags=True), dict(emergency="general"), dict(squawk="7500"), dict(squawk=7700),
    dict(alt_baro="ground"), dict(lat=27.4), dict(seen_pos=121), dict(seen_pos=-1),
    dict(seen_pos=None), dict(hex="~aaaa01"), dict(hex="invalid"), dict(hex="000000"),
])
def test_exclude_aircraft(changes):
    plane = dict(hex="aaaa01", category="A3", flight="AAL555", lat=22.13, lon=-79.12, seen_pos=2)
    assert not _run("adsblol", dict(now=NOW * 1000, ac=[dict(plane, **changes)]))[0]


def test_exclude_private_and_emergency_duplicates():
    plane = dict(hex="aaaa01", lat=22.13, lon=-79.12, seen_pos=2)
    other = dict(plane, hex="aaaa02")
    rows = [plane, dict(plane, hex="AAAA01", dbFlags=5), dict(other, squawk="7600"), other]
    assert not _run("adsblol", dict(now=NOW * 1000, ac=rows))[0]


def test_no_aircraft_data():
    assert not _run("adsblol", dict(now=NOW * 1000, ac=[]))[0]
    with pytest.raises(ValueError):
        _run("adsblol", dict(now=(NOW - 180) * 1000, ac=[]))
    with pytest.raises(ValueError):
        _run("adsblol", dict(error="Busy"))
    with pytest.raises(ValueError, match="smaller area"):
        _run("adsblol", {}, dict(bbox=[-150, -60, 120, 60], layers=["aviation"]))


def test_ship_samples():
    def ship(key, **data):
        p = dict(kind="vessel", license="CC0-1.0", type=71, source="station:private", position_at="2026-01-03T11:58:00Z")
        return _feature(key, -77.2, 18.4, **{**p, **data})

    ships = _geo(ship(123456780, name="OLD"), ship(123456781, source="udp:private", type=55),
                 ship("123456780", position_at="2026-01-03T11:58:00.8Z", name="EXAMPLE@@", operator="Sample Line"),
                 ship(123456780, position_at="2026-01-03T11:58:00.5Z", name="OLDER"),
                 ship(123456780, position_at="2026-01-03T11:58:00.799999999+00:00", name="OLDER"),
                 ship(123456782, source="aisstream"), ship(123456783, source="aishub"),
                 ship(123456784, type=35), ship(123456785, kind="sar"), ship(123456786, nav_status=14),
                 ship(123456786), ship(123456787, position_at="2026-01-03T10:58:00Z"),
                 ship(123456788, license="unknown"), ship(123456789, type=None), ship(123), ship("invalid"),
                 ship(123456790, position_at="2026-01-03T11:58:00"), ship(123456791, type=True),
                 ship(123456792, position_at="2026-01-03T12:01:01Z"))
    events, calls = _run("openwaters", ships, load_region("jamaica"))
    url, headers = calls[0]
    assert len(calls) == 1 and headers["User-Agent"].startswith("CheyenneSitrep/")
    query = parse_qs(urlsplit(url).query)
    assert query == dict(bbox=["17.3,-78.9,18.9,-75.9"], max_age=["30m"], kind=["vessel"])
    assert [r["id"] for r in events] == ["123456780", "123456781", "123456784", "123456789"]
    cargo, police, military, other = events
    for event in events:
        assert event["metric"] == "transport" and event["status"] == "measured"
        assert event["precision"] == "point" and event["time"] == NOW - 120 and type(event["time"]) is int
        assert event["geometry"] == {"type": "Point", "coordinates": [-77.2, 18.4]}
        assert event["url"] == "https://openwaters.io/ais/" and "track" not in event
    assert cargo["identity"] == "MMSI 123456780" and "EXAMPLE" in cargo["title"]
    assert cargo["role"] == "Cargo" and cargo["operator"] == "Sample Line" and cargo["receiver"] == "station"
    assert cargo["classification"] == "civilian" and "inferred" in cargo["basis"] and "71" in cargo["basis"]
    assert police["classification"] == "unknown" and police["role"] == "Law enforcement"
    assert police["receiver"] == "udp" and police["operator"] == "unknown"
    assert military["classification"] == "military" and "35" in military["basis"]
    assert other["classification"] == other["role"] == "unknown"
    assert all(item not in json.dumps(events) for item in ("private", "OLD", "@@"))


@pytest.mark.parametrize("origin", ["aishub", "aisstream", "station-data", "new", "", None])
def test_unknown_or_restricted_ship_source(origin):
    p = dict(source=origin, type=60, kind="vessel", license="CC0-1.0", position_at="2026-01-03T11:59:00Z")
    assert not _run("openwaters", _geo(_feature(123456780, -79.3, 21.3, **p)))[0]


@pytest.mark.parametrize("origin", ["station", "udp", "mmsi", "peer"])
def test_volunteer_ship_source(origin):
    p = dict(source=origin + ":private", type=80, kind="vessel", license="CC0-1.0", position_at="2026-01-03T11:59:00Z")
    ships = _geo(_feature(123456780, -79.3, 21.3, **p), _feature(123456781, 21.3, -79.3, **p))
    events, calls = _run("openwaters", ships)
    assert len(events) == 1 and events[0]["receiver"] == origin and events[0]["role"] == "Tanker"
    assert events[0]["geometry"]["coordinates"] == [-79.3, 21.3]
    assert parse_qs(urlsplit(calls[0][0]).query)["bbox"] == ["19,-84,27,-75"]


def test_large_ship_area():
    zone = dict(bbox=[-50, 0, 50, 40], layers=["maritime"])
    assert "Central area" in sources(zone)[0]["coverage"]
    p = dict(kind="vessel", license="CC0-1.0", type=71, source="station", position_at="2026-01-03T11:58:00Z")
    events, calls = _run("openwaters", _geo(_feature(123456780, 40, 20, **p)), zone)
    assert not events
    box = parse_qs(urlsplit(calls[0][0]).query)["bbox"][0]
    s, w, n, e = map(float, box.split(","))
    assert 0 < (e - w) * (n - s) <= 100


def test_exclude_points_in_a_hole():
    region = sample_region()
    region.pop("aviation_bbox")
    region.pop("maritime_bbox")
    region["boundary"]["coordinates"].append([[-80, 22], [-79.8, 22], [-79.8, 22.2], [-80, 22.2], [-80, 22]])
    plane = dict(hex="aaaa01", flight="AAL123", category="A3", lat=22.13, lon=-79.91, seen_pos=2)
    events, _ = _run("adsblol", dict(now=NOW * 1000, ac=[plane]), region)
    assert not events
    p = dict(kind="vessel", license="CC0-1.0", type=71, source="station", position_at="2026-01-03T11:58:00Z")
    assert not _run("openwaters", _geo(_feature(123456780, -79.91, 22.13, **p)), region)[0]


def test_usgs():
    p = dict(type="earthquake", time=NOW * 1000 + 300, mag=3.4, place="Example", url="https://invalid.example/")
    events, _ = _run("usgs", _geo(_feature("us1", -80, 22, **p), _feature("us2", -81, 25, **p),
                                  _feature("us3", -80, 22, **p, status="deleted"), {}, None))
    assert len(events) == 1
    event = events[0]
    assert event["id"] == "us1" and event["value"] == 3.4 and event["time"] == NOW
    assert event["url"] == "https://earthquake.usgs.gov/earthquakes/eventpage/us1"


def test_firms():
    rows = (b"latitude,longitude,frp,acq_date,acq_time,confidence\n"
            b"22,-79,9.3,2026-01-03,0204,nominal\n"
            b"22,-79,8.4,2026-01-03,0204,low\n"
            b"22,-79,8.4,2026-01-01,0204,high\n"
            b"25,-79,10.2,2026-01-03,1159,high\n"
            b"22,-79,NaN,2026-01-03,1159,high\n"
            b"22,-79,9.2,2026-01-03,2500,high\n")
    events, _ = _run("firms", rows)
    assert len(events) == 1 and events[0]["value"] == 9.3
    assert events[0]["time"] == NOW - (9 * 60 + 56) * 60
    assert events[0]["geometry"]["coordinates"] == [-79, 22]


@pytest.mark.parametrize("key", ["usgs", "firms", "openwaters", "gibs", "adsblol"])
def test_reject_invalid_data(key):
    with pytest.raises(ValueError):
        _run(key, b"<html>Service error</html>")


def test_satellite_images():
    data = b"<Domain>2026-01-01T10:00:00Z/2026-01-03T11:40:00Z/PT10M</Domain>"
    events, _ = _run("gibs", data)
    assert len(events) == 1 and events[0]["time"] == NOW - 1200
    url = urlsplit(events[0]["image"])
    query = parse_qs(url.query)
    assert url.hostname == "gibs.earthdata.nasa.gov" and query["LAYERS"] == ["GOES-East_ABI_GeoColor"]
    assert query["TIME"] == ["2026-01-03T11:40:00Z"] and query["BBOX"] == ["-84,20,-75,24"]
    zone = dict(bbox=[137, 34, 141, 37], layers=["imagery"])
    events, _ = _run("gibs", b"<Domain>2025-01-01/2026-01-03/P1D</Domain>", zone)
    assert events[0]["time_precision"] == "day" and "TIME=2026-01-02" in events[0]["image"]
    assert "VIIRS_NOAA20" in events[0]["image"]


def test_undocumented_ship_license():
    props = dict(kind="vessel", source="station", type=71, position_at="2026-01-03T11:58:00Z")
    assert not _run("openwaters", _geo(_feature(339000001, -79, 22, **props)))[0]


@pytest.mark.parametrize("change", [dict(lat=28), dict(alt_baro="ground")])
def test_newer_aircraft_report_leaves_sample(change):
    row = dict(hex="aaaa01", lat=22, lon=-79, seen_pos=30)
    latest = dict(row, seen_pos=2, **change)
    assert not _run("adsblol", dict(now=NOW * 1000, ac=[latest, row]))[0]


def test_aircraft_area_and_provider(monkeypatch):
    sleeps = []
    monkeypatch.setattr("sitrep.layers.time.sleep", sleeps.append)
    region = dict(sample_region(), aircraft_source="adsbfi")
    plane = dict(hex="aaaa01", dbFlags=1, category="A7", flight="ACX042 ", desc="Rotorcraft",
                 lat=26.1, lon=-80.5, seen_pos=1)
    events, calls = _run("adsbfi", dict(now=NOW*1000, ac=[plane]), region)
    assert len(calls) == 4 and len(sleeps) == 3 and min(sleeps) >= 1
    assert all(url.startswith("https://opendata.adsb.fi/api/v3/lat/") for url, _ in calls)
    assert len(events) == 1
    row = events[0]
    assert row["classification"] == "military" and row["basis"].startswith("adsb.fi ")
    assert row["flight"] == "ACX042" and row["description"] == "Rotorcraft"
    assert row["url"] == "https://adsb.fi" and region["bbox"][3] == 24
    quake = _feature("other", -80.5, 26.1, title="Quake", type="earthquake", time=NOW*1000)
    assert not _run("usgs", _geo(quake), region)[0]


def _pair(monkeypatch, primary, secondary, delta=0):
    from sitrep.store import event_record

    monkeypatch.setattr("sitrep.layers.time.sleep", lambda delay: None)
    region = dict(sample_region(), compare_aircraft=True, aircraft_source="adsbfi")
    feeds = [s for s in sources(region) if s["category"] == "aviation"]
    assert [s["id"] for s in feeds] == ["adsbfi", "adsblol"]
    assert [s["interval"] for s in feeds] == [30, 1440]
    assert all(s["max_age"] == 120 for s in feeds)
    assert feeds[0]["_circles"] == feeds[1]["_circles"]
    events = []
    samples = {}
    for source, rows, timestamp in zip(feeds, (primary, secondary), (NOW, NOW - delta)):
        source["success"] = NOW
        data = {"now": timestamp * 1000, "ac": rows}
        sample, calls = _run(source["id"], data, region)
        assert len(calls) == 4
        events.extend(event_record(row, source, region) for row in sample)
        samples[source["id"]] = dict(stamp=sample.stamp, end=sample.end, seen=sorted(sample.seen),
                                     excluded=sorted(sample.excluded))
    return events, feeds, samples


def test_paired_aircraft(monkeypatch):
    from sitrep.layers import compare_aircraft, paired_at

    plane = dict(hex="aaaa01", lat=22.1, lon=-79, seen_pos=1)
    primary = [dict(plane, hex="AAAA01", seen_pos=5, ownOp="Owner", desc="Type", dbFlags=1),
               dict(plane, hex="aaaa02")]
    secondary = [dict(plane, lon=-79.1), dict(plane, hex="aaaa03")]
    events, feeds, samples = _pair(monkeypatch, primary, secondary)
    assert paired_at(feeds, NOW, samples) == NOW
    unrelated = dict(source="openwaters", category="maritime", time=NOW-1)
    rows = compare_aircraft([unrelated, *events], feeds, NOW, samples)
    assert len(rows) == 4 and unrelated in rows
    aircraft = {row["identity"]: row for row in rows if row["category"] == "aviation"}
    common = aircraft["ICAO AAAA01"]
    assert common["source"] == "adsblol" and common["time"] == NOW - 1
    assert common["geometry"]["coordinates"] == [-79.1, 22.1]
    assert common["operator"] == "Owner" and common["description"] == "Type"
    assert common["classification"] == "military" and common["basis"].startswith("adsb.fi ")
    assert common["feeds"] == ["adsbfi", "adsblol"] and "missing_feed" not in common
    assert aircraft["ICAO AAAA02"]["missing_feed"] == "adsblol"
    assert aircraft["ICAO AAAA03"]["missing_feed"] == "adsbfi"
    assert all(row["compared_at"] == NOW for row in aircraft.values())
    assert all("feeds" not in event for event in events)


def test_paired_exclusions(monkeypatch):
    from sitrep.layers import compare_aircraft

    test = dict(lat=22.1, lon=-79, seen_pos=1)
    primary = [dict(test, hex="aaaa01"), dict(test, hex="aaaa02", squawk="7700"),
               dict(test, hex="aaaa03"), dict(test, hex="aaaa04")]
    secondary = [dict(test, hex="aaaa01", dbFlags=8), dict(test, hex="aaaa02"),
                 dict(test, hex="aaaa03", alt_baro="ground"), dict(test, hex="aaaa04", seen_pos=180)]
    events, feeds, samples = _pair(monkeypatch, primary, secondary)
    assert samples["adsblol"]["excluded"] == ["aaaa01"]
    assert samples["adsblol"]["seen"] == ["aaaa02", "aaaa03", "aaaa04"]
    rows = compare_aircraft(events, feeds, NOW, samples)
    assert {row["identity"] for row in rows} == {"ICAO AAAA03", "ICAO AAAA04"}
    assert all("missing_feed" not in row for row in rows)


@pytest.mark.parametrize("reason", ["time", "partial", "offline", "error", "expired", "span"])
def test_no_false_absence(monkeypatch, reason):
    from sitrep.layers import compare_aircraft, paired_at

    plane = dict(hex="aaaa01", lat=22.1, lon=-79, seen_pos=2)
    events, feeds, samples = _pair(monkeypatch, [plane], [dict(plane, ownOp="Owner"), dict(plane, hex="aaaa02")],
                                    31 if reason == "time" else 0)
    if reason == "partial":
        del samples["adsblol"]
    if reason == "offline":
        feeds[1]["success"] = None
    if reason == "error":
        feeds[1]["error"] = "HTTP 429"
    if reason == "expired":
        feeds[1]["success"] = NOW - 121
    if reason == "span":
        samples["adsblol"]["stamp"] = NOW - 31
    rows = compare_aircraft(events, feeds, NOW, samples)
    assert paired_at(feeds, NOW, samples) is None
    assert len(rows) == (1 if reason in ("offline", "error", "expired") else 2)
    assert all("missing_feed" not in row and "compared_at" not in row for row in rows)
    common = next(row for row in rows if row["identity"] == "ICAO AAAA01")
    assert common["source"] == "adsbfi"
    assert common["feeds"] == (["adsbfi"] if len(rows) == 1 else ["adsbfi", "adsblol"])
    assert common["operator"] == ("unknown" if len(rows) == 1 else "Owner")
    assert not compare_aircraft(events, feeds, NOW + 121, samples)


def test_ground_reports(tmp_path):
    from sitrep.store import connect, ingest, snapshot

    region = dict(sample_region(), include_ground=True)
    source = _source('adsblol', region)
    plane = dict(hex='aaaa01', lat=22, lon=-79, seen_pos=1, alt_baro='ground', type='adsb_icao')
    aircraft = [plane, dict(plane, hex='aaaa02', dbFlags=8),
                dict(plane, hex='aaaa03', alt_baro=800, baro_rate=-64)]
    rows, _ = _run('adsblol', dict(now=NOW * 1000, ac=aircraft), region)
    db = connect(tmp_path / 'ground.db')
    ingest(db, source, region, rows, NOW)
    result = snapshot(db, region, [source], NOW)
    flight, = result['events']
    assert flight['identity'] == 'ICAO AAAA03' and flight['vertical_fpm'] == -64
    report, = result['ground']
    assert report['category'] == 'ground' and report['identity'] == 'ICAO AAAA01'
    assert report['ground'] and report['position_source'] == 'adsb_icao'
    assert 'altitude_ft' not in report and 'track' not in report
    assert not snapshot(db, region, [source], NOW + 121)['ground']
    disabled = snapshot(db, dict(region, include_ground=False), [source], NOW)
    assert 'ground' not in disabled and disabled['events'] == [flight]
    db.close()
