import json

import pytest

from test_prepare_world import publish
from tools import prepare_world


def test_political_map(tmp_path, monkeypatch):
    pytest.importorskip('shapefile')
    pytest.importorskip('shapely', minversion='2')
    from tools import world_borders
    publish(tmp_path / 'xx')
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: {})
    monkeypatch.setattr(world_borders, 'boundaries', lambda folder: [])
    monkeypatch.setattr(world_borders, 'labels', lambda folder: [['Example', 1, [[1, 2]]]])
    index = prepare_world.build(tmp_path, tmp_path / 'land.zip', borders=True)
    assert 'data-borders' in index.read_text()
    assert json.loads((tmp_path / 'world-assets/borders.geojson').read_bytes())['labels'][0][0] == 'Example'
