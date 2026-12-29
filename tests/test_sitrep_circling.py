import math

import pytest

from sitrep.circling import detect


def track(angles, radius=2500, interval=35, lon=-79, lat=22):
    samples = []
    for i, angle in enumerate(angles):
        x = radius * math.cos(math.radians(angle)) / (111195 * math.cos(math.radians(lat)))
        y = radius * math.sin(math.radians(angle)) / 111195
        samples.append((1000 + i * interval, (lon + x + 180) % 360 - 180, lat + y))
    return samples


def test_aircraft_turn_across_dateline():
    samples = track(range(0, 361, 45), lon=179.99)
    result = detect('aviation', samples)
    assert result['direction'] == 'counterclockwise'
    assert result['end'] == samples[-1][0]
    assert result['start'] == samples[-result['samples']][0]
    assert 315 <= result['degrees'] <= 361
    assert result['radius_m'] == pytest.approx(2500, rel=0.1)


def test_ship_turn_after_earlier_gap():
    samples = track(range(360, -1, -30), radius=300, interval=75)
    result = detect('maritime', [(5, -79, 22)] + samples)
    assert result['direction'] == 'clockwise'
    assert result['end'] == samples[-1][0]
    assert result['radius_m'] == pytest.approx(300, rel=0.1)
    assert 315 <= result['degrees'] <= 361


def test_irregular_samples_and_interrupted_turn():
    samples = track([5, 39, 82, 129, 158, 196, 244, 284, 308, 339, 365])
    samples = [(time + i % 3 * 3, x + (i % 2) * 0.0002, y) for i, (time, x, y) in enumerate(samples)]
    result = detect('aviation', samples)
    assert result['direction'] == 'counterclockwise'
    assert result['end'] == samples[-1][0]
    time, x, y = samples[5]
    for interrupted in [(time, x - 180, -y), (time, x + 1, y), samples[4]]:
        assert detect('aviation', samples[:5] + [interrupted] + samples[6:]) is None


@pytest.mark.parametrize('angles', [
    range(0, 361, 90),
    range(0, 301, 30),
    [0, 45, 90, 135, 180, 135, 90, 45, 0],
    [0, 45, 90, 135, 270, 315, 360],
    [0, 45, 90, 135, 90, 135, 180, 225, 270, 315, 360],
])
def test_incomplete_or_inconsistent_turn(angles):
    assert detect('aviation', track(angles)) is None


@pytest.mark.parametrize('category, radius, interval', [
    ('aviation', 200, 15),
    ('aviation', 50000, 30),
    ('aviation', 3000, 110),
    ('maritime', 30, 60),
    ('maritime', 30000, 60),
    ('maritime', 1000, 370),
])
def test_noise_speed_and_gaps(category, radius, interval):
    assert detect(category, track(range(0, 361, 45), radius, interval)) is None


def test_turn_must_end_at_last_position():
    samples = track(range(0, 361, 45))
    time, x, y = samples[-1]
    for last in [(time + 35, x, y), (time + 35, x + 0.07, y), (time + 500, x, y)]:
        assert detect('aviation', samples + [last]) is None
    assert detect('aviation', [(i * 35, -79 + i * 0.01, 22) for i in range(50)]) is None
