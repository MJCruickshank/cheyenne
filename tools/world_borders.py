import shapefile
from shapely import get_parts, line_merge, make_valid
from shapely.geometry import MultiLineString, shape

from tools.prepare_map import label_anchors


def boundaries(cache):
    lines = {False: [], True: []}
    with shapefile.Reader(str(cache / 'ne_10m_admin_0_boundary_lines_land.zip')) as reader:
        for record in reader.iterShapeRecords(fields=['FEATURECLA']):
            kind = record.record[0].lower()
            if kind not in ('overlay limit', 'lease limit'):
                lines[not kind.startswith('international')].extend(get_parts(shape(record.shape.__geo_interface__)))
    for disputed, segments in lines.items():
        merged = line_merge(MultiLineString(segments)).simplify(0.055, preserve_topology=False)
        paths = []
        for line in get_parts(merged):
            points = [[round(x, 3), round(y, 3)] for x, y in line.coords]
            if len(points) > 1 and len(set(map(tuple, points))) > 1:
                paths.append(points)
        yield dict(type='Feature', properties=dict(disputed=disputed),
                   geometry=dict(type='MultiLineString', coordinates=paths))


def labels(cache):
    items = []
    fields = ['NAME', 'NAME_LONG', 'MIN_LABEL', 'TYPE', 'POP_EST']
    with shapefile.Reader(str(cache / 'ne_10m_admin_0_countries.zip')) as reader:
        for row in reader.iterShapeRecords(fields=fields):
            record = row.record.as_dict()
            if record['TYPE'] == 'Lease' or record['POP_EST'] <= 0:
                continue
            area = shape(row.shape.__geo_interface__)
            if not area.is_valid:
                area = make_valid(area)
            points = label_anchors(area)
            if not points:
                continue
            name = min(record['NAME'], record['NAME_LONG'], key=len)
            items.append((-area.area, [name, record['MIN_LABEL'], points]))
    return [entry for _, entry in sorted(items)]


def political_map(cache):
    return dict(type='FeatureCollection', features=list(boundaries(cache)), labels=labels(cache))
