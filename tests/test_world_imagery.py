from io import BytesIO
import os

import pytest


def test_world_image_cache(tmp_path, monkeypatch):
    image = pytest.importorskip('PIL.Image')
    from tools import world_imagery as earth
    output = BytesIO()
    image.linear_gradient('L').convert('RGB').save(output, 'JPEG')
    path = tmp_path / 'earth.jpg'
    path.write_bytes(output.getvalue())
    assert earth.fetch(tmp_path, path.name, '4326', (), 256, 256) == output.getvalue()
    with pytest.raises(ValueError):
        earth.fetch(tmp_path, path.name, '4326', (), 128, 128)
    os.link(path, tmp_path / 'other.jpg')
    with pytest.raises(ValueError):
        earth.fetch(tmp_path, path.name, '4326', (), 256, 256)
    monkeypatch.setattr(earth, 'fetch', lambda folder, name, code, box, w, h: box)
    frames = dict(earth.blue_marble(tmp_path))
    assert len(frames) == 5 and frames['earth.jpg'] == (-180, -90, 180, 90)
    assert frames['earth-1-0-0.jpg'][2] == frames['earth-1-1-1.jpg'][0] == 0
