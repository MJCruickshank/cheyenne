import hashlib
import io
import json

import pytest

from sitrep.products import add_products
from sitrep.publish import export
from sitrep.regions import load_region
from sitrep.store import connect
from tools import prepare_imagery as imagery


@pytest.fixture
def area(tmp_path, monkeypatch):
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    monkeypatch.setattr(imagery, 'SIZE', 128)
    monkeypatch.setattr(imagery, 'request_image', lambda *args: pytest.fail('Unexpected request.'))
    return dict(load_region('jamaica'), satellite=True, aviation_bbox=[-80, 16, -74, 19], satellite_history=3)


def store(area, day, *, current=False, label=None, frame=None):
    path = imagery.cache_path(area)
    if not current:
        path = path.with_suffix('') / (day + '.bin')
    payload = b'\xff\xd8' + day.encode() + b'\xff\xd9'
    meta = dict(date=label or day, area=frame or imagery.frame(area), layer=imagery.LAYER,
                digest=hashlib.sha256(payload).hexdigest())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(meta).encode() + b'\n' + payload)
    return path


def published(area):
    files = {'land.geojson': b'{}'}
    imagery.add_imagery(files, area)
    rows = add_products(files, None, imagery.frame(area)['bbox'], '.', region=area)
    return files, rows


def test_history_export(tmp_path, area):
    store(area, '2025-01-19', current=True)
    for day in ('2025-01-02', '2025-01-06', '2025-01-13'):
        store(area, day)
    site = tmp_path / 'site'
    db = connect(tmp_path / 'history.db')
    try:
        export(db, area, [], site)
    finally:
        db.close()
    index = json.loads((site / 'data/latest.json').read_bytes())
    rows = json.loads((site / index['snapshot']).read_bytes())['products']
    assert [row['time'] for row in rows] == ['2025-01-06', '2025-01-13', '2025-01-19']
    assert rows[-1]['file'] == 'satellite.jpg'
    for row in rows:
        data = (site / index['assets'] / row['file']).read_bytes()
        assert row['time'].encode() in data
        assert row['source'] == 'NASA GIBS / NOAA-20 VIIRS'
        assert row['kind'] == 'visual'
        if row != rows[-1]:
            assert row['file'] == 'product-' + hashlib.sha256(data).hexdigest()[:16] + '.jpg'
    assert not list(site.rglob('*.bin'))


def test_history_optional(area):
    store(area, '2025-01-10')
    assert not published(area)[1]
    store(area, '2025-01-19', current=True)
    assert not published(dict(area, satellite=False))[1]
    del area['satellite_history']
    assert len(published(area)[1]) == 1
    assert len(published(dict(area, satellite_history=1))[1]) == 1
    for bad in (0, 8, True, 2.5, '2'):
        with pytest.raises(ValueError):
            published(dict(area, satellite_history=bad))


def test_history_checks(area):
    current = store(area, '2025-01-19', current=True)
    good = store(area, '2025-01-01')
    store(area, '2025-01-02', frame=dict(imagery.frame(area), width=12))
    store(area, '2025-01-03', label='2025-01-01')
    store(area, '2025-01-04').write_bytes(b'broken')
    store(area, '2025-01-19')
    store(area, '2025-01-21')
    (good.parent / '2025-01-07.bin').symlink_to(current)
    files, rows = published(area)
    assert [row['time'] for row in rows] == ['2025-01-01', '2025-01-19']
    assert len(files) == 3
    folder = good.parent
    other = folder.rename(folder.with_name('other'))
    folder.symlink_to(other, target_is_directory=True)
    assert len(published(area)[1]) == 1
    with pytest.raises(ValueError, match='link'):
        imagery._replace(area, imagery.frame(area), '2025-01-21', b'', imagery.cached(area))
    assert imagery.cached(area)[0]['date'] == '2025-01-19'


def test_history_rotation(area, monkeypatch):
    image = pytest.importorskip('PIL.Image')
    current = store(area, '2025-01-01', current=True)
    folder = current.with_suffix('')
    original = current.read_bytes()
    data = io.BytesIO()
    picture = image.new('RGB', (128, 64))
    picture.paste('white', (0, 0, 65, 50))
    picture.save(data, 'JPEG')
    calls = []

    def request(frame, day):
        calls.append(day)
        return data.getvalue()

    monkeypatch.setattr(imagery, 'request_image', request)
    imagery.prepare(area, '2025-01-03')
    assert (folder / '2025-01-01.bin').read_bytes() == original
    assert not (folder / '2025-01-01.bin').stat().st_mode & 0o077
    imagery.prepare(area, '2025-01-03')
    imagery.prepare(area, '2025-01-06')
    imagery.prepare(area, '2025-01-07')
    assert calls == ['2025-01-03', '2025-01-06', '2025-01-07']
    assert sorted(p.name for p in folder.iterdir()) == ['2025-01-03.bin', '2025-01-06.bin']
    assert [row['time'] for row in published(area)[1]] == ['2025-01-03', '2025-01-06', '2025-01-07']
    imagery.prepare(dict(area, satellite_history=1), '2025-01-08')
    assert not list(folder.iterdir())
