"""
CHEYENNE desktop - entry point of the bundled server.

The desktop shell (main.js) starts this program, hands it a port and the folders for its cache and
data, and keeps its standard input open. When the shell goes away, for any reason, standard input
closes and the server stops, so no server is ever left running behind a closed app.

Frozen with PyInstaller (see cheyenne-server.spec). Run unfrozen, it finds server.py one folder up.
"""

import os
import sys
import threading


def _stop_with_parent():
    """Leave as soon as the shell closes our standard input."""
    try:
        while sys.stdin.buffer.read(4096):
            pass
    except Exception:
        pass
    os._exit(0)


def main():
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if os.environ.get("CHEYENNE_DESKTOP") and sys.stdin is not None:
        threading.Thread(target=_stop_with_parent, name="parent-watch", daemon=True).start()
    import server
    server.main()


if __name__ == "__main__":
    main()
