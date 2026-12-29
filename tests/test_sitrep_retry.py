import io
import urllib.error
import urllib.request
from email.utils import formatdate
from types import SimpleNamespace

import pytest

from sitrep import collector
from sitrep.store import check, connect


NOW = 1777000000
URL = 'https://api.adsb.lol/v2/point/1/2/5'
SOURCE = dict(id='adsblol', category='aviation')


@pytest.mark.parametrize('status', [200, 429])
def test_response_limits(monkeypatch, status):
    calls = []
    headers = {'x-ratelimit-limit': '20, 500', 'X-RateLimit-Remaining': ' 0, 381',
               'RateLimit-Reset': '45, 6000', 'Server': 'secret', 'X-API-Key': 'secret',
               'Retry-After': formatdate(NOW + 315, usegmt=True)}
    monkeypatch.setattr(collector, 'time', SimpleNamespace(time=lambda: NOW))
    monkeypatch.setenv('ADSB_LOL_API_KEY', 'secret')

    def request(opener, request, timeout):
        if status != 200:
            raise urllib.error.HTTPError(URL, status, 'secret', headers, None)
        response = io.BytesIO(b'{}')
        response.headers = headers
        response.status = status
        return response

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', request)
    fetch = collector.downloader(dict(SOURCE, _on_response=lambda *args: calls.append(args)))
    for _ in range(2):
        if status == 200:
            assert fetch(URL) == b'{}'
        else:
            with pytest.raises(urllib.error.HTTPError) as error:
                fetch(URL)
            assert error.value.code == status
    expected = dict(limit=[20, 500], remaining=[0, 381], reset=[45, 6000], retry_after=315)
    assert calls == [(status, expected), (status, expected)]


def test_response_limits_ignore_other_feeds_and_invalid_headers():
    calls = []
    source = dict(SOURCE, _on_response=lambda *args: calls.append(args))
    headers = {'X-RateLimit-Limit': '8, 99secret', 'RateLimit-Remaining': '1,' * 10 + '0',
               'X-RateLimit-Reset': '9' * 40, 'Retry-After': '8' * 1000, 'Set-Cookie': 'secret'}
    collector._record_limits(dict(source, id='adsbfi'), 200, headers)
    collector._record_limits(dict(source, category='news'), 200, headers)
    collector._record_limits(source, 200, headers)
    collector._record_limits(source, 429, {'Retry-After': ' 600 '})
    assert calls == [(200, {}), (429, {'retry_after': 600})]


@pytest.mark.parametrize('as_date', [False, True])
@pytest.mark.parametrize('fixed', [False, True])
def test_retry_from_failed_response(monkeypatch, tmp_path, as_date, fixed):
    clock = SimpleNamespace(now=NOW)
    monkeypatch.setattr(collector, 'time', SimpleNamespace(time=lambda: clock.now))
    source = dict(id='sample', category='news', interval=30)
    received = NOW if fixed else NOW + 28

    def stop(source, region, fetch, now):
        clock.now += 28
        delay = formatdate(received + 600, usegmt=True) if as_date else '600'
        raise urllib.error.HTTPError(URL, 429, 'Error', {'Retry-After': delay}, None)

    db = connect(tmp_path / 'data.db')
    try:
        collector.collect(db, {}, [(source, stop)], NOW if fixed else None)
        state = check(db, source['id'])
        assert state['checked'] == received
        assert state['due'] == received + 600
        assert state['error'] == 'HTTP 429'
    finally:
        db.close()


def test_diagnostics_cannot_mask_retry(monkeypatch):
    logs = []
    monkeypatch.setattr(collector, 'log', lambda *args: logs.append(args))

    def fail(status, fields):
        raise OSError('secret')

    def reject(opener, request, timeout):
        raise urllib.error.HTTPError(URL, 429, 'Error', {'Retry-After': '300'}, None)

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', reject)
    with pytest.raises(urllib.error.HTTPError) as error:
        collector.downloader(dict(SOURCE, _on_response=fail))(URL)
    assert error.value.code == 429
    assert logs and 'secret' not in str(logs)


def test_private_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(collector, 'CACHE', tmp_path)
    calls = []

    def receive(opener, request, timeout):
        calls.append(request)
        if len(calls) == 5:
            raise urllib.error.HTTPError(URL, 304, 'Unchanged', {}, None)
        return io.BytesIO(str(len(calls)).encode())

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', receive)
    first = collector.downloader(SOURCE, 'first')
    assert first(URL) == b'1'
    assert first(URL + '/next') == b'2'
    assert collector.downloader(SOURCE, 'second')(URL) == b'3'
    assert collector.downloader(SOURCE, 'first')(URL) == b'4'
    with pytest.raises(urllib.error.HTTPError):
        collector.downloader(SOURCE, 'first')(URL)
    cache = tmp_path / 'sitrep' / 'http'
    assert sorted(p.read_bytes() for p in (cache / 'first').rglob('*.bin')) == [b'2', b'4']
    assert [p.read_bytes() for p in (cache / 'second').rglob('*.bin')] == [b'3']
    assert not any(p.stat().st_mode & 0o077 for p in cache.rglob('*.bin'))


def test_changing_query_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(collector, 'CACHE', tmp_path)
    source = dict(id='sample', category='internet')

    def receive(opener, request, timeout):
        assert request.get_header('Authorization') == 'Bearer secret'
        response = io.BytesIO(request.full_url.split('=')[-1].encode())
        response.headers = {'Set-Cookie': 'secret'}
        return response

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', receive)
    for i in range(3):
        collector.downloader(source)('https://example.org/?time=' + str(i), {'Authorization': 'Bearer secret'})
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert len(files) == 1 and files[0].read_bytes() == b'2'
    assert 'secret' not in str(files[0])


def test_news_validators_require_matching_url_and_body(monkeypatch, tmp_path):
    monkeypatch.setattr(collector, 'CACHE', tmp_path)
    source = dict(id='sample', category='news')
    url = 'https://news.example/first'
    requests = []

    def receive(opener, request, timeout):
        requests.append(request.get_header('If-none-match'))
        if requests[-1]:
            raise urllib.error.HTTPError(url, 304, 'Unchanged', {}, None)
        response = io.BytesIO(b'report')
        response.getheader = {'ETag': '"one"', 'Set-Cookie': 'private'}.get
        return response

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', receive)
    fetch = collector.downloader(source)
    assert fetch(url) == fetch(url) == b'report'
    assert fetch(url + '/other') == b'report'
    cache, = tmp_path.rglob('*.bin')
    cache.write_bytes(b'changed')
    assert fetch(url + '/other') == b'report'
    assert requests == [None, '"one"', None, None]
    assert b'private' not in next(tmp_path.rglob('*.json')).read_bytes()
