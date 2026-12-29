from datetime import datetime, timezone

import pytest


def test_infrared_window(tmp_path, monkeypatch):
    pytest.importorskip('PIL.Image')
    from tools import world_clouds as sky
    now = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
    rows = ''.join(f'<Layer><Name>{name}</Name><Extent default="2026-01-01T00:{minute}:00Z"/></Layer>'
                   for name, minute in zip(sky.LAYERS, ('30', '40', '50')))
    data = ('<Layers>' + rows + '</Layers>').encode()
    assert sky.available(data).minute == 30
    monkeypatch.setattr(sky, 'request_gibs', lambda *args: data)
    monkeypatch.setattr(sky, 'clouds', lambda code, stamp: code.encode())
    sky.refresh(tmp_path, now.timestamp())
    assert (tmp_path / 'clouds-flat.png').read_bytes() == b'4326'
    assert (tmp_path / 'clouds.png').read_bytes() == b'3857'
    with pytest.raises(ValueError):
        sky.refresh(tmp_path, now.timestamp() + 10801)
    assert (tmp_path / 'clouds.txt').read_text() == str(int(sky.available(data).timestamp()))
    assert sky.current(tmp_path, now.timestamp())
    assert not sky.current(tmp_path, now.timestamp() + 10800)
    assert not sky.current(tmp_path, now.timestamp() - 3600)
    (tmp_path / 'clouds.txt').write_bytes(b'invalid')
    assert not sky.current(tmp_path, now.timestamp())


@pytest.mark.parametrize('raw', [b'<bad', b'<Layers/>', b'<!ENTITY item "text">', b'<Layer><Extent/></Layer>'])
def test_invalid_image_time(raw):
    pytest.importorskip('PIL.Image')
    from tools import world_clouds as sky
    with pytest.raises(ValueError):
        sky.available(raw)
