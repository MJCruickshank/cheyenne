import adsb

from .regions import area_for, distance_nm


INTERVAL = 240


def covers(area, row):
    lon, lat = row['geometry']['coordinates']
    return distance_nm(lon, lat, area['lon'], area['lat']) <= area['radius_nm']


def aircraft_circles(region):
    area = area_for(region, 'aviation')
    if 'aviation_radius_nm' in region:
        lon, lat = region['center']
        return [(lat, lon, region['aviation_radius_nm'])]
    return adsb.circles(area['bbox'], max_circles=21 if region.get('wide_traffic') else adsb.MAX_CIRCLES)


def searches(region):
    circles = aircraft_circles(region)
    if not circles:
        return []
    if 'view_bbox' in region:
        w, s, e, n = region['view_bbox']
        x, y = (w + e) / 2, (s + n) / 2
    else:
        x, y = region['center']
    return sorted(circles, key=lambda c: distance_nm(c[1], c[0], x, y))


def next_area(region, samples):
    circles = searches(region)
    if not circles:
        return None
    last = samples.get('adsblol', {}).get('area', {})
    index = last.get('index', 0) % len(circles)
    lat, lon, radius = circles[index]
    return dict(index=index + 1, total=len(circles), lat=round(lat, 4), lon=round(lon, 4), radius_nm=radius)


def schedule(region, due, samples):
    area = next_area(region, samples)
    if not area:
        return due
    result = []
    circles = searches(region)
    first = circles.pop(area['index'] - 1)
    for source, worker in due:
        if source['id'] in ('adsbfi', 'adsblol'):
            selected = [first] + circles if source['id'] == 'adsbfi' else [first]
            source = dict(source, _circles=selected, _area=area)
        result.append((source, worker))
    return result
