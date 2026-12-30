import concurrent.futures
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from common import CACHE, SSL_CTX, USER_AGENT, log
from .regions import https, identifier
from .store import TRANSPORT, check, current_reports, digest, failure, ingest


def adapters(region):
    from . import feeds, layers
    pairs = [(source, module.collect) for module in (feeds, layers)
             for source in module.sources(region)]
    if len({identifier(s['id']) for s, _ in pairs}) != len(pairs):
        raise ValueError('Use a different identifier for each source.')
    return pairs


def write_file(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow=True):
        super().__init__()
        self.allow = allow

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allow:
            return None
        https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _transport_key(source, request):
    if source['category'] == 'aviation' and source['id'] == 'adsblol':
        host, name, prefix = 'api.adsb.lol', 'x-api-key', ''
        value = os.environ.get('ADSB_LOL_API_KEY')
    elif source['category'] == 'maritime' and source['id'] == 'openwaters':
        host, name, prefix = 'ais.openwaters.io', 'Authorization', 'Bearer '
        value = os.environ.get('OPENWATERS_API_TOKEN')
    else:
        return
    if not value:
        return
    if request.type != 'https' or request.host != host:
        raise ValueError('Check the data source address.')
    if not value.isascii() or not value.isprintable() or ' ' in value:
        raise ValueError('Check the data source key.')
    request.add_unredirected_header(name, prefix + value)


def _record_limits(source, status, headers):
    callback = source.get('_on_response')
    if not callback or source.get('id') != 'adsblol' or source.get('category') != 'aviation':
        return
    fields = {}
    for name, value in (headers or {}).items():
        if not isinstance(value, str) or not value.isascii() or len(value) > 160:
            continue
        key = name.lower().removeprefix('x-')
        if key == 'retry-after':
            seconds = retry_after(value, int(time.time()))
            if seconds or value.strip() == '0':
                fields['retry_after'] = seconds
        elif key in ('ratelimit-limit', 'ratelimit-remaining', 'ratelimit-reset'):
            parts = [part.strip() for part in value.split(',')]
            if len(parts) <= 8 and all(part.isdecimal() and len(part) <= 13 for part in parts):
                fields[key.removeprefix('ratelimit-')] = [int(part) for part in parts]
    try:
        callback(status, fields)
    except Exception:
        log('adsblol', 'Cannot save response limits.')


def downloader(source, region_id='default'):
    transport = source['category'] in TRANSPORT
    redirects = SecureRedirect(not transport)
    opener = urllib.request.build_opener(redirects, urllib.request.HTTPSHandler(context=SSL_CTX))
    folder = Path(CACHE) / 'sitrep' / 'http' / identifier(region_id) / identifier(source['id'])
    slot = 0

    def fetch(url, headers=None):
        nonlocal slot
        request = urllib.request.Request(https(url), headers={'User-Agent': USER_AGENT})
        for name, value in (headers or {}).items():
            request.add_unredirected_header(name, value)
        _transport_key(source, request)
        conditional = source['category'] in ('news', 'power', 'advisory') and not headers
        body = folder / (str(slot) + '.bin')
        metadata = folder / 'validators.json'
        previous = None
        if conditional and metadata.is_file() and body.is_file():
            saved = json.loads(metadata.read_bytes())
            if saved.get('url') == digest(url.encode()):
                data = body.read_bytes()
                if saved.get('body') == digest(data):
                    for name in ('If-Modified-Since', 'If-None-Match'):
                        if saved.get(name):
                            request.add_header(name, saved[name])
                            previous = data
        try:
            response = opener.open(request, timeout=15)
        except urllib.error.HTTPError as error:
            _record_limits(source, error.code, error.headers)
            if error.code == 304 and previous is not None:
                return previous
            raise
        with response:
            _record_limits(source, getattr(response, 'status', 200), getattr(response, 'headers', None))
            limit = 16 * 1024 * 1024
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError('The response is too large.')
            if source['category'] == 'maritime' and source['id'] == 'openwaters':
                return data
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_file(body, data)
            if transport:
                slot = (slot + 1) % 32
            if conditional:
                validators = {name: response.getheader(field) for name, field in (
                    ('If-Modified-Since', 'Last-Modified'), ('If-None-Match', 'ETag')) if response.getheader(field)}
                validators.update(url=digest(url.encode()), body=digest(data))
                write_file(metadata, json.dumps(validators).encode())
            return data

    return fetch


def retry_after(value, now):
    if not isinstance(value, str) or not value.isascii() or len(value) > 160:
        return 0
    value = value.strip()
    try:
        if value.isdecimal():
            return int(value) if len(value) <= 10 else 0
        stamp = parsedate_to_datetime(value)
        return max(0, int(stamp.astimezone(timezone.utc).timestamp()) - now)
    except (ValueError, TypeError, OverflowError):
        return 0


def collect(db, region, pairs, now=None):
    fixed_time = now is not None
    now = now if fixed_time else int(time.time())
    due = [(s, worker) for s, worker in pairs if check(db, s['id']).get('due', 0) <= now]
    compare = region.get('compare_aircraft') is True
    if compare and not any(s['id'] == 'adsbfi' for s, _ in due):
        due = [(s, worker) for s, worker in due if s['id'] != 'adsblol']
    if compare:
        due.sort(key=lambda pair: pair[0]['id'] not in ('adsbfi', 'adsblol'))
        if region.get('rotate_comparisons') and any(s['id'] == 'adsblol' for s, _ in due):
            from .comparison import samples_for
            from .rotation import schedule
            due = schedule(region, due, samples_for(db, region))
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(worker, source, region, downloader(source, region.get('id', 'default')), now): source
                for source, worker in due}
        for job in concurrent.futures.as_completed(jobs):
            source = jobs[job]
            checked = now if fixed_time else int(time.time())
            retry = 0
            try:
                count = ingest(db, source, region, job.result(), checked)
                log(source['id'], count, 'records')
                continue
            except urllib.error.HTTPError as error:
                reason = 'HTTP %d' % error.code
                retry = retry_after((error.headers or {}).get('Retry-After', ''), checked)
            except (OSError, TimeoutError):
                reason = 'Connection failed'
            except Exception as error:
                reason = 'Invalid data'
                log(source['id'], type(error).__name__)
            failure(db, source, checked, reason, retry, region)
            log(source['id'], reason)

    finished = now if fixed_time else int(time.time())
    if compare:
        from .comparison import AIR_FEEDS, save_comparison
        air = [s for s, _ in due if s['id'] in AIR_FEEDS]
        if len(air) == 2:
            save_comparison(db, region, air, finished)
    categories = {s['category'] for s, _ in due if s['category'] in TRANSPORT}
    if categories:
        from .tracks import save_positions
        traffic = [s for s, _ in pairs if s['category'] in categories]
        report = current_reports(db, region, traffic, finished)
        save_positions(db, region, report['events'], finished)
        if 'aviation' in categories:
            from .last_seen import save
            save(db, region, report, finished, {s['id'] for s, _ in due if s['category'] == 'aviation'})
