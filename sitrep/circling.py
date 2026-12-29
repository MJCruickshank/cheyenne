import math


_LIMITS = {
    'aviation': (100, 90, 250, 8, 420),
    'maritime': (360, 300, 60, 0.4, 60),
}


def _turn(points, center, min_radius):
    cx, cy = center
    vectors = [(x - cx, y - cy) for x, y in points]
    radii = [math.hypot(x, y) for x, y in vectors]
    radius = sum(radii) / len(radii)
    if radius < min_radius or min(radii) < radius * 0.5 or max(radii) > radius * 1.5:
        return None
    if math.hypot(*points[-1]) > radius * 0.8:
        return None
    angles = [math.degrees(math.atan2(x*v - y*u, x*u + y*v))
              for (x, y), (u, v) in zip(vectors[1:], vectors)]
    turn = sum(angles)
    if abs(turn) < 315 or abs(turn) < 0.9 * sum(map(abs, angles)):
        return None
    if max(map(abs, angles)) > 100 or angles[0] * turn <= 0:
        return None
    return dict(direction='clockwise' if turn < 0 else 'counterclockwise',
                degrees=round(abs(turn)), radius_m=round(radius))


def detect(category, samples):
    if category not in _LIMITS or len(samples) < 7:
        return None
    max_gap, min_time, min_radius, min_speed, max_speed = _LIMITS[category]
    end, lon, lat = samples[-1]
    north = math.radians(lat)
    sin_lat, cos_lat = math.sin(north), math.cos(north)
    points = [(0, 0)]
    left = right = top = bottom = 0
    last = end
    for start, x, y in reversed(samples[:-1]):
        gap = last - start
        if not 0 < gap <= max_gap:
            break
        longitude = math.radians(x - lon)
        latitude = math.radians(y)
        axial = math.cos(latitude) * math.cos(longitude)
        if math.sin(latitude) * sin_lat + axial * cos_lat <= 0:
            break
        east = math.cos(latitude) * math.sin(longitude)
        up = math.sin(latitude) * cos_lat - axial * sin_lat
        point = east * 6371000, up * 6371000
        step = math.dist(points[-1], point)
        if not min_speed * gap <= step <= max_speed * gap:
            break
        last = start
        points.append(point)
        left, right = min(left, point[0]), max(right, point[0])
        bottom, top = min(bottom, point[1]), max(top, point[1])
        if len(points) < 7 or end - start < min_time:
            continue
        width, height = right - left, top - bottom
        if min(width, height) < min_radius or math.hypot(*point) > max(width, height) * 0.5:
            continue
        turn = _turn(points, ((left + right) / 2, (top + bottom) / 2), min_radius)
        if turn:
            return dict(start=start, end=end, samples=len(points), **turn)
    return None
