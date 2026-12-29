"""
Shared fixtures. `board` starts the real server on a free port in a subprocess (with its own cache
folder, so a test run never touches .cache) and stops it afterwards.
"""

import http.client
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import os
import socket
import subprocess
import sys
import time

import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# Modules imported by the tests themselves write a session secret and folders at import time:
# keep those out of the real .cache and data/ too.
os.environ.setdefault("CHEYENNE_CACHE", tempfile.mkdtemp(prefix="cheyenne-cache-"))
os.environ.setdefault("CHEYENNE_STATE", tempfile.mkdtemp(prefix="cheyenne-state-"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Board:
    def __init__(self, port, cache):
        self.port = port
        self.cache = cache
        self.url = "http://localhost:%d/" % port
        self._cookie = None

    def request(self, method, path, host=None, headers=None, body=None):
        """A raw request with exactly the headers given. Returns (status, headers, body bytes)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", host or "localhost:%d" % self.port)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        data = body.encode() if isinstance(body, str) else body
        if data is not None:
            c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        out = r.status, dict(r.getheaders()), r.read()
        c.close()
        return out

    @property
    def cookie(self):
        """The session cookie the board's pages hand out, as a Cookie header value."""
        if not self._cookie:
            _, h, _ = self.request("GET", "/")
            self._cookie = h["Set-Cookie"].split(";")[0]
        return self._cookie


def launch(tmp_path_factory, env_extra=None, args=("--allow-host", "board.test")):
    """Start a server in a subprocess and wait for it. Returns (process, Board)."""
    port = free_port()
    cache = str(tmp_path_factory.mktemp("cache"))
    state = str(tmp_path_factory.mktemp("state"))
    env = dict(os.environ, CHEYENNE_CACHE=cache, CHEYENNE_STATE=state)
    env.pop("AIS_LOGGER_URL", None)                      # a developer's own logger never leaks into a test
    env.update(env_extra or {})
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", str(port), *args],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    b = Board(port, cache)
    deadline = time.time() + 30
    while True:
        try:
            if b.request("GET", "/")[0] == 200:
                break
        except OSError:
            pass
        if proc.poll() is not None or time.time() > deadline:
            proc.kill()
            raise RuntimeError("server did not start: %s" % proc.stderr.read().decode(errors="replace")[-2000:])
        time.sleep(0.3)
    return proc, b


def shut(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="session")
def board(tmp_path_factory):
    proc, b = launch(tmp_path_factory)
    yield b
    shut(proc)


@pytest.fixture
def site(tmp_path):
    directory = tmp_path / 'site'
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield directory, 'http://127.0.0.1:%d/' % server.server_port
        finally:
            server.shutdown()
            thread.join()
