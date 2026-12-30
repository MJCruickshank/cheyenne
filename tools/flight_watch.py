import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sitrep import flight_archive
from sitrep.flight_watch import WatchStore


def main():
    parser = argparse.ArgumentParser(description='Manage the private aircraft watchlist.')
    parser.add_argument('--archive', type=Path, default=flight_archive.directory())
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('list')
    add = actions.add_parser('add')
    add.add_argument('kind', choices=('flight', 'tail', 'hex'))
    add.add_argument('value')
    for action in ('pause', 'resume', 'detail'):
        actions.add_parser(action).add_argument('id', type=int)
    args = vars(parser.parse_args())
    try:
        store = WatchStore.for_archive(args.pop('archive'))
        action = args['action']
        if action in ('add', 'resume', 'pause'):
            result = store.read('detail', store.change(args))
        else:
            result = store.read(action, args.get('id'))
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
