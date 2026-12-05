"""
Who may use the local server. Every request must name a host this server answers to (localhost, an
IP address, or a name given with --allow-host), which blocks DNS rebinding; every /api/ request must
also come from the board's own pages, carrying the session cookie they set. Work that fetches or
streams upstream data runs in a few shared slots. The checks themselves are in server.Handler.
"""

import ipaddress
import os
import re
import secrets
import threading

from common import CACHE

# Host names this server answers to, besides IP addresses. A page on any other name could be a DNS
# rebinding attack: a site whose name has been pointed at this machine to reach the API.
ALLOWED_HOSTS = {"localhost"}
HOST_HEADER = re.compile(r"^(?:\[([0-9A-Fa-f:.]+)\]|([A-Za-z0-9.\-]+))(?::(\d{1,5}))?$")

# Upstream work runs in a few slots at a time; a request waits for a slot, then gives up with 503.
HEAVY_ROUTES = ("/api/tle", "/api/plans", "/api/firms", "/api/geo", "/api/meteo", "/api/cams",
                "/api/opendata", "/api/nisar/", "/api/ais/at", "/api/ais/ship")
STREAM_ROUTES = ("/api/download", "/api/export")
HEAVY = threading.BoundedSemaphore(8)
STREAMS = threading.BoundedSemaphore(3)
HEAVY_WAIT, STREAM_WAIT = 30, 10


def _session_token():
    """The secret in the board's session cookie. Kept on disk (owner-only) so restarts keep pages working."""
    path = os.path.join(CACHE, "session-token")
    try:
        with open(path) as f:
            token = f.read().strip()
        if len(token) >= 32:
            os.chmod(path, 0o600)
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    os.makedirs(CACHE, exist_ok=True)      # a fresh install has no cache folder yet
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    os.replace(tmp, path)
    return token


SESSION = _session_token()


def host_allowed(raw):
    """True if a Host header names this server: localhost, an IP address or an --allow-host name."""
    m = HOST_HEADER.match(raw or "")
    if not m:
        return False
    name = (m.group(1) or m.group(2)).lower().rstrip(".")
    if m.group(2) and name in ALLOWED_HOSTS:
        return True
    try:
        ipaddress.ip_address(name)     # an address cannot be rebound: the page really is on it
        return True
    except ValueError:
        return False
