import os
from pathlib import Path
import runpy
import sys


def main():
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    home = Path.home()
    for name, default in [('CACHE', home / '.cache'), ('STATE', home / '.local/state')]:
        folder = Path(os.getenv('XDG_' + name + '_HOME') or default)
        key = 'CHEYENNE_' + name
        os.environ[key] = os.getenv(key) or str(folder / 'cheyenne')
    script = 'server.py'
    if sys.argv[1:2] == ['publish']:
        sys.argv.pop(1)
        script = 'publish.py'
    elif sys.argv[1:2] == ['world']:
        sys.argv.pop(1)
        script = 'tools/run_world.py'
    sys.path.insert(0, str(root))
    runpy.run_path(str(root / script), run_name='__main__')
