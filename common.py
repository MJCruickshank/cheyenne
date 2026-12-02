"""
Shared by the server and its data modules: paths, the HTTPS context, HTTP helpers and the log.
Standard library only.
"""

import os
import ssl
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
# Runtime files. The tests point both at temporary folders so a test run never touches real data.
CACHE = os.environ.get("CHEYENNE_CACHE") or os.path.join(ROOT, ".cache")
STATE = os.environ.get("CHEYENNE_STATE") or ROOT       # data/ (Intel posts, AIS recordings) goes under this
USER_AGENT = "Cheyenne/1.0 (local earth-observation tracking board)"

def _ssl_context():
    ctx = ssl.create_default_context()
    try:                                    # some Python installs ship without a CA bundle
        if not ctx.get_ca_certs():
            import certifi                  # type: ignore
            ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    return ctx


SSL_CTX = _ssl_context()


def http_open(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX)


def http_get(url, timeout=60):
    with http_open(url, timeout) as r:
        return r.read()


def log(*a):
    print(time.strftime("%H:%M:%SZ", time.gmtime()), *a, file=sys.stderr, flush=True)
