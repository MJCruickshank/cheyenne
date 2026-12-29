import io
import urllib.error
import urllib.request

import pytest

from sitrep import collector
from test_regions import sample_region
from sitrep.store import connect, snapshot


@pytest.fixture(params=[
    ('adsblol', 'aviation', 'https://api.adsb.lol/v2/point/1/2/5', 'ADSB_LOL_API_KEY', 'X-api-key', ''),
    ('openwaters', 'maritime', 'https://ais.openwaters.io/v1/vessels', 'OPENWATERS_API_TOKEN',
     'Authorization', 'Bearer '),
])
def service(request, monkeypatch):
    key, category, url, variable, header, prefix = request.param
    monkeypatch.setenv('ADSB_LOL_API_KEY', 'air-test')
    monkeypatch.setenv('OPENWATERS_API_TOKEN', 'sea-test')
    return dict(id=key, category=category), url, variable, header, prefix


def test_transport_key(service, monkeypatch, tmp_path):
    source, url, variable, header, prefix = service
    monkeypatch.setattr(collector, 'CACHE', tmp_path)
    calls = []

    def receive(opener, request, timeout):
        calls.append(request)
        redirect = next(h for h in opener.handlers if isinstance(h, collector.SecureRedirect))
        assert redirect.redirect_request(request, None, 302, '', {}, 'https://example.org/') is None
        return io.BytesIO(b'{}')

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', receive)
    monkeypatch.setenv(variable, 'sample.token-1')
    fetch = collector.downloader(source)
    assert fetch(url, headers={'User-Agent': 'Sample'}) == b'{}'
    assert calls[0].full_url == url
    assert calls[0].unredirected_hdrs == {'User-agent': 'Sample', header: prefix + 'sample.token-1'}
    assert header not in calls[0].headers
    assert 'sample.token-1' not in str(source)
    if source['id'] == 'openwaters':
        assert not list(tmp_path.iterdir())
    else:
        files = [p for p in tmp_path.rglob('*') if p.is_file()]
        assert len(files) == 1 and files[0].read_bytes() == b'{}'
        assert 'sample.token-1' not in str(files[0])
    monkeypatch.delenv(variable)
    fetch(url)
    assert not calls[-1].unredirected_hdrs
    collector.downloader(dict(id='adsbfi', category='aviation'))('https://opendata.adsb.fi/api')
    assert not calls[-1].unredirected_hdrs


def test_transport_key_limits(service, monkeypatch):
    source, url, variable, _, _ = service
    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', lambda *a, **k: pytest.fail('Unexpected request'))
    fetch = collector.downloader(source)
    host = urllib.request.Request(url).host
    for suffix in ('.example.org', ':444', '@example.org'):
        with pytest.raises(ValueError):
            fetch(url.replace(host, host + suffix))
    with pytest.raises(ValueError):
        fetch(url.replace('https:', 'http:'))
    for value in ('sample token', 'sample\r\nX: value', 'sample\x7f', 'sample\xf1'):
        monkeypatch.setenv(variable, value)
        with pytest.raises(ValueError) as error:
            fetch(url)
        assert 'sample' not in str(error.value)


def test_transport_key_error(service, monkeypatch, tmp_path):
    source, url, variable, header, _ = service
    region = sample_region()
    source = next(s for s, _ in collector.adapters(region) if s['id'] == source['id'])
    monkeypatch.setenv(variable, 'sample.token-1')
    logs = []
    monkeypatch.setattr(collector, 'log', lambda *parts: logs.append(parts))

    def reject(opener, request, timeout):
        raise urllib.error.HTTPError(url, 401, request.get_header(header), {}, None)

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', reject)
    db = connect(tmp_path / 'data.db')
    try:
        now = 1777000000
        collector.collect(db, region, [(source, lambda s, r, fetch, t: fetch(url))], now)
        report = snapshot(db, region, [source], now)
        assert report['sources'][0]['error'] == 'HTTP 401'
        assert 'sample.token-1' not in str((report, logs, source))
    finally:
        db.close()
