import json
import sys
import zipfile

import pytest

from sitrep.regions import contains, load_region
from tools import prepare_map


def archive_shapes(dataset):
    with zipfile.ZipFile(dataset.with_suffix(".zip"), "w") as archive:
        for ext in (".shp", ".shx", ".dbf"):
            archive.write(dataset.with_suffix(ext), dataset.name + ext)


@pytest.fixture
def map_files(tmp_path):
    shapefile = pytest.importorskip("shapefile")
    pytest.importorskip("shapely", minversion="2")
    path = tmp_path / "custom.json"
    region = load_region("jamaica")
    region.pop("boundary")
    region.update(id="custom", bbox=[1, 1, 3, 5])
    path.write_text(json.dumps(region))
    land = tmp_path / "ne_10m_land"
    places = tmp_path / "ne_10m_populated_places_simple"
    with shapefile.Writer(str(land)) as writer:
        writer.field("name", "C")
        writer.poly([[[-1, -3], [-1, 12], [10, 12], [10, -3], [-1, -3]]])
        writer.record("land")
    with shapefile.Writer(str(places)) as writer:
        for field in ("name", "nameascii", "iso_a2"):
            writer.field(field, "C")
        for field in ("pop_max", "adm0cap"):
            writer.field(field, "N")
        writer.point(2.012345, 3)
        writer.record("Town", "Town", "XX", 50, 1)
        writer.point(7, 4)
        writer.record("Other", "Other", "XX", 75, 0)
    for dataset in (land, places):
        archive_shapes(dataset)
    return path


def test_cached_map(tmp_path, monkeypatch, map_files):
    monkeypatch.setattr("common.CACHE", str(tmp_path))
    folder = tmp_path / "sitrep"
    folder.mkdir()
    for path in tmp_path.glob("ne_*.zip"):
        path.rename(folder / path.name)
    monkeypatch.setattr(sys, "argv", ["prepare_map.py", "--region", str(map_files)])
    prepare_map.main()
    path = folder / "maps" / "custom.geojson"
    saved = path.read_bytes()
    doc = json.loads(saved.decode("ascii"))
    assert doc["type"] == "FeatureCollection"
    assert doc["bbox"] == prepare_map.map_bounds([1, 1, 3, 5])
    assert doc["features"][1]["properties"]["name"] == "Town"
    monkeypatch.setattr(prepare_map, "build", lambda *_: {"invalid": float("nan")})
    with pytest.raises(ValueError):
        prepare_map.main()
    assert path.read_bytes() == saved
    assert list(path.parent.iterdir()) == [path]


def test_build_map(tmp_path, monkeypatch, map_files):
    target = tmp_path / "test.geojson"
    monkeypatch.setattr(sys, "argv", ["prepare_map.py", "--region", str(map_files),
                                     "--input-dir", str(tmp_path), "--output", str(target)])
    prepare_map.main()
    doc = json.loads(target.read_text(encoding="ascii"))
    assert doc["bbox"] == [0, -4, 4, 10]
    land, town = doc["features"]
    assert contains(land["geometry"], (1, 1))
    assert not contains(land["geometry"], (5, 1))
    assert town["properties"] == dict(name="Town", country="XX", population=50, capital=True)
    assert town["geometry"]["coordinates"] == [2.0123, 3]


def test_map_details(tmp_path, map_files):
    import shapefile
    from shapely.geometry import box, shape

    region = load_region(str(map_files))
    water = tmp_path / "ne_10m_rivers_lake_centerlines"
    with shapefile.Writer(str(water)) as writer:
        writer.field("featurecla", "C")
        writer.field("scalerank", "N")
        for kind in ("River (Intermittent)", "Lake Centerline", "Canal"):
            writer.line([[[-1, 2], [1, 2], [5, 2]]])
            writer.record(kind, 4)
        writer.line([[[-1, 3], [0, 3]]])
        writer.record("River", 1)
    archive_shapes(water)
    doc = prepare_map.build(region, tmp_path)
    land, river, town = doc["features"]
    assert river["properties"] == dict(kind="river", rank=4, intermittent=True)
    assert list(shape(river["geometry"]).coords) == [(0, 2), (4, 2)]

    lakes = tmp_path / "ne_10m_lakes"
    with shapefile.Writer(str(lakes)) as writer:
        writer.field("scalerank", "N")
        writer.poly([[[-1, 3], [-1, 8], [3, 8], [3, 3], [-1, 3]],
                     [[1, 4], [2, 4], [2, 5], [1, 5], [1, 4]]])
        writer.record(0)
    archive_shapes(lakes)
    lines = tmp_path / "ne_10m_admin_0_boundary_lines_land"
    with shapefile.Writer(str(lines)) as writer:
        writer.field("FEATURECLA", "C")
        for kind in ("Disputed (please verify)", "Lease limit", "Overlay limit"):
            writer.line([[[1, -6], [1, 12]], [[3, -6], [3, 12]]])
            writer.record(kind)
        writer.line([[[0, 1], [4, 1]]])
        writer.record("International boundary (verify)")
    archive_shapes(lines)
    doc = prepare_map.build(region, tmp_path)
    land, river, lake, disputed, border, town = doc["features"]
    assert lake["properties"] == dict(kind="lake", rank=0)
    assert contains(lake["geometry"], (0.5, 4.5))
    assert not contains(lake["geometry"], (1.5, 4.5))
    assert disputed["properties"] == dict(kind="border", disputed=True)
    assert shape(disputed["geometry"]).length == 28
    assert border["properties"] == dict(kind="border")
    for row in doc["features"]:
        geometry = shape(row["geometry"])
        assert geometry.is_valid and not geometry.is_empty
        assert box(*doc["bbox"]).covers(geometry)


def test_map_names_and_anchors(tmp_path, map_files):
    import shapefile
    from shapely.geometry import Point, box, shape

    region = load_region(str(map_files))
    limits = box(0, -4, 4, 10)
    assert "countries" not in prepare_map.build(region, tmp_path)
    country = tmp_path / "ne_10m_admin_0_countries"
    rings = [[[-2, 0], [-2, 6], [3, 6], [3, 0], [-2, 0]],
             [[1, 2], [2, 2], [2, 4], [1, 4], [1, 2]]]
    with shapefile.Writer(str(country)) as writer:
        for field in ("NAME", "NAME_LONG", "TYPE"):
            writer.field(field, "C")
        writer.poly(rings)
        writer.record("The Western Territory", "West", "Country")
        writer.poly([[[4, 0], [4, 3], [6, 3], [6, 0], [4, 0]]])
        writer.record("Outside", "", "Country")
        for name, kind in (("Unknown", "Country"), ("Station", "Lease")):
            writer.poly(rings)
            writer.record(name, "", kind)
    archive_shapes(country)
    water = tmp_path / "ne_10m_rivers_lake_centerlines"
    with shapefile.Writer(str(water)) as writer:
        writer.field("NAME_EN", "C")
        writer.field("NAME", "C")
        for i, names in enumerate((("River One", "Local"), ("-99", "River Two"), ("", "Unnamed"))):
            writer.line([[[-1, i], [2, i]]])
            writer.record(*names)
    archive_shapes(water)
    lake = tmp_path / "ne_10m_lakes"
    with shapefile.Writer(str(lake)) as writer:
        writer.field("name", "C")
        writer.poly(rings)
        writer.record("Lake   One")
    archive_shapes(lake)
    doc = prepare_map.build(region, tmp_path)
    land, first, second, unnamed, lake, town = doc["features"]
    assert first["properties"]["name"] == "River One"
    assert second["properties"]["name"] == "River Two"
    assert "name" not in unnamed["properties"]
    assert lake["properties"]["name"] == "Lake One"
    label, = doc["countries"]
    assert label["name"] == "West"
    assert len(label["clearance"]) == len(label["anchors"])
    assert min(label["clearance"]) > 0
    area = shape(lake["geometry"])
    for anchors in (lake["properties"]["anchors"], label["anchors"]):
        assert len(anchors) > 1
        assert all(area.contains(Point(p)) and limits.contains(Point(p)) for p in anchors)
