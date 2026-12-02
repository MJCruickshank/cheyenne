"""The local server's access rules and API, against a real server on a free port."""

import http.client
import threading
import time

import pytest

import access


def test_pages_set_the_session_cookie(board):
    status, h, _ = board.request("GET", "/")
    assert status == 200
    assert "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"]
    assert h["Set-Cookie"].startswith("cheyenne_%d=" % board.port)


@pytest.mark.parametrize("host,want", [
    ("evil.example:{port}", 421),            # DNS rebinding
    ("evil.com@127.0.0.1:{port}", 421),
    ("[::1]:{port}", 200),
    ("192.168.1.20:{port}", 200),
    ("LOCALHOST.:{port}", 200),
    ("board.test:{port}", 200),               # --allow-host
])
def test_host_names(board, host, want):
    status, h, _ = board.request("GET", "/", host=host.format(port=board.port))
    assert status == want
    if want == 421:
        assert "Set-Cookie" not in h


@pytest.mark.parametrize("headers,want", [
    ({}, 403),                                                    # no cookie
    ({"Cookie": "cheyenne_0=nope"}, 403),
    ("COOKIE", 200),
    ("COOKIE+cross-site", 403),
    ("COOKIE+same-site", 403),
    ("COOKIE+foreign-origin", 403),
    ("COOKIE+own-origin", 200),
])
def test_api_reads(board, headers, want):
    if isinstance(headers, str):
        hd = {"Cookie": board.cookie}
        if "cross-site" in headers:
            hd["Sec-Fetch-Site"] = "cross-site"
        if "same-site" in headers:
            hd["Sec-Fetch-Site"] = "same-site"
        if "foreign-origin" in headers:
            hd["Origin"] = "http://evil.example:%d" % board.port
        if "own-origin" in headers:
            hd["Origin"] = "http://localhost:%d" % board.port
            hd["Sec-Fetch-Site"] = "same-origin"
        headers = hd
    status, _, _ = board.request("GET", "/api/status", headers=headers)
    assert status == want


def test_api_with_a_rebound_host_is_refused_even_with_the_cookie(board):
    status, _, _ = board.request("GET", "/api/status", host="evil.example:%d" % board.port, headers={"Cookie": board.cookie})
    assert status == 421


def test_absolute_form_request_line_is_refused(board):
    status, _, _ = board.request("GET", "http://localhost:%d/api/status" % board.port)
    assert status == 400


@pytest.mark.parametrize("origin,want", [
    (None, 403),                                  # a change must say where it came from
    ("http://evil.example:{port}", 403),
    ("http://localhost:{port}", 400),             # reaches the handler, which rejects the unknown action
])
def test_api_writes(board, origin, want):
    hd = {"Cookie": board.cookie, "Content-Type": "application/json"}
    if origin:
        hd["Origin"] = origin.format(port=board.port)
    status, _, body = board.request("POST", "/api/adsb", headers=hd, body='{"action":"nope"}')
    assert status == want, body


def test_status_reports_the_cache(board):
    status, _, body = board.request("GET", "/api/status", headers={"Cookie": board.cookie})
    assert status == 200 and b'"ok":true' in body and b'"cacheMB"' in body


def test_malformed_request_lines_get_an_answer(board):
    import socket
    for raw in (b"GARBAGE\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n"):
        s = socket.create_connection(("127.0.0.1", board.port), timeout=5)
        s.sendall(raw)
        assert s.recv(200)                       # an error page, not a dropped connection
        s.close()


def test_upstream_work_waits_for_a_slot_then_gives_up(monkeypatch):
    """In-process: with every slot taken, a heavy route answers 503 and a light one is unaffected."""
    import server
    from http.server import ThreadingHTTPServer
    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(access, "HEAVY", full)
    monkeypatch.setattr(access, "HEAVY_WAIT", 0.3)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", path, headers={"Host": "localhost:%d" % port, "Cookie": "cheyenne_%d=%s" % (port, access.SESSION)})
            r = c.getresponse()
            return r.status, r.read()
        t = time.time()
        assert get("/api/tle")[0] == 503 and time.time() - t < 3
        assert get("/api/status")[0] == 200
    finally:
        httpd.shutdown()
