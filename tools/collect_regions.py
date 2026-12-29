import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import stat
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adsb import REQ_GAP
from common import STATE
from sitrep.collector import adapters, collect, write_file
from sitrep.regions import load_region
from sitrep.store import check, connect


DAY = 86400
BUDGET = 288


def active(stamp):
    if stamp is None:
        return True
    try:
        info = stamp.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISREG(info.st_mode) and 0 <= time.time() - info.st_mtime < 120


def provider(source):
    if source.get('_feed'):
        return urlsplit(source['_feed']).hostname
    return source['id']


def reserve(state, source, region, now):
    calls = state.setdefault('requests', [])
    calls[:] = [stamp for stamp in calls if stamp > now - DAY]
    cost = len(source['_circles'] or [])
    if cost and region.get('compare_aircraft') and region.get('rotate_comparisons'):
        cost = 1
    if not cost or len(calls) + cost > BUDGET:
        return False
    calls.extend([now] * cost)
    state['last'] = region['id']
    state['after'][provider(source)] = now + cost * DAY // BUDGET
    return True


def update(folder, region, state, stamp):
    path = folder / 'schedule.json'
    after = state['after']
    pairs = adapters(region)
    with closing(connect(folder / (region['id'] + '.db'))) as db:
        due = [(s, worker) for s, worker in pairs if check(db, s['id']).get('due', 0) <= time.time()]
        if not due:
            return
        delay = state.get('finished', 0) + REQ_GAP - time.time()
        if delay > 0:
            time.sleep(min(delay, REQ_GAP))
        if not active(stamp):
            return
        now = int(time.time())
        ready = [(s, worker) for s, worker in due if after.get(provider(s), 0) <= now]
        paired = any(s['id'] == 'adsbfi' for s, _ in ready)
        responses = []
        selected = []
        for source, worker in ready:
            if source['id'] == 'adsblol' and source['category'] == 'aviation':
                if region.get('compare_aircraft') and not paired:
                    continue
                if not reserve(state, source, region, now):
                    continue
                write_file(path, json.dumps(state).encode())
                source['_on_response'] = lambda status, fields: responses.append(fields)
            selected.append((source, worker))
        if not selected:
            return
        collect(db, region, selected)
        state['finished'] = time.time()
        end = int(state['finished'])
        for source, _ in selected:
            key = provider(source)
            result = check(db, source['id'])
            if result.get('error') in ('HTTP 429', 'HTTP 503'):
                after[key] = max(after.get(key, 0), min(result['due'], end + DAY))
            if source.get('_on_response'):
                for fields in responses:
                    wait = fields.get('retry_after', 0)
                    if 0 in fields.get('remaining', ()):
                        for reset in fields.get('reset', []):
                            wait = max(wait, reset - end if reset >= end else reset)
                    after[key] = max(after[key], end + min(wait, DAY))
        write_file(path, json.dumps(state).encode())


def run(profiles, stamp=None):
    if not active(stamp):
        return
    regions = [load_region(profile) for profile in profiles]
    names = [region['id'] for region in regions]
    if len(set(names)) != len(names):
        raise ValueError('Use each region ID once.')
    folder = Path(STATE) / 'data/sitrep'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / 'schedule.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        path = folder / 'schedule.json'
        state = json.loads(path.read_bytes()) if path.exists() else {'after': {}}
        last = state.get('last')
        start = names.index(last) + 1 if last in names else 0
        for region in regions[start:] + regions[:start]:
            if not active(stamp):
                break
            update(folder, region, state, stamp)


def main():
    parser = argparse.ArgumentParser(description='Check regional feeds once. Use a timer to repeat the checks.')
    parser.add_argument('profiles', nargs='+', help='Use region names or local JSON files.')
    parser.add_argument('--activity', type=Path, help='Pause if this file has no update for 120 seconds.')
    args = parser.parse_args()
    try:
        run(args.profiles, args.activity)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    os.umask(0o077)
    main()
