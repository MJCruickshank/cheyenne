import pytest

from gazetteer import Gazetteer


def test_extra_countries(monkeypatch, tmp_path):
    base = Gazetteer(tmp_path, None, None, [])
    monkeypatch.setenv('CHEYENNE_GAZ_COUNTRIES', 'nz, JM,jm')
    custom = Gazetteer(tmp_path, None, None)
    assert custom.countries == base.countries + ['JM', 'NZ']
    assert custom.path != base.path
    assert custom.path == Gazetteer(tmp_path, None, None, ['JM', 'NZ']).path
    with pytest.raises(ValueError):
        Gazetteer(tmp_path, None, None, ['../'])
