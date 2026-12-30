import base64
from email.message import Message
import hashlib
import io
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from sitrep.publish import export
from sitrep.regions import load_region
from sitrep.store import connect
from test_sitrep_site import SOURCE
from tools import prepare_imagery as imagery


@pytest.fixture
def area(tmp_path, monkeypatch):
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    monkeypatch.setattr(imagery, 'SIZE', 128)
    region = load_region('jamaica')
    region.update(satellite=True, aviation_bbox=[-80, 16, -74, 19])
    return region


def store(area, data):
    path = imagery.cache_path(area)
    path.parent.mkdir(parents=True, exist_ok=True)
    label = dict(date='2025-01-01', area=imagery.frame(area), layer=imagery.LAYER,
                 digest=hashlib.sha256(data).hexdigest())
    path.write_bytes(json.dumps(label).encode() + b'\n' + data)
    return path


def test_satellite_cache(area, monkeypatch):
    monkeypatch.setattr(imagery, 'request_image', lambda *args: pytest.fail('Unexpected request.'))
    with pytest.raises(ValueError, match='No saved image'):
        imagery.prepare(area, offline=True)
    path = store(area, b'\xff\xd8image\xff\xd9')
    assert imagery.prepare(area, '2025-01-01')['bbox'] == [-80, 16, -74, 19]
    assert imagery.prepare(area, offline=True)['height'] == 64
    with pytest.raises(ValueError, match='No saved image'):
        imagery.prepare(area, '2025-01-02', offline=True)
    files = {'land.geojson': b'{"type":"FeatureCollection","features":[]}'}
    imagery.add_imagery(files, dict(area, satellite=False))
    assert len(files) == 1
    imagery.add_imagery(files, dict(area, aviation_bbox=[-80, 16, -74, 20]))
    assert len(files) == 1
    imagery.add_imagery(files, area)
    assert 'satellite.jpg' in files
    assert json.loads(files['land.geojson'])['imagery']['date'] == '2025-01-01'
    path.write_bytes(path.read_bytes().replace(b'image', b'dirty'))
    with pytest.raises(ValueError, match='digest'):
        imagery.cached(area)
    path.unlink()
    path.symlink_to(path.parent / 'other')
    with pytest.raises(ValueError, match='link'):
        imagery.cached(area)


def test_daily_image_check(area, monkeypatch, capsys):
    calls = []

    def failed(region, day):
        calls.append(day)
        raise OSError('No data')

    monkeypatch.setattr(imagery, 'prepare', failed)
    now = 1735862400
    store(area, b'\xff\xd8image\xff\xd9')
    imagery.refresh_imagery(area, now-86400)
    assert not calls
    for delta in (0, 100, 3599, 3600):
        imagery.refresh_imagery(area, now+delta)
    assert calls == ['2025-01-02', '2025-01-02']
    assert 'Cannot update' in capsys.readouterr().err
    assert imagery.cached(area)[0]['date'] == '2025-01-01'


def test_satellite_request(area, monkeypatch):
    reply = io.BytesIO(b'image')
    reply.status = 200
    reply.headers = Message()
    reply.headers['Content-Type'] = 'image/jpeg'
    calls = []

    def opened(opener, request, timeout):
        calls.append(request)
        return reply

    monkeypatch.setattr('urllib.request.OpenerDirector.open', opened)
    image = imagery.request_image(imagery.frame(area), '2025-01-01')
    assert image == b'image'
    url = urlsplit(calls[0].full_url)
    query = parse_qs(url.query)
    assert url.scheme == 'https' and url.netloc == 'gibs.earthdata.nasa.gov'
    assert query['BBOX'] == ['-80,16,-74,19']
    assert query['TIME'] == ['2025-01-01']
    assert query['SRS'] == ['EPSG:4326']
    assert query['WIDTH'] == ['128'] and query['HEIGHT'] == ['64']
    reply = io.BytesIO(b'123456')
    reply.status = 200
    reply.headers = Message()
    reply.headers['Content-Type'] = 'image/jpeg'
    monkeypatch.setattr(imagery, 'LIMIT', 5)
    with pytest.raises(ValueError, match='too large'):
        imagery.request_image(imagery.frame(area), '2025-01-01')
    reply = io.BytesIO(b'<Error/>')
    reply.status = 200
    reply.headers = Message()
    reply.headers['Content-Type'] = 'text/xml'
    with pytest.raises(ValueError, match='JPEG'):
        imagery.request_image(imagery.frame(area), '2025-01-01')


def test_satellite_prepare(area, monkeypatch):
    image = pytest.importorskip('PIL.Image')
    output = io.BytesIO()
    picture = image.new('RGB', (128, 64))
    picture.paste('white', (0, 0, 70, 50))
    picture.save(output, 'JPEG', comment=b'test source')
    monkeypatch.setattr(imagery, 'request_image', lambda *args: output.getvalue())
    assert imagery.prepare(area, '2025-01-01')['width'] == 128
    cached = imagery.cache_path(area)
    assert not cached.stat().st_mode & 0o077
    assert b'test source' not in cached.read_bytes()
    output = io.BytesIO()
    image.new('RGB', (128, 64)).save(output, 'JPEG')
    with pytest.raises(ValueError, match='No satellite detail'):
        imagery.prepare(area, '2025-01-02')
    assert imagery.prepare(area, offline=True)['date'] == '2025-01-01'


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_local_satellite_map(site, area, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        errors = []
        requests = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda request: requests.append(request.url))
        pixels = page.evaluate("""() => {
          const canvas = document.createElement('canvas');
          canvas.width = 128;
          canvas.height = 64;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#9b7c54';
          ctx.fillRect(0,0,128,64);
          return canvas.toDataURL('image/jpeg').split(',')[1];
        }""")
        store(area, base64.b64decode(pixels))
        db = connect(directory.parent / 'archive.db')
        export(db, area, [SOURCE], directory)
        db.close()
        page.goto(url + suffix)
        page.wait_for_selector('.simple-map' if suffix else '.maplibregl-canvas')
        assert not any(path.endswith('/satellite.jpg') for path in requests)
        page.locator('#layers').tap()
        with page.expect_response('**/satellite.jpg'):
            page.locator('#map-satellite').check()
        page.locator('#layers').tap()
        if suffix:
            page.wait_for_selector('.simple-map image')
            assert page.locator('.simple-map image').get_attribute('transform') == 'scale(1 -1)'
        else:
            page.wait_for_timeout(500)
            assert page.locator('.maplibregl-canvas').count() == 1
        api.expect(page.locator('.satellite-credit')).to_contain_text('2025-01-01')
        page.locator('#fit').tap()
        api.expect(page.locator('.satellite-credit')).to_have_count(0)
        assert not errors
        browser.close()
