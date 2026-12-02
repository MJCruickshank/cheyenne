"""Offline unit tests: no network and no running server."""

import json
import os
import threading
import time

import access
import cachekeeper
import feeds
import gazetteer
import ground
import telegram


# --------------------------------------------------------------------------- access

def test_hosts_the_server_answers_to():
    assert access.host_allowed("localhost:8642")
    assert access.host_allowed("LOCALHOST.:8642")
    assert access.host_allowed("127.0.0.1:8642")
    assert access.host_allowed("192.168.1.20")
    assert access.host_allowed("[::1]:8642")


def test_hosts_that_could_be_rebound_are_refused():
    assert not access.host_allowed("evil.example:8642")
    assert not access.host_allowed("evil.com@127.0.0.1:8642")       # userinfo trick
    assert not access.host_allowed("localhost.evil.example")
    assert not access.host_allowed("")
    assert not access.host_allowed(None)
    assert not access.host_allowed("[evil.example]")


# --------------------------------------------------------------------------- cache keeper

def _touch(path, age, size=100):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * size)
    t = time.time() - age
    os.utime(path, (t, t))


def test_cache_keeper_rules(tmp_path):
    root = str(tmp_path)
    day = 86400
    _touch(os.path.join(root, "plans", "s1c_mp_user_20200101t000000_20200110t000000.json"), 400 * day)   # ended long ago
    fresh_plan = time.strftime("s2b_mp_user_%Y%m%dt000000_", time.gmtime()) + time.strftime("%Y%m%dt000000.json", time.gmtime(time.time() + 10 * day))
    _touch(os.path.join(root, "plans", fresh_plan), 2 * day)
    _touch(os.path.join(root, "firms", "OLD_Global_7d.csv"), 4 * day)
    _touch(os.path.join(root, "firms", "NEW_Global_24h.csv"), 3600)
    _touch(os.path.join(root, "meteo", "left.part"), 2 * 3600)
    _touch(os.path.join(root, "gazetteer", "places.db"), 900 * day)
    _touch(os.path.join(root, "session-token"), 900 * day, 43)
    k = cachekeeper.CacheKeeper(root, lambda *a: None, max_mb=100)
    res = k.sweep()
    left = {os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs}
    assert res["removed"] == 3
    assert left == {os.path.join("plans", fresh_plan), os.path.join("firms", "NEW_Global_24h.csv"),
                    os.path.join("gazetteer", "places.db"), "session-token"}


def test_cache_keeper_size_cap_removes_oldest_first(tmp_path):
    root = str(tmp_path)
    for i, age in enumerate([5000, 4000, 3000, 2000]):
        _touch(os.path.join(root, "opendata", "f%d.json" % i), age, 600_000)
    _touch(os.path.join(root, "gazetteer", "places.db"), 9000, 5_000_000)     # never counted or removed
    k = cachekeeper.CacheKeeper(root, lambda *a: None, max_mb=1.5)
    k.sweep()
    assert sorted(os.listdir(os.path.join(root, "opendata"))) == ["f2.json", "f3.json"]
    assert os.path.exists(os.path.join(root, "gazetteer", "places.db"))


# --------------------------------------------------------------------------- cameras

def test_saved_camera_list_is_served_at_once_and_rebuilt_once(tmp_path):
    rec = {"id": "tfl-x", "src": "tfl", "lon": 0.1, "lat": 51.5, "name": "TEST", "still": {"url": "u"}}
    with open(os.path.join(str(tmp_path), "cams.json"), "w") as f:
        json.dump({"built": time.time() - 13 * 3600, "status": {}, "records": [rec]}, f)
    cams = ground.Cams(str(tmp_path), lambda *a: None)
    builds = []
    gate = threading.Event()

    def fake_build():
        builds.append(1)
        gate.wait(2)
        cams.records = {"tfl-y": dict(rec, id="tfl-y")}
        cams.built = time.time()
        cams._compact({})
    cams._build = fake_build
    t0 = time.time()
    first = json.loads(cams.catalogue())
    assert time.time() - t0 < 0.5 and first["cams"][0][0] == "tfl-x"
    cams.catalogue()
    cams.catalogue()
    gate.set()
    for _ in range(50):
        if json.loads(cams.catalogue())["cams"][0][0] == "tfl-y":
            break
        time.sleep(0.05)
    assert builds == [1]
    assert json.loads(cams.catalogue())["cams"][0][0] == "tfl-y"


# --------------------------------------------------------------------------- Intel helpers

PAGE = ('<meta property="og:title" content="Chan"><div class="tgme_widget_message_wrap"><div data-post="chan/12">'
        '<div class="tgme_widget_message_text">Hello <b>world</b></div>'
        '<time datetime="2026-12-02T08:00:00+00:00" class="time"></time></div></div>')


def test_telegram_preview_page():
    title, posts = telegram.parse_page(PAGE)
    assert title == "Chan"
    assert posts[0]["channel"] == "chan" and posts[0]["id"] == 12
    assert posts[0]["ts"] == 1796198400.0


def test_coordinates_written_in_a_post():
    assert telegram.written_coords("Strike at 50.4501, 30.5234 this morning") == (50.4501, 30.5234)
    assert telegram.written_coords("No place here, 12 dead") is None


def test_gazetteer_name_normalising():
    assert gazetteer.norm("Al-Khartoum") == "al khartoum"
    assert "settlement" in gazetteer.KINDS


# --------------------------------------------------------------------------- feeds

def test_footprint_box_test_across_the_antimeridian():
    ring = [[179.0, 10.0], [181.0, 10.0], [181.0, 12.0], [179.0, 12.0], [179.0, 10.0]]
    rec = {"ring": ring, "bbox": [179.0, 10.0, 181.0, 12.0]}
    assert feeds.ring_hits_box(rec, -180.0, 10.5, -179.5, 11.5)       # the same place, the other side of 180°
    assert not feeds.ring_hits_box(rec, 0.0, 10.0, 1.0, 11.0)
