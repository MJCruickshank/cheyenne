import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import common
from sitrep.regions import load_region, map_area, map_path


def map_bounds(bounds):
    west, south, east, north = bounds
    dx = (east - west) / 2
    dy = (north - south) * 1.25
    return [round(x, 4) for x in (max(-180, west - dx), max(-90, south - dy),
                                 min(180, east + dx), min(90, north + dy))]


def feature(geometry, **properties):
    return {"type": "Feature", "properties": properties, "geometry": geometry}


def label_name(data, *fields):
    for field in fields:
        value = data.get(field)
        if isinstance(value, str):
            name = " ".join(value.split())
            if name.casefold() not in ("", "-", "-99", "unknown", "unnamed", "null", "none", "n/a"):
                return name
    return None


def label_anchors(geometry, spacing=None):
    from shapely import contains_xy, get_parts

    parts = sorted((p for p in get_parts(geometry) if p.geom_type == "Polygon" and p.area),
                   key=lambda p: p.area, reverse=True)
    anchors = []
    for part in parts[:4]:
        x0, y0, x1, y1 = part.bounds
        columns = max(3, round((x1 - x0) / spacing)) if spacing else 3
        rows = max(3, round((y1 - y0) / spacing)) if spacing else 3
        center = part.representative_point()
        candidates = [(center.x, center.y)]
        candidates.extend((x0 + (i + 0.5) * (x1 - x0) / columns, y0 + (j + 0.5) * (y1 - y0) / rows)
                          for i in range(columns) for j in range(rows))
        for x, y in candidates:
            point = [round(x, 5), round(y, 5)]
            if point not in anchors and contains_xy(part, *point):
                anchors.append(point)
    return anchors


def country_labels(folder, bounds):
    import shapefile
    from shapely import distance, make_valid, points
    from shapely.geometry import box, shape

    path = folder / "ne_10m_admin_0_countries.zip"
    if not path.is_file():
        return []
    limits = box(*bounds)
    spacing = max(bounds[2] - bounds[0], bounds[3] - bounds[1]) / 16
    labels = []
    with shapefile.Reader(str(path)) as dataset:
        names = ("name", "name_long", "name_en", "admin", "type")
        fields = [f[0] for f in dataset.fields[1:] if f[0].lower() in names]
        for record in dataset.iterShapeRecords(fields=fields or None, bbox=bounds):
            data = {k.lower(): v for k, v in record.record.as_dict().items()}
            name = label_name(data, "name", "name_en", "admin")
            short = label_name(data, "name_long")
            if short and (not name or len(short) < len(name)):
                name = short
            if not name or data.get("type") == "Lease":
                continue
            geometry = shape(record.shape.__geo_interface__)
            if not geometry.is_valid:
                geometry = make_valid(geometry)
            part = geometry.intersection(limits)
            if part.area:
                anchors = label_anchors(part, spacing)
                if anchors:
                    edges = distance(geometry.boundary, points(anchors))
                    clearance = [round(float(value), 5) for value in edges]
                    labels.append((part.area, dict(name=name, anchors=anchors, clearance=clearance)))
    return [label for _, label in sorted(labels, key=lambda pair: -pair[0])]


def clipped_features(record, limits, tolerance, **properties):
    from shapely import make_valid, set_precision
    from shapely.geometry import mapping, shape
    from shapely.ops import orient

    geometry = shape(record.__geo_interface__)
    if not geometry.is_valid:
        geometry = make_valid(geometry)
    clipped = geometry.intersection(limits)
    if clipped.is_empty:
        return
    result = set_precision(clipped.simplify(tolerance), 0.0001)
    line = properties.get("kind") in ("border", "river")
    types = ("LineString", "MultiLineString") if line else ("Polygon", "MultiPolygon")
    parts = result.geoms if result.geom_type == "GeometryCollection" else [result]
    for part in parts:
        if not part.is_empty and part.geom_type in types:
            item = feature(mapping(part if line else orient(part)), **properties)
            if properties.get("kind") == "lake" and properties.get("name"):
                item["properties"]["anchors"] = label_anchors(part)
            yield item


def map_details(folder, bounds, limits, tolerance):
    import shapefile

    for kind, name in (("river", "rivers_lake_centerlines"), ("lake", "lakes"),
                       ("border", "admin_0_boundary_lines_land")):
        path = folder / ("ne_10m_" + name + ".zip")
        if not path.is_file():
            continue
        with shapefile.Reader(str(path)) as dataset:
            keys = ("featurecla", "scalerank", "name_en", "name")
            fields = [f[0] for f in dataset.fields[1:] if f[0].lower() in keys]
            for record in dataset.iterShapeRecords(fields=fields or None, bbox=bounds):
                data = {k.lower(): v for k, v in record.record.as_dict().items()}
                category = (data.get("featurecla") or "").lower()
                if kind == "river" and category in ("lake centerline", "canal"):
                    continue
                if kind == "border" and category in ("overlay limit", "lease limit"):
                    continue
                properties = {"kind": kind}
                if kind == "border" and category.startswith(("disputed", "line of control")):
                    properties["disputed"] = True
                if kind == "river" and "intermittent" in category:
                    properties["intermittent"] = True
                if kind in ("river", "lake"):
                    label = label_name(data, "name_en", "name")
                    if label:
                        properties["name"] = label
                rank = data.get("scalerank")
                if kind != "border" and isinstance(rank, int) and 0 <= rank <= 12:
                    properties["rank"] = rank
                yield from clipped_features(record.shape, limits, tolerance, **properties)


def build(region, folder):
    import shapefile
    from shapely.geometry import box

    limits = zip(map_bounds(region["bbox"]), map_area(region))
    bounds = [min(pair) if i < 2 else max(pair) for i, pair in enumerate(limits)]
    west, south, east, north = bounds
    limits = box(*bounds)
    tolerance = max(east - west, north - south) / 20000
    features = []
    with shapefile.Reader(str(folder / "ne_10m_land.zip")) as land:
        for record in land.iterShapes(bbox=bounds):
            features.extend(clipped_features(record, limits, tolerance))
    features.extend(map_details(folder, bounds, limits, tolerance))

    cities = []
    with shapefile.Reader(str(folder / "ne_10m_populated_places_simple.zip")) as places:
        for place in places.iterShapeRecords(bbox=bounds):
            x, y = place.shape.points[0]
            if not (west <= x <= east and south <= y <= north):
                continue
            fields = place.record.as_dict()
            country = fields["iso_a2"]
            name = unicodedata.normalize("NFKD", fields["nameascii"] or fields["name"])
            name = name.encode("ascii", "ignore").decode().strip()
            if not name or not re.fullmatch("[A-Z]{2}", country):
                continue
            point = {"type": "Point", "coordinates": [round(x, 4), round(y, 4)]}
            cities.append(feature(point, name=name, country=country, capital=bool(fields["adm0cap"]),
                                  population=max(0, int(fields["pop_max"] or 0))))
    cities.sort(key=lambda f: -f["properties"]["population"])
    result = {"type": "FeatureCollection", "bbox": bounds, "features": features + cities}
    countries = country_labels(folder, bounds)
    if countries:
        result["countries"] = countries
    return result


def main():
    parser = argparse.ArgumentParser(description="Prepare a regional map from Natural Earth files.")
    parser.add_argument("--region", required=True, help="Use a region name or a JSON file.")
    parser.add_argument("--input-dir", type=Path, default=Path(common.CACHE) / "sitrep")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    region = load_region(args.region)
    target = args.output or map_path(region["id"])
    try:
        data = build(region, args.input_dir)
    except ImportError:
        parser.error("Install pyshp and shapely. See docs/sitrep.md.")
    except FileNotFoundError:
        parser.error("Get the Natural Earth files. See docs/sitrep.md.")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=target.parent, delete=False)
    try:
        with temporary:
            json.dump(data, temporary, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
            temporary.write("\n")
        Path(temporary.name).replace(target)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    print(target)


if __name__ == "__main__":
    main()
