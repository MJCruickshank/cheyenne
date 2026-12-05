"""
The optional AIS logger (aislog.py): how answers are split and merged, the board's AIS store with a
stub logger in process, and the real server with the logger reachable, unreachable and not set.
"""

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import ais
import aislog
import server
from conftest import free_port, launch, shut

SHIP = 219945000


# --------------------------------------------------------------------------- a stub logger

class Stub(BaseHTTPRequestHandler):
    """Answers like the logger's API (v1), with times relative to now."""
    seen = []

    def log_message(self, *a):
        pass

    def reply(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        Stub.seen.append((url.path, q))
        now = int(time.time() * 1000)
        if url.path == "/v1/health":
            return self.reply(200, {"ok": True, "version": 1, "recordingSince": now - 86400000, "oldest": now - 90000000,
                                    "newest": now, "feeds": {"aisstream": {"receiving": True}, "pelyr": {"receiving": False}}})
        if url.path == "/v1/at":
            w, s, e, n = (float(v) for v in q["bbox"].split(","))
            if ((e - w) % 360 or 360) * (n - s) > 25:
                return self.reply(400, {"error": "bbox is larger than 25 square degrees"})
            return self.reply(200, {
                "t": int(q["t"]), "window": int(q.get("win", 1800)), "recorded": True, "live": False, "truncated": False,
                "areas": ["LOGGER: AISSTREAM", "LOGGER: OPENWATERS"], "areaShips": 29, "heard": 1,
                "ships": [{"mmsi": SHIP, "lat": 59.32886, "lon": 10.58584, "sog": 17.2, "cog": 171, "dt": 16, "how": "interpolated",
                           "name": "NORDIC PEARL", "category": "passenger", "length": 178.0, "beam": 30.0, "imo": 8701674,
                           "call": "OWFU2", "type": 69, "feeds": ["aisstream", "openwaters"]}],
                "feeds": {"aisstream": {"recording": True, "reports": 146}},
                "attribution": ["AIS data from aisstream.io", "Open Waters AIS (https://openwaters.io/ais/)"]})
        if url.path == "/v1/ship" and q.get("mmsi") == str(SHIP):
            return self.reply(200, {
                "mmsi": SHIP, "name": "NORDIC PEARL", "imo": 8701674, "call": "OWFU2", "type": 69, "dest": "DKCPH",
                "length": 178.0, "beam": 30.0, "lat": 59.23742, "lon": 10.61592, "sog": 16.8, "cog": 170.8, "hdg": 171, "nav": 0,
                "t": now - 600000, "age": 600, "category": "passenger",
                "sources": [{"source": "logger/openwaters", "ago": 600}, {"source": "logger/aisstream", "ago": 900}],
                "track": [[now - 4000000, 59.51842, 10.58348, 17.3], [now - 3000000, 59.50393, 10.57412, 17.4]],
                "trackFrom": now - 6 * 3600000, "trackTo": now,
                "identities": [{"name": "NORDIC PEARL", "call": "OWFU2", "imo": 8701674, "type": 69, "first": now - 9e6, "last": now, "reports": 4},
                               {"name": "PEARL", "call": "OWFU2", "imo": 8701674, "type": 69, "first": now - 9e8, "last": now - 9e7, "reports": 2}],
                "voyages": [{"dest": "DKCPH", "eta": {"Month": 12, "Day": 3, "Hour": 9, "Minute": 0}, "draught": 6.3, "first": now - 9e6, "last": now}]})
        return self.reply(404, {"error": "no data"})


@pytest.fixture(scope="module")
def stub():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % httpd.server_address[1]
    httpd.shutdown()


def store(tmp_path, url=None, monkeypatch=None):
    """The board's AIS store with a logger at `url`, its live feeds kept switched off."""
    logs = []
    a = ais.AIS(str(tmp_path), lambda *m: logs.append(" ".join(map(str, m))),
                logger=aislog.Logger(url, lambda *m: logs.append(" ".join(map(str, m)))) if url else None)
    monkeypatch.setattr(a, "touch", lambda *x, **k: None)
    return a, logs


def wait_for(fn, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return fn()


# --------------------------------------------------------------------------- pure helpers

def test_small_areas_are_asked_for_whole():
    assert aislog.tiles((10, 59, 11.5, 60)) == [(10, 59, 11.5, 60)]


@pytest.mark.parametrize("box", [(0, 50, 10, 60), (0, 0, 100, 1), (170, 0, -170, 4)])
def test_large_areas_are_split_into_few_boxes_the_logger_accepts(box):
    parts = aislog.tiles(box)
    w, s, e, n = box
    whole = ((e - w) % 360) * (n - s)
    assert 1 < len(parts) <= -(-whole // 24) + 1                 # close to the fewest possible
    area = lambda b: ((b[2] - b[0]) % 360) * (b[3] - b[1])
    assert all(area(b) <= 25 for b in parts)
    assert abs(sum(area(b) for b in parts) - whole) < 1e-3     # and together they cover it


def test_an_area_too_large_for_the_logger_is_refused():
    with pytest.raises(aislog.LoggerError):
        aislog.tiles((0, 0, 40, 40))


def test_merging_keeps_the_report_closer_in_time():
    local = {"ships": [{"mmsi": 1, "dt": 30, "src": "board"}, {"mmsi": 2, "dt": 900, "src": "board"}], "recorded": False,
             "areas": ["S1 HERE"], "areaShips": 3, "heard": 1, "live": True}
    remote = {"ships": [{"mmsi": 1, "dt": 100, "src": "logger"}, {"mmsi": 2, "dt": 10, "src": "logger"}, {"mmsi": 3, "dt": 2000, "src": "logger"}],
              "recorded": True, "areas": ["LOGGER: AISSTREAM", "S1 HERE"], "areaShips": 7, "attribution": ["X"]}
    m = aislog.merge_at(local, remote)
    assert {s["mmsi"]: s["src"] for s in m["ships"]} == {1: "board", 2: "logger", 3: "logger"}
    assert m["recorded"] and m["live"] and m["logger"]
    assert m["areas"] == ["S1 HERE", "LOGGER: AISSTREAM"]
    assert m["areaShips"] == 7 and m["heard"] == 2 and m["attribution"] == ["X"]
    assert aislog.merge_at(local, None) is local


def test_merging_tiles_counts_each_ship_once():
    a = {"ships": [{"mmsi": 1, "dt": 50}], "recorded": False, "areas": ["A"], "areaShips": 1, "attribution": ["X"],
         "feeds": {"f": {"recording": True, "reports": 2}}}
    b = {"ships": [{"mmsi": 1, "dt": 5}, {"mmsi": 2, "dt": 1000}], "recorded": True, "areas": ["A", "B"], "areaShips": 4,
         "attribution": ["X", "Y"], "feeds": {"f": {"recording": False, "reports": 3}}}
    m = aislog.merge_tiles([a, b])
    assert sorted((s["mmsi"], s["dt"]) for s in m["ships"]) == [(1, 5), (2, 1000)]
    assert m["recorded"] and m["areas"] == ["A", "B"] and m["attribution"] == ["X", "Y"]
    assert m["areaShips"] == 5 and m["heard"] == 1 and m["feeds"]["f"] == {"recording": True, "reports": 5}


def test_merging_a_ship_takes_the_newer_position_and_the_longer_track():
    local = {"mmsi": 1, "t": 2000, "lat": 2.0, "name": "", "sources": [{"source": "aisstream", "ago": 1}], "track": [[1500, 0, 0, 1], [2000, 2.0, 0, 1]]}
    remote = {"mmsi": 1, "t": 1000, "lat": 1.0, "name": "OLD NAME", "sources": [{"source": "logger/pelyr", "ago": 50}],
              "track": [[100, 0, 0, 1], [1000, 1.0, 0, 1]], "identities": [{}], "voyages": []}
    m = aislog.merge_ship(local, remote)
    assert m["lat"] == 2.0 and m["name"] == "OLD NAME"                  # an empty newer value does not hide a known one
    assert [p[0] for p in m["track"]] == [100, 1000, 1500, 2000] and m["trackSource"] == "logger"
    assert [x["source"] for x in m["sources"]] == ["aisstream", "logger/pelyr"]
    assert m["identities"] == [{}] and m["voyages"] == []
    assert aislog.merge_ship(None, remote)["fromLogger"]
    assert aislog.merge_ship(local, None)["trackSource"] == "board"
    assert aislog.merge_ship(None, None) is None


@pytest.mark.parametrize("host,want", [("127.0.0.1", True), ("localhost", True), ("::1", True), ("[::1]", True),
                                       ("0.0.0.0", False), ("192.168.1.5", False), ("mybox.local", False)])
def test_the_logger_is_used_only_while_the_board_is_local(host, want):
    assert server.local_only(host) is want


# --------------------------------------------------------------------------- the AIS store with a stub logger

def test_a_ship_this_board_never_heard_opens_from_the_logger(tmp_path, stub, monkeypatch):
    a, _ = store(tmp_path, stub, monkeypatch)
    s = a.ship(SHIP, hours=24)
    assert s["fromLogger"] and s["trackSource"] == "logger" and len(s["track"]) == 2
    assert s["identities"][1]["name"] == "PEARL" and s["voyages"][0]["dest"] == "DKCPH"
    assert ("/v1/ship", {"mmsi": str(SHIP), "hours": "24"}) in Stub.seen
    with pytest.raises(KeyError):
        a.ship(111111111)


def test_a_ship_heard_here_too_keeps_the_newest_report(tmp_path, stub, monkeypatch):
    a, _ = store(tmp_path, stub, monkeypatch)
    a.ingest_position("aisstream", None, SHIP, 59.1, 10.7, 16.0, 170.0, 171, 0, "A", time.time())
    s = a.ship(SHIP)
    assert (s["lat"], s["lon"]) == (59.1, 10.7)
    assert len(s["track"]) == 3 and s["track"][-1][1] == 59.1        # the logger's track, then this board's newer point
    assert {x["source"] for x in s["sources"]} == {"aisstream", "logger/openwaters", "logger/aisstream"}


def test_comparing_with_ais_at_a_time_uses_the_logger(tmp_path, stub, monkeypatch):
    a, _ = store(tmp_path, stub, monkeypatch)
    r = a.at(time.time() - 3600, (10, 59, 11.5, 60))
    assert [s["mmsi"] for s in r["ships"]] == [SHIP] and r["recorded"] and r["logger"]
    assert "LOGGER: AISSTREAM" in r["areas"] and r["attribution"]
    big = a.at(time.time() - 3600, (0, 50, 10, 60))                 # split into several questions
    assert [s["mmsi"] for s in big["ships"]] == [SHIP] and "loggerError" not in big


def test_the_panel_hears_how_the_logger_is(tmp_path, stub, monkeypatch):
    a, _ = store(tmp_path, stub, monkeypatch)
    st = wait_for(lambda: a.meta()["logger"]["state"] == "ok" and a.meta()["logger"])
    assert st["state"] == "ok" and st["feeds"] == ["aisstream"] and st["oldest"] < st["since"]


def test_an_unreachable_logger_never_fails_a_request(tmp_path, monkeypatch):
    a, logs = store(tmp_path, "http://127.0.0.1:%d" % free_port(), monkeypatch)
    r = a.at(time.time() - 3600, (10, 59, 11.5, 60))
    assert r["ships"] == [] and "UNREACHABLE" in r["loggerError"] and "logger" not in r
    t = time.time()
    assert "loggerError" in a.at(time.time() - 3600, (10, 59, 11.5, 60)) and time.time() - t < 0.5     # paused: not asked again
    with pytest.raises(KeyError, match="unreachable"):
        a.ship(SHIP)
    a.ingest_position("aisstream", None, SHIP, 59.1, 10.7, 16.0, 170.0, 171, 0, "A", time.time())
    assert a.ship(SHIP)["loggerError"]
    assert wait_for(lambda: a.meta()["logger"]["state"] == "down")
    assert sum("ais logger" in m for m in logs) == 1                # logged once, not on every request


def test_a_switched_off_logger_is_not_asked(tmp_path, stub, monkeypatch):
    a, _ = store(tmp_path, stub, monkeypatch)
    a.logger.disable("NOT USED: SHARED")
    Stub.seen.clear()
    r = a.at(time.time() - 3600, (10, 59, 11.5, 60))
    assert "logger" not in r and "loggerError" not in r
    assert a.meta()["logger"] == {"state": "off", "error": "NOT USED: SHARED"}
    assert not Stub.seen


def test_without_a_logger_nothing_changes(tmp_path, monkeypatch):
    a, _ = store(tmp_path, None, monkeypatch)
    r = a.at(time.time() - 3600, (10, 59, 11.5, 60))
    assert set(r) == {"t", "ships", "areas", "recorded", "live", "areaShips", "heard", "window"}
    assert "logger" not in a.meta()
    with pytest.raises(KeyError, match="^'ship not heard from recently'$"):
        a.ship(SHIP)


# --------------------------------------------------------------------------- the real server

def at_json(b):
    status, _, body = b.request("GET", "/api/ais/at?t=%d&bbox=10,59,11.5,60" % ((time.time() - 3600) * 1000), headers={"Cookie": b.cookie})
    assert status == 200, body
    return json.loads(body)


def test_the_server_merges_the_logger_when_it_is_set(tmp_path_factory, stub):
    proc, b = launch(tmp_path_factory, {"AIS_LOGGER_URL": stub})
    try:
        r = at_json(b)
        assert [s["mmsi"] for s in r["ships"]] == [SHIP] and r["recorded"] and r["attribution"]
    finally:
        shut(proc)


def test_the_server_answers_from_its_own_data_when_the_logger_is_down(tmp_path_factory):
    proc, b = launch(tmp_path_factory, {"AIS_LOGGER_URL": "http://127.0.0.1:%d" % free_port()})
    try:
        r = at_json(b)
        assert r["ships"] == [] and "UNREACHABLE" in r["loggerError"]
    finally:
        shut(proc)


def test_the_server_without_a_logger_answers_as_before(board):
    r = at_json(board)
    assert "loggerError" not in r and "logger" not in r and "attribution" not in r
