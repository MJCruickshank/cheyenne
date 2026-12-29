import io
import json
import re

import pytest

from sitrep import products
from sitrep.publish import icon


AREA = [-80, 16, -74, 19]
FIRST = dict(file='first.png', kind='radar', time='2025-02-01T04:05:06Z', source='Observation')
SECOND = dict(FIRST, file='second.png', time='2025-02-02T04:05:06Z')


def manifest(folder, scenes, area=AREA):
    (folder / 'products.json').write_text(json.dumps(dict(bbox=area, scenes=scenes)))


@pytest.fixture
def folder(tmp_path):
    source = tmp_path / 'input'
    source.mkdir()
    manifest(source, [FIRST])
    (source / 'first.png').write_bytes(icon(32))
    return source


def test_products_fallback():
    files = {}
    assert products.add_products(files, None, AREA, '.') == []
    meta = dict(date='2025-01-01', source='Image credit', bbox=AREA, width=64, height=32)
    files = {'land.geojson': json.dumps(dict(imagery=meta)).encode(), 'satellite.jpg': b'cached'}
    rows = products.add_products(files, None, AREA, '.')
    assert rows == [dict(file='satellite.jpg', kind='visual', time=meta['date'], source=meta['source'],
                         bbox=AREA, width=64, height=32)]
    assert len(files) == 2


@pytest.mark.parametrize('bad', [
    {'file': '../secret.png'}, {'file': '/map.png'}, {'file': 'file.svg'}, {'file': '.file.jpg'},
    {'file': 'map.png?version'}, {'kind': 'not supported'}, {'source': '\n'}, {'source': 'A' * 161},
    {'time': '2025-02-01'}, {'time': '2025-02-30T00:00:00Z'}, {'time': '9999-12-31T23:59:59Z'},
    {'extra': 'private'}])
def test_bad_product(folder, bad):
    manifest(folder, [dict(FIRST, **bad)])
    with pytest.raises(ValueError):
        products.add_products({}, folder, AREA, folder.parent / 'site')


def test_product_limits(folder, monkeypatch):
    site = folder.parent / 'site'
    for area in ([0, 0, 1, 1], [-80, 16, -80, 17], [-80, 16, float('nan'), 17], []):
        manifest(folder, [FIRST], area)
        with pytest.raises(ValueError, match='area'):
            products.add_products({}, folder, AREA, site)
    for scenes in ([], [FIRST] * 25, None):
        manifest(folder, scenes)
        with pytest.raises(ValueError, match='24 scenes'):
            products.add_products({}, folder, AREA, site)
    manifest(folder, [FIRST])
    monkeypatch.setattr(products, 'LIMIT', 8)
    with pytest.raises(ValueError, match='limit'):
        products.add_products({}, folder, AREA, site)
    (folder / 'products.json').write_bytes(b' ' * 65537)
    with pytest.raises(ValueError, match='limit'):
        products.add_products({}, folder, AREA, site)


def test_product_links(folder):
    site = folder.parent / 'site'
    link = folder.parent / 'linked'
    link.symlink_to(folder)
    with pytest.raises(ValueError, match='link'):
        products.add_products({}, link, AREA, site)
    for path in (folder, folder / 'output', folder.parent):
        with pytest.raises(ValueError, match='separate'):
            products.add_products({}, folder, AREA, path)
    for name in ('first.png', 'products.json'):
        path = folder / name
        other = path.rename(folder.parent / name)
        path.symlink_to(other)
        with pytest.raises(ValueError, match='regular'):
            products.add_products({}, folder, AREA, site)


def test_import_products(folder):
    image = pytest.importorskip('PIL.Image')
    output = folder.parent / 'site'
    png = pytest.importorskip('PIL.PngImagePlugin')
    info = png.PngInfo()
    info.add_text('Author', 'Private metadata')
    image.new('RGB', (32, 32), 'blue').save(folder / 'second.png', pnginfo=info)
    image.new('RGB', (16, 8), 'red').save(folder / 'extra.jpg')
    (folder / 'unlisted.png').write_bytes(icon(16))
    manifest(folder, [SECOND, FIRST, dict(SECOND, file='extra.jpg', kind='lights')])
    files = {}
    rows = products.add_products(files, folder, AREA, output)
    assert [row['kind'] for row in rows] == ['radar', 'radar', 'lights']
    assert [row['time'] for row in rows[:2]] == [FIRST['time'], SECOND['time']]
    assert set(files) == {row['file'] for row in rows}
    assert len(files) == 3
    assert all(re.fullmatch(r'product-[a-f0-9]{16}\.(png|jpg)', name) for name in files)
    assert all(b'Private metadata' not in data for data in files.values())
    assert 'first.png' not in json.dumps(rows)
    with image.open(io.BytesIO(files[rows[1]['file']])) as result:
        assert result.size == (32, 32)
    manifest(folder, [FIRST, FIRST])
    with pytest.raises(ValueError, match='one scene'):
        products.add_products({}, folder, AREA, output)
    manifest(folder, [FIRST, SECOND])
    for payload in (icon(16), b'<svg/>'):
        (folder / 'second.png').write_bytes(payload)
        files = {}
        with pytest.raises(ValueError):
            products.add_products(files, folder, AREA, output)
        assert not files


def test_scene_export(folder, monkeypatch):
    import publish
    import sys
    pytest.importorskip('PIL.Image')
    output = folder.parent / 'site'
    monkeypatch.setattr(publish, 'STATE', str(folder.parent))
    monkeypatch.setattr('common.CACHE', str(folder.parent / 'cache'))
    manifest(folder, [FIRST], [-77.1, 17.9, -76.9, 18.1])
    argv = ['publish.py', '--region', 'jamaica', '--output', str(output), '--offline']
    monkeypatch.setattr(sys, 'argv', argv + ['--products', str(folder)])
    publish.main()
    latest = json.loads((output / 'data/latest.json').read_bytes())
    report = json.loads((output / latest['snapshot']).read_bytes())
    asset = output / latest['assets'] / report['products'][0]['file']
    assert asset.is_file()
    assert not list(output.rglob('products.json'))
    assert not list(output.rglob('first.png'))
    monkeypatch.setattr(sys, 'argv', argv)
    publish.main()
    latest = json.loads((output / 'data/latest.json').read_bytes())
    assert not json.loads((output / latest['snapshot']).read_bytes()).get('products')


@pytest.mark.browser
def test_product_viewer(site, tmp_path, monkeypatch):
    from test_sitrep_map_controls_site import compact_page
    from test_sitrep_saved_traffic_site import saved_site
    api = pytest.importorskip('playwright.sync_api')
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    directory, url = site
    now, report = saved_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    report['products'] = []
    for i, row in enumerate((FIRST, SECOND, dict(SECOND, kind='lights')), 1):
        name = 'product-%016x.png' % i
        (directory / latest['assets'] / name).write_bytes(icon(32))
        report['products'].append(dict(row, file=name, width=32, height=32, bbox=AREA))
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = compact_page(browser, directory, url, '?simple', errors, (now, report))
        page.locator('#board').tap()
        page.locator('#products').tap()
        link = page.locator('#product-save')
        api.expect(link).to_be_visible()
        assert link.get_attribute('download') == 'radar-2025-02-02-04-05-06Z.png'
        api.expect(page.locator('.product-credit')).to_contain_text('Observation')
        api.expect(page.locator('#product-before')).to_have_value(FIRST['time'])
        api.expect(page.locator('#product-after')).to_have_value(SECOND['time'])
        stage = page.locator('.product-stage')
        api.expect(stage.locator('img')).to_have_count(2)
        page.locator('#product-swipe').fill('25')
        assert stage.evaluate('el => el.style.getPropertyValue("--split")') == '25%'
        stage.tap(position=dict(x=85, y=55))
        api.expect(page.locator('#product-compare')).to_have_attribute('aria-pressed', 'true')
        page.locator('#product-compare').tap()
        api.expect(stage.locator('img')).to_have_count(1)
        play = page.locator('#product-play')
        play.tap()
        api.expect(page.locator('#product-after')).to_have_value(FIRST['time'])
        api.expect(page.locator('#product-after')).to_have_value(SECOND['time'])
        play.tap()
        page.locator('#product-kind').select_option('lights')
        api.expect(play).to_be_hidden()
        api.expect(page.locator('#product-swipe')).to_be_hidden()
        api.expect(link).to_be_visible()
        assert link.get_attribute('download').startswith('lights-')
        assert page.locator('#panel').evaluate('el => el.scrollWidth <= el.clientWidth')
        assert not errors
        browser.close()
