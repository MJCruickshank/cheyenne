import json
import os

import pytest

from sitrep import orbit_feed, orbits
from test_sitrep_gp import record
from test_sitrep_orbits import FIRST, REGION, SECOND


URL = 'https://example.org/catalog'


@pytest.fixture
def feed(monkeypatch, tmp_path):
    monkeypatch.setattr(orbit_feed.common, 'CACHE', tmp_path)
    monkeypatch.setenv('CHEYENNE_SSN_URL', URL)
    calls = []

    def download(url):
        calls.append(url)
        return json.dumps([record()]).encode()

    monkeypatch.setattr(orbit_feed, '_download', download)
    return calls


def test_reuse_feed(feed, monkeypatch):
    orbit_feed.refresh_orbits()
    orbit_feed.refresh_orbits()
    assert feed == [URL]
    row, = orbits.read_orbits(REGION)
    assert row['norad'] == '99999'
    assert orbits.read_orbits({'id': 'second'}) == [row]
    file, _ = orbit_feed._paths(orbit_feed._sources())
    assert b'private' not in file.read_bytes()
    assert URL.encode() not in file.read_bytes()
    monkeypatch.setenv('CHEYENNE_SSN_URL', URL + '/another')
    assert not orbits.read_orbits(REGION)
    monkeypatch.delenv('CHEYENNE_SSN_URL')
    orbit_feed.refresh_orbits()
    assert not orbits.read_orbits(REGION)
    assert feed == [URL]


@pytest.mark.parametrize('bad', [b'[]', b'not valid', b'X' * (orbits.MAX_BYTES + 1), None])
def test_keep_valid_feed(feed, monkeypatch, bad):
    orbit_feed.refresh_orbits()
    file, stamp = orbit_feed._paths(orbit_feed._sources())
    good = file.read_bytes()
    os.utime(stamp, (1, 1))

    def fail(url):
        feed.append(url)
        if bad is None:
            raise TimeoutError()
        return bad

    monkeypatch.setattr(orbit_feed, '_download', fail)
    orbit_feed.refresh_orbits()
    orbit_feed.refresh_orbits()
    assert file.read_bytes() == good
    assert feed == [URL, URL]


def test_local_priority(feed, monkeypatch):
    raw = ('Global\n' + FIRST + '\n' + SECOND).encode()
    monkeypatch.setattr(orbit_feed, '_download', lambda url: raw)
    orbit_feed.refresh_orbits()
    assert orbits.read_orbits(REGION)[0]['name'] == 'Global'
    file, _ = orbit_feed._paths(orbit_feed._sources())
    (file.parent.parent / 'sample.tle').write_bytes(raw.replace(b'Global', b'Local'))
    assert orbits.read_orbits(REGION)[0]['name'] == 'Local'


def test_feed_paths(feed, monkeypatch, tmp_path):
    for url in ['http://example.org/data', 'https://user:pass@example.org/data']:
        monkeypatch.setenv('CHEYENNE_SSN_URL', url)
        with pytest.raises(ValueError):
            orbit_feed.refresh_orbits()
    monkeypatch.setenv('CHEYENNE_SSN_URL', URL)
    (tmp_path / 'sitrep').symlink_to(tmp_path)
    with pytest.raises(ValueError):
        orbit_feed.refresh_orbits()
    assert not feed


def test_public_groups(feed, monkeypatch):
    from test_sitrep_omm import SAMPLE, table

    monkeypatch.setenv('CHEYENNE_ORBIT_SOURCE', 'celestrak')

    def group(url):
        feed.append(url)
        if 'GROUP=visual' in url:
            return table(SAMPLE, dict(SAMPLE, NORAD_CAT_ID='100123', OBJECT_NAME='Test R/B'))
        return table(dict(SAMPLE, EPOCH='2026-04-11T02:00:00Z', OBJECT_NAME='Newer name'))

    monkeypatch.setattr(orbit_feed, '_download', group)
    orbit_feed.refresh_orbits()
    orbit_feed.refresh_orbits()
    assert feed == [orbit_feed.GP.format(k) for k in ('visual', 'resource')]
    rows = orbits.read_orbits(REGION)
    assert rows == orbits.read_orbits({'id': 'another'})
    assert [(r['name'], r['catalog']) for r in rows] == [('Newer name', 'both'), ('Test R/B', 'visual')]
    assert all(r['fetched'] > 0 for r in rows)
    assert all('https:' not in str(r) for r in rows)


def test_partial_catalog(feed, monkeypatch):
    from test_sitrep_omm import SAMPLE, table

    monkeypatch.setenv('CHEYENNE_ORBIT_SOURCE', 'celestrak')
    monkeypatch.setattr(orbit_feed, '_download', lambda url: b'broken' if 'visual' in url else table(SAMPLE))
    orbit_feed.refresh_orbits()
    row, = orbits.read_orbits(REGION)
    assert row['catalog'] == 'resource'


def test_gzip_limit(monkeypatch):
    from gzip import compress
    from io import BytesIO

    data = compress(b'X' * (orbits.MAX_BYTES + 100))

    class Opener:
        def open(self, request, timeout):
            assert request.get_header('Accept-encoding') == 'gzip'
            response = BytesIO(data)
            response.status = 200
            response.headers = {'Content-Encoding': 'gzip'}
            return response

    monkeypatch.setattr(orbit_feed.urllib.request, 'build_opener', lambda *args: Opener())
    assert len(orbit_feed._download(URL)) == orbits.MAX_BYTES + 1


def test_concurrent_refresh(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    stamp = tmp_path / 'old.checked'
    stamp.touch()
    os.utime(stamp, (1, 1))
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(orbit_feed._claim, [stamp] * 24)) == 1


def test_keep_combined_catalog(feed, monkeypatch):
    from test_sitrep_omm import SAMPLE, table

    monkeypatch.setenv('CHEYENNE_ORBIT_SOURCE', 'celestrak')
    monkeypatch.setattr(orbit_feed, 'LIMIT', 1)
    monkeypatch.setattr(orbit_feed, '_download', lambda url: table(SAMPLE))
    orbit_feed.refresh_orbits()
    file, stamp = orbit_feed._paths(orbit_feed._sources())
    previous = file.read_bytes()
    os.utime(stamp, (1, 1))

    def replacement(url):
        number = '100120' if 'visual' in url else '100121'
        return table(dict(SAMPLE, NORAD_CAT_ID=number))

    monkeypatch.setattr(orbit_feed, '_download', replacement)
    orbit_feed.refresh_orbits()
    assert file.read_bytes() == previous
    row, = orbits.read_orbits(REGION)
    assert row['norad'] == '99999' and row['catalog'] == 'both'


def test_group_identity(feed, monkeypatch):
    first = orbit_feed.GP.format('visual')
    monkeypatch.setenv('CHEYENNE_SSN_URL', first)
    single = orbit_feed._paths(orbit_feed._sources())
    monkeypatch.setenv('CHEYENNE_ORBIT_SOURCE', 'celestrak')
    assert single != orbit_feed._paths(orbit_feed._sources())
