from contextlib import closing
import base64
import http.client
import json
import os
import shutil
import ssl
import subprocess
import threading
import time

import pytest

import common
from sitrep import flight_archive
from sitrep.store import connect
from test_flight_archive import aircraft
from tools import serve_world as web


pytestmark = pytest.mark.skipif(os.name != 'posix', reason='The server needs POSIX file handles.')


def auth(name, password):
    token = base64.b64encode((name + ':' + password).encode('ascii')).decode('ascii')
    return {'Authorization': 'Basic ' + token}


def test_separate_accounts(tmp_path):
    path = tmp_path / 'accounts'
    users = web.create_accounts(path)
    assert users['reader'] != users['writer']
    assert all(value not in path.read_text() for value in users.values())
    with pytest.raises(FileExistsError):
        web.create_accounts(path)
    db = web.accounts(path)
    path.chmod(0o644)
    with pytest.raises(ValueError):
        web.accounts(path)
    path.chmod(0o600)
    db['writer'] = db['reader']
    path.write_text(json.dumps(db))
    with pytest.raises(ValueError):
        web.accounts(path)


@pytest.fixture(scope='module')
def cert(tmp_path_factory):
    if not shutil.which('openssl'):
        pytest.skip('OpenSSL is unavailable.')
    folder = tmp_path_factory.mktemp('tls')
    pem = folder / 'cert.pem'
    key = folder / 'key.pem'
    subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-keyout', str(key), '-out', str(pem), '-days', '1', '-subj', '/CN=localhost',
                    '-addext', 'subjectAltName=IP:127.0.0.1'], check=True, stderr=subprocess.PIPE)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(pem, key)
    return tls, ssl.create_default_context(cafile=str(pem))


@pytest.fixture
def reader(tmp_path, cert, monkeypatch):
    tls, client = cert
    root = tmp_path / 'world'
    root.mkdir()
    (root / 'index.html').write_text('<html lang="en"><nav id="regions"></nav></html>')
    (root / 'world-assets').mkdir()
    (root / 'world-assets/world.js').write_text('void 0')
    region = root / 'xx'
    (region / 'data/snapshots').mkdir(parents=True)
    (region / 'data/latest.json').write_text('{}')
    (region / 'index.html').write_text('<html lang="en"></html>')
    bundle = region / 'assets' / ('a' * 16)
    bundle.mkdir(parents=True)
    (bundle / 'app.js').write_text('void 0')
    monkeypatch.setattr(common, 'STATE', str(tmp_path / 'state'))
    path = tmp_path / 'accounts'
    users = web.create_accounts(path)
    activity = tmp_path / 'active'
    with web.Server(('127.0.0.1', 0), tls, root, web.accounts(path), activity, True) as instance:
        thread = threading.Thread(target=instance.serve_forever, kwargs=dict(poll_interval=0.02))
        thread.start()
        origin = 'https://127.0.0.1:' + str(instance.server_port)

        def request(url, method='GET', headers=None, body=None):
            with closing(http.client.HTTPSConnection(*instance.server_address, context=client, timeout=5)) as conn:
                conn.request(method, url, headers=headers or {}, body=body)
                res = conn.getresponse()
                assert 'no-store' in res.getheader('Cache-Control')
                return res.status, res.read(), res.headers
        try:
            yield instance, users, request, origin
        finally:
            instance.shutdown()
            thread.join(3)


def test_require_reader_before_any_content(reader):
    site, users, request, _ = reader
    for url in ('/', web.WORLD, web.FLIGHTS, '/not-found', web.WORLD + 'world-assets/world.js',
                web.FLIGHTS + 'data.json?op=list', web.WORLD + 'xx/data/latest.json'):
        status, data, headers = request(url)
        assert status == 401 and data == b'' and headers['WWW-Authenticate'].startswith('Basic ')
    assert request('/', 'HEAD')[0] == 401
    assert request(web.FLIGHTS + 'change.json', 'POST')[0] == 401
    assert request('/', headers=auth('writer', users['writer']))[0] == 401
    assert request('/', headers={'Authorization': 'Basic %'})[0] == 401
    assert not site.activity.exists()
    headers = auth('reader', users['reader'])
    assert request('/', headers=headers)[2]['Location'] == web.WORLD
    assert request(web.WORLD, 'HEAD', headers)[:2] == (200, b'')
    assert not site.activity.exists()
    assert b'Flight log' in request(web.WORLD, headers=headers)[1]
    assert site.activity.is_file()
    for name in ('xx/', 'xx/data/latest.json', 'xx/assets/' + 'a'*16 + '/app.js', 'world-assets/world.js'):
        assert request(web.WORLD + name, headers=headers)[0] == 200
    for name in web.PAGES:
        assert request(web.FLIGHTS + name, headers=headers)[0] == 200
    site.archive = None
    assert b'Flight log' not in request(web.WORLD, headers=headers)[1]
    assert request(web.FLIGHTS, headers=headers)[0] == 404
    assert request(web.FLIGHTS + 'data.json?op=list', headers=headers)[0] == 404


def test_reject_unpublished_files_and_links(reader):
    site, users, request, _ = reader
    root = site.root
    secret = root.parent / 'secret'
    secret.write_bytes(b'private')
    (root / 'world-assets/secret.json').write_bytes(b'private')
    (root / 'world-assets/land.geojson').symlink_to(secret)
    os.link(secret, root / 'world-assets/borders.geojson')
    (root / 'hidden').symlink_to(root.parent)
    (root.parent / 'index.html').write_bytes(b'private')
    for path in ('../secret', '%2e%2e/secret', 'xx/sw.js', 'hidden/', 'world-assets/secret.json',
                 'world-assets/land.geojson', 'world-assets/borders.geojson', 'xx/data/../index.html'):
        status, data, _ = request(web.WORLD + path, headers=auth('reader', users['reader']))
        assert status >= 400 and not data


def test_watch_changes_require_both_accounts_and_same_origin(reader):
    site, users, request, origin = reader
    headers = auth('reader', users['reader'])
    url = web.FLIGHTS + 'change.json'
    body = dict(user='writer', password=users['writer'], action='add', kind='flight', value='ABC123')
    write = {**headers, 'Origin': origin, 'Content-Type': 'application/json'}
    for other in (headers, {**write, 'Origin': 'https://example.org'}, {**write, 'Content-Type': 'text/plain'}):
        assert request(url, 'POST', other, json.dumps(body))[0] == 403
    for other in (dict(body, user='reader'), dict(body, password=users['reader'])):
        assert request(url, 'POST', write, json.dumps(other))[0] == 403
    assert request(url, 'POST', write, 'x'*1025)[0] == 413
    assert request(url, 'POST', write, '{}')[0] == 400
    assert site.watches.read('list')['watches'] == []
    result = request(url, 'POST', write, json.dumps(body))
    assert result[0] == 200 and json.loads(result[1])['id'] == 1
    now = int(time.time())
    with closing(connect(site.root.parent / 'source.db')) as db:
        flight_archive.record(site.archive, db, 'xx', dict(events=[aircraft(time=now)]), now)
    data = web.FLIGHTS + 'data.json?op='

    def get(args):
        status, result, _ = request(data + args, headers=headers)
        assert status == 200
        return json.loads(result)
    period = '&start=0&end=' + str(now)
    assert get('list')['watches'][0]['positions'] == 1
    assert get('evidence&id=1')['records'][0]['sha256']
    assert get('detail&id=1')['watch']['value'] == 'ABC123'
    assert get('preview&kind=flight&q=ABC123')['preview']
    assert get('search&q=ABC123' + period)['records'][0]['region'] == 'xx'
    assert not get('search&q=ABC123&region=yy' + period)['records']
    case = get('case&q=C-ABCD' + period)
    assert set(case) == {'evidence', 'sha256'} and case['evidence']['record_count'] == 1
    for args in ('case&q=C-ABCD&flags=1' + period, 'search&q=A&q=B', 'evidence&id=-1', 'list&op=list'):
        assert request(data + args, headers=headers)[0] == 400


@pytest.mark.browser
def test_flight_log_on_a_phone(reader):
    api = pytest.importorskip('playwright.sync_api')
    site, users, _, origin = reader
    now = int(time.time())
    with closing(connect(site.root.parent / 'source.db')) as db:
        flight_archive.record(site.archive, db, 'xx', dict(events=[aircraft(time=now)]), now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=800), is_mobile=True, has_touch=True,
                                ignore_https_errors=True, http_credentials=dict(username='reader', password=users['reader']))
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(origin + web.WORLD)
        page.get_by_text('Flight log').tap()
        api.expect(page.locator('#reports summary')).to_contain_text('ABC123')
        page.locator('#q').fill('ABC123')
        page.locator('#preview').tap()
        api.expect(page.locator('#analysis')).to_contain_text('insufficient')
        page.locator('#add').tap()
        page.locator('#user').fill('writer')
        page.locator('#password').fill(users['writer'])
        page.get_by_role('button', name='Apply', exact=True).tap()
        api.expect(page.locator('#watches')).to_contain_text('ABC123 / flight / Active')
        api.expect(page.locator('#password')).to_have_value('')
        page.reload()
        api.expect(page.locator('#watches')).to_contain_text('1 position')
        api.expect(page.locator('#status')).to_contain_text('1 report on this page.')
        page.locator('#q').fill('C-ABCD')
        with page.expect_download() as download:
            page.locator('#case').tap()
        assert json.loads(download.value.path().read_bytes())['evidence']['record_count'] == 1
        page.locator('#flight-review summary').tap()
        page.get_by_role('button', name='Identity', exact=True).tap()
        api.expect(page.locator('#review-results')).to_contain_text('C-ABCD')
        with page.expect_download() as download:
            page.get_by_role('button', name='Records JSON', exact=True).tap()
        saved = json.loads(download.value.path().read_bytes())
        assert saved['record_count'] == 1 and saved['format'] == 'cheyenne-flight-records-1'
        assert not errors
        browser.close()


def test_flight_review(reader):
    site, users, request, _ = reader
    headers = auth('reader', users['reader'])
    now = int(time.time())
    with closing(connect(site.root.parent / 'source.db')) as db:
        flight_archive.record(site.archive, db, 'xx', dict(events=[aircraft(time=now)]), now)
    url = web.FLIGHTS + 'review.json?q=C-ABCD&start=0&end=' + str(now) + '&op='
    assert request(url + 'identity')[0] == 401
    assert request(url + 'identity&q=other', headers=headers)[0] == 400
    assert request(url + 'other', headers=headers)[0] == 400
    status, raw, _ = request(url + 'identity', headers=headers)
    assert status == 200 and json.loads(raw)['periods'][0]['registration'] == 'C-ABCD'
    status, raw, _ = request(url + 'wind&kind=tail', headers=headers)
    assert status == 200 and 'actual' in json.loads(raw)
    status, raw, info = request(url + 'package', headers=headers)
    assert status == 200 and info['Content-Type'] == 'application/zip' and raw.startswith(b'PK')
    status, raw, _ = request(url + 'paired', headers=headers)
    assert status == 200 and not json.loads(raw)['pairs']
    status, raw, _ = request(url + 'approaches', headers=headers)
    assert status == 200 and not json.loads(raw)['events']
    for fmt in ('json', 'text'):
        status, raw, _ = request(url + fmt, headers=headers)
        assert status == 200 and b'C-ABCD' in raw and b'adsb.fi' in raw


def test_reader_cannot_change_areas(reader):
    _, users, request, origin = reader
    url = web.FLIGHTS + 'areas.json'
    body = dict(user='writer', password=users['writer'], action='save', name='Bay', region='xx',
                points=[[0, 0], [1, 0], [1, 1]], kind='both', events=['entry'], dwell=1)
    headers = auth('reader', users['reader'])
    write = {**headers, 'Origin': origin, 'Content-Type': 'application/json', 'X-Cheyenne-Watch': '1'}
    assert request(url + '?region=xx')[0] == 401
    assert request(url, 'POST', write, json.dumps(dict(body, password=users['reader'])))[0] == 403
    assert request(url, 'POST', dict(write, Origin='https://example.org'), json.dumps(body))[0] == 403
    assert request(url, 'POST', write, 'x' * 4097)[0] == 413
    assert request(url, 'POST', write, json.dumps(body))[0] == 200
    status, data, _ = request(url + '?region=xx', headers=headers)
    assert status == 200 and json.loads(data)['rules'][0]['name'] == 'Bay'
    assert request(url + '?region=yy', headers=headers)[0] == 404
